"""Developer approval workflow including plan approval gate (P3-11, G-03)."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy.orm import Session

from core.contracts import (
    Actor,
    ApprovalDecision,
    ApprovalResponse,
    EventType,
    RecordApprovalRequest,
    TaskStatus,
)
from core.decision_engine.dependency_graph import promote_unblocked_planned_tasks
from core.decision_engine.state_machine import transition_task
from core.project_state.errors import StaleVersionError
from core.project_state.event_log import append_event, new_id
from core.project_state.manager import ProjectStateManager, to_approval_model
from core.project_state.models import ApprovalORM


class ApprovalService:
    """Persists developer approvals and applies resulting plan/task/settings state changes."""

    def __init__(self, state_manager: ProjectStateManager | None = None) -> None:
        self.state_manager = state_manager or ProjectStateManager()

    def record_approval(
        self,
        session: Session,
        *,
        project_id: str,
        request: RecordApprovalRequest,
        actor: Actor,
    ) -> ApprovalResponse:
        project = self.state_manager.get_project(session, project_id)
        now = datetime.now(UTC)

        target_task_id: str | None = None
        if request.subject_ref.startswith("task:"):
            target_task_id = request.subject_ref.split(":", 1)[1]

        if request.expected_task_version is not None and target_task_id is not None:
            task_row = self.state_manager.get_task(session, project_id, target_task_id)
            if task_row.version != request.expected_task_version:
                raise StaleVersionError(
                    f"Stale task version for {target_task_id}: "
                    f"expected {request.expected_task_version}, current {task_row.version}."
                )

        approval_row = ApprovalORM(
            id=new_id("appr"),
            project_id=project_id,
            subject_ref=request.subject_ref,
            action_type=request.action_type,
            decision=request.decision.value,
            actor_json=actor.model_dump(exclude_none=True, mode="json"),
            comment=request.comment,
            created_at=now,
        )
        session.add(approval_row)
        session.flush()

        self.state_manager.record_audit_log(
            session,
            project_id=project_id,
            actor=actor,
            action=f"approval.{request.action_type}.{request.decision.value}",
            target=request.subject_ref,
            details={"approval_id": approval_row.id, "comment": request.comment},
        )

        append_event(
            session,
            project_id=project_id,
            event_type=EventType.APPROVAL_RECORDED,
            actor=actor,
            task_id=target_task_id,
            payload={
                "approval_id": approval_row.id,
                "subject_ref": request.subject_ref,
                "decision": request.decision.value,
                "comment": request.comment,
            },
            occurred_at=now,
        )

        resulting_status: TaskStatus | None = None

        # P3-11 (G-03): Developer review before a generated plan becomes active & model consent
        if request.action_type == "model_consent_granted":
            settings = dict(project.settings_json or {})
            settings["model_consent_granted"] = request.decision == ApprovalDecision.APPROVE
            project.settings_json = settings
            project.updated_at = now
            session.flush()
        elif request.action_type in ("plan_approval", "plan_rework") or request.subject_ref.startswith("plan:"):
            if request.decision == ApprovalDecision.APPROVE:
                project.plan_status = "active"
                project.updated_at = now
                session.flush()
                self.state_manager.record_decision(
                    session,
                    project_id=project_id,
                    kind="plan_approved",
                    rationale=request.comment or f"Developer approved plan {request.subject_ref}.",
                    evidence_refs=[request.subject_ref],
                )
                promote_unblocked_planned_tasks(session, project_id, actor=actor)
            else:
                project.plan_status = "rework_requested"
                project.updated_at = now
                session.flush()
                self.state_manager.record_decision(
                    session,
                    project_id=project_id,
                    kind="rework_triggered",
                    rationale=request.comment
                    or f"Developer requested plan rework/rejection for {request.subject_ref}.",
                    evidence_refs=[request.subject_ref],
                )
        elif target_task_id is not None:
            task_row = self.state_manager.get_task(session, project_id, target_task_id)
            if (
                task_row.status == TaskStatus.BLOCKED.value
                and request.decision == ApprovalDecision.APPROVE
            ):
                updated = transition_task(
                    session,
                    project_id=project_id,
                    task_id=target_task_id,
                    to_status=TaskStatus.READY,
                    actor=actor,
                    expected_version=request.expected_task_version,
                    reason=request.comment or "Developer approved blocked action",
                )
                resulting_status = TaskStatus(updated.status)
            elif (
                task_row.status == TaskStatus.VERIFICATION.value
                and request.decision == ApprovalDecision.REWORK
            ):
                updated = transition_task(
                    session,
                    project_id=project_id,
                    task_id=target_task_id,
                    to_status=TaskStatus.REWORK,
                    actor=actor,
                    expected_version=request.expected_task_version,
                    reason=request.comment or "Developer requested rework",
                    rework_reason=request.comment or "Developer requested rework",
                    increment_rework_count=True,
                )
                updated = transition_task(
                    session,
                    project_id=project_id,
                    task_id=target_task_id,
                    to_status=TaskStatus.READY,
                    actor=actor,
                    expected_version=updated.version,
                    reason="Rework feedback attached; task re-queued",
                )
                resulting_status = TaskStatus(updated.status)
            else:
                resulting_status = TaskStatus(task_row.status)

        return ApprovalResponse(
            approval=to_approval_model(approval_row),
            idempotent_replay=False,
            resulting_task_status=resulting_status,
        )
