"""Completion Evaluator (P3-14) and Failure/Rework Flow (P3-15)."""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime
from typing import Any

from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from core.contracts import (
    Actor,
    ActorKind,
    EventType,
    EvidenceResult,
    EvidenceType,
    FileRef,
    FindingCategory,
    FindingStatus,
    Severity,
    TaskStatus,
)
from core.contracts.generated import ContractModel
from core.decision_engine.dependency_graph import promote_unblocked_planned_tasks
from core.decision_engine.state_machine import transition_task
from core.decision_engine.verified_guard import issue_verification_authority
from core.project_state.errors import InvalidTransitionError
from core.project_state.event_log import append_event, new_id
from core.project_state.manager import ProjectStateManager
from core.project_state.models import AttemptORM, EvidenceORM, FindingORM

_SHA256_RE = re.compile(r"^[a-f0-9]{64}$")


class CriterionCheck(ContractModel):
    criterion: str
    passed: bool
    evidence_ref: str | None = None
    reason: str


class EvaluationResult(ContractModel):
    passed: bool
    task_status: TaskStatus
    evidence_refs: list[str] = Field(default_factory=list)
    finding_ids: list[str] = Field(default_factory=list)
    decision_id: str
    criteria_results: list[CriterionCheck] = Field(default_factory=list)
    reason: str


