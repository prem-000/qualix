"""Project state retrieval over all stored QAG entities for grounded chat (P5-12)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from core.contracts import ChatCitation
from core.project_state.models import (
    ApprovalORM,
    ChangeRecordORM,
    DecisionORM,
    EventORM,
    EvidenceORM,
    FindingORM,
    ProjectORM,
    RequirementORM,
    TaskORM,
)


@dataclass(frozen=True)
class RetrievedRecord:
    """Authoritative DB record normalized for grounded chat retrieval."""

    record_ref: str
    record_type: str
    summary: str
    is_verified: bool
    is_agent_unverified: bool = False


@dataclass(frozen=True)
class RetrievedProjectContext:
    """Snapshot of all stored project records used to ground a ChatResponse."""

    project: ProjectORM
    context_sequence: int
    data_stale: bool
    records_by_ref: dict[str, RetrievedRecord]
    tasks: list[TaskORM]
    requirements: list[RequirementORM]
    changes: list[ChangeRecordORM]
    findings: list[FindingORM]
    evidence: list[EvidenceORM]
    decisions: list[DecisionORM]
    approvals: list[ApprovalORM]

    def to_citations(self, refs: list[str]) -> list[ChatCitation]:
        citations: list[ChatCitation] = []
        seen: set[str] = set()
        for ref in refs:
            if ref in seen or ref not in self.records_by_ref:
                continue
            seen.add(ref)
            rec = self.records_by_ref[ref]
            citations.append(
                ChatCitation(
                    record_ref=rec.record_ref,
                    record_type=rec.record_type,  # type: ignore[arg-type]
                    summary=rec.summary[:500],
                )
            )
        return citations


def retrieve_project_context(
    session: Session,
    *,
    project: ProjectORM,
    question: str,
    focus_task_id: str | None = None,
) -> RetrievedProjectContext:
    """Retrieve stored tasks, changes, findings, evidence, decisions, requirements, plan, approvals."""
    pid = project.id
    q_lower = question.lower()

    tasks = list(
        session.execute(
            select(TaskORM)
            .where(TaskORM.project_id == pid, TaskORM.archived_at.is_(None))
            .order_by(TaskORM.updated_at.desc(), TaskORM.id.asc())
        ).scalars()
    )
    requirements = list(
        session.execute(select(RequirementORM).where(RequirementORM.project_id == pid)).scalars()
    )
    changes = list(
        session.execute(
            select(ChangeRecordORM)
            .where(ChangeRecordORM.project_id == pid)
            .order_by(ChangeRecordORM.detected_at.desc())
            .limit(100)
        ).scalars()
    )
    findings = list(
        session.execute(
            select(FindingORM)
            .where(FindingORM.project_id == pid)
            .order_by(FindingORM.created_at.desc())
            .limit(100)
        ).scalars()
    )
    evidence = list(
        session.execute(
            select(EvidenceORM)
            .where(EvidenceORM.project_id == pid)
            .order_by(EvidenceORM.created_at.desc())
            .limit(100)
        ).scalars()
    )
    decisions = list(
        session.execute(
            select(DecisionORM)
            .where(DecisionORM.project_id == pid)
            .order_by(DecisionORM.created_at.desc())
            .limit(100)
        ).scalars()
    )
    approvals = list(
        session.execute(
            select(ApprovalORM)
            .where(ApprovalORM.project_id == pid)
            .order_by(ApprovalORM.created_at.desc())
            .limit(100)
        ).scalars()
    )

    last_seq = int(
        session.execute(
            select(func.coalesce(func.max(EventORM.sequence), 0)).where(EventORM.project_id == pid)
        ).scalar_one()
    )

    # Mark stale if extension has synced changes older than 24h while tasks are active, else False
    data_stale = False
    if changes:
        latest_det = changes[0].detected_at
        if latest_det.tzinfo is None:
            latest_det = latest_det.replace(tzinfo=UTC)
        age_s = (datetime.now(UTC) - latest_det).total_seconds()
        if age_s > 86400 and any(t.status in ("Assigned", "InProgress") for t in tasks):
            data_stale = True

    records_by_ref: dict[str, RetrievedRecord] = {}
    plan_ref = f"plan:{pid}-v{project.plan_version}"
    records_by_ref[plan_ref] = RetrievedRecord(
        record_ref=plan_ref,
        record_type="plan",
        summary=f"Master Plan v{project.plan_version} (status={project.plan_status}, phase={project.current_phase}, tasks={len(tasks)})",
        is_verified=True,
    )

    for r in requirements:
        ref = f"req:{r.id}"
        records_by_ref[ref] = RetrievedRecord(
            record_ref=ref,
            record_type="requirement",
            summary=f"Requirement {r.id} ({r.status}): {r.text[:300]}",
            is_verified=True,
        )

    # Prioritize focus_task_id or keyword matches first
    ordered_tasks = sorted(
        tasks,
        key=lambda t: (
            0 if focus_task_id and t.id == focus_task_id else 1,
            0 if (t.id.lower() in q_lower or t.name.lower() in q_lower) else 1,
            t.id,
        ),
    )
    for t in ordered_tasks:
        ref = f"task:{t.id}"
        records_by_ref[ref] = RetrievedRecord(
            record_ref=ref,
            record_type="task",
            summary=f"Task {t.id} '{t.name}' status={t.status}, priority={t.priority}, owner={t.owner}",
            is_verified=True,
        )

    for c in changes:
        ref = f"change:{c.id}"
        diff_note = f" diff={c.diff_summary[:180]}" if c.diff_summary else ""
        records_by_ref[ref] = RetrievedRecord(
            record_ref=ref,
            record_type="change",
            summary=f"Change {c.change_type} on {c.path} (task={c.task_id or 'unassigned'}, evidence={c.association_evidence}){diff_note}",
            is_verified=True,
        )

    for ev in evidence:
        ref = f"evidence:{ev.id}"
        records_by_ref[ref] = RetrievedRecord(
            record_ref=ref,
            record_type="evidence",
            summary=f"Evidence {ev.id} ({ev.type}, result={ev.result}, audited={ev.verified_by_auditor}): {ev.artifact_ref}",
            is_verified=bool(ev.verified_by_auditor),
            is_agent_unverified=not bool(ev.verified_by_auditor),
        )

    for f in findings:
        ref = f"finding:{f.id}"
        records_by_ref[ref] = RetrievedRecord(
            record_ref=ref,
            record_type="finding",
            summary=f"Finding {f.id} [{f.severity}/{f.category}/{f.status}] ({f.certainty}): {f.message[:240]}",
            is_verified=(f.certainty == "verified_fact" and bool(f.verified_by_auditor)),
            is_agent_unverified=(f.certainty == "agent_reported_unverified"),
        )

    for d in decisions:
        ref = f"decision:{d.id}"
        records_by_ref[ref] = RetrievedRecord(
            record_ref=ref,
            record_type="decision",
            summary=f"Decision {d.id} ({d.kind}): {d.rationale[:280]}",
            is_verified=True,
        )

    for a in approvals:
        ref = f"approval:{a.id}"
        records_by_ref[ref] = RetrievedRecord(
            record_ref=ref,
            record_type="approval",
            summary=f"Approval {a.id} ({a.action_type}={a.decision}) for {a.subject_ref}",
            is_verified=True,
        )

    return RetrievedProjectContext(
        project=project,
        context_sequence=last_seq,
        data_stale=data_stale,
        records_by_ref=records_by_ref,
        tasks=ordered_tasks,
        requirements=requirements,
        changes=changes,
        findings=findings,
        evidence=evidence,
        decisions=decisions,
        approvals=approvals,
    )
