"""Architecture Agent (P4-21): checks module boundaries and dependency cycles."""

from __future__ import annotations

import ast
from typing import cast

from agents.base import AgentRuntimeContext, BaseAgent, UntrustedDataBoundary
from core.contracts import (
    AgentIdentifier,
    AgentInput,
    AgentOutput,
    EvidenceAttachment,
    EvidenceResult,
    EvidenceType,
    FindingCategory,
    HandoffRequest,
    NormalizedToolFinding,
    Severity,
)
from core.contracts.helpers import AgentStatus
from core.contracts.scope import matches_scope, normalize_relative_path


def _find_cycle(edges: list[tuple[str, str]]) -> list[str] | None:
    adj: dict[str, list[str]] = {}
    for src, dst in edges:
        adj.setdefault(src, []).append(dst)
    state: dict[str, int] = {}
    stack: list[str] = []

    def _dfs(node: str) -> list[str] | None:
        state[node] = 1
        stack.append(node)
        for nxt in adj.get(node, []):
            st = state.get(nxt, 0)
            if st == 1:
                idx = stack.index(nxt)
                return [*stack[idx:], nxt]
            if st == 0:
                found = _dfs(nxt)
                if found is not None:
                    return found
        stack.pop()
        state[node] = 2
        return None

    for n in sorted(adj):
        if state.get(n, 0) == 0:
            cyc = _dfs(n)
            if cyc is not None:
                return cyc
    return None


class ArchitectureAgent(BaseAgent):
    """Inspects imports, boundary rules, and dependency cycles across scoped files."""

    agent_id = AgentIdentifier.ARCHITECTURE

    def _execute(self, agent_input: AgentInput, ctx: AgentRuntimeContext) -> AgentOutput:
        forbidden_rules: dict[str, list[str]] = {
            str(k): [str(p) for p in v]
            for k, v in dict(ctx.extras.get("forbidden_imports", {})).items()
        }
        explicit_edges: list[tuple[str, str]] = [
            (str(src), str(dst)) for src, dst in list(ctx.extras.get("module_edges", []))
        ]
        candidate_files = [str(p) for p in list(ctx.extras.get("inspect_files", []))]
        if not candidate_files:
            candidate_files = [
                ref.split(":", 1)[1]
                for ref in agent_input.context_refs
                if ref.startswith("file:")
            ]

        boundary_violations: list[tuple[str, str, int | None]] = []
        inspected_count = 0

        for raw_path in candidate_files:
            try:
                norm = normalize_relative_path(raw_path)
            except ValueError:
                continue
            if not matches_scope(norm, agent_input.scope):
                continue
            content: str | None = None
            if "fs.read" in agent_input.allowed_tools and ctx.workspace_dir is not None:
                if (ctx.workspace_dir / norm).is_file():
                    res = self.invoke_tool(
                        tool_name="fs.read",
                        arguments={"path": norm, "max_chars": 32000},
                        agent_input=agent_input,
                        ctx=ctx,
                    )
                    wrapped = UntrustedDataBoundary.wrap_untrusted_text(
                        f"file:{norm}", str(res.data.get("content", ""))
                    )
                    content = str(wrapped["content"])
            elif ctx.workspace_dir is not None and (ctx.workspace_dir / norm).is_file():
                content = (ctx.workspace_dir / norm).read_text(encoding="utf-8", errors="replace")

            if content is None:
                continue
            inspected_count += 1
            if norm.endswith(".py"):
                try:
                    tree = ast.parse(content)
                except SyntaxError:
                    continue
                for node in ast.walk(tree):
                    mod_name: str | None = None
                    lineno = getattr(node, "lineno", None)
                    if isinstance(node, ast.Import) and node.names:
                        mod_name = node.names[0].name
                    elif isinstance(node, ast.ImportFrom) and node.module:
                        mod_name = node.module
                    if not mod_name:
                        continue
                    for src_prefix, banned in forbidden_rules.items():
                        if norm.startswith(src_prefix) and any(
                            mod_name.startswith(b) for b in banned
                        ):
                            boundary_violations.append((norm, mod_name, lineno))

        cycle = _find_cycle(explicit_edges)
        art = ctx.artifact_store.store_json(
            {
                "task_id": agent_input.task_id,
                "attempt": agent_input.attempt,
                "inspected_files": inspected_count,
                "boundary_violations": [
                    {"file": f, "import": imp, "line": ln}
                    for f, imp, ln in boundary_violations
                ],
                "cycle": cycle,
            },
            filename=f"architecture-{agent_input.task_id}-a{agent_input.attempt}.json",
        )

        findings: list[NormalizedToolFinding] = []
        for fpath, imp, ln in boundary_violations:
            findings.append(
                NormalizedToolFinding(
                    tool="architecture",
                    severity=Severity.HIGH,
                    category=FindingCategory.ARCHITECTURE,
                    message=f"Layer boundary violation: '{fpath}' imports forbidden '{imp}'",
                    rule_id="arch::boundary_violation",
                    file=fpath,
                    line=ln,
                    evidence_ref=art.artifact_ref,
                    reproducible=True,
                )
            )
        if cycle is not None:
            findings.append(
                NormalizedToolFinding(
                    tool="architecture",
                    severity=Severity.HIGH,
                    category=FindingCategory.ARCHITECTURE,
                    message=f"Module dependency cycle detected: {' -> '.join(cycle)}",
                    rule_id="arch::dependency_cycle",
                    evidence_ref=art.artifact_ref,
                    reproducible=True,
                )
            )

        ev = ctx.artifact_store.create_evidence(
            project_id=ctx.project_id,
            task_id=agent_input.task_id,
            attempt_id=ctx.attempt_id,
            attempt=agent_input.attempt,
            evidence_type=EvidenceType.STATIC_ANALYSIS,
            artifact=art,
            result=EvidenceResult.FAIL if findings else EvidenceResult.PASS,
            tool="architecture",
            summary=(
                f"architecture: inspected {inspected_count} file(s), "
                f"{len(findings)} violation(s)"
            ),
        )
        return AgentOutput(
            project_id=ctx.project_id,
            task_id=agent_input.task_id,
            attempt=agent_input.attempt,
            attempt_id=ctx.attempt_id,
            agent=self.agent_id,
            status=cast(AgentStatus, AgentStatus.COMPLETED_UNVERIFIED).value,
            summary=ev.summary or "Architecture inspection completed",
            changes=[],
            findings=findings,
            evidence=[
                EvidenceAttachment(
                    type=ev.type,
                    ref=ev.artifact_ref,
                    result=ev.result,
                    tool=ev.tool,
                    summary=ev.summary,
                )
            ],
            claims=[f"Inspected {inspected_count} file(s) for architectural boundaries"],
            handoff_requests=[
                HandoffRequest(
                    target_agent=(
                        AgentIdentifier.IMPLEMENTATION
                        if findings
                        else AgentIdentifier.EVIDENCE_AUDITOR
                    ),
                    reason=(
                        "Architectural violation requires remediation"
                        if findings
                        else "Architecture inspection passed; submit for verification"
                    ),
                    context_refs=[ev.artifact_ref],
                )
            ],
        )
