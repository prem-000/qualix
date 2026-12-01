"""End-to-end Walking Skeleton tests covering all 6 steps of full-task-flow.svg (P4-25)."""

from __future__ import annotations

from pathlib import Path

from core.contracts import (
    AttemptOutcome,
    EventType,
    FindingStatus,
    TaskStatus,
    validate_against_schema,
)
from core.contracts.helpers import dump_for_schema
from core.events import EventLog
from core.walking_skeleton import run_walking_skeleton


def test_walking_skeleton_end_to_end_fail_and_pass_branches(tmp_path: Path) -> None:
    ws = tmp_path / "workspace"
    artifacts = tmp_path / "protected_artifacts"
    replay_path = tmp_path / "replay_events.jsonl"

    report = run_walking_skeleton(
        workspace_dir=ws,
        artifact_root=artifacts,
        replay_log_path=replay_path,
    )

    assert report.tasks["TASK-001"].status == TaskStatus.VERIFIED
    assert report.tasks["TASK-001"].rework_count == 1
    assert len(report.tasks["TASK-001"].evidence_refs) >= 1
    assert report.tasks["TASK-002"].status == TaskStatus.READY
    assert report.next_selected_task_id == "TASK-002"

    assert report.fail_audit.passed is False
    assert report.pass_audit.passed is True
    assert len(report.attempts) == 2
    assert report.attempts[0].outcome == AttemptOutcome.FAILED
    assert report.attempts[1].outcome == AttemptOutcome.VERIFIED
    assert len(report.findings) >= 1
    assert all(
        f.certainty == "verified_fact" and f.verified_by_auditor for f in report.findings
    )
    assert all(f.status == FindingStatus.RESOLVED for f in report.findings)

    expected_types = {e.value for e in EventType} - {EventType.EVIDENCE_SUBMITTED.value}
    seen_types = set()
    for idx, evt in enumerate(report.events, start=1):
        assert evt.sequence == idx
        evt_t = evt.type.value if isinstance(evt.type, EventType) else str(evt.type)
        seen_types.add(evt_t)
        validate_against_schema(
            dump_for_schema(evt, preserve_null_keys=("task_id", "attempt")),
            "event-schemas/schemas/event.schema.json",
        )
    assert seen_types == expected_types

    reloaded = EventLog.load_jsonl(replay_path)
    reloaded_events = reloaded.list_events(report.project.id)
    assert [e.id for e in reloaded_events] == [e.id for e in report.events]
    assert len(report.sse_frames) == len(report.events)
    assert f"id: {report.events[0].id}\n" in report.sse_frames[0]
