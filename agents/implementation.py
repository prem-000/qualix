"""Implementation Coordination Agent: proposes patch_ref and requires approval (P4-17)."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from agents.base import AgentRuntimeContext, BaseAgent
from core.approvals import ApprovalRejectedError, ApprovalRequiredError
from core.contracts import (
    AgentError,
    AgentIdentifier,
    AgentInput,
    AgentOutput,
    EvidenceAttachment,
    FileChangeType,
    HandoffRequest,
    ReportedChange,
)
from core.contracts.helpers import AgentStatus


@dataclass(frozen=True)
class ProposedEdit:
    path: str
    new_content: str


class ImplementationAgent(BaseAgent):
    """Coordinates code patches via patch.propose + approval-gated patch.apply."""

    agent_id = AgentIdentifier.IMPLEMENTATION

    def _execute(self, agent_input: AgentInput, ctx: AgentRuntimeContext) -> AgentOutput:
        edits: list[ProposedEdit] = list(ctx.extras.get("proposed_edits", []))
        if not edits:
            return AgentOutput(
                project_id=ctx.project_id,
                task_id=agent_input.task_id,
                attempt=agent_input.attempt,
                attempt_id=ctx.attempt_id,
                agent=self.agent_id,
                status=AgentStatus.BLOCKED.value,
                summary="No proposed edits supplied for implementation task",
                changes=[],
                findings=[],
                evidence=[],
                claims=[],
                error=AgentError(
                    code="missing_proposed_edits",
                    message="Implementation coordination requires at least one ProposedEdit",
                    retryable=False,
                ),
            )

        reported_changes: list[ReportedChange] = []
        evidences: list[EvidenceAttachment] = []
        proposed_records: list[tuple[ProposedEdit, str, FileChangeType, str]] = []
        ProposalCache = dict[
            tuple[str, str], tuple[str, FileChangeType, EvidenceAttachment, str]
        ]
        cached_proposals: ProposalCache = ctx.extras.setdefault(
            "_proposed_patches_cache", {}
        )

        for edit in edits:
            edit_digest = hashlib.sha256(edit.new_content.encode("utf-8")).hexdigest()
            cache_key = (edit.path, edit_digest)
            cached = cached_proposals.get(cache_key)
            if cached is not None and ctx.artifact_store.verify_integrity(cached[0]):
                patch_ref, ctype, cached_ev_att, ev_id = cached
                proposed_records.append((edit, patch_ref, ctype, ev_id))
                evidences.append(cached_ev_att)
            else:
                prop_res = self.invoke_tool(
                    tool_name="patch.propose",
                    arguments={"path": edit.path, "new_content": edit.new_content},
                    agent_input=agent_input,
                    ctx=ctx,
                )
                patch_ref = prop_res.data["patch_ref"]
                ctype = FileChangeType(prop_res.data["change_type"])
                ev = prop_res.evidence[0]
                ev_att = EvidenceAttachment(
                    type=ev.type,
                    ref=ev.artifact_ref,
                    result=ev.result,
                    tool=ev.tool,
                    summary=ev.summary,
                )
                cached_proposals[cache_key] = (patch_ref, ctype, ev_att, ev.id)
                proposed_records.append((edit, patch_ref, ctype, ev.id))
                evidences.append(ev_att)

            reported_changes.append(
                ReportedChange(
                    path=edit.path,
                    type=ctype,
                    patch_ref=patch_ref,
                    requires_approval=True,
                )
            )

        ctx.extras["proposed_patch_refs"] = [p[1] for p in proposed_records]

        applied_count = 0
        for edit, patch_ref, _, _ in proposed_records:
            try:
                apply_res = self.invoke_tool(
                    tool_name="patch.apply",
                    arguments={
                        "path": edit.path,
                        "patch_ref": patch_ref,
                        "evidence_refs": [patch_ref],
                    },
                    agent_input=agent_input,
                    ctx=ctx,
                    subject_ref_override=patch_ref,
                    diff_ref=patch_ref,
                )
                applied_count += 1
                ev = apply_res.evidence[0]
                evidences.append(
                    EvidenceAttachment(
                        type=ev.type,
                        ref=ev.artifact_ref,
                        result=ev.result,
                        tool=ev.tool,
                        summary=ev.summary,
                    )
                )
            except ApprovalRequiredError as exc:
                ctx.extras["pending_approval_id"] = exc.approval_id
                return AgentOutput(
                    project_id=ctx.project_id,
                    task_id=agent_input.task_id,
                    attempt=agent_input.attempt,
                    attempt_id=ctx.attempt_id,
                    agent=self.agent_id,
                    status=AgentStatus.BLOCKED.value,
                    summary=f"Patch {patch_ref} awaiting developer approval ({exc.approval_id})",
                    changes=reported_changes,
                    findings=[],
                    evidence=evidences,
                    claims=[
                        f"Proposed {len(reported_changes)} patch(es) awaiting developer approval"
                    ],
                    error=AgentError(
                        code="approval_required",
                        message=str(exc),
                        retryable=True,
                    ),
                )
            except ApprovalRejectedError as exc:
                return AgentOutput(
                    project_id=ctx.project_id,
                    task_id=agent_input.task_id,
                    attempt=agent_input.attempt,
                    attempt_id=ctx.attempt_id,
                    agent=self.agent_id,
                    status=AgentStatus.FAILED.value,
                    summary=f"Patch {patch_ref} was rejected by developer",
                    changes=reported_changes,
                    findings=[],
                    evidence=evidences,
                    claims=[],
                    error=AgentError(
                        code="approval_rejected",
                        message=str(exc),
                        retryable=False,
                    ),
                )

        return AgentOutput(
            project_id=ctx.project_id,
            task_id=agent_input.task_id,
            attempt=agent_input.attempt,
            attempt_id=ctx.attempt_id,
            agent=self.agent_id,
            status=AgentStatus.COMPLETED_UNVERIFIED.value,
            summary=f"Applied {applied_count} approved patch(es) within task scope",
            changes=reported_changes,
            findings=[],
            evidence=evidences,
            claims=[f"Applied {applied_count} approved patch(es); awaiting testing and audit"],
            handoff_requests=[
                HandoffRequest(
                    target_agent=AgentIdentifier.TESTING,
                    reason="Approved patch applied; run independent tests",
                    context_refs=[e.ref for e in evidences],
                )
            ],
        )
