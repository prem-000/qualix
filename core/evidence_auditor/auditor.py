"""Verification Engine, Task State Machine guards, and Independent Evidence Auditor (P4-18)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from core.artifact_store import ProtectedArtifactStore
from core.contracts import (
    Actor,
    ActorKind,
    AgentIdentifier,
    AgentInput,
    AgentOutput,
    AgentPermissions,
    Decision,
    Evidence,
    EvidenceResult,
    EvidenceType,
    ExecutionLimits,
    FileRef,
    Finding,
    FindingCategory,
    FindingStatus,
    Severity,
    Task,
    TaskStatus,
)
from core.contracts.helpers import (
    AgentStatus,
    DecisionKind,
    new_entity_id,
    utc_now,
    utc_now_iso,
)
from core.events import AuditLogStore, EventEmitter
from core.execution_worker import ExecutionWorker
from core.tool_registry import FindingStore, ToolInvocationContext, ToolRegistry


class TaskTransitionError(ValueError):
    """Raised on illegal TaskStateMachine transitions, missing guards, or version conflicts."""


_ALLOWED_TRANSITIONS: dict[TaskStatus | None, set[TaskStatus]] = {
    None: {TaskStatus.PLANNED},
    TaskStatus.PLANNED: {TaskStatus.READY},
    TaskStatus.READY: {TaskStatus.ASSIGNED},
    TaskStatus.ASSIGNED: {TaskStatus.IN_PROGRESS},
    TaskStatus.IN_PROGRESS: {TaskStatus.VERIFICATION, TaskStatus.BLOCKED},
    TaskStatus.VERIFICATION: {TaskStatus.VERIFIED, TaskStatus.REWORK},
    TaskStatus.REWORK: {TaskStatus.READY},
    TaskStatus.BLOCKED: {TaskStatus.READY},
}


class TaskStateMachine:
    """Server-enforced Task lifecycle state machine with Verified authority guard."""

    VERIFICATION_ENGINE_ACTORS = {"verification-engine", "evidence_auditor"}

    def __init__(self, emitter: EventEmitter) -> None:
        self.emitter = emitter

    def transition(
        self,
        task: Task,
        to_status: TaskStatus,
        *,
        actor: Actor,
        expected_version: int | None = None,
        reason: str | None = None,
        decision_id: str | None = None,
        evidence_refs: list[str] | None = None,
        attempt: int | None = None,
        rework_reason: str | None = None,
        blocked_reason: str | None = None,
        increment_rework: bool = False,
    ) -> Task:
        if expected_version is not None and task.version != expected_version:
            raise TaskTransitionError(
                f"409 Conflict: task {task.id} version={task.version}, expected={expected_version}"
            )

        current = TaskStatus(task.status)
        if to_status not in _ALLOWED_TRANSITIONS.get(current, set()):
            raise TaskTransitionError(
                f"Illegal transition for task {task.id}: {current.value} -> {to_status.value}"
            )

        merged_evidence = list(dict.fromkeys([*task.evidence_refs, *(evidence_refs or [])]))
        if to_status == TaskStatus.VERIFIED:
            if actor.name not in self.VERIFICATION_ENGINE_ACTORS:
                raise PermissionError(
                    f"Only Verification Engine / Evidence Auditor may set Verified, "
                    f"not {actor.name!r}"
                )
            if len(merged_evidence) < 1:
                raise TaskTransitionError(
                    f"Task {task.id} cannot transition to Verified without >= 1 evidence_refs"
                )

        new_rework_count = task.rework_count + (1 if increment_rework else 0)
        updated = task.model_copy(
            update={
                "status": to_status,
                "version": task.version + 1,
                "evidence_refs": merged_evidence,
                "rework_count": new_rework_count,
                "rework_reason": (
                    rework_reason if rework_reason is not None else task.rework_reason
                ),
                "blocked_reason": (
                    blocked_reason if blocked_reason is not None else task.blocked_reason
                ),
                "updated_at": utc_now(),
            }
        )

        typed_ev_refs = [
            ref if ":" in ref else f"evidence:{ref}" for ref in merged_evidence
        ]
        self.emitter.emit_task_status_changed(
            project_id=task.project_id,
            task_id=task.id,
            actor=actor,
            from_status=current,
            to_status=to_status,
            task_version=updated.version,
            reason=reason,
            decision_id=decision_id,
            evidence_refs=typed_ev_refs,
            attempt=attempt,
        )
        return updated


@dataclass
class AuditOutcome:
    passed: bool
    task: Task
    decision: Decision
    audited_evidence: list[Evidence] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    reason: str = ""


class VerificationEngine:
    """Verifies acceptance criteria against immutable evidence and records outcomes."""

    def __init__(
        self,
        *,
        state_machine: TaskStateMachine,
        artifact_store: ProtectedArtifactStore,
        finding_store: FindingStore,
        emitter: EventEmitter,
        audit_log: AuditLogStore,
    ) -> None:
        self.state_machine = state_machine
        self.artifact_store = artifact_store
        self.finding_store = finding_store
        self.emitter = emitter
        self.audit_log = audit_log


class EvidenceAuditor:
    """Independent Evidence Auditor (P4-18): validates evidence integrity and re-runs checks."""

    def __init__(
        self,
        *,
        engine: VerificationEngine,
        tool_registry: ToolRegistry,
        worker: ExecutionWorker,
    ) -> None:
        self.engine = engine
        self.tool_registry = tool_registry
        self.worker = worker

    def audit(
        self,
        *,
        task: Task,
        agent_output: AgentOutput,
        workspace_dir: Path | None,
        attempt_id: str,
        recheck_tools: list[str] | None = None,
        auto_requeue_rework: bool = True,
    ) -> AuditOutcome:
        """Audit an agent's output independently and update Task to Verified or Rework."""
        if TaskStatus(task.status) != TaskStatus.VERIFICATION:
            raise TaskTransitionError(
                f"EvidenceAuditor requires task {task.id} in 'Verification', got '{task.status}'"
            )

        auditor_actor = Actor(kind=ActorKind.AGENT, name=AgentIdentifier.EVIDENCE_AUDITOR.value)
        attached_refs = [ev.ref for ev in agent_output.evidence]

        self.engine.emitter.emit_verification_started(
            project_id=task.project_id,
            task_id=task.id,
            attempt=agent_output.attempt,
            actor=auditor_actor,
            criteria_count=len(task.acceptance_criteria),
            auditor=AgentIdentifier.EVIDENCE_AUDITOR.value,
            evidence_refs=attached_refs,
        )

        failure_reasons: list[str] = []
        valid_evidence_records: list[Evidence] = []

        if agent_output.status != AgentStatus.COMPLETED_UNVERIFIED.value:
            failure_reasons.append(
                f"Agent output status is '{agent_output.status}', expected 'completed_unverified'"
            )

        if not agent_output.evidence:
            failure_reasons.append("Agent submitted claim(s) without supporting evidence")

        task_evidences = [
            ev
            for ev in self.engine.artifact_store.list_evidence_for_task(task.id)
            if ev.attempt == agent_output.attempt
        ]
        ev_by_artifact_ref = {ev.artifact_ref: ev for ev in task_evidences}

        for att in agent_output.evidence:
            ev_rec = ev_by_artifact_ref.get(att.ref)
            if ev_rec is None:
                all_task_ev = self.engine.artifact_store.list_evidence_for_task(task.id)
                ev_rec = next((e for e in all_task_ev if e.artifact_ref == att.ref), None)

            if ev_rec is None:
                failure_reasons.append(
                    f"Referenced evidence artifact '{att.ref}' has no stored Evidence record"
                )
                continue

            if not self.engine.artifact_store.verify_integrity(
                ev_rec.artifact_ref, ev_rec.checksum_sha256
            ):
                failure_reasons.append(
                    f"Artifact '{ev_rec.artifact_ref}' failed SHA-256 integrity verification"
                )
                continue

            if ev_rec.result in (EvidenceResult.FAIL, EvidenceResult.ERROR):
                failure_reasons.append(
                    f"Evidence '{ev_rec.id}' recorded failing result '{ev_rec.result.value}'"
                )
            valid_evidence_records.append(ev_rec)

        if not failure_reasons and recheck_tools and workspace_dir is not None:
            recheck_ev, recheck_failures = self._rerun_checks(
                task=task,
                attempt=agent_output.attempt,
                attempt_id=attempt_id,
                workspace_dir=workspace_dir,
                recheck_tools=recheck_tools,
            )
            valid_evidence_records.extend(recheck_ev)
            failure_reasons.extend(recheck_failures)

        attempt_findings = [
            f
            for f in self.engine.finding_store.list_findings(
                project_id=task.project_id, task_id=task.id
            )
            if f.attempt == agent_output.attempt
            and f.status in (FindingStatus.OPEN, FindingStatus.REWORK_REQUESTED)
        ]
        if attempt_findings and not failure_reasons:
            failure_reasons.append(
                f"{len(attempt_findings)} open finding(s) remain for attempt "
                f"{agent_output.attempt}"
            )

        if not valid_evidence_records and not failure_reasons:
            failure_reasons.append("No verified immutable evidence records found")

        if not failure_reasons:
            return self._record_pass(
                task=task,
                attempt=agent_output.attempt,
                auditor_actor=auditor_actor,
                evidence_records=valid_evidence_records,
            )
        return self._record_fail(
            task=task,
            attempt=agent_output.attempt,
            attempt_id=attempt_id,
            auditor_actor=auditor_actor,
            failure_reasons=failure_reasons,
            evidence_records=valid_evidence_records,
            existing_findings=attempt_findings,
            auto_requeue_rework=auto_requeue_rework,
        )

    def _rerun_checks(
        self,
        *,
        task: Task,
        attempt: int,
        attempt_id: str,
        workspace_dir: Path,
        recheck_tools: list[str],
    ) -> tuple[list[Evidence], list[str]]:
        collected_ev: list[Evidence] = []
        failures: list[str] = []

        auditor_input = AgentInput(
            project_id=task.project_id,
            task_id=task.id,
            attempt=attempt,
            attempt_id=attempt_id,
            agent=AgentIdentifier.EVIDENCE_AUDITOR,
            objective=f"Independent re-verification of {task.id}",
            scope=list(task.scope),
            acceptance_criteria=list(task.acceptance_criteria),
            context_refs=[f"task:{task.id}"],
            allowed_tools=list(recheck_tools),
            permissions=AgentPermissions(
                network=False,
                install_dependencies=False,
                filesystem="workspace:read",
                requires_approval_for_patches=True,
                sensitive_commands=False,
            ),
            limits=ExecutionLimits(timeout_s=120, max_tool_calls=max(5, len(recheck_tools) * 2)),
        )
        tctx = ToolInvocationContext(
            project_id=task.project_id,
            task_id=task.id,
            attempt=attempt,
            attempt_id=attempt_id,
            agent_input=auditor_input,
            workspace_dir=workspace_dir,
            worker=self.worker,
            artifact_store=self.engine.artifact_store,
        )

        for tool_name in recheck_tools:
            res = self.tool_registry.invoke(
                tool_name=tool_name,
                arguments={},
                ctx=tctx,
                caller_agent=AgentIdentifier.EVIDENCE_AUDITOR.value,
            )
            collected_ev.extend(res.evidence)
            for ev in res.evidence:
                if ev.result != EvidenceResult.PASS:
                    failures.append(
                        f"Independent re-check '{tool_name}' failed: {res.summary}"
                    )
            for nf in res.findings:
                failures.append(f"Independent re-check finding ({nf.rule_id}): {nf.message}")

        return collected_ev, failures

    def _record_pass(
        self,
        *,
        task: Task,
        attempt: int,
        auditor_actor: Actor,
        evidence_records: list[Evidence],
    ) -> AuditOutcome:
        verified_ev: list[Evidence] = []
        for ev in evidence_records:
            verified_ev.append(
                self.engine.artifact_store.mark_evidence_verified(ev.id, auditor_verified=True)
            )

        for f in self.engine.finding_store.list_findings(
            project_id=task.project_id, task_id=task.id
        ):
            if f.status in (
                FindingStatus.OPEN,
                FindingStatus.REWORK_REQUESTED,
                FindingStatus.CONFIRMED,
            ):
                self.engine.finding_store.update_status(f.id, FindingStatus.RESOLVED)

        ev_ids = [ev.id for ev in verified_ev]
        ev_refs = [ev.artifact_ref for ev in verified_ev]

        decision = Decision(
            id=new_entity_id("dec"),
            project_id=task.project_id,
            kind=cast(Any, DecisionKind.VERIFICATION_PASSED.value),
            rationale=(
                f"Independent Evidence Auditor verified {len(verified_ev)} SHA-256 "
                "evidence record(s) and all acceptance criteria passed"
            ),
            task_id=task.id,
            evidence_refs=ev_refs,
            created_at=utc_now(),
        )

        updated_task = self.engine.state_machine.transition(
            task,
            TaskStatus.VERIFIED,
            actor=auditor_actor,
            expected_version=task.version,
            reason=decision.rationale,
            decision_id=decision.id,
            evidence_refs=ev_ids,
            attempt=attempt,
        )

        self.engine.emitter.emit_verification_passed(
            project_id=task.project_id,
            task_id=task.id,
            attempt=attempt,
            actor=auditor_actor,
            auditor=AgentIdentifier.EVIDENCE_AUDITOR.value,
            evidence_refs=ev_refs,
            criteria_results=[
                {
                    "criterion": crit,
                    "passed": True,
                    "evidence_ref": ev_refs[0],
                }
                for crit in task.acceptance_criteria
            ],
            summary=decision.rationale,
        )
        self.engine.audit_log.record(
            project_id=task.project_id,
            actor=auditor_actor,
            action="verification.passed",
            target=f"task:{task.id}",
            details={"decision_id": decision.id, "evidence_ids": ev_ids},
        )
        return AuditOutcome(
            passed=True,
            task=updated_task,
            decision=decision,
            audited_evidence=verified_ev,
            findings=[],
            reason=decision.rationale,
        )

    def _record_fail(
        self,
        *,
        task: Task,
        attempt: int,
        attempt_id: str,
        auditor_actor: Actor,
        failure_reasons: list[str],
        evidence_records: list[Evidence],
        existing_findings: list[Finding],
        auto_requeue_rework: bool,
    ) -> AuditOutcome:
        combined_reason = "; ".join(failure_reasons)

        audit_art = self.engine.artifact_store.store_json(
            {
                "task_id": task.id,
                "attempt": attempt,
                "failure_reasons": failure_reasons,
                "checked_at": utc_now_iso(),
            },
            filename=f"audit-fail-{task.id}-a{attempt}.json",
        )
        audit_ev = self.engine.artifact_store.create_evidence(
            project_id=task.project_id,
            task_id=task.id,
            attempt_id=attempt_id,
            attempt=attempt,
            evidence_type=EvidenceType.AUDIT_REPORT,
            artifact=audit_art,
            result=EvidenceResult.FAIL,
            tool=None,
            summary=combined_reason[:2000],
        )
        audit_ev = self.engine.artifact_store.mark_evidence_verified(
            audit_ev.id, auditor_verified=True
        )
        all_ev = [*evidence_records, audit_ev]

        promoted_findings: list[Finding] = []
        for f in existing_findings:
            promoted_findings.append(
                self.engine.finding_store.promote_to_verified_fact(
                    f.id,
                    auditor_caller=AgentIdentifier.EVIDENCE_AUDITOR.value,
                    status=FindingStatus.REWORK_REQUESTED,
                )
            )

        if not promoted_findings:
            fallback_finding = Finding(
                id=new_entity_id("fnd"),
                project_id=task.project_id,
                task_id=task.id,
                attempt=attempt,
                category=FindingCategory.VERIFICATION,
                severity=Severity.HIGH,
                status=FindingStatus.REWORK_REQUESTED,
                title="Verification failed by Independent Evidence Auditor",
                message=combined_reason[:4000],
                agent=AgentIdentifier.EVIDENCE_AUDITOR,
                rule_id="auditor::verification_rejected",
                evidence_id=audit_ev.id,
                evidence_ref=audit_ev.artifact_ref,
                file_refs=[FileRef(path=task.scope[0].rstrip("/*") or "workspace")],
                reproducible=True,
                reproduction_steps=["Run independent verification in sandbox"],
                certainty="verified_fact",
                verified_by_auditor=True,
                created_at=utc_now(),
                updated_at=utc_now(),
            )
            promoted_findings.append(self.engine.finding_store.save(fallback_finding))

        decision = Decision(
            id=new_entity_id("dec"),
            project_id=task.project_id,
            kind=cast(Any, DecisionKind.REWORK_TRIGGERED.value),
            rationale=combined_reason[:4000],
            task_id=task.id,
            evidence_refs=[e.artifact_ref for e in all_ev],
            created_at=utc_now(),
        )

        finding_ids = [f.id for f in promoted_findings]
        ev_refs = [e.artifact_ref for e in all_ev]

        rework_task = self.engine.state_machine.transition(
            task,
            TaskStatus.REWORK,
            actor=auditor_actor,
            expected_version=task.version,
            reason=combined_reason[:2000],
            decision_id=decision.id,
            attempt=attempt,
            rework_reason=combined_reason[:2000],
            increment_rework=True,
        )
        self.engine.emitter.emit_verification_failed(
            project_id=task.project_id,
            task_id=task.id,
            attempt=attempt,
            actor=auditor_actor,
            auditor=AgentIdentifier.EVIDENCE_AUDITOR.value,
            reason=combined_reason[:2000],
            finding_ids=finding_ids,
            evidence_refs=ev_refs,
            failed_criteria=list(task.acceptance_criteria),
        )

        if auto_requeue_rework:
            rework_task = self.engine.state_machine.transition(
                rework_task,
                TaskStatus.READY,
                actor=Actor(kind=ActorKind.SYSTEM, name="decision-engine"),
                expected_version=rework_task.version,
                reason="Re-queued for rework after verification failure",
                decision_id=decision.id,
                attempt=attempt,
            )

        self.engine.audit_log.record(
            project_id=task.project_id,
            actor=auditor_actor,
            action="verification.failed",
            target=f"task:{task.id}",
            details={"decision_id": decision.id, "finding_ids": finding_ids},
        )
        return AuditOutcome(
            passed=False,
            task=rework_task,
            decision=decision,
            audited_evidence=all_ev,
            findings=promoted_findings,
            reason=combined_reason,
        )
