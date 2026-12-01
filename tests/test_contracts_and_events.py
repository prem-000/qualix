"""Contract invariants, JSON Schema validation, and EventLog tests (P4-19)."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from core.contracts import (
    Actor,
    ActorKind,
    AgentOutput,
    EventType,
    Priority,
    SchemaValidationError,
    Task,
    TaskStatus,
    validate_against_schema,
)
from core.events import EventEmitter, EventLog


def test_agent_output_forbids_verified_status() -> None:
    payload = {
        "task_id": "TASK-001",
        "attempt": 1,
        "status": "verified",
        "summary": "Claimed verified",
        "changes": [],
        "findings": [],
        "evidence": [],
        "claims": ["done"],
    }
    with pytest.raises(ValidationError):
        AgentOutput.model_validate(payload)
    with pytest.raises(SchemaValidationError):
        validate_against_schema(payload, "shared-types/schemas/agent-output.schema.json")


def test_task_verified_requires_evidence_refs() -> None:
    with pytest.raises(ValidationError):
        Task(
            id="TASK-001",
            project_id="proj-1",
            name="Test task",
            status=TaskStatus.VERIFIED,
            priority=Priority.HIGH,
            owner="testing",
            scope=["src/**"],
            acceptance_criteria=["Tests pass"],
            evidence_refs=[],
            version=1,
        )


def test_event_log_enforces_schema_sequence_and_sse_replay(tmp_path: Path) -> None:
    log = EventLog()
    emitter = EventEmitter(log)
    actor = Actor(kind=ActorKind.SYSTEM, name="decision-engine")

    with pytest.raises(ValueError):
        log.append(
            project_id="proj-1",
            event_type=EventType.ATTEMPT_RETRY,
            actor=actor,
            task_id="TASK-001",
            attempt=1,
            payload={
                "previous_attempt": 1,
                "new_attempt": 2,
                "agent": "testing",
                "reason": "retry",
            },
        )

    with pytest.raises(ValueError):
        log.append(
            project_id="proj-1",
            event_type=EventType.AGENT_STARTED,
            actor=actor,
            task_id=None,
            attempt=None,
            payload={"agent": "testing"},
        )

    e1 = emitter.emit_plan_revised(
        project_id="proj-1",
        actor=actor,
        plan_version=1,
        revision_kind="initial",
        summary="Init",
        affected_task_ids=["TASK-001"],
    )
    e2 = emitter.emit_task_next_selected(
        project_id="proj-1",
        actor=actor,
        selected_task_id="TASK-001",
        rationale="Ready",
    )
    e3 = emitter.emit_agent_assigned(
        project_id="proj-1",
        task_id="TASK-001",
        attempt=1,
        actor=actor,
        agent="testing",
        allowed_tools=["test.pytest"],
    )

    assert [e1.sequence, e2.sequence, e3.sequence] == [1, 2, 3]
    replayed = log.replay_after("proj-1", e1.id)
    assert [e.id for e in replayed] == [e2.id, e3.id]

    sse = log.format_sse(e2)
    assert f"id: {e2.id}\n" in sse
    assert "event: task.next_selected\n" in sse

    jsonl_path = tmp_path / "events.jsonl"
    log.save_jsonl("proj-1", jsonl_path)
    loaded = EventLog.load_jsonl(jsonl_path)
    assert [e.id for e in loaded.list_events("proj-1")] == [e1.id, e2.id, e3.id]
