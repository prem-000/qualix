"""Schema-validated EventLog, EventEmitter (P4-19), and AuditLogStore."""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from core.contracts import (
    Actor,
    AgentIdentifier,
    ApprovalDecision,
    AuditLog,
    EntityId,
    EventEnvelope,
    EventType,
    TaskStatus,
    TypedRef,
    validate_against_schema,
)
from core.contracts.helpers import (
    ApprovalActionType,
    dump_for_schema,
    new_entity_id,
    utc_now,
)


def _format_ts(dt: datetime | str | None) -> str:
    if dt is None:
        return utc_now().isoformat().replace("+00:00", "Z")
    if isinstance(dt, str):
        return dt
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


class EventLog:
    """Append-only, per-project monotonically sequenced event store with SSE replay support."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._events_by_project: dict[str, list[EventEnvelope]] = {}
        self._seen_ids: set[str] = set()

    def append(
        self,
        *,
        project_id: EntityId,
        event_type: EventType | str,
        actor: Actor,
        payload: dict[str, Any],
        task_id: str | None = None,
        attempt: int | None = None,
        event_id: str | None = None,
        occurred_at: datetime | str | None = None,
        schema_version: int = 1,
    ) -> EventEnvelope:
        """Validate against event.schema.json and atomically assign the next sequence."""
        type_str = event_type.value if isinstance(event_type, EventType) else event_type
        eid = event_id or new_entity_id("evt")
        ts_str = _format_ts(occurred_at)

        with self._lock:
            if eid in self._seen_ids:
                raise ValueError(f"Duplicate event id '{eid}'")
            project_events = self._events_by_project.setdefault(project_id, [])
            next_seq = len(project_events) + 1

            raw: dict[str, Any] = {
                "id": eid,
                "project_id": project_id,
                "sequence": next_seq,
                "type": type_str,
                "occurred_at": ts_str,
                "task_id": task_id,
                "attempt": attempt,
                "actor": actor.model_dump(mode="json", exclude_none=True),
                "payload": payload,
                "schema_version": schema_version,
            }
            validate_against_schema(raw, "event-schemas/schemas/event.schema.json")
            envelope = EventEnvelope.model_validate(raw)
            project_events.append(envelope)
            self._seen_ids.add(eid)
            return envelope

    def list_events(self, project_id: str) -> list[EventEnvelope]:
        """Return a copy of all events for a project ordered by sequence."""
        with self._lock:
            return list(self._events_by_project.get(project_id, []))

    def replay_after(
        self, project_id: str, last_event_id: str | None = None
    ) -> list[EventEnvelope]:
        """Return events strictly after `last_event_id` (or all events if None/unknown)."""
        events = self.list_events(project_id)
        if not last_event_id:
            return events
        for idx, evt in enumerate(events):
            if evt.id == last_event_id:
                return events[idx + 1 :]
        return events

    @staticmethod
    def format_sse(event: EventEnvelope) -> str:
        """Format an EventEnvelope as an SSE frame with id, event, and JSON data."""
        evt_type = event.type.value if isinstance(event.type, EventType) else str(event.type)
        raw = dump_for_schema(event, preserve_null_keys=("task_id", "attempt"))
        data = json.dumps(raw, separators=(",", ":"))
        return f"id: {event.id}\nevent: {evt_type}\ndata: {data}\n\n"

    def save_jsonl(self, project_id: str, dest: Path) -> Path:
        """Persist ordered project events to a replayable JSONL file."""
        dest.parent.mkdir(parents=True, exist_ok=True)
        lines = [
            json.dumps(dump_for_schema(e, preserve_null_keys=("task_id", "attempt")))
            for e in self.list_events(project_id)
        ]
        dest.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
        return dest

    @classmethod
    def load_jsonl(cls, src: Path) -> EventLog:
        """Reconstruct and schema-validate an EventLog from a JSONL replay file."""
        log = cls()
        for line in src.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            raw = json.loads(line)
            validate_against_schema(raw, "event-schemas/schemas/event.schema.json")
            env = EventEnvelope.model_validate(raw)
            with log._lock:
                events = log._events_by_project.setdefault(env.project_id, [])
                expected_seq = len(events) + 1
                if env.sequence != expected_seq:
                    raise ValueError(
                        f"Sequence gap on replay: expected {expected_seq}, got {env.sequence}"
                    )
                if env.id in log._seen_ids:
                    raise ValueError(f"Duplicate event id '{env.id}' in replay log")
                events.append(env)
                log._seen_ids.add(env.id)
        return log


class EventEmitter:
    """Typed helper for emitting schema-validated Phase 4 events."""

    def __init__(self, event_log: EventLog) -> None:
        self.event_log = event_log

    def emit_plan_revised(
        self,
        *,
        project_id: str,
        actor: Actor,
        plan_version: int,
        revision_kind: str,
        summary: str,
        affected_task_ids: list[str],
        decision_id: str | None = None,
    ) -> EventEnvelope:
        payload: dict[str, Any] = {
            "plan_version": plan_version,
            "revision_kind": revision_kind,
            "summary": summary,
            "affected_task_ids": affected_task_ids,
        }
        if decision_id is not None:
            payload["decision_id"] = decision_id
        return self.event_log.append(
            project_id=project_id,
            event_type=EventType.PLAN_REVISED,
            actor=actor,
            payload=payload,
            task_id=None,
            attempt=None,
        )

    def emit_task_status_changed(
        self,
        *,
        project_id: str,
        task_id: str,
        actor: Actor,
        from_status: TaskStatus | str | None,
        to_status: TaskStatus | str,
        task_version: int | None = None,
        reason: str | None = None,
        decision_id: str | None = None,
        evidence_refs: list[str] | None = None,
        attempt: int | None = None,
    ) -> EventEnvelope:
        from_val = from_status.value if isinstance(from_status, TaskStatus) else from_status
        to_val = to_status.value if isinstance(to_status, TaskStatus) else to_status
        payload: dict[str, Any] = {
            "from_status": from_val,
            "to_status": to_val,
            "evidence_refs": evidence_refs or [],
        }
        if task_version is not None:
            payload["task_version"] = task_version
        if reason is not None:
            payload["reason"] = reason
        if decision_id is not None:
            payload["decision_id"] = decision_id
        return self.event_log.append(
            project_id=project_id,
            event_type=EventType.TASK_STATUS_CHANGED,
            actor=actor,
            payload=payload,
            task_id=task_id,
            attempt=attempt,
        )

    def emit_task_next_selected(
        self,
        *,
        project_id: str,
        actor: Actor,
        selected_task_id: str,
        rationale: str,
        decision_id: str | None = None,
        eligible_task_ids: list[str] | None = None,
        priority: str | None = None,
        unblocks_count: int | None = None,
    ) -> EventEnvelope:
        payload: dict[str, Any] = {
            "selected_task_id": selected_task_id,
            "rationale": rationale,
        }
        if decision_id is not None:
            payload["decision_id"] = decision_id
        if eligible_task_ids is not None:
            payload["eligible_task_ids"] = eligible_task_ids
        if priority is not None:
            payload["priority"] = priority
        if unblocks_count is not None:
            payload["unblocks_count"] = unblocks_count
        return self.event_log.append(
            project_id=project_id,
            event_type=EventType.TASK_NEXT_SELECTED,
            actor=actor,
            payload=payload,
            task_id=selected_task_id,
            attempt=None,
        )

    def emit_agent_assigned(
        self,
        *,
        project_id: str,
        task_id: str,
        attempt: int,
        actor: Actor,
        agent: AgentIdentifier | str,
        allowed_tools: list[str],
        attempt_id: str | None = None,
        limits: dict[str, Any] | None = None,
        rationale: str | None = None,
    ) -> EventEnvelope:
        agent_val = agent.value if isinstance(agent, AgentIdentifier) else agent
        payload: dict[str, Any] = {"agent": agent_val, "allowed_tools": allowed_tools}
        if attempt_id is not None:
            payload["attempt_id"] = attempt_id
        if limits is not None:
            payload["limits"] = limits
        if rationale is not None:
            payload["rationale"] = rationale
        return self.event_log.append(
            project_id=project_id,
            event_type=EventType.AGENT_ASSIGNED,
            actor=actor,
            payload=payload,
            task_id=task_id,
            attempt=attempt,
        )

    def emit_agent_started(
        self,
        *,
        project_id: str,
        task_id: str,
        attempt: int,
        actor: Actor,
        agent: AgentIdentifier | str,
        attempt_id: str | None = None,
        objective: str | None = None,
        scope: list[str] | None = None,
    ) -> EventEnvelope:
        agent_val = agent.value if isinstance(agent, AgentIdentifier) else agent
        payload: dict[str, Any] = {"agent": agent_val}
        if attempt_id is not None:
            payload["attempt_id"] = attempt_id
        if objective is not None:
            payload["objective"] = objective
        if scope is not None:
            payload["scope"] = scope
        return self.event_log.append(
            project_id=project_id,
            event_type=EventType.AGENT_STARTED,
            actor=actor,
            payload=payload,
            task_id=task_id,
            attempt=attempt,
        )

    def emit_tool_started(
        self,
        *,
        project_id: str,
        task_id: str,
        attempt: int,
        actor: Actor,
        tool_name: str,
        call_id: str,
        adapter: str | None = None,
        requires_approval: bool = False,
    ) -> EventEnvelope:
        payload: dict[str, Any] = {
            "tool_name": tool_name,
            "call_id": call_id,
            "requires_approval": requires_approval,
        }
        if adapter is not None:
            payload["adapter"] = adapter
        return self.event_log.append(
            project_id=project_id,
            event_type=EventType.TOOL_STARTED,
            actor=actor,
            payload=payload,
            task_id=task_id,
            attempt=attempt,
        )

    def emit_tool_finished(
        self,
        *,
        project_id: str,
        task_id: str,
        attempt: int,
        actor: Actor,
        tool_name: str,
        call_id: str,
        status: str,
        duration_ms: int | None = None,
        exit_code: int | None = None,
        evidence_ref: str | None = None,
        error_code: str | None = None,
    ) -> EventEnvelope:
        payload: dict[str, Any] = {
            "tool_name": tool_name,
            "call_id": call_id,
            "status": status,
        }
        if duration_ms is not None:
            payload["duration_ms"] = duration_ms
        if exit_code is not None:
            payload["exit_code"] = exit_code
        if evidence_ref is not None:
            payload["evidence_ref"] = evidence_ref
        if error_code is not None:
            payload["error_code"] = error_code
        return self.event_log.append(
            project_id=project_id,
            event_type=EventType.TOOL_FINISHED,
            actor=actor,
            payload=payload,
            task_id=task_id,
            attempt=attempt,
        )

    def emit_agent_handoff(
        self,
        *,
        project_id: str,
        task_id: str,
        attempt: int,
        actor: Actor,
        from_agent: str,
        to_agent: str,
        reason: str,
        context_refs: list[str] | None = None,
    ) -> EventEnvelope:
        payload: dict[str, Any] = {
            "from_agent": from_agent,
            "to_agent": to_agent,
            "reason": reason,
            "context_refs": context_refs or [],
        }
        return self.event_log.append(
            project_id=project_id,
            event_type=EventType.AGENT_HANDOFF,
            actor=actor,
            payload=payload,
            task_id=task_id,
            attempt=attempt,
        )

    def emit_agent_finished(
        self,
        *,
        project_id: str,
        task_id: str,
        attempt: int,
        actor: Actor,
        agent: str,
        status: str,
        summary: str,
        attempt_id: str | None = None,
        evidence_refs: list[str] | None = None,
        finding_ids: list[str] | None = None,
        changes_count: int | None = None,
        duration_ms: int | None = None,
    ) -> EventEnvelope:
        payload: dict[str, Any] = {
            "agent": agent,
            "status": status,
            "summary": summary,
            "evidence_refs": evidence_refs or [],
            "finding_ids": finding_ids or [],
        }
        if attempt_id is not None:
            payload["attempt_id"] = attempt_id
        if changes_count is not None:
            payload["changes_count"] = changes_count
        if duration_ms is not None:
            payload["duration_ms"] = duration_ms
        return self.event_log.append(
            project_id=project_id,
            event_type=EventType.AGENT_FINISHED,
            actor=actor,
            payload=payload,
            task_id=task_id,
            attempt=attempt,
        )

    def emit_attempt_retry(
        self,
        *,
        project_id: str,
        task_id: str,
        previous_attempt: int,
        new_attempt: int,
        actor: Actor,
        agent: str,
        reason: str,
        backoff_ms: int | None = None,
    ) -> EventEnvelope:
        payload: dict[str, Any] = {
            "previous_attempt": previous_attempt,
            "new_attempt": new_attempt,
            "agent": agent,
            "reason": reason,
        }
        if backoff_ms is not None:
            payload["backoff_ms"] = backoff_ms
        return self.event_log.append(
            project_id=project_id,
            event_type=EventType.ATTEMPT_RETRY,
            actor=actor,
            payload=payload,
            task_id=task_id,
            attempt=new_attempt,
        )

    def emit_verification_started(
        self,
        *,
        project_id: str,
        task_id: str,
        attempt: int,
        actor: Actor,
        criteria_count: int,
        auditor: str = "evidence_auditor",
        evidence_refs: list[str] | None = None,
    ) -> EventEnvelope:
        payload: dict[str, Any] = {
            "auditor": auditor,
            "criteria_count": criteria_count,
            "evidence_refs": evidence_refs or [],
        }
        return self.event_log.append(
            project_id=project_id,
            event_type=EventType.VERIFICATION_STARTED,
            actor=actor,
            payload=payload,
            task_id=task_id,
            attempt=attempt,
        )

    def emit_verification_passed(
        self,
        *,
        project_id: str,
        task_id: str,
        attempt: int,
        actor: Actor,
        auditor: str,
        evidence_refs: list[str],
        criteria_results: list[dict[str, Any]] | None = None,
        summary: str | None = None,
    ) -> EventEnvelope:
        payload: dict[str, Any] = {
            "auditor": auditor,
            "evidence_refs": evidence_refs,
        }
        if criteria_results is not None:
            payload["criteria_results"] = criteria_results
        if summary is not None:
            payload["summary"] = summary
        return self.event_log.append(
            project_id=project_id,
            event_type=EventType.VERIFICATION_PASSED,
            actor=actor,
            payload=payload,
            task_id=task_id,
            attempt=attempt,
        )

    def emit_verification_failed(
        self,
        *,
        project_id: str,
        task_id: str,
        attempt: int,
        actor: Actor,
        auditor: str,
        reason: str,
        finding_ids: list[str],
        evidence_refs: list[str] | None = None,
        failed_criteria: list[str] | None = None,
    ) -> EventEnvelope:
        payload: dict[str, Any] = {
            "auditor": auditor,
            "reason": reason,
            "finding_ids": finding_ids,
            "evidence_refs": evidence_refs or [],
            "failed_criteria": failed_criteria or [],
        }
        return self.event_log.append(
            project_id=project_id,
            event_type=EventType.VERIFICATION_FAILED,
            actor=actor,
            payload=payload,
            task_id=task_id,
            attempt=attempt,
        )

    def emit_change_detected(
        self,
        *,
        project_id: str,
        actor: Actor,
        source: str,
        changes: list[dict[str, Any]],
        task_id: str | None = None,
        attempt: int | None = None,
        batch_id: str | None = None,
        branch: str | None = None,
        commit_sha: str | None = None,
    ) -> EventEnvelope:
        payload: dict[str, Any] = {"source": source, "changes": changes}
        if batch_id is not None:
            payload["batch_id"] = batch_id
        if branch is not None:
            payload["branch"] = branch
        if commit_sha is not None:
            payload["commit_sha"] = commit_sha
        return self.event_log.append(
            project_id=project_id,
            event_type=EventType.CHANGE_DETECTED,
            actor=actor,
            payload=payload,
            task_id=task_id,
            attempt=attempt,
        )

    def emit_approval_requested(
        self,
        *,
        project_id: str,
        actor: Actor,
        approval_id: str,
        action_type: ApprovalActionType | str,
        subject_ref: TypedRef,
        summary: str,
        proposing_agent: str | None = None,
        diff_ref: TypedRef | None = None,
        evidence_refs: list[str] | None = None,
        task_id: str | None = None,
        attempt: int | None = None,
    ) -> EventEnvelope:
        action_val = (
            action_type.value if isinstance(action_type, ApprovalActionType) else action_type
        )
        payload: dict[str, Any] = {
            "approval_id": approval_id,
            "action_type": action_val,
            "subject_ref": subject_ref,
            "summary": summary,
            "evidence_refs": evidence_refs or [],
        }
        if proposing_agent is not None:
            payload["proposing_agent"] = proposing_agent
        if diff_ref is not None:
            payload["diff_ref"] = diff_ref
        return self.event_log.append(
            project_id=project_id,
            event_type=EventType.APPROVAL_REQUESTED,
            actor=actor,
            payload=payload,
            task_id=task_id,
            attempt=attempt,
        )

    def emit_approval_recorded(
        self,
        *,
        project_id: str,
        actor: Actor,
        approval_id: str,
        subject_ref: TypedRef,
        decision: ApprovalDecision | str,
        comment: str | None = None,
        task_id: str | None = None,
        attempt: int | None = None,
    ) -> EventEnvelope:
        decision_val = decision.value if isinstance(decision, ApprovalDecision) else decision
        payload: dict[str, Any] = {
            "approval_id": approval_id,
            "subject_ref": subject_ref,
            "decision": decision_val,
            "comment": comment,
        }
        return self.event_log.append(
            project_id=project_id,
            event_type=EventType.APPROVAL_RECORDED,
            actor=actor,
            payload=payload,
            task_id=task_id,
            attempt=attempt,
        )


class AuditLogStore:
    """Append-only AuditLog persistence validated against project.schema.json#/$defs/AuditLog."""

    def __init__(self) -> None:
        self._entries: list[AuditLog] = []
        self._lock = threading.Lock()

    def record(
        self,
        *,
        project_id: str | None,
        actor: Actor,
        action: str,
        target: TypedRef,
        details: dict[str, Any] | None = None,
    ) -> AuditLog:
        entry = AuditLog(
            id=new_entity_id("aud"),
            project_id=project_id,
            actor=actor,
            action=action,
            target=target,
            created_at=utc_now(),
            details=details or {},
        )
        validate_against_schema(
            dump_for_schema(entry),
            "shared-types/schemas/project.schema.json",
            fragment="/$defs/AuditLog",
        )
        with self._lock:
            self._entries.append(entry)
        return entry

    def list_entries(self, project_id: str | None = None) -> list[AuditLog]:
        with self._lock:
            if project_id is None:
                return list(self._entries)
            return [e for e in self._entries if e.project_id == project_id]
