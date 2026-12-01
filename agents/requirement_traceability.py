"""Requirement Traceability Agent (P4-20): maps requirements to scoped code and tests."""

from __future__ import annotations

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


class RequirementTraceabilityAgent(BaseAgent):
    """Traces req:* references against scoped files and test evidence."""

    agent_id = AgentIdentifier.REQUIREMENT_TRACEABILITY

    def _execute(self, agent_input: AgentInput, ctx: AgentRuntimeContext) -> AgentOutput:
        req_ids = list(
            dict.fromkeys(
                [
                    ref.split(":", 1)[1]
                    for ref in agent_input.context_refs
                    if ref.startswith("req:")
                ]
                + [str(r) for r in ctx.extras.get("requirement_ids", [])]
            )
        )
        req_links: dict[str, list[str]] = {
            str(k): [str(x) for x in v]
            for k, v in dict(ctx.extras.get("requirement_links", {})).items()
        }
        scoped_evidence = list(ctx.extras.get("requirement_evidence", []))

        read_snippets: list[dict[str, object]] = []
        if "fs.read" in agent_input.allowed_tools and ctx.workspace_dir is not None:
            for ref in agent_input.context_refs:
                if not ref.startswith("file:"):
                    continue
                rel = ref.split(":", 1)[1]
                try:
                    norm = normalize_relative_path(rel)
                except ValueError:
                    continue
                if matches_scope(norm, agent_input.scope) and (ctx.workspace_dir / norm).is_file():
                    res = self.invoke_tool(
                        tool_name="fs.read",
                        arguments={"path": norm, "max_chars": 2000},
                        agent_input=agent_input,
                        ctx=ctx,
                    )
                    read_snippets.append(
                        UntrustedDataBoundary.wrap_untrusted_text(
                            ref, str(res.data.get("content", ""))
                        )
                    )

        findings: list[NormalizedToolFinding] = []
        matrix: list[dict[str, object]] = []
        placeholder_id = f"trace-{agent_input.task_id}"

        art = ctx.artifact_store.store_json(
            {
                "task_id": agent_input.task_id,
                "attempt": agent_input.attempt,
                "requirements": req_ids,
                "links": req_links,
                "evidence_count": len(scoped_evidence),
                "inspected_snippets": len(read_snippets),
            },
            filename=f"traceability-{agent_input.task_id}-a{agent_input.attempt}.json",
        )

        for rid in req_ids:
            targets = req_links.get(rid, [])
            covered = len(targets) > 0
            matrix.append({"requirement_id": rid, "targets": targets, "covered": covered})
            if not covered:
                findings.append(
                    NormalizedToolFinding(
                        tool="requirement_traceability",
                        severity=Severity.HIGH,
                        category=FindingCategory.COMPLIANCE,
                        message=f"Requirement '{rid}' has no linked implementation or test file",
                        rule_id=f"traceability::uncovered::{rid}"[:256],
                        evidence_ref=art.artifact_ref,
                        reproducible=True,
                        reproduction_steps=[f"Map req:{rid} to scoped files and tests"],
                    )
                )

        if not req_ids and not matrix:
            matrix.append({"placeholder": placeholder_id, "covered": True})

        ev = ctx.artifact_store.create_evidence(
            project_id=ctx.project_id,
            task_id=agent_input.task_id,
            attempt_id=ctx.attempt_id,
            attempt=agent_input.attempt,
            evidence_type=EvidenceType.AUDIT_REPORT,
            artifact=art,
            result=EvidenceResult.FAIL if findings else EvidenceResult.PASS,
            tool="requirement_traceability",
            summary=(
                f"Traced {len(req_ids)} requirement(s): "
                f"{len(findings)} uncovered gap(s)"
            ),
        )
        ctx.extras["traceability_matrix"] = matrix

        return AgentOutput(
            project_id=ctx.project_id,
            task_id=agent_input.task_id,
            attempt=agent_input.attempt,
            attempt_id=ctx.attempt_id,
            agent=self.agent_id,
            status=cast(AgentStatus, AgentStatus.COMPLETED_UNVERIFIED).value,
            summary=ev.summary or "Completed requirement traceability check",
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
            claims=[f"Evaluated traceability for {len(req_ids)} requirement(s) (unverified)"],
            handoff_requests=[
                HandoffRequest(
                    target_agent=AgentIdentifier.EVIDENCE_AUDITOR,
                    reason="Requirement traceability report ready for audit",
                    context_refs=[ev.artifact_ref],
                )
            ],
        )
