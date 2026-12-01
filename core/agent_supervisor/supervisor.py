"""Execution Supervisor (P3-13): maps AgentOutput.status, enforces limits, handles G-01."""

from __future__ import annotations

import concurrent.futures
import hashlib
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.contracts import (
    Actor,
    ActorKind,
    AgentError,
    AgentIdentifier,
    AgentInput,
    AgentOutput,
    AgentOutputMetrics,
    AttemptOutcome,
    EventType,
    EvidenceResult,
    EvidenceType,
    FileRef,
    FindingStatus,
    TaskStatus,
    validate_against_schema,
)
from core.decision_engine.state_machine import transition_task
from core.project_state.errors import PlanningValidationError
from core.project_state.event_log import append_event, new_id
from core.project_state.manager import ProjectStateManager
from core.project_state.models import AttemptORM, EvidenceORM, FindingORM, TaskORM

DEFAULT_MAX_ATTEMPTS = 3


class ExecutionSupervisor:
    """Supervises specialist agent execution, timeouts, tool-call budgets, and outcomes."""

    def __init__(self, state_manager: ProjectStateManager | None = None) -> None:
        self.state_manager = state_manager or ProjectStateManager()

    def start_attempt(
        self,
        session: Session,
        *,
        project_id: str,
        agent_input: AgentInput,
    ) -> TaskORM:
        """Transition task Assigned -> InProgress and emit `agent.started`."""
        task = self.state_manager.get_task(session, project_id, agent_input.task_id)
        agent_name = (
            agent_input.agent.value if agent_input.agent else AgentIdentifier.IMPLEMENTATION.value
        )
        agent_actor = Actor(kind=ActorKind.AGENT, name=agent_name, id=agent_input.attempt_id)

        updated = transition_task(
            session,
            project_id=project_id,
            task_id=task.id,
            to_status=TaskStatus.IN_PROGRESS,
            actor=agent_actor,
            expected_version=task.version,
            reason=f"Specialist agent {agent_name} started execution",
            attempt_for_event=agent_input.attempt,
        )

        payload: dict[str, Any] = {"agent": agent_name}
        if agent_input.attempt_id:
            payload["attempt_id"] = agent_input.attempt_id

        append_event(
            session,
            project_id=project_id,
            event_type=EventType.AGENT_STARTED,
            actor=agent_actor,
            task_id=task.id,
            attempt=agent_input.attempt,
            payload=payload,
        )
        return updated

    def run_attempt(
        self,
        session: Session,
        *,
        project_id: str,
        agent_input: AgentInput,
        executor: Callable[[AgentInput], AgentOutput | dict[str, Any]],
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    ) -> TaskORM:
        """Start attempt, invoke `executor` under wall-clock timeout, and record outcome."""
        self.start_attempt(session, project_id=project_id, agent_input=agent_input)

        started = time.perf_counter()
        raw_output: AgentOutput | dict[str, Any]
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(executor, agent_input)
            try:
                raw_output = future.result(timeout=agent_input.limits.timeout_s)
            except concurrent.futures.TimeoutError:
                elapsed_ms = max(1, int((time.perf_counter() - started) * 1000))
                raw_output = AgentOutput(
                    schema_version=1,
                    project_id=project_id,
                    task_id=agent_input.task_id,
                    attempt=agent_input.attempt,
                    attempt_id=agent_input.attempt_id,
                    agent=agent_input.agent,
                    status="timed_out",
                    summary=f"Execution exceeded wall-clock timeout of {agent_input.limits.timeout_s}s.",
                    changes=[],
                    findings=[],
                    evidence=[],
                    claims=[],
                    error=AgentError(
                        code="execution_timeout",
                        message=f"Attempt timed out after {agent_input.limits.timeout_s}s.",
                        retryable=True,
                    ),
                    metrics=AgentOutputMetrics(tool_calls_used=0, duration_ms=elapsed_ms),
                    completed_at=datetime.now(UTC),
                )

        return self.process_agent_output(
            session,
            project_id=project_id,
            agent_input=agent_input,
            raw_output=raw_output,
            max_attempts=max_attempts,
        )

    def process_agent_output(
        self,
        session: Session,
        *,
        project_id: str,
        agent_input: AgentInput,
        raw_output: AgentOutput | dict[str, Any],
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    ) -> TaskORM:
        """Validate AgentOutput, enforce tool-call budget, persist Evidence/Findings, and transition."""
        payload_dict = (
            raw_output.model_dump(exclude_none=True, mode="json")
            if isinstance(raw_output, AgentOutput)
            else dict(raw_output)
        )
        validate_against_schema(payload_dict, "shared-types/schemas/agent-output.schema.json")
        output = AgentOutput.model_validate(payload_dict)

        if output.task_id != agent_input.task_id or output.attempt != agent_input.attempt:
            raise PlanningValidationError(
                f"AgentOutput task/attempt mismatch: expected ({agent_input.task_id}, {agent_input.attempt}), "
                f"got ({output.task_id}, {output.attempt})."
            )

        task = self.state_manager.get_task(session, project_id, agent_input.task_id)
        if task.status != TaskStatus.IN_PROGRESS.value:
            raise PlanningValidationError(
                f"Task {task.id} must be InProgress to record AgentOutput; current status is {task.status!r}."
            )

        attempt_row = session.execute(
            select(AttemptORM).where(
                AttemptORM.task_id == task.id,
                AttemptORM.attempt == agent_input.attempt,
            )
        ).scalar_one_or_none()
        if attempt_row is None:
            raise PlanningValidationError(
                f"Attempt #{agent_input.attempt} not found for task {task.id}."
            )

        agent_name = (
            (output.agent or agent_input.agent or AgentIdentifier.IMPLEMENTATION).value
        )
        agent_actor = Actor(kind=ActorKind.AGENT, name=agent_name, id=attempt_row.id)
        now = datetime.now(UTC)

        tool_calls_used = output.metrics.tool_calls_used if output.metrics and output.metrics.tool_calls_used is not None else 0
        duration_ms = output.metrics.duration_ms if output.metrics else None

        effective_status = output.status
        failure_reason = output.error.message if output.error else None
        retryable = bool(output.error.retryable) if output.error else (
            effective_status in ("timed_out", "cancelled")
        )

        # Enforce tool-call budget (P3-13)
        if tool_calls_used > agent_input.limits.max_tool_calls:
            effective_status = "failed"
            failure_reason = (
                f"Tool-call budget exceeded: used {tool_calls_used} > limit "
                f"{agent_input.limits.max_tool_calls}."
            )
            retryable = False

        # Persist raw execution evidence (always verified_by_auditor=False until Verification Engine checks it)
        persisted_evidence_ids: list[str] = []
        persisted_evidence_refs: list[str] = []
        for att in output.evidence:
            ev_id = new_id("ev")
            digest = hashlib.sha256(
                f"{project_id}:{task.id}:{attempt_row.id}:{att.ref}:{att.result.value}".encode()
            ).hexdigest()
            ev_row = EvidenceORM(
                id=ev_id,
                project_id=project_id,
                task_id=task.id,
                attempt_id=attempt_row.id,
                attempt=attempt_row.attempt,
                type=att.type.value,
                artifact_ref=att.ref,
                result=att.result.value,
                tool=att.tool,
                summary=att.summary or output.summary,
                verified_by_auditor=False,
                checksum_sha256=digest,
                metadata_json={"source": "agent_output", "agent": agent_name},
                created_at=now,
            )
            session.add(ev_row)
            persisted_evidence_ids.append(ev_id)
            persisted_evidence_refs.append(att.ref)
        session.flush()

        # Persist agent-reported findings with certainty='agent_reported_unverified'
        persisted_finding_ids: list[str] = []
        for nf in output.findings:
            # Ensure valid Evidence FK exists for every Finding
            backing_ev_id = persisted_evidence_ids[0] if persisted_evidence_ids else None
            if backing_ev_id is None:
                backing_ev_id = new_id("ev")
                session.add(
                    EvidenceORM(
                        id=backing_ev_id,
                        project_id=project_id,
                        task_id=task.id,
                        attempt_id=attempt_row.id,
                        attempt=attempt_row.attempt,
                        type=EvidenceType.LOG.value,
                        artifact_ref=nf.evidence_ref,
                        result=EvidenceResult.INFO.value,
                        tool=nf.tool,
                        summary=nf.message,
                        verified_by_auditor=False,
                        created_at=now,
                    )
                )
                session.flush()
                persisted_evidence_ids.append(backing_ev_id)

            file_refs: list[dict[str, Any]] = []
            if nf.file:
                ref_obj = FileRef(
                    path=nf.file,
                    line=nf.line,
                    end_line=nf.end_line,
                    column=nf.column,
                    end_column=nf.end_column,
                )
                file_refs.append(ref_obj.model_dump(exclude_none=True, mode="json"))
            for fr in nf.file_refs or []:
                file_refs.append(fr.model_dump(exclude_none=True, mode="json"))

            finding_id = new_id("fnd")
            session.add(
                FindingORM(
                    id=finding_id,
                    project_id=project_id,
                    task_id=task.id,
                    attempt=attempt_row.attempt,
                    category=nf.category.value,
                    severity=nf.severity.value,
                    status=FindingStatus.OPEN.value,
                    title=nf.rule_id or f"{nf.tool} finding",
                    message=nf.message,
                    tool=nf.tool,
                    agent=agent_name,
                    rule_id=nf.rule_id,
                    evidence_id=backing_ev_id,
                    evidence_ref=nf.evidence_ref,
                    file_refs_json=file_refs,
                    reproducible=nf.reproducible,
                    reproduction_steps_json=list(nf.reproduction_steps or []),
                    proposed_fix_json=(
                        {"description": nf.proposed_fix, "requires_approval": True}
                        if nf.proposed_fix
                        else None
                    ),
                    certainty="agent_reported_unverified",
                    verified_by_auditor=False,
                    created_at=now,
                    updated_at=now,
                )
            )
            persisted_finding_ids.append(finding_id)
        session.flush()

        # Map status to AttemptOutcome & record tool_calls_used / failure_reason
        outcome_map = {
            "completed_unverified": AttemptOutcome.COMPLETED_UNVERIFIED.value,
            "failed": AttemptOutcome.FAILED.value,
            "timed_out": AttemptOutcome.TIMED_OUT.value,
            "blocked": AttemptOutcome.FAILED.value,
            "cancelled": AttemptOutcome.CANCELLED.value,
            "conflict_detected": AttemptOutcome.CONFLICT_DETECTED.value,
        }
        attempt_row.outcome = outcome_map[effective_status]
        attempt_row.tool_calls_used = tool_calls_used
        attempt_row.evidence_refs_json = persisted_evidence_ids
        attempt_row.failure_reason = failure_reason or (
            output.summary if effective_status != "completed_unverified" else None
        )
        attempt_row.ended_at = now
        session.flush()

        finished_payload: dict[str, Any] = {
            "agent": agent_name,
            "attempt_id": attempt_row.id,
            "status": effective_status,
            "summary": output.summary,
            "evidence_refs": persisted_evidence_refs,
            "finding_ids": persisted_finding_ids,
            "changes_count": len(output.changes),
        }
        if duration_ms is not None:
            finished_payload["duration_ms"] = duration_ms

        append_event(
            session,
            project_id=project_id,
            event_type=EventType.AGENT_FINISHED,
            actor=agent_actor,
            task_id=task.id,
            attempt=attempt_row.attempt,
            payload=finished_payload,
            occurred_at=now,
        )

        # Supervisor state transitions (P3-13 + G-01)
        supervisor_actor = Actor(kind=ActorKind.SYSTEM, name="execution-supervisor")

        if effective_status == "completed_unverified":
            return transition_task(
                session,
                project_id=project_id,
                task_id=task.id,
                to_status=TaskStatus.VERIFICATION,
                actor=supervisor_actor,
                expected_version=task.version,
                reason="Agent finished with completed_unverified; awaiting independent verification",
                evidence_refs=persisted_evidence_ids,
                attempt_for_event=attempt_row.attempt,
            )

        if effective_status in ("blocked", "conflict_detected"):
            dec_kind = (
                "conflict_reconciliation"
                if effective_status == "conflict_detected"
                else "escalation"
            )
            dec = self.state_manager.record_decision(
                session,
                project_id=project_id,
                kind=dec_kind,
                task_id=task.id,
                rationale=failure_reason or output.summary,
                evidence_refs=[f"attempt:{attempt_row.id}"],
            )
            return transition_task(
                session,
                project_id=project_id,
                task_id=task.id,
                to_status=TaskStatus.BLOCKED,
                actor=supervisor_actor,
                expected_version=task.version,
                reason=failure_reason or output.summary,
                decision_id=dec.id,
                blocked_reason=failure_reason or output.summary,
                attempt_for_event=attempt_row.attempt,
            )

        # G-01: failed, timed_out, cancelled -> Ready (retry) or Blocked (exhausted / non-retryable)
        if retryable and attempt_row.attempt < max_attempts:
            dec = self.state_manager.record_decision(
                session,
                project_id=project_id,
                kind="attempt_retry",
                task_id=task.id,
                rationale=(
                    f"Attempt #{attempt_row.attempt} ended with {effective_status}; "
                    f"re-queuing task to Ready for retry (max_attempts={max_attempts})."
                ),
                evidence_refs=[f"attempt:{attempt_row.id}"],
            )
            return transition_task(
                session,
                project_id=project_id,
                task_id=task.id,
                to_status=TaskStatus.READY,
                actor=supervisor_actor,
                expected_version=task.version,
                reason=f"Retryable {effective_status}; returning task to Ready (G-01)",
                decision_id=dec.id,
                evidence_refs=persisted_evidence_ids,
                attempt_for_event=attempt_row.attempt,
            )

        exhaust_reason = (
            f"Attempt #{attempt_row.attempt} {effective_status} "
            f"(retryable={retryable}, max_attempts={max_attempts}): "
            f"{failure_reason or output.summary}"
        )
        dec = self.state_manager.record_decision(
            session,
            project_id=project_id,
            kind="escalation",
            task_id=task.id,
            rationale=exhaust_reason,
            evidence_refs=[f"attempt:{attempt_row.id}"],
        )
        return transition_task(
            session,
            project_id=project_id,
            task_id=task.id,
            to_status=TaskStatus.BLOCKED,
            actor=supervisor_actor,
            expected_version=task.version,
            reason=exhaust_reason,
            decision_id=dec.id,
            blocked_reason=exhaust_reason,
            evidence_refs=persisted_evidence_ids,
            attempt_for_event=attempt_row.attempt,
        )
