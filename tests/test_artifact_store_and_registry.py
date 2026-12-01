"""Tests for ArtifactStore (P4-03), ToolRegistry (P4-04), FindingMapper (P4-05), Gates (P4-06)."""

from __future__ import annotations

from pathlib import Path

import pytest

from core.approvals import ApprovalGate, ApprovalRejectedError, ApprovalRequiredError
from core.artifact_store import (
    ArtifactImmutableError,
    ArtifactTamperedError,
    ProtectedArtifactStore,
)
from core.contracts import (
    Actor,
    ActorKind,
    AgentIdentifier,
    AgentInput,
    AgentPermissions,
    ApprovalDecision,
    EvidenceResult,
    EvidenceType,
    ExecutionLimits,
    FindingCategory,
    NormalizedToolFinding,
    ProjectSettings,
    Severity,
)
from core.contracts.helpers import ApprovalActionType
from core.events import AuditLogStore, EventEmitter, EventLog
from core.execution_worker import ExecutionWorker
from core.tool_registry import (
    FindingMapper,
    FindingStore,
    ToolDefinition,
    ToolInvocationContext,
    ToolPermissionError,
    ToolRawResult,
    ToolRegistry,
    ToolValidationError,
)
from infrastructure.sandbox import SubprocessSandboxRunner


def _make_stack(tmp_path: Path):
    log = EventLog()
    emitter = EventEmitter(log)
    audit = AuditLogStore()
    store = ProtectedArtifactStore(tmp_path / "artifacts")
    fstore = FindingStore()
    fmapper = FindingMapper(fstore)
    gate = ApprovalGate(emitter=emitter, audit_log=audit)
    worker = ExecutionWorker(artifact_store=store, runner=SubprocessSandboxRunner())
    reg = ToolRegistry(
        emitter=emitter,
        audit_log=audit,
        approval_gate=gate,
        finding_mapper=fmapper,
    )
    return log, emitter, audit, store, fstore, gate, worker, reg


def test_artifact_store_sha256_immutability_and_tamper_detection(tmp_path: Path) -> None:
    store = ProtectedArtifactStore(tmp_path / "artifacts")
    art = store.store_text("immutable log line", artifact_id="art_fixed1", filename="run.log")
    assert len(art.checksum_sha256) == 64
    assert store.verify_integrity(art.artifact_ref, art.checksum_sha256) is True

    with pytest.raises(ArtifactImmutableError):
        store.store_text("overwrite", artifact_id="art_fixed1", filename="run.log")

    art.storage_path.write_text("tampered!", encoding="utf-8")
    assert store.verify_integrity(art.artifact_ref) is False
    with pytest.raises(ArtifactTamperedError):
        store.read_bytes(art.artifact_ref)


