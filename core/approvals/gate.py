"""Approval Gate enforcement for apply_patch, run_command, install_dependencies, network (P4-06)."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any, cast

from core.contracts import (
    Actor,
    ActorKind,
    Approval,
    ApprovalDecision,
    TypedRef,
    validate_against_schema,
)
from core.contracts.helpers import (
    ApprovalActionType,
    dump_for_schema,
    new_entity_id,
    utc_now,
    utc_now_iso,
)
from core.events import AuditLogStore, EventEmitter


class ApprovalRequiredError(PermissionError):
    """Raised when a consequential action cannot proceed without developer approval."""

    def __init__(self, approval_id: str, action_type: str, subject_ref: str, summary: str) -> None:
        self.approval_id = approval_id
        self.action_type = action_type
        self.subject_ref = subject_ref
        super().__init__(
            f"Developer approval required ({approval_id}) for {action_type} "
            f"on {subject_ref}: {summary}"
        )


class ApprovalRejectedError(PermissionError):
    """Raised when a developer rejected or requested rework on a pending action."""

    def __init__(self, approval_id: str, decision: str, subject_ref: str) -> None:
        self.approval_id = approval_id
        self.decision = decision
        self.subject_ref = subject_ref
        super().__init__(f"Approval '{approval_id}' on {subject_ref} was '{decision}'")


@dataclass(frozen=True)
class PendingApproval:
    approval_id: str
    project_id: str
    action_type: ApprovalActionType
    subject_ref: TypedRef
    summary: str
    proposing_agent: str | None = None
    diff_ref: TypedRef | None = None
    evidence_refs: tuple[str, ...] = ()
    task_id: str | None = None
    attempt: int | None = None
    created_at: str = field(default_factory=utc_now_iso)


GATED_ACTION_TYPES = {
    ApprovalActionType.APPLY_PATCH,
    ApprovalActionType.RUN_COMMAND,
    ApprovalActionType.INSTALL_DEPENDENCIES,
    ApprovalActionType.NETWORK_ACCESS,
}


class ApprovalGate:
    """Enforces human approval before patches, commands, installs, or network access execute."""

    def __init__(
        self,
        *,
        emitter: EventEmitter,
        audit_log: AuditLogStore,
    ) -> None:
        self.emitter = emitter
        self.audit_log = audit_log
        self._lock = threading.Lock()
        self._pending: dict[tuple[str, str, str], PendingApproval] = {}
        self._decisions: dict[tuple[str, str, str], Approval] = {}

    @staticmethod
    def _key(
        project_id: str, subject_ref: str, action_type: ApprovalActionType | str
    ) -> tuple[str, str, str]:
        action_val = (
            action_type.value if isinstance(action_type, ApprovalActionType) else action_type
        )
        return (project_id, subject_ref, action_val)

    def request_approval(
        self,
        *,
        project_id: str,
        action_type: ApprovalActionType | str,
        subject_ref: TypedRef,
        summary: str,
        proposing_agent: str | None = None,
        diff_ref: TypedRef | None = None,
        evidence_refs: list[str] | None = None,
        task_id: str | None = None,
        attempt: int | None = None,
    ) -> PendingApproval:
        """Create a pending approval request (idempotent per key) and emit approval.requested."""
        action_enum = (
            action_type
            if isinstance(action_type, ApprovalActionType)
            else ApprovalActionType(action_type)
        )
        key = self._key(project_id, subject_ref, action_enum)

        with self._lock:
            existing = self._pending.get(key)
            if existing is not None:
                return existing
            req = PendingApproval(
                approval_id=new_entity_id("apr"),
                project_id=project_id,
                action_type=action_enum,
                subject_ref=subject_ref,
                summary=summary,
                proposing_agent=proposing_agent,
                diff_ref=diff_ref,
                evidence_refs=tuple(evidence_refs or []),
                task_id=task_id,
                attempt=attempt,
            )
            self._pending[key] = req

        actor = (
            Actor(kind=ActorKind.AGENT, name=proposing_agent)
            if proposing_agent
            else Actor(kind=ActorKind.SYSTEM, name="approval-gate")
        )
        self.emitter.emit_approval_requested(
            project_id=project_id,
            actor=actor,
            approval_id=req.approval_id,
            action_type=action_enum,
            subject_ref=subject_ref,
            summary=summary,
            proposing_agent=proposing_agent,
            diff_ref=diff_ref,
            evidence_refs=list(req.evidence_refs),
            task_id=task_id,
            attempt=attempt,
        )
        self.audit_log.record(
            project_id=project_id,
            actor=actor,
            action="approval.requested",
            target=subject_ref,
            details={
                "approval_id": req.approval_id,
                "action_type": action_enum.value,
                "diff_ref": diff_ref,
            },
        )
        return req

    def record_decision(
        self,
        *,
        project_id: str,
        subject_ref: TypedRef,
        action_type: ApprovalActionType | str,
        decision: ApprovalDecision | str,
        actor: Actor,
        comment: str | None = None,
        task_id: str | None = None,
        attempt: int | None = None,
    ) -> Approval:
        """Record a developer's approve/reject/rework decision and emit approval.recorded."""
        action_enum = (
            action_type
            if isinstance(action_type, ApprovalActionType)
            else ApprovalActionType(action_type)
        )
        decision_enum = (
            decision if isinstance(decision, ApprovalDecision) else ApprovalDecision(decision)
        )
        key = self._key(project_id, subject_ref, action_enum)

        with self._lock:
            pending = self._pending.get(key)
            approval_id = pending.approval_id if pending else new_entity_id("apr")
            record = Approval(
                id=approval_id,
                project_id=project_id,
                subject_ref=subject_ref,
                action_type=cast(Any, action_enum.value),
                decision=decision_enum,
                actor=actor,
                comment=comment,
                created_at=utc_now(),
            )
            validate_against_schema(
                dump_for_schema(record),
                "shared-types/schemas/project.schema.json",
                fragment="/$defs/Approval",
            )
            self._decisions[key] = record
            if pending is not None:
                task_id = task_id or pending.task_id
                attempt = attempt or pending.attempt

        self.emitter.emit_approval_recorded(
            project_id=project_id,
            actor=actor,
            approval_id=record.id,
            subject_ref=subject_ref,
            decision=decision_enum,
            comment=comment,
            task_id=task_id,
            attempt=attempt,
        )
        self.audit_log.record(
            project_id=project_id,
            actor=actor,
            action=f"approval.{decision_enum.value}",
            target=subject_ref,
            details={"approval_id": record.id, "action_type": action_enum.value},
        )
        return record

    def is_approved(
        self,
        project_id: str,
        subject_ref: TypedRef,
        action_type: ApprovalActionType | str,
    ) -> bool:
        key = self._key(project_id, subject_ref, action_type)
        with self._lock:
            rec = self._decisions.get(key)
            return rec is not None and rec.decision == ApprovalDecision.APPROVE

    def require_approved(
        self,
        *,
        project_id: str,
        action_type: ApprovalActionType | str,
        subject_ref: TypedRef,
        summary: str,
        proposing_agent: str | None = None,
        diff_ref: TypedRef | None = None,
        evidence_refs: list[str] | None = None,
        task_id: str | None = None,
        attempt: int | None = None,
    ) -> Approval:
        """Return the matching Approval if approved; otherwise emit request and raise."""
        key = self._key(project_id, subject_ref, action_type)
        with self._lock:
            decision_rec = self._decisions.get(key)
        if decision_rec is not None:
            if decision_rec.decision == ApprovalDecision.APPROVE:
                return decision_rec
            raise ApprovalRejectedError(decision_rec.id, decision_rec.decision.value, subject_ref)

        pending = self.request_approval(
            project_id=project_id,
            action_type=action_type,
            subject_ref=subject_ref,
            summary=summary,
            proposing_agent=proposing_agent,
            diff_ref=diff_ref,
            evidence_refs=evidence_refs,
            task_id=task_id,
            attempt=attempt,
        )
        raise ApprovalRequiredError(
            approval_id=pending.approval_id,
            action_type=pending.action_type.value,
            subject_ref=subject_ref,
            summary=summary,
        )

    def list_pending(self, project_id: str | None = None) -> list[PendingApproval]:
        with self._lock:
            result: list[PendingApproval] = []
            for key, req in self._pending.items():
                if project_id is not None and req.project_id != project_id:
                    continue
                if key not in self._decisions:
                    result.append(req)
            return result
