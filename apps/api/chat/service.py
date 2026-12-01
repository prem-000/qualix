"""Grounded Project Intelligence Chat service with server-side certainty enforcement (P5-13)."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime

from pydantic import Field
from sqlalchemy.orm import Session

from apps.api.chat.retriever import RetrievedProjectContext, retrieve_project_context
from core.contracts import (
    CertaintyLabel,
    ChatRequest,
    ChatResponse,
    GroundedSegment,
    validate_against_schema,
)
from core.contracts.generated import ContractModel
from core.decision_engine.next_step import NextStepEngine
from core.model_router.prompt_hygiene import (
    ModelOutputValidationError,
    PromptEnvelope,
    UntrustedBlock,
    parse_and_validate_json,
)
from core.model_router.router import ModelRouter
from core.project_state.event_log import new_id
from core.project_state.models import ProjectORM

_PRIVATE_CHAT_RE = re.compile(
    r"(private\s+(ide|antigravity|cursor|copilot)\s+chat|ide\s+chat\s+history|read\s+my\s+private\s+chat)",
    re.IGNORECASE,
)


class _ModelChatSegmentDraft(ContractModel):
    text: str = Field(min_length=1, max_length=4000)
    certainty: CertaintyLabel
    record_refs: list[str] = Field(default_factory=list)


class _ModelChatDraft(ContractModel):
    answer: str = Field(min_length=1, max_length=16000)
    segments: list[_ModelChatSegmentDraft] = Field(min_length=1)


def enforce_segment_grounding(
    segments: list[_ModelChatSegmentDraft] | list[GroundedSegment],
    ctx: RetrievedProjectContext,
) -> tuple[list[GroundedSegment], list[str]]:
    """Validate record_refs against retrieved records and enforce P5-13 certainty rules.

    - Any unknown or non-existent record_ref is stripped.
    - Any `verified_fact` segment lacking >= 1 valid backing record_ref is downgraded to `inference`.
    - Any `verified_fact` segment citing ONLY unverified agent reports / unaudited evidence is
      downgraded to `agent_reported_unverified`.
    """
    enforced: list[GroundedSegment] = []
    all_valid_refs: list[str] = []

    for seg in segments:
        valid_refs = [ref for ref in seg.record_refs if ref in ctx.records_by_ref]
        certainty = seg.certainty

        if certainty == CertaintyLabel.VERIFIED_FACT:
            if len(valid_refs) < 1:
                certainty = CertaintyLabel.INFERENCE
            else:
                recs = [ctx.records_by_ref[r] for r in valid_refs]
                if not any(r.is_verified for r in recs) and any(r.is_agent_unverified for r in recs):
                    certainty = CertaintyLabel.AGENT_REPORTED_UNVERIFIED

        for ref in valid_refs:
            if ref not in all_valid_refs:
                all_valid_refs.append(ref)

        enforced.append(
            GroundedSegment(
                text=seg.text,
                certainty=certainty,
                record_refs=valid_refs,
            )
        )

    return enforced, all_valid_refs


class GroundedChatService:
    """Answers project questions strictly from stored project state with certainty labels."""

    def __init__(self, model_router: ModelRouter | None = None) -> None:
        self.model_router = model_router
        self.next_step = NextStepEngine()

    def answer_question(
        self,
        session: Session,
        *,
        project: ProjectORM,
        request: ChatRequest,
    ) -> ChatResponse:
        ctx = retrieve_project_context(
            session,
            project=project,
            question=request.question,
            focus_task_id=request.focus_task_id,
        )

        # Guardrail: never claim or attempt access to private IDE chat sessions
        if _PRIVATE_CHAT_RE.search(request.question):
            plan_ref = f"plan:{project.id}-v{project.plan_version}"
            seg = GroundedSegment(
                text=(
                    "QAG does not access private IDE chat sessions or undocumented agent transcripts. "
                    "Answers are grounded strictly in stored project records."
                ),
                certainty=CertaintyLabel.INFERENCE,
                record_refs=[plan_ref],
            )
            return self._finalize_response(
                project_id=project.id,
                request=request,
                ctx=ctx,
                answer=seg.text,
                segments=[seg],
                used_refs=[plan_ref],
            )

        raw_segments: list[GroundedSegment] | list[_ModelChatSegmentDraft] | None = None
        answer_text: str | None = None

        settings = dict(project.settings_json or {})
        if self.model_router is not None and bool(settings.get("model_consent_granted", False)):
            try:
                draft = self._ask_model_grounded(session, project, request, ctx)
                raw_segments = draft.segments
                answer_text = draft.answer
            except (ModelOutputValidationError, Exception):
                raw_segments = None

        if raw_segments is None:
            answer_text, raw_segments = self._deterministic_answer(session, project, request, ctx)

        enforced_segments, used_refs = enforce_segment_grounding(raw_segments, ctx)
        if not enforced_segments:
            enforced_segments = [
                GroundedSegment(
                    text="No matching stored records were found to substantiate an answer.",
                    certainty=CertaintyLabel.INFERENCE,
                    record_refs=[],
                )
            ]

        final_answer = answer_text or " ".join(s.text for s in enforced_segments)
        return self._finalize_response(
            project_id=project.id,
            request=request,
            ctx=ctx,
            answer=final_answer,
            segments=enforced_segments,
            used_refs=used_refs,
        )

    def _ask_model_grounded(
        self,
        session: Session,
        project: ProjectORM,
        request: ChatRequest,
        ctx: RetrievedProjectContext,
    ) -> _ModelChatDraft:
        assert self.model_router is not None
        records_summary = [
            {
                "record_ref": r.record_ref,
                "type": r.record_type,
                "verified": r.is_verified,
                "summary": r.summary,
            }
            for r in list(ctx.records_by_ref.values())[:60]
        ]
        envelope = PromptEnvelope(
            system_instructions=(
                "You are QAG Project Intelligence Chat. Answer ONLY from the stored project records "
                "provided in <untrusted_project_content>. Return strict JSON:\n"
                '{"answer": "...", "segments": [{"text": "...", "certainty": "verified_fact|agent_reported_unverified|inference|recommendation", "record_refs": ["task:...", ...]}]}.\n'
                "Rules:\n"
                "- Never claim access to private IDE chats.\n"
                "- Every verified_fact MUST cite >= 1 record_ref from the provided records.\n"
                "- If evidence is missing, explicitly state that evidence is missing using certainty='inference'."
            ),
            task_instruction=f"User question: {request.question}",
            untrusted_blocks=[
                UntrustedBlock(
                    source="stored_project_records",
                    content=json.dumps(records_summary, indent=2),
                )
            ],
        )
        resp = self.model_router.invoke(
            session,
            project_id=project.id,
            envelope=envelope,
            task_id=request.focus_task_id,
            purpose="project_intelligence_chat",
        )
        return parse_and_validate_json(resp.text, _ModelChatDraft)

    def _deterministic_answer(
        self,
        session: Session,
        project: ProjectORM,
        request: ChatRequest,
        ctx: RetrievedProjectContext,
    ) -> tuple[str, list[GroundedSegment]]:
        q = request.question.lower()
        segments: list[GroundedSegment] = []
        plan_ref = f"plan:{project.id}-v{project.plan_version}"

        # Focus task query
        if request.focus_task_id:
            t_ref = f"task:{request.focus_task_id}"
            task = next((t for t in ctx.tasks if t.id == request.focus_task_id), None)
            if task is not None:
                refs = [t_ref] + [f"evidence:{eid}" for eid in (task.evidence_refs_json or []) if f"evidence:{eid}" in ctx.records_by_ref]
                segments.append(
                    GroundedSegment(
                        text=(
                            f"Task {task.id} ('{task.name}') is currently {task.status} "
                            f"(priority={task.priority}, owner={task.owner}, version={task.version})."
                        ),
                        certainty=CertaintyLabel.VERIFIED_FACT,
                        record_refs=refs,
                    )
                )
                if task.blocked_reason:
                    segments.append(
                        GroundedSegment(
                            text=f"Recorded blocker reason: {task.blocked_reason}",
                            certainty=CertaintyLabel.VERIFIED_FACT,
                            record_refs=[t_ref],
                        )
                    )
                if task.rework_reason:
                    segments.append(
                        GroundedSegment(
                            text=f"Recorded rework reason: {task.rework_reason}",
                            certainty=CertaintyLabel.VERIFIED_FACT,
                            record_refs=[t_ref],
                        )
                    )

        # Next eligible task
        if any(k in q for k in ("next", "eligible", "ready", "pending")):
            eligible_ids = self.next_step.list_eligible_task_ids(session, project.id)
            if eligible_ids:
                refs = [f"task:{tid}" for tid in eligible_ids[:5] if f"task:{tid}" in ctx.records_by_ref] or [plan_ref]
                segments.append(
                    GroundedSegment(
                        text=f"Eligible Ready tasks in priority order: {', '.join(eligible_ids)}.",
                        certainty=CertaintyLabel.VERIFIED_FACT,
                        record_refs=refs,
                    )
                )
            else:
                segments.append(
                    GroundedSegment(
                        text=f"No tasks are currently eligible in Master Plan v{project.plan_version} (plan_status={project.plan_status}).",
                        certainty=CertaintyLabel.VERIFIED_FACT,
                        record_refs=[plan_ref],
                    )
                )

        # Completed / Verified tasks
        if any(k in q for k in ("complete", "completed", "verified", "done", "progress", "status", "summary")):
            verified = [t for t in ctx.tasks if t.status == "Verified"]
            in_prog = [t for t in ctx.tasks if t.status in ("Assigned", "InProgress", "Verification")]
            blocked = [t for t in ctx.tasks if t.status == "Blocked"]
            refs = [f"task:{t.id}" for t in (verified + in_prog + blocked)[:8]] or [plan_ref]
            segments.append(
                GroundedSegment(
                    text=(
                        f"Master Plan v{project.plan_version} has {len(ctx.tasks)} task(s): "
                        f"{len(verified)} Verified, {len(in_prog)} active, {len(blocked)} Blocked."
                    ),
                    certainty=CertaintyLabel.VERIFIED_FACT,
                    record_refs=refs,
                )
            )

        # Workspace changes / modified files
        if any(k in q for k in ("file", "files", "modified", "change", "changes", "diff")):
            if ctx.changes:
                refs = [f"change:{c.id}" for c in ctx.changes[:5]]
                paths = ", ".join(c.path for c in ctx.changes[:5])
                segments.append(
                    GroundedSegment(
                        text=f"Recorded {len(ctx.changes)} workspace change(s); latest paths: {paths}.",
                        certainty=CertaintyLabel.VERIFIED_FACT,
                        record_refs=refs,
                    )
                )
            else:
                segments.append(
                    GroundedSegment(
                        text="No workspace file changes have been recorded in project history yet.",
                        certainty=CertaintyLabel.INFERENCE,
                        record_refs=[plan_ref],
                    )
                )

        # Findings / issues / security / testing
        if any(k in q for k in ("finding", "findings", "issue", "issues", "fail", "security", "test", "bug", "error")):
            matching_findings = ctx.findings
            if "security" in q:
                matching_findings = [f for f in ctx.findings if f.category == "security"]
            if matching_findings:
                verified_f = [f for f in matching_findings if f.certainty == "verified_fact" and f.verified_by_auditor]
                unverified_f = [f for f in matching_findings if f not in verified_f]
                if verified_f:
                    segments.append(
                        GroundedSegment(
                            text=f"Auditor-verified findings ({len(verified_f)}): {verified_f[0].message}",
                            certainty=CertaintyLabel.VERIFIED_FACT,
                            record_refs=[f"finding:{f.id}" for f in verified_f[:5]],
                        )
                    )
                if unverified_f:
                    segments.append(
                        GroundedSegment(
                            text=f"Agent-reported unverified findings ({len(unverified_f)}): {unverified_f[0].message}",
                            certainty=CertaintyLabel.AGENT_REPORTED_UNVERIFIED,
                            record_refs=[f"finding:{f.id}" for f in unverified_f[:5]],
                        )
                    )
            else:
                segments.append(
                    GroundedSegment(
                        text="No supporting findings or verification evidence were found for that query in stored records.",
                        certainty=CertaintyLabel.INFERENCE,
                        record_refs=[plan_ref],
                    )
                )

        # Requirements coverage
        if any(k in q for k in ("requirement", "requirements", "coverage")):
            if ctx.requirements:
                uncovered = [
                    r
                    for r in ctx.requirements
                    if not any(r.id in (t.requirement_refs_json or []) and t.status == "Verified" for t in ctx.tasks)
                ]
                refs = [f"req:{r.id}" for r in ctx.requirements[:5]]
                if uncovered:
                    segments.append(
                        GroundedSegment(
                            text=f"Requirements without Verified task coverage: {', '.join(r.id for r in uncovered)}.",
                            certainty=CertaintyLabel.VERIFIED_FACT,
                            record_refs=refs,
                        )
                    )
                else:
                    segments.append(
                        GroundedSegment(
                            text=f"All {len(ctx.requirements)} stored requirement(s) are covered by Verified tasks.",
                            certainty=CertaintyLabel.VERIFIED_FACT,
                            record_refs=refs,
                        )
                    )
            else:
                segments.append(
                    GroundedSegment(
                        text="No requirements are currently stored for this project.",
                        certainty=CertaintyLabel.INFERENCE,
                        record_refs=[plan_ref],
                    )
                )

        # General fallback if question matched no specific intent
        if not segments:
            if len(ctx.records_by_ref) <= 1 and not ctx.tasks:
                segments.append(
                    GroundedSegment(
                        text="Not enough project evidence or tasks exist yet to substantiate a detailed answer.",
                        certainty=CertaintyLabel.INFERENCE,
                        record_refs=[plan_ref],
                    )
                )
            else:
                refs = [plan_ref] + [f"task:{t.id}" for t in ctx.tasks[:3]]
                segments.append(
                    GroundedSegment(
                        text=(
                            f"Project '{project.name}' is in phase {project.current_phase} "
                            f"(plan v{project.plan_version}, {len(ctx.tasks)} tasks, "
                            f"{len(ctx.findings)} findings, {len(ctx.evidence)} evidence records)."
                        ),
                        certainty=CertaintyLabel.VERIFIED_FACT,
                        record_refs=refs,
                    )
                )
                segments.append(
                    GroundedSegment(
                        text="Ask about specific task IDs, findings, modified files, or next eligible tasks for targeted citations.",
                        certainty=CertaintyLabel.RECOMMENDATION,
                        record_refs=[plan_ref],
                    )
                )

        answer = " ".join(s.text for s in segments)
        return answer, segments

    def _finalize_response(
        self,
        *,
        project_id: str,
        request: ChatRequest,
        ctx: RetrievedProjectContext,
        answer: str,
        segments: list[GroundedSegment],
        used_refs: list[str],
    ) -> ChatResponse:
        resp = ChatResponse(
            schema_version=1,
            answer_id=new_id("ans"),
            project_id=project_id,
            conversation_id=request.conversation_id,
            answer=answer,
            segments=segments,
            citations=ctx.to_citations(used_refs),
            grounded_at=datetime.now(UTC),
            context_sequence=ctx.context_sequence,
            idempotent_replay=False,
            data_stale=ctx.data_stale,
            private_ide_chat_accessed=False,
        )
        validate_against_schema(
            resp.model_dump_contract(),
            "api-contracts/schemas/chat.schema.json",
            fragment="/$defs/ChatResponse",
        )
        return resp