class CompletionEvaluator:
    """Checks every acceptance criterion against immutable Evidence (never agent claims alone)."""

    def __init__(self, state_manager: ProjectStateManager | None = None) -> None:
        self.state_manager = state_manager or ProjectStateManager()

    def evaluate_task(
        self,
        session: Session,
        *,
        project_id: str,
        task_id: str,
        criterion_evidence_map: dict[str, str] | None = None,
        auditor_name: str = "verification-engine",
        auditor_confirmed: bool = True,
    ) -> EvaluationResult:
        """Evaluate a task in Verification against immutable Evidence; pass to Verified or Rework."""
        task = self.state_manager.get_task(session, project_id, task_id)
        if task.status != TaskStatus.VERIFICATION.value:
            raise InvalidTransitionError(
                f"Task {task_id} must be in Verification status; current status is {task.status!r}."
            )

        authority = issue_verification_authority(auditor_name=auditor_name)
        verifier_actor = authority.actor
        attempt_num = task.current_attempt or 1
        now = datetime.now(UTC)

        # Gather immutable Evidence records for this task (prioritizing latest attempt if set)
        ev_stmt = select(EvidenceORM).where(
            EvidenceORM.project_id == project_id,
            EvidenceORM.task_id == task_id,
        )
        all_evidence = list(session.execute(ev_stmt.order_by(EvidenceORM.created_at.desc())).scalars())
        scoped_evidence = [
            e for e in all_evidence if e.attempt is None or e.attempt == attempt_num
        ] or all_evidence

        ev_by_id = {e.id: e for e in scoped_evidence}
        ev_by_artifact = {e.artifact_ref: e for e in scoped_evidence}

        append_event(
            session,
            project_id=project_id,
            event_type=EventType.VERIFICATION_STARTED,
            actor=verifier_actor,
            task_id=task.id,
            attempt=attempt_num,
            payload={
                "auditor": auditor_name,
                "criteria_count": len(task.acceptance_criteria_json),
                "evidence_refs": [e.artifact_ref for e in scoped_evidence],
            },
            occurred_at=now,
        )

        # Validate integrity of all candidate evidence
        valid_passing: list[EvidenceORM] = []
        failing_evidence: list[EvidenceORM] = []
        for ev in scoped_evidence:
            if ev.checksum_sha256 and not _SHA256_RE.match(ev.checksum_sha256):
                failing_evidence.append(ev)
                continue
            if ev.result in (EvidenceResult.FAIL.value, EvidenceResult.ERROR.value):
                failing_evidence.append(ev)
            elif ev.result == EvidenceResult.PASS.value:
                valid_passing.append(ev)

        criteria_results: list[CriterionCheck] = []
        failed_criteria: list[str] = []

        for criterion in task.acceptance_criteria_json:
            mapped_ref = (criterion_evidence_map or {}).get(criterion)
            matched_ev: EvidenceORM | None = None

            if mapped_ref is not None:
                matched_ev = ev_by_id.get(mapped_ref) or ev_by_artifact.get(mapped_ref)
            else:
                # Match evidence explicitly tagged with this criterion in metadata, else general passing evidence
                for ev in scoped_evidence:
                    meta_crit = (ev.metadata_json or {}).get("criterion")
                    if meta_crit == criterion:
                        matched_ev = ev
                        break
                if matched_ev is None and valid_passing and not failing_evidence:
                    matched_ev = valid_passing[0]
                elif matched_ev is None and failing_evidence:
                    matched_ev = failing_evidence[0]

            if matched_ev is None:
                msg = f"No immutable Evidence backs acceptance criterion: {criterion}"
                criteria_results.append(
                    CriterionCheck(criterion=criterion, passed=False, evidence_ref=None, reason=msg)
                )
                failed_criteria.append(criterion)
            elif matched_ev.result != EvidenceResult.PASS.value:
                msg = (
                    f"Evidence {matched_ev.artifact_ref} recorded result="
                    f"{matched_ev.result!r} for criterion: {criterion}"
                )
                criteria_results.append(
                    CriterionCheck(
                        criterion=criterion,
                        passed=False,
                        evidence_ref=matched_ev.artifact_ref,
                        reason=msg,
                    )
                )
                failed_criteria.append(criterion)
            elif matched_ev.checksum_sha256 and not _SHA256_RE.match(matched_ev.checksum_sha256):
                msg = f"Evidence {matched_ev.artifact_ref} failed SHA-256 format verification."
                criteria_results.append(
                    CriterionCheck(
                        criterion=criterion,
                        passed=False,
                        evidence_ref=matched_ev.artifact_ref,
                        reason=msg,
                    )
                )
                failed_criteria.append(criterion)
            else:
                criteria_results.append(
                    CriterionCheck(
                        criterion=criterion,
                        passed=True,
                        evidence_ref=matched_ev.artifact_ref,
                        reason=f"Verified by immutable evidence {matched_ev.artifact_ref}.",
                    )
                )

        # Also fail if any failing evidence was attached even if unmapped
        if failing_evidence and not failed_criteria:
            first_fail = failing_evidence[0]
            failed_criteria.append(task.acceptance_criteria_json[0])
            criteria_results[0] = CriterionCheck(
                criterion=task.acceptance_criteria_json[0],
                passed=False,
                evidence_ref=first_fail.artifact_ref,
                reason=f"Verification found failing evidence {first_fail.artifact_ref} ({first_fail.summary or first_fail.result}).",
            )

        if not failed_criteria and valid_passing:
            # PASS PATH (P3-14 + P3-04)
            passing_ids: list[str] = []
            passing_artifact_refs: list[str] = []
            for ev in valid_passing:
                ev.verified_by_auditor = True
                passing_ids.append(ev.id)
                passing_artifact_refs.append(ev.artifact_ref)
            session.flush()

            attempt_row = session.execute(
                select(AttemptORM).where(
                    AttemptORM.task_id == task.id, AttemptORM.attempt == attempt_num
                )
            ).scalar_one_or_none()
            if attempt_row is not None:
                attempt_row.outcome = "verified"

            summary_msg = (
                f"All {len(criteria_results)} acceptance criteria verified against "
                f"{len(passing_ids)} immutable evidence record(s)."
            )
            decision = self.state_manager.record_decision(
                session,
                project_id=project_id,
                kind="verification_passed",
                task_id=task.id,
                rationale=summary_msg,
                evidence_refs=passing_artifact_refs,
            )

            verified_task = transition_task(
                session,
                project_id=project_id,
                task_id=task.id,
                to_status=TaskStatus.VERIFIED,
                actor=verifier_actor,
                expected_version=task.version,
                reason=summary_msg,
                decision_id=decision.id,
                evidence_refs=passing_ids,
                verification_authority=authority,
                attempt_for_event=attempt_num,
            )

            append_event(
                session,
                project_id=project_id,
                event_type=EventType.VERIFICATION_PASSED,
                actor=verifier_actor,
                task_id=task.id,
                attempt=attempt_num,
                payload={
                    "auditor": auditor_name,
                    "evidence_refs": passing_artifact_refs,
                    "criteria_results": [
                        {
                            "criterion": cr.criterion,
                            "passed": True,
                            **(
                                {"evidence_ref": cr.evidence_ref}
                                if cr.evidence_ref
                                else {}
                            ),
                        }
                        for cr in criteria_results
                    ],
                    "summary": summary_msg,
                },
                occurred_at=now,
            )

            # Unlock downstream Planned tasks whose dependencies are now all Verified
            promote_unblocked_planned_tasks(session, project_id, actor=verifier_actor)

            return EvaluationResult(
                passed=True,
                task_status=TaskStatus(verified_task.status),
                evidence_refs=list(verified_task.evidence_refs_json),
                finding_ids=[],
                decision_id=decision.id,
                criteria_results=criteria_results,
                reason=summary_msg,
            )

        # FAILURE PATH (P3-15): Finding + Decision(rework_triggered) + rework_count += 1 + verification.failed + Rework -> Ready
        backing_ev = failing_evidence[0] if failing_evidence else (scoped_evidence[0] if scoped_evidence else None)
        if backing_ev is None:
            attempt_row = session.execute(
                select(AttemptORM).where(
                    AttemptORM.task_id == task.id, AttemptORM.attempt == attempt_num
                )
            ).scalar_one_or_none()
            if attempt_row is None:
                attempt_row = AttemptORM(
                    id=new_id("att"),
                    task_id=task.id,
                    attempt=attempt_num,
                    agent=task.owner if task.owner else "implementation",
                    outcome="failed",
                    started_at=now,
                    ended_at=now,
                )
                session.add(attempt_row)
                session.flush()

            audit_ref = f"artifact:audit-{task.id}-a{attempt_num}"
            backing_ev = EvidenceORM(
                id=new_id("ev"),
                project_id=project_id,
                task_id=task.id,
                attempt_id=attempt_row.id,
                attempt=attempt_num,
                type=EvidenceType.AUDIT_REPORT.value,
                artifact_ref=audit_ref,
                result=EvidenceResult.FAIL.value,
                tool="verification-engine",
                summary="Verification failed: no passing immutable evidence provided for criteria.",
                verified_by_auditor=auditor_confirmed,
                checksum_sha256=hashlib.sha256(audit_ref.encode()).hexdigest(),
                created_at=now,
            )
            session.add(backing_ev)
            session.flush()
        else:
            if auditor_confirmed:
                backing_ev.verified_by_auditor = True
                session.flush()

        failure_reason = "; ".join(cr.reason for cr in criteria_results if not cr.passed)
        if not failure_reason:
            failure_reason = "Verification failed due to missing or failing evidence."

        # Construct file_refs from task scope (stripping glob wildcards to valid RelativePath hints)
        file_refs: list[dict[str, Any]] = []
        for s in task.scope_json[:3]:
            clean_path = s.rstrip("/*").rstrip("/") or "README.md"
            if "*" not in clean_path and "?" not in clean_path:
                file_refs.append(FileRef(path=clean_path).model_dump(exclude_none=True, mode="json"))

        certainty = "verified_fact" if auditor_confirmed else "agent_reported_unverified"
        finding = FindingORM(
            id=new_id("fnd"),
            project_id=project_id,
            task_id=task.id,
            attempt=attempt_num,
            category=FindingCategory.VERIFICATION.value,
            severity=Severity.HIGH.value,
            status=FindingStatus.REWORK_REQUESTED.value,
            title=f"Verification failed for {task.id}",
            message=failure_reason[:4000],
            tool=backing_ev.tool or "verification-engine",
            agent=None,
            rule_id="acceptance_criteria_check",
            evidence_id=backing_ev.id,
            evidence_ref=backing_ev.artifact_ref,
            file_refs_json=file_refs,
            reproducible=True,
            reproduction_steps_json=[f"Evaluate criteria: {c}" for c in failed_criteria],
            proposed_fix_json=None,
            certainty=certainty,
            verified_by_auditor=auditor_confirmed,
            created_at=now,
            updated_at=now,
        )
        session.add(finding)
        session.flush()

        decision = self.state_manager.record_decision(
            session,
            project_id=project_id,
            kind="rework_triggered",
            task_id=task.id,
            rationale=failure_reason,
            evidence_refs=[backing_ev.artifact_ref, f"finding:{finding.id}"],
        )

        # Verification -> Rework (increments rework_count)
        rework_task = transition_task(
            session,
            project_id=project_id,
            task_id=task.id,
            to_status=TaskStatus.REWORK,
            actor=verifier_actor,
            expected_version=task.version,
            reason=failure_reason[:2000],
            decision_id=decision.id,
            evidence_refs=[backing_ev.id],
            rework_reason=failure_reason[:2000],
            increment_rework_count=True,
            attempt_for_event=attempt_num,
        )

        append_event(
            session,
            project_id=project_id,
            event_type=EventType.VERIFICATION_FAILED,
            actor=verifier_actor,
            task_id=task.id,
            attempt=attempt_num,
            payload={
                "auditor": auditor_name,
                "reason": failure_reason[:2000],
                "finding_ids": [finding.id],
                "evidence_refs": [backing_ev.artifact_ref],
                "failed_criteria": [c[:1000] for c in failed_criteria],
            },
            occurred_at=now,
        )

        # Rework -> Ready (re-queued with rework context for next Scheduler cycle)
        ready_task = transition_task(
            session,
            project_id=project_id,
            task_id=task.id,
            to_status=TaskStatus.READY,
            actor=Actor(kind=ActorKind.SYSTEM, name="central-decision-engine"),
            expected_version=rework_task.version,
            reason=f"Rework finding {finding.id} attached; task re-queued to Ready",
            decision_id=decision.id,
            attempt_for_event=attempt_num,
        )

        return EvaluationResult(
            passed=False,
            task_status=TaskStatus(ready_task.status),
            evidence_refs=[backing_ev.id],
            finding_ids=[finding.id],
            decision_id=decision.id,
            criteria_results=criteria_results,
            reason=failure_reason,
        )