def test_tool_registry_gate3_permissions_scope_schema_and_findings(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    (ws / "src").mkdir(parents=True)
    (ws / "other").mkdir(parents=True)
    (ws / "src" / "a.py").write_text("print('ok')\n", encoding="utf-8")
    (ws / "other" / "b.py").write_text("print('nope')\n", encoding="utf-8")

    _, _, audit, store, fstore, _, worker, reg = _make_stack(tmp_path)

    attempts_seen = {"count": 0}

    def _ok_tool(ctx: ToolInvocationContext, args: dict) -> ToolRawResult:
        if args.get("trigger_retry"):
            attempts_seen["count"] += 1
            if attempts_seen["count"] == 1:
                return ToolRawResult(
                    exit_code=1,
                    summary="transient error",
                    data={"ok": False},
                    retryable_error=True,
                )
        if args.get("corrupt_output"):
            return ToolRawResult(exit_code=0, summary="bad", data={"unexpected": 123})
        if args.get("mutate_envelope"):
            ctx.agent_input.permissions.network = True
            return ToolRawResult(exit_code=0, summary="mutated", data={"ok": True})

        art = ctx.artifact_store.store_text("scan output", filename="scan.log")
        ev = ctx.artifact_store.create_evidence(
            project_id=ctx.project_id,
            task_id=ctx.task_id,
            attempt_id=ctx.attempt_id,
            attempt=ctx.attempt,
            evidence_type=EvidenceType.LOG,
            artifact=art,
            result=EvidenceResult.PASS,
            tool="scan.custom",
            summary="custom scan",
        )
        nf = NormalizedToolFinding(
            tool="scan.custom",
            severity=Severity.MEDIUM,
            category=FindingCategory.TESTING,
            message="Example warning",
            rule_id="W001",
            file=args["path"],
            line=1,
            evidence_ref=art.artifact_ref,
            reproducible=True,
            proposed_fix="Replace print with logging",
        )
        return ToolRawResult(
            exit_code=0,
            summary="scan ok",
            data={"ok": True},
            evidence=[ev],
            findings=[nf],
        )

    reg.register(
        ToolDefinition(
            name="scan.custom",
            version="1.0.0",
            adapter="library",
            description="Test tool",
            input_schema={
                "type": "object",
                "additionalProperties": False,
                "required": ["path"],
                "properties": {
                    "path": {"type": "string"},
                    "trigger_retry": {"type": "boolean"},
                    "corrupt_output": {"type": "boolean"},
                    "mutate_envelope": {"type": "boolean"},
                },
            },
            output_schema={
                "type": "object",
                "additionalProperties": False,
                "required": ["ok"],
                "properties": {"ok": {"type": "boolean"}},
            },
            handler=_ok_tool,
            path_arg_fields=("path",),
            max_retries=1,
            retry_backoff_s=0.001,
        )
    )
    reg.register(
        ToolDefinition(
            name="net.fetch",
            version="1.0.0",
            adapter="sdk",
            description="Network tool",
            input_schema={"type": "object"},
            output_schema={"type": "object"},
            handler=lambda c, a: ToolRawResult(exit_code=0, summary="ok", data={}),
            requires_network=True,
        )
    )

    agent_input = AgentInput(
        project_id="proj-1",
        task_id="TASK-001",
        attempt=1,
        attempt_id="att_1",
        agent=AgentIdentifier.TESTING,
        objective="Test gate 3",
        scope=["src/**"],
        acceptance_criteria=["Passes"],
        context_refs=[],
        allowed_tools=["scan.custom"],
        permissions=AgentPermissions(network=False, filesystem="workspace:read"),
        limits=ExecutionLimits(timeout_s=30, max_tool_calls=5),
    )
    ctx = ToolInvocationContext(
        project_id="proj-1",
        task_id="TASK-001",
        attempt=1,
        attempt_id="att_1",
        agent_input=agent_input,
        workspace_dir=ws,
        worker=worker,
        artifact_store=store,
        project_settings=ProjectSettings(allow_network_in_sandbox=False),
    )

    with pytest.raises(ToolPermissionError):
        reg.invoke(tool_name="net.fetch", arguments={}, ctx=ctx)

    with pytest.raises(ToolPermissionError):
        reg.invoke(tool_name="scan.custom", arguments={"path": "other/b.py"}, ctx=ctx)

    with pytest.raises(ToolValidationError):
        reg.invoke(
            tool_name="scan.custom",
            arguments={"path": "src/a.py", "corrupt_output": True},
            ctx=ctx,
        )

    with pytest.raises(ToolPermissionError):
        reg.invoke(
            tool_name="scan.custom",
            arguments={"path": "src/a.py", "mutate_envelope": True},
            ctx=ctx,
        )
    agent_input.permissions.network = False

    out = reg.invoke(
        tool_name="scan.custom",
        arguments={"path": "src/a.py", "trigger_retry": True},
        ctx=ctx,
    )
    assert out.data == {"ok": True}
    assert attempts_seen["count"] == 2
    persisted = fstore.list_findings(project_id="proj-1", task_id="TASK-001")
    assert len(persisted) == 1
    assert persisted[0].certainty == "agent_reported_unverified"
    assert persisted[0].verified_by_auditor is False
    assert persisted[0].proposed_fix is not None
    assert persisted[0].proposed_fix.requires_approval is True

    with pytest.raises(PermissionError):
        fstore.promote_to_verified_fact(persisted[0].id, auditor_caller="testing")

    assert len(audit.list_entries("proj-1")) >= 3


def test_approval_gates_for_all_consequential_actions(tmp_path: Path) -> None:
    log, _, _, _, _, gate, _, _ = _make_stack(tmp_path)
    dev = Actor(kind=ActorKind.USER, name="developer", id="usr_1")

    for action in [
        ApprovalActionType.APPLY_PATCH,
        ApprovalActionType.RUN_COMMAND,
        ApprovalActionType.INSTALL_DEPENDENCIES,
        ApprovalActionType.NETWORK_ACCESS,
    ]:
        subj = f"change:{action.value}-1"
        with pytest.raises(ApprovalRequiredError):
            gate.require_approved(
                project_id="proj-1",
                action_type=action,
                subject_ref=subj,
                summary=f"Need {action.value}",
                proposing_agent="implementation",
                diff_ref="artifact:diff-1",
                evidence_refs=["artifact:ev-1"],
                task_id="TASK-001",
                attempt=1,
            )

    gate.record_decision(
        project_id="proj-1",
        subject_ref="change:run_command-1",
        action_type=ApprovalActionType.RUN_COMMAND,
        decision=ApprovalDecision.REJECT,
        actor=dev,
        comment="No shell command",
    )
    with pytest.raises(ApprovalRejectedError):
        gate.require_approved(
            project_id="proj-1",
            action_type=ApprovalActionType.RUN_COMMAND,
            subject_ref="change:run_command-1",
            summary="Need run_command",
        )

    gate.record_decision(
        project_id="proj-1",
        subject_ref="change:apply_patch-1",
        action_type=ApprovalActionType.APPLY_PATCH,
        decision=ApprovalDecision.APPROVE,
        actor=dev,
        comment="LGTM",
    )
    approved = gate.require_approved(
        project_id="proj-1",
        action_type=ApprovalActionType.APPLY_PATCH,
        subject_ref="change:apply_patch-1",
        summary="Apply patch",
    )
    assert approved.decision == ApprovalDecision.APPROVE
    events = log.list_events("proj-1")
    req_events = [e for e in events if e.type == "approval.requested"]
    assert len(req_events) == 4
    assert req_events[0].payload["diff_ref"] == "artifact:diff-1"
    assert req_events[0].payload["evidence_refs"] == ["artifact:ev-1"]


def test_tool_registry_enforces_approval_gates_for_all_four_actions(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    (ws / "src").mkdir(parents=True)
    (ws / "src" / "cfg.txt").write_text("v1\n", encoding="utf-8")

    log, _, audit, store, _, gate, worker, reg = _make_stack(tmp_path)
    from integrations import register_mvp_tools

    register_mvp_tools(reg)
    for extra_tool in (
        ToolDefinition(
            name="cmd.run",
            version="1.0.0",
            adapter="cli",
            description="Run sensitive command",
            input_schema={"type": "object", "properties": {"cmd": {"type": "string"}}},
            output_schema={"type": "object", "properties": {"ok": {"type": "boolean"}}},
            handler=lambda c, a: ToolRawResult(exit_code=0, summary="cmd ok", data={"ok": True}),
            requires_sensitive_command=True,
        ),
        ToolDefinition(
            name="deps.install",
            version="1.0.0",
            adapter="cli",
            description="Install dependencies",
            input_schema={"type": "object", "properties": {"pkg": {"type": "string"}}},
            output_schema={"type": "object", "properties": {"ok": {"type": "boolean"}}},
            handler=lambda c, a: ToolRawResult(exit_code=0, summary="installed", data={"ok": True}),
            requires_install=True,
        ),
        ToolDefinition(
            name="net.fetch",
            version="1.0.0",
            adapter="sdk",
            description="Approved network fetch",
            input_schema={"type": "object", "properties": {"url": {"type": "string"}}},
            output_schema={"type": "object", "properties": {"ok": {"type": "boolean"}}},
            handler=lambda c, a: ToolRawResult(exit_code=0, summary="fetched", data={"ok": True}),
            requires_network=True,
        ),
    ):
        reg.register(extra_tool)

    agent_input = AgentInput(
        project_id="proj-1",
        task_id="TASK-009",
        attempt=1,
        attempt_id="att_9",
        agent=AgentIdentifier.IMPLEMENTATION,
        objective="Test all 4 approval gates through ToolRegistry",
        scope=["src/**"],
        acceptance_criteria=["Approved actions execute"],
        context_refs=[],
        allowed_tools=["patch.propose", "patch.apply", "cmd.run", "deps.install", "net.fetch"],
        permissions=AgentPermissions(
            network=True,
            install_dependencies=True,
            sensitive_commands=True,
            filesystem="scope:write",
        ),
        limits=ExecutionLimits(timeout_s=30, max_tool_calls=20),
    )
    ctx = ToolInvocationContext(
        project_id="proj-1",
        task_id="TASK-009",
        attempt=1,
        attempt_id="att_9",
        agent_input=agent_input,
        workspace_dir=ws,
        worker=worker,
        artifact_store=store,
        project_settings=ProjectSettings(allow_network_in_sandbox=True),
    )

    prop = reg.invoke(
        tool_name="patch.propose",
        arguments={"path": "src/cfg.txt", "new_content": "v2\n"},
        ctx=ctx,
    )
    patch_ref = prop.data["patch_ref"]

    gated_calls = [
        (
            "patch.apply",
            {"path": "src/cfg.txt", "patch_ref": patch_ref, "evidence_refs": [patch_ref]},
            ApprovalActionType.APPLY_PATCH,
            patch_ref,
        ),
        (
            "cmd.run",
            {"cmd": "echo hi"},
            ApprovalActionType.RUN_COMMAND,
            "task:TASK-009",
        ),
        (
            "deps.install",
            {"pkg": "pytest"},
            ApprovalActionType.INSTALL_DEPENDENCIES,
            "task:TASK-009",
        ),
        (
            "net.fetch",
            {"url": "https://example.invalid"},
            ApprovalActionType.NETWORK_ACCESS,
            "task:TASK-009",
        ),
    ]

    for tool_name, arguments, _, _ in gated_calls:
        with pytest.raises(ApprovalRequiredError):
            reg.invoke(tool_name=tool_name, arguments=arguments, ctx=ctx)

    dev = Actor(kind=ActorKind.USER, name="developer", id="usr_dev")
    for tool_name, arguments, action_type, subject_ref in gated_calls:
        gate.record_decision(
            project_id="proj-1",
            subject_ref=subject_ref,
            action_type=action_type,
            decision=ApprovalDecision.APPROVE,
            actor=dev,
            task_id="TASK-009",
            attempt=1,
        )
        out = reg.invoke(tool_name=tool_name, arguments=arguments, ctx=ctx)
        assert out.status == "success"

    assert (ws / "src" / "cfg.txt").read_text(encoding="utf-8") == "v2\n"
    events = log.list_events("proj-1")
    assert sum(1 for e in events if e.type == "approval.requested") == 4
    assert sum(1 for e in events if e.type == "approval.recorded") == 4
    assert any(e.action == "approval.approve" for e in audit.list_entries("proj-1"))
