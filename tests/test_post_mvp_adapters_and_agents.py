"""Tests for Post-MVP adapters (P4-10..P4-13) and deferred agents (P4-20..P4-24)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agents import (
    DESIGN_TEAM_AGENTS,
    AgentRuntimeContext,
    ArchitectureAgent,
    DesignEvidenceAuditorAgent,
    DesignIntelligenceSupervisor,
    RequirementTraceabilityAgent,
    RuntimeBehaviourAgent,
    SecurityAgent,
)
from core.approvals import ApprovalGate
from core.artifact_store import ProtectedArtifactStore
from core.contracts import (
    Actor,
    ActorKind,
    AgentIdentifier,
    AgentInput,
    AgentPermissions,
    ApprovalDecision,
    EvidenceType,
    ExecutionLimits,
    FindingCategory,
    Severity,
)
from core.contracts.helpers import ApprovalActionType
from core.events import AuditLogStore, EventEmitter, EventLog
from core.execution_worker import ExecutionWorker
from core.tool_registry import FindingMapper, FindingStore, ToolPermissionError, ToolRegistry
from infrastructure.sandbox import SandboxPolicy, SandboxResult, SandboxRunner
from integrations import (
    InMemoryMcpTransport,
    McpClientWrapper,
    McpToolSpec,
    PinnedMcpServer,
    parse_axe_json,
    parse_lighthouse_json,
    parse_semgrep_json,
    parse_storybook_json,
    parse_trivy_json,
    register_all_tools,
)
from integrations.mcp_client.wrapper import McpCallResponse, compute_manifest_checksum


class _MultiToolStubRunner(SandboxRunner):
    """Deterministic stub SandboxRunner returning valid tool artifacts per command."""

    def __init__(self, *, timeout_tools: set[str] | None = None) -> None:
        self.commands: list[list[str]] = []
        self.timeout_tools = timeout_tools or set()

    def run(
        self,
        *,
        policy: SandboxPolicy,
        command: list[str],
        workspace_dir: Path | None,
        scope_globs: list[str],
        run_id: str | None = None,
    ) -> SandboxResult:
        self.commands.append(list(command))
        joined = " ".join(command)
        if any(t in joined for t in self.timeout_tools):
            return SandboxResult(
                run_id=run_id or "run-to",
                exit_code=None,
                stdout="",
                stderr="timed out",
                timed_out=True,
                cancelled=False,
                duration_ms=100,
                artifact_files={},
                command_executed=command,
                isolation_mode="stub",
            )
        if "semgrep" in joined:
            payload = {
                "results": [
                    {
                        "check_id": "python.lang.security.audit.exec-used",
                        "path": "src/app.py",
                        "start": {"line": 4, "col": 1},
                        "end": {"line": 4, "col": 12},
                        "extra": {
                            "severity": "ERROR",
                            "message": "Dangerous exec() usage",
                            "fix": "Remove exec()",
                            "metadata": {"category": "security"},
                        },
                    }
                ],
                "errors": [],
            }
            return SandboxResult(
                run_id=run_id or "run-sg",
                exit_code=1,
                stdout="semgrep finished",
                stderr="",
                timed_out=False,
                cancelled=False,
                duration_ms=20,
                artifact_files={"semgrep.json": json.dumps(payload).encode("utf-8")},
                command_executed=command,
                isolation_mode="stub",
            )
        if "trivy" in joined:
            payload = {
                "Results": [
                    {
                        "Target": "requirements.txt",
                        "Vulnerabilities": [
                            {
                                "VulnerabilityID": "CVE-2026-0001",
                                "PkgName": "urllib3",
                                "InstalledVersion": "1.26.0",
                                "FixedVersion": "2.2.0",
                                "Severity": "HIGH",
                                "Title": "HTTP header smuggling",
                            }
                        ],
                        "Misconfigurations": [],
                    }
                ]
            }
            return SandboxResult(
                run_id=run_id or "run-trivy",
                exit_code=0,
                stdout="trivy finished",
                stderr="",
                timed_out=False,
                cancelled=False,
                duration_ms=25,
                artifact_files={"trivy.json": json.dumps(payload).encode("utf-8")},
                command_executed=command,
                isolation_mode="stub",
            )
        if "axe" in joined:
            payload = {
                "url": "http://127.0.0.1:3000",
                "passes": [{"id": "html-has-lang"}],
                "violations": [
                    {
                        "id": "color-contrast",
                        "impact": "serious",
                        "help": "Insufficient color contrast",
                        "helpUrl": "https://dequeuniversity.com/rules/axe/4.9/color-contrast",
                        "nodes": [{"target": ["button.primary"]}],
                    }
                ],
            }
            return SandboxResult(
                run_id=run_id or "run-axe",
                exit_code=1,
                stdout="axe done",
                stderr="",
                timed_out=False,
                cancelled=False,
                duration_ms=15,
                artifact_files={"axe-report.json": json.dumps(payload).encode("utf-8")},
                command_executed=command,
                isolation_mode="stub",
            )
        if "storybook" in joined:
            payload = {
                "numTotalTests": 3,
                "numPassedTests": 3,
                "numFailedTests": 0,
                "testResults": [],
            }
            return SandboxResult(
                run_id=run_id or "run-sb",
                exit_code=0,
                stdout="storybook done",
                stderr="",
                timed_out=False,
                cancelled=False,
                duration_ms=15,
                artifact_files={"storybook-report.json": json.dumps(payload).encode("utf-8")},
                command_executed=command,
                isolation_mode="stub",
            )
        if "lighthouse" in joined:
            payload = {
                "finalDisplayedUrl": "http://127.0.0.1:3000",
                "categories": {
                    "performance": {"score": 0.95},
                    "accessibility": {"score": 0.91},
                },
            }
            return SandboxResult(
                run_id=run_id or "run-lh",
                exit_code=0,
                stdout="lh done",
                stderr="",
                timed_out=False,
                cancelled=False,
                duration_ms=20,
                artifact_files={"lighthouse-report.json": json.dumps(payload).encode("utf-8")},
                command_executed=command,
                isolation_mode="stub",
            )
        pw_rep = {"stats": {"expected": 2, "unexpected": 0, "flaky": 0}, "suites": []}
        return SandboxResult(
            run_id=run_id or "run-pw",
            exit_code=0,
            stdout="pw done",
            stderr="",
            timed_out=False,
            cancelled=False,
            duration_ms=15,
            artifact_files={
                "playwright-report.json": json.dumps(pw_rep).encode("utf-8"),
                "view.png": b"\x89PNG\r\n\x1a\npw",
                "console.log": b"[CONSOLE:INFO] clean\n",
            },
            command_executed=command,
            isolation_mode="stub",
        )

    def cancel(self, run_id: str) -> bool:
        return False


def _setup_stack(tmp_path: Path, *, timeout_tools: set[str] | None = None):
    log = EventLog()
    emitter = EventEmitter(log)
    audit = AuditLogStore()
    store = ProtectedArtifactStore(tmp_path / "artifacts")
    fstore = FindingStore()
    gate = ApprovalGate(emitter=emitter, audit_log=audit)
    stub = _MultiToolStubRunner(timeout_tools=timeout_tools)
    worker = ExecutionWorker(artifact_store=store, runner=stub)
    reg = register_all_tools(
        ToolRegistry(
            emitter=emitter,
            audit_log=audit,
            approval_gate=gate,
            finding_mapper=FindingMapper(fstore),
        )
    )
    return log, emitter, audit, store, fstore, gate, worker, reg, stub


def test_semgrep_trivy_and_ui_parsers_and_registry_dispatch(tmp_path: Path) -> None:
    _, _, _, store, fstore, _, worker, reg, _ = _setup_stack(tmp_path)

    sg_counts, sg_findings = parse_semgrep_json(
        json.dumps(
            {
                "results": [
                    {
                        "check_id": "rule.sql",
                        "path": "src/db.py",
                        "start": {"line": 10},
                        "extra": {"severity": "WARNING", "message": "Raw SQL"},
                    }
                ]
            }
        ),
        evidence_ref="artifact:sg-1",
    )
    assert sg_counts == {"findings_count": 1, "errors_count": 0}
    assert sg_findings[0].severity == Severity.MEDIUM

    tr_counts, tr_findings = parse_trivy_json(
        json.dumps(
            {
                "Results": [
                    {
                        "Target": "Dockerfile",
                        "Misconfigurations": [
                            {"ID": "DS002", "Severity": "HIGH", "Message": "Root user"}
                        ],
                    }
                ]
            }
        ),
        evidence_ref="artifact:tr-1",
    )
    assert tr_counts == {"vulnerabilities_count": 0, "misconfigs_count": 1}
    assert tr_findings[0].rule_id == "DS002"

    axe_c, axe_f = parse_axe_json(
        json.dumps(
            {
                "passes": [],
                "violations": [{"id": "label", "impact": "moderate", "help": "Missing label"}],
            }
        ),
        evidence_ref="artifact:axe-1",
    )
    assert axe_c["violations_count"] == 1
    assert axe_f[0].category == FindingCategory.ACCESSIBILITY

    sb_c, sb_f = parse_storybook_json(
        json.dumps(
            {
                "numTotalTests": 2,
                "numPassedTests": 1,
                "numFailedTests": 1,
                "testResults": [
                    {
                        "name": "Button.stories.tsx",
                        "assertionResults": [
                            {
                                "status": "failed",
                                "fullName": "Button/Primary",
                                "failureMessages": ["broken"],
                            }
                        ],
                    }
                ],
            }
        ),
        evidence_ref="artifact:sb-1",
    )
    assert sb_c["failed"] == 1 and sb_f[0].category == FindingCategory.DESIGN

    lh_s, lh_fail, lh_f = parse_lighthouse_json(
        json.dumps({"categories": {"performance": {"score": 0.45}}}),
        evidence_ref="artifact:lh-1",
        min_score=0.8,
    )
    assert lh_s["performance"] == 0.45 and lh_fail == ["performance"] and len(lh_f) == 1

    # Dispatch Storybook and Lighthouse cleanly through ToolRegistry
    from core.tool_registry import ToolInvocationContext

    ai = AgentInput(
        project_id="proj-1",
        task_id="TASK-301",
        attempt=1,
        agent=AgentIdentifier.DESIGN_INTELLIGENCE_SUPERVISOR,
        objective="Check UI quality",
        scope=["apps/web/**"],
        acceptance_criteria=["Storybook and Lighthouse pass"],
        context_refs=[],
        allowed_tools=["test.storybook", "audit.lighthouse"],
        permissions=AgentPermissions(),
        limits=ExecutionLimits(timeout_s=60, max_tool_calls=10),
    )
    tctx = ToolInvocationContext(
        project_id="proj-1",
        task_id="TASK-301",
        attempt=1,
        attempt_id="att_301",
        agent_input=ai,
        workspace_dir=tmp_path,
        worker=worker,
        artifact_store=store,
    )
    sb_out = reg.invoke(tool_name="test.storybook", arguments={}, ctx=tctx)
    lh_out = reg.invoke(tool_name="audit.lighthouse", arguments={"min_score": 0.8}, ctx=tctx)
    assert sb_out.data["passed"] == 3
    assert lh_out.data["scores"]["performance"] == 0.95
    assert fstore.list_findings(project_id="proj-1") == []


def test_mcp_client_wrapper_pinned_versions_checksum_and_gate3(tmp_path: Path) -> None:
    digest = compute_manifest_checksum("qag-docs-mcp@1.4.2")
    with pytest.raises(ValueError):
        PinnedMcpServer(server_id="docs", version="latest", checksum_sha256=digest)
    with pytest.raises(ValueError):
        PinnedMcpServer(server_id="docs", version="^1.4.0", checksum_sha256=digest)
    with pytest.raises(ValueError):
        PinnedMcpServer(server_id="docs", version="1.4.2", checksum_sha256="bad-sha")

    server = PinnedMcpServer(server_id="docs", version="1.4.2", checksum_sha256=digest)
    transport = InMemoryMcpTransport(server=server)
    transport.register_handler(
        "search_docs", lambda args: {"matches": [f"doc:{args['query']}"]}
    )

    _, _, audit, store, _, gate, worker, reg, _ = _setup_stack(tmp_path)
    wrapper = McpClientWrapper(server=server, transport=transport)
    registered = wrapper.register_tools(
        reg,
        [
            McpToolSpec(
                mcp_tool_name="search_docs",
                registry_name="mcp.docs.search",
                description="Pinned MCP docs lookup",
                input_schema={
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["query"],
                    "properties": {"query": {"type": "string", "minLength": 1}},
                },
                output_schema={
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["matches"],
                    "properties": {"matches": {"type": "array", "items": {"type": "string"}}},
                },
                requires_approval=True,
                approval_action_type=ApprovalActionType.OTHER,
            )
        ],
    )
    assert registered == ["mcp.docs.search"]

    from core.approvals import ApprovalRequiredError
    from core.tool_registry import ToolInvocationContext

    ai = AgentInput(
        project_id="proj-1",
        task_id="TASK-302",
        attempt=1,
        agent=AgentIdentifier.REQUIREMENT_TRACEABILITY,
        objective="Search pinned docs MCP",
        scope=["docs/**"],
        acceptance_criteria=["Returns grounded docs"],
        context_refs=[],
        allowed_tools=["mcp.docs.search"],
        permissions=AgentPermissions(),
        limits=ExecutionLimits(timeout_s=30, max_tool_calls=5),
    )
    tctx = ToolInvocationContext(
        project_id="proj-1",
        task_id="TASK-302",
        attempt=1,
        attempt_id="att_302",
        agent_input=ai,
        workspace_dir=tmp_path,
        worker=worker,
        artifact_store=store,
    )
    with pytest.raises(ApprovalRequiredError):
        reg.invoke(tool_name="mcp.docs.search", arguments={"query": "auth"}, ctx=tctx)

    gate.record_decision(
        project_id="proj-1",
        subject_ref="task:TASK-302",
        action_type=ApprovalActionType.OTHER,
        decision=ApprovalDecision.APPROVE,
        actor=Actor(kind=ActorKind.USER, name="dev"),
    )
    out = reg.invoke(tool_name="mcp.docs.search", arguments={"query": "auth"}, ctx=tctx)
    assert out.data["matches"] == ["doc:auth"]
    assert store.verify_integrity(out.evidence[0].artifact_ref, out.evidence[0].checksum_sha256)
    assert any(e.action == "tool.mcp.docs.search" for e in audit.list_entries("proj-1"))

    # Mismatched runtime server version fails closed
    class _DriftedTransport:
        def call_tool(self, *, server, tool_name, arguments):
            return McpCallResponse(
                reported_version="9.9.9",
                reported_checksum=server.checksum_sha256,
                data={"matches": []},
            )

    drifted = McpClientWrapper(server=server, transport=_DriftedTransport())
    drifted.register_tools(
        reg,
        [
            McpToolSpec(
                mcp_tool_name="search_docs",
                registry_name="mcp.docs.search",
                description="Drifted MCP",
                input_schema={"type": "object"},
                output_schema={"type": "object"},
            )
        ],
    )
    with pytest.raises(ToolPermissionError):
        reg.invoke(tool_name="mcp.docs.search", arguments={"query": "auth"}, ctx=tctx)


def test_post_mvp_specialist_agents_requirement_arch_security_runtime(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    (ws / "core").mkdir(parents=True)
    (ws / "src").mkdir(parents=True)
    (ws / "core" / "service.py").write_text("import apps.api.main\n", encoding="utf-8")
    (ws / "src" / "app.py").write_text("exec('1+1')\n", encoding="utf-8")

    _, emitter, _, store, fstore, _, worker, reg, _ = _setup_stack(tmp_path)

    def _ctx(attempt_id: str, **extras):
        return AgentRuntimeContext(
            project_id="proj-1",
            attempt_id=attempt_id,
            workspace_dir=ws,
            tool_registry=reg,
            worker=worker,
            artifact_store=store,
            emitter=emitter,
            extras=extras,
        )

    # P4-20 RequirementTraceabilityAgent
    req_agent = RequirementTraceabilityAgent()
    req_out = req_agent.run(
        AgentInput(
            project_id="proj-1",
            task_id="TASK-401",
            attempt=1,
            agent=AgentIdentifier.REQUIREMENT_TRACEABILITY,
            objective="Verify req traceability",
            scope=["core/**"],
            acceptance_criteria=["All requirements traced"],
            context_refs=["req:REQ-1", "req:REQ-2", "file:core/service.py"],
            allowed_tools=["fs.read"],
            permissions=AgentPermissions(),
            limits=ExecutionLimits(timeout_s=30, max_tool_calls=5),
        ),
        _ctx("att_req_1", requirement_links={"REQ-1": ["core/service.py"]}),
    )
    assert req_out.status == "completed_unverified"
    assert len(req_out.findings) == 1
    assert req_out.findings[0].rule_id == "traceability::uncovered::REQ-2"

    # P4-21 ArchitectureAgent
    arch_agent = ArchitectureAgent()
    arch_out = arch_agent.run(
        AgentInput(
            project_id="proj-1",
            task_id="TASK-402",
            attempt=1,
            agent=AgentIdentifier.ARCHITECTURE,
            objective="Check module boundaries",
            scope=["core/**"],
            acceptance_criteria=["No cycles or layer leaks"],
            context_refs=["file:core/service.py"],
            allowed_tools=["fs.read"],
            permissions=AgentPermissions(),
            limits=ExecutionLimits(timeout_s=30, max_tool_calls=5),
        ),
        _ctx(
            "att_arch_1",
            forbidden_imports={"core/": ["apps."]},
            module_edges=[("core.a", "core.b"), ("core.b", "core.a")],
        ),
    )
    assert arch_out.status == "completed_unverified"
    assert {f.rule_id for f in arch_out.findings} == {
        "arch::boundary_violation",
        "arch::dependency_cycle",
    }

    # P4-22 SecurityAgent
    sec_agent = SecurityAgent()
    sec_out = sec_agent.run(
        AgentInput(
            project_id="proj-1",
            task_id="TASK-403",
            attempt=1,
            agent=AgentIdentifier.SECURITY,
            objective="Scan and triage security issues",
            scope=["src/**"],
            acceptance_criteria=["No high/critical issues"],
            context_refs=[],
            allowed_tools=["scan.semgrep", "scan.trivy"],
            permissions=AgentPermissions(),
            limits=ExecutionLimits(timeout_s=60, max_tool_calls=5),
        ),
        _ctx("att_sec_1"),
    )
    assert sec_out.status == "completed_unverified"
    assert len(sec_out.findings) == 2
    assert sec_out.handoff_requests[0].target_agent == AgentIdentifier.IMPLEMENTATION
    persisted_sec = fstore.list_findings(project_id="proj-1", task_id="TASK-403")
    assert len(persisted_sec) == 2
    assert all(f.certainty == "agent_reported_unverified" for f in persisted_sec)

    # Blocked when scanners disallowed
    sec_blocked = sec_agent.run(
        AgentInput(
            project_id="proj-1",
            task_id="TASK-403",
            attempt=2,
            agent=AgentIdentifier.SECURITY,
            objective="Scan",
            scope=["src/**"],
            acceptance_criteria=["Clean"],
            context_refs=[],
            allowed_tools=["fs.read"],
            permissions=AgentPermissions(),
            limits=ExecutionLimits(timeout_s=30, max_tool_calls=5),
        ),
        _ctx("att_sec_2"),
    )
    assert sec_blocked.status == "blocked"

    # P4-23 RuntimeBehaviourAgent
    rt_agent = RuntimeBehaviourAgent()
    rt_out = rt_agent.run(
        AgentInput(
            project_id="proj-1",
            task_id="TASK-404",
            attempt=1,
            agent=AgentIdentifier.RUNTIME_BEHAVIOUR,
            objective="Validate UI runtime behaviour",
            scope=["src/**"],
            acceptance_criteria=["User journey succeeds"],
            context_refs=[],
            allowed_tools=["browser.playwright"],
            permissions=AgentPermissions(),
            limits=ExecutionLimits(timeout_s=60, max_tool_calls=5),
        ),
        _ctx("att_rt_1", target_url="http://127.0.0.1:3000"),
    )
    assert rt_out.status == "completed_unverified"
    assert any(ev.type == EvidenceType.SCREENSHOT for ev in rt_out.evidence)


def test_design_intelligence_supervisor_and_10_team_agents(tmp_path: Path) -> None:
    expected_team = {
        AgentIdentifier.DESIGN_THINKING,
        AgentIdentifier.LAYOUT_COMPOSITION,
        AgentIdentifier.RESPONSIVE_DESIGN,
        AgentIdentifier.COMPONENT_INTELLIGENCE,
        AgentIdentifier.TYPOGRAPHY_COLOUR,
        AgentIdentifier.ACCESSIBILITY,
        AgentIdentifier.INTERACTION_UX,
        AgentIdentifier.VISUAL_CONSISTENCY,
        AgentIdentifier.VISUAL_REGRESSION,
        AgentIdentifier.DESIGN_EVIDENCE_AUDITOR,
    }
    assert set(DESIGN_TEAM_AGENTS.keys()) == expected_team

    log, emitter, _, store, _, _, worker, reg, _ = _setup_stack(tmp_path)
    sup = DesignIntelligenceSupervisor()

    all_specialists = [aid.value for aid in expected_team]
    out = sup.run(
        AgentInput(
            project_id="proj-1",
            task_id="TASK-500",
            attempt=1,
            agent=AgentIdentifier.DESIGN_INTELLIGENCE_SUPERVISOR,
            objective="Audit dashboard UI, accessibility, components, typography, and regression",
            scope=["apps/web/**"],
            acceptance_criteria=["WCAG, Lighthouse, Storybook, responsive layout verified"],
            context_refs=[],
            allowed_tools=[
                "audit.axe_core",
                "test.storybook",
                "audit.lighthouse",
                "browser.playwright",
            ],
            permissions=AgentPermissions(),
            limits=ExecutionLimits(timeout_s=120, max_tool_calls=30),
        ),
        AgentRuntimeContext(
            project_id="proj-1",
            attempt_id="att_500",
            workspace_dir=tmp_path,
            tool_registry=reg,
            worker=worker,
            artifact_store=store,
            emitter=emitter,
            extras={"requested_design_specialists": all_specialists},
        ),
    )
    assert out.status == "completed_unverified"
    assert any(f.tool == "axe-core" for f in out.findings)
    assert len(out.evidence) >= 10
    events = log.list_events("proj-1")
    started_agents = {e.payload["agent"] for e in events if e.type == "agent.started"}
    assert "design_intelligence_supervisor" in started_agents
    for member in expected_team:
        assert member.value in started_agents

    # DesignEvidenceAuditorAgent fails closed when referenced artifact is missing/tampered
    dea = DesignEvidenceAuditorAgent()
    bad_out = dea.run(
        AgentInput(
            project_id="proj-1",
            task_id="TASK-501",
            attempt=1,
            agent=AgentIdentifier.DESIGN_EVIDENCE_AUDITOR,
            objective="Verify tampered artifact",
            scope=["apps/web/**"],
            acceptance_criteria=["Artifacts intact"],
            context_refs=["artifact:art_missing"],
            allowed_tools=[],
            permissions=AgentPermissions(),
            limits=ExecutionLimits(timeout_s=30, max_tool_calls=5),
        ),
        AgentRuntimeContext(
            project_id="proj-1",
            attempt_id="att_501",
            workspace_dir=tmp_path,
            tool_registry=reg,
            worker=worker,
            artifact_store=store,
            emitter=emitter,
        ),
    )
    assert bad_out.status == "failed"
