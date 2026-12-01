"""Project State Manager: authoritative persistence, optimistic concurrency, and serialization."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.contracts import (
    Actor,
    ActorKind,
    Approval,
    ApprovalDecision,
    Attempt,
    AttemptOutcome,
    ChangeRecord,
    Decision,
    Evidence,
    EvidenceResult,
    EvidenceType,
    FileChangeType,
    FileRef,
    Finding,
    FindingCategory,
    FindingStatus,
    PlanRevision,
    Priority,
    Project,
    ProjectPhase,
    ProjectSettings,
    Requirement,
    Severity,
    Task,
    TaskDependency,
    TaskStatus,
)
from core.project_state.errors import ProjectNotFoundError, TaskNotFoundError
from core.project_state.event_log import new_id
from core.project_state.models import (
    ApprovalORM,
    AttemptORM,
    AuditLogORM,
    ChangeRecordORM,
    DecisionORM,
    EvidenceORM,
    FindingORM,
    PlanRevisionORM,
    ProjectMembershipORM,
    ProjectORM,
    RequirementORM,
    TaskDependencyORM,
    TaskORM,
)

SYSTEM_ACTOR = Actor(kind=ActorKind.SYSTEM, name="central-decision-engine")


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def to_project_model(row: ProjectORM) -> Project:
    settings = ProjectSettings.model_validate(row.settings_json or {})
    return Project(
        id=row.id,
        name=row.name,
        owner=row.owner,
        repository_url=row.repository_url,
        settings=settings,
        current_phase=ProjectPhase(row.current_phase),
        plan_version=row.plan_version,
        plan_status=row.plan_status,  # type: ignore[arg-type]
        created_at=_ensure_utc(row.created_at),
        updated_at=_ensure_utc(row.updated_at),
    )


def to_requirement_model(row: RequirementORM) -> Requirement:
    return Requirement(
        id=row.id,
        project_id=row.project_id,
        text=row.text,
        source=row.source,
        status=row.status,  # type: ignore[arg-type]
    )


def to_task_model(row: TaskORM, depends_on: list[str] | None = None) -> Task:
    return Task(
        id=row.id,
        project_id=row.project_id,
        name=row.name,
        description=row.description,
        phase=ProjectPhase(row.phase) if row.phase else None,
        status=TaskStatus(row.status),
        priority=Priority(row.priority),
        owner=row.owner,
        scope=list(row.scope_json),
        acceptance_criteria=list(row.acceptance_criteria_json),
        depends_on=list(depends_on or []),
        requirement_refs=list(row.requirement_refs_json or []),
        current_attempt=row.current_attempt,
        rework_count=row.rework_count,
        rework_reason=row.rework_reason,
        blocked_reason=row.blocked_reason,
        evidence_refs=list(row.evidence_refs_json or []),
        version=row.version,
        created_at=_ensure_utc(row.created_at),
        updated_at=_ensure_utc(row.updated_at),
        archived_at=_ensure_utc(row.archived_at),
    )


def to_attempt_model(row: AttemptORM) -> Attempt:
    return Attempt(
        id=row.id,
        task_id=row.task_id,
        attempt=row.attempt,
        agent=row.agent,  # type: ignore[arg-type]
        started_at=_ensure_utc(row.started_at),  # type: ignore[arg-type]
        ended_at=_ensure_utc(row.ended_at),
        outcome=AttemptOutcome(row.outcome),
        tool_calls_used=row.tool_calls_used,
        evidence_refs=list(row.evidence_refs_json or []),
        failure_reason=row.failure_reason,
    )


def to_evidence_model(row: EvidenceORM) -> Evidence:
    return Evidence(
        id=row.id,
        project_id=row.project_id,
        task_id=row.task_id,
        attempt_id=row.attempt_id,
        attempt=row.attempt,
        type=EvidenceType(row.type),
        artifact_ref=row.artifact_ref,
        result=EvidenceResult(row.result),
        tool=row.tool,
        summary=row.summary,
        verified_by_auditor=row.verified_by_auditor,
        checksum_sha256=row.checksum_sha256,
        created_at=_ensure_utc(row.created_at),
        metadata=row.metadata_json,
    )


def to_finding_model(row: FindingORM) -> Finding:
    return Finding(
        id=row.id,
        project_id=row.project_id,
        task_id=row.task_id,
        attempt=row.attempt,
        category=FindingCategory(row.category),
        severity=Severity(row.severity),
        status=FindingStatus(row.status),
        title=row.title,
        message=row.message,
        tool=row.tool,
        agent=row.agent,  # type: ignore[arg-type]
        rule_id=row.rule_id,
        evidence_id=row.evidence_id,
        evidence_ref=row.evidence_ref,
        file_refs=[FileRef.model_validate(item) for item in (row.file_refs_json or [])],
        reproducible=row.reproducible,
        reproduction_steps=list(row.reproduction_steps_json or []),
        proposed_fix=row.proposed_fix_json,  # type: ignore[arg-type]
        certainty=row.certainty,  # type: ignore[arg-type]
        verified_by_auditor=row.verified_by_auditor,
        created_at=_ensure_utc(row.created_at),
        updated_at=_ensure_utc(row.updated_at),
    )


def to_change_record_model(row: ChangeRecordORM) -> ChangeRecord:
    return ChangeRecord(
        id=row.id,
        project_id=row.project_id,
        path=row.path,
        previous_path=row.previous_path,
        change_type=FileChangeType(row.change_type),
        task_id=row.task_id,
        association_evidence=row.association_evidence,  # type: ignore[arg-type]
        source=row.source,  # type: ignore[arg-type]
        diff_summary=row.diff_summary,
        branch=row.branch,
        commit_sha=row.commit_sha,
        conflict_detected=row.conflict_detected,
        detected_at=_ensure_utc(row.detected_at),  # type: ignore[arg-type]
    )


def to_decision_model(row: DecisionORM) -> Decision:
    return Decision(
        id=row.id,
        project_id=row.project_id,
        kind=row.kind,  # type: ignore[arg-type]
        rationale=row.rationale,
        task_id=row.task_id,
        evidence_refs=list(row.evidence_refs_json or []),
        created_at=_ensure_utc(row.created_at),  # type: ignore[arg-type]
    )


def to_approval_model(row: ApprovalORM) -> Approval:
    return Approval(
        id=row.id,
        project_id=row.project_id,
        subject_ref=row.subject_ref,
        action_type=row.action_type,  # type: ignore[arg-type]
        decision=ApprovalDecision(row.decision),
        actor=Actor.model_validate(row.actor_json),
        comment=row.comment,
        created_at=_ensure_utc(row.created_at),  # type: ignore[arg-type]
    )


def to_plan_revision_model(row: PlanRevisionORM) -> PlanRevision:
    return PlanRevision(
        id=row.id,
        project_id=row.project_id,
        plan_version=row.plan_version,
        revision_kind=row.revision_kind,  # type: ignore[arg-type]
        summary=row.summary,
        affected_task_ids=list(row.affected_task_ids_json),
        decision_id=row.decision_id,
        actor=Actor.model_validate(row.actor_json),
        created_at=_ensure_utc(row.created_at),  # type: ignore[arg-type]
    )


class ProjectStateManager:
    """Authoritative repository and state operations for projects, tasks, and decisions."""

    def create_project(
        self,
        session: Session,
        *,
        name: str,
        owner: str,
        project_id: str | None = None,
        owner_user_id: str | None = None,
        repository_url: str | None = None,
        settings: ProjectSettings | None = None,
        current_phase: ProjectPhase = ProjectPhase.DECISION_ENGINE,
        plan_status: str = "active",
        requirements: list[dict[str, str]] | None = None,
    ) -> ProjectORM:
        pid = project_id or new_id("proj")
        cfg = settings or ProjectSettings()
        now = datetime.now(UTC)
        project = ProjectORM(
            id=pid,
            name=name,
            owner=owner,
            repository_url=repository_url,
            settings_json=cfg.model_dump(mode="json"),
            current_phase=current_phase.value,
            plan_version=1,
            plan_status=plan_status,
            created_at=now,
            updated_at=now,
        )
        session.add(project)
        session.flush()

        if owner_user_id:
            session.add(
                ProjectMembershipORM(project_id=pid, user_id=owner_user_id, role="owner", created_at=now)
            )

        for idx, req in enumerate(requirements or [], start=1):
            session.add(
                RequirementORM(
                    id=req.get("id") or f"REQ-{idx:03d}-{pid[:8]}",
                    project_id=pid,
                    text=req["text"],
                    source=req["source"],
                    status="draft",
                )
            )
        session.flush()
        return project

    def get_project(self, session: Session, project_id: str) -> ProjectORM:
        row = session.get(ProjectORM, project_id)
        if row is None:
            raise ProjectNotFoundError(f"Project {project_id!r} not found")
        return row

    def get_task(self, session: Session, project_id: str, task_id: str) -> TaskORM:
        row = session.execute(
            select(TaskORM).where(
                TaskORM.project_id == project_id,
                TaskORM.id == task_id,
            )
        ).scalar_one_or_none()
        if row is None:
            raise TaskNotFoundError(f"Task {task_id!r} not found in project {project_id!r}")
        return row

    def list_tasks(
        self,
        session: Session,
        project_id: str,
        *,
        include_archived: bool = False,
    ) -> list[TaskORM]:
        stmt = select(TaskORM).where(TaskORM.project_id == project_id)
        if not include_archived:
            stmt = stmt.where(TaskORM.archived_at.is_(None))
        stmt = stmt.order_by(TaskORM.created_at.asc(), TaskORM.id.asc())
        return list(session.execute(stmt).scalars())

    def get_dependencies_map(self, session: Session, project_id: str) -> dict[str, list[str]]:
        """Return mapping task_id -> sorted list of prerequisite depends_on_task_id."""
        task_ids = list(
            session.execute(
                select(TaskORM.id).where(
                    TaskORM.project_id == project_id, TaskORM.archived_at.is_(None)
                )
            ).scalars()
        )
        deps_map: dict[str, list[str]] = {tid: [] for tid in task_ids}
        if not task_ids:
            return deps_map
        rows = session.execute(
            select(TaskDependencyORM).where(TaskDependencyORM.task_id.in_(task_ids))
        ).scalars()
        for row in rows:
            deps_map.setdefault(row.task_id, []).append(row.depends_on_task_id)
        for tid in deps_map:
            deps_map[tid].sort()
        return deps_map

    def list_dependency_edges(self, session: Session, project_id: str) -> list[TaskDependency]:
        deps_map = self.get_dependencies_map(session, project_id)
        edges: list[TaskDependency] = []
        for task_id, prereqs in sorted(deps_map.items()):
            for dep_id in prereqs:
                edges.append(TaskDependency(task_id=task_id, depends_on_task_id=dep_id))
        return edges

    def record_decision(
        self,
        session: Session,
        *,
        project_id: str,
        kind: str,
        rationale: str,
        task_id: str | None = None,
        evidence_refs: list[str] | None = None,
    ) -> DecisionORM:
        row = DecisionORM(
            id=new_id("dec"),
            project_id=project_id,
            task_id=task_id,
            kind=kind,
            rationale=rationale,
            evidence_refs_json=list(evidence_refs or []),
            created_at=datetime.now(UTC),
        )
        session.add(row)
        session.flush()
        return row

    def record_audit_log(
        self,
        session: Session,
        *,
        project_id: str,
        actor: Actor | dict[str, Any],
        action: str,
        target: str,
        details: dict[str, Any] | None = None,
    ) -> AuditLogORM:
        actor_dict = (
            actor.model_dump(exclude_none=True, mode="json")
            if isinstance(actor, Actor)
            else dict(actor)
        )
        row = AuditLogORM(
            id=new_id("aud"),
            project_id=project_id,
            actor_json=actor_dict,
            action=action,
            target=target,
            details_json=details,
            created_at=datetime.now(UTC),
        )
        session.add(row)
        session.flush()
        return row
