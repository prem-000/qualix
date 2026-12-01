"""Phase 6 pipeline hardening tests (P6-01, P6-02, P6-03, P6-05)."""

from __future__ import annotations

import asyncio
import threading
from typing import Any

from pathlib import Path

from sqlalchemy import select

from core.contracts import Actor, ActorKind, ApprovalDecision, EventType, TaskStatus
from core.events.emitter import EventEmitter, EventLog
from core.project_state.database import create_db_engine, create_session_factory
from core.project_state.event_log import (
    EventBroadcaster,
    EventFanOutBackend,
    RedisEventBroadcaster,
    append_event,
    query_events_after,
)
from core.project_state.manager import ProjectStateManager
from core.project_state.models import Base, EventORM


def test_broadcaster_implements_interface_and_isolates_slow_consumers() -> None:
    broadcaster = EventBroadcaster(default_max_queue_size=4, coalesce_threshold_ratio=0.75)
    assert isinstance(broadcaster, EventFanOutBackend)

    fast_q = broadcaster.subscribe("proj_1", max_queue_size=64)
    slow_q = broadcaster.subscribe("proj_1", max_queue_size=4)

    for seq in range(1, 21):
        broadcaster.publish(
            "proj_1",
            {
                "id": f"evt_{seq}",
                "project_id": "proj_1",
                "sequence": seq,
                "type": "task.status_changed",
                "payload": {},
            },
        )

    # Fast consumer receives all 20 events unaffected by slow consumer
    assert fast_q.qsize() == 20
    # Slow consumer is bounded at 4 and drops oldest
    assert slow_q.qsize() == 4
    metrics = broadcaster.get_metrics("proj_1")
    assert metrics.published_count == 20
    assert metrics.dropped_count == 16
    assert metrics.active_subscribers == 2

    broadcaster.unsubscribe("proj_1", fast_q)
    broadcaster.unsubscribe("proj_1", slow_q)
    assert broadcaster.get_metrics("proj_1").active_subscribers == 0


def test_broadcaster_coalesces_high_frequency_change_detected_events() -> None:
    broadcaster = EventBroadcaster(default_max_queue_size=4, coalesce_threshold_ratio=0.75)
    q = broadcaster.subscribe("proj_burst", max_queue_size=4)

    for seq in range(1, 10):
        broadcaster.publish(
            "proj_burst",
            {
                "id": f"evt_chg_{seq}",
                "project_id": "proj_burst",
                "sequence": seq,
                "type": "change.detected",
                "payload": {"source": "workspace_monitor", "changes": []},
            },
        )

    metrics = broadcaster.get_metrics("proj_burst")
    assert metrics.coalesced_count >= 1
    assert q.qsize() <= 4
    # Most recent coalesced event is preserved in queue
    items: list[dict[str, Any]] = []
    while not q.empty():
        items.append(q.get_nowait())
    assert items[-1]["sequence"] == 9


def test_all_lifecycle_event_types_emitted_and_schema_validated() -> None:
    log = EventLog()
    emitter = EventEmitter(log)
    actor_sys = Actor(kind=ActorKind.SYSTEM, name="decision-engine")
    actor_agent = Actor(kind=ActorKind.AGENT, name="implementation", id="impl_1")
    actor_user = Actor(kind=ActorKind.USER, name="Dev", id="user_1")
    pid = "proj_cov_16"
    tid = "task_cov_1"

    emitter.emit_agent_assigned(
        project_id=pid,
        task_id=tid,
        attempt=1,
        actor=actor_sys,
        agent="implementation",
        allowed_tools=["pytest"],
    )
    emitter.emit_agent_started(
        project_id=pid, task_id=tid, attempt=1, actor=actor_agent, agent="implementation"
    )
    emitter.emit_tool_started(
        project_id=pid,
        task_id=tid,
        attempt=1,
        actor=actor_agent,
        tool_name="pytest",
        call_id="call_1",
    )
    emitter.emit_tool_finished(
        project_id=pid,
        task_id=tid,
        attempt=1,
        actor=actor_agent,
        tool_name="pytest",
        call_id="call_1",
        status="success",
    )
    emitter.emit_agent_handoff(
        project_id=pid,
        task_id=tid,
        attempt=1,
        actor=actor_agent,
        from_agent="implementation",
        to_agent="testing",
        reason="Ready for tests",
    )
    emitter.emit_agent_finished(
        project_id=pid,
        task_id=tid,
        attempt=1,
        actor=actor_agent,
        agent="implementation",
        status="completed_unverified",
        summary="Done",
    )
    emitter.emit_verification_started(
        project_id=pid, task_id=tid, attempt=1, actor=actor_sys, criteria_count=1
    )
    emitter.emit_verification_passed(
        project_id=pid,
        task_id=tid,
        attempt=1,
        actor=actor_sys,
        auditor="evidence_auditor",
        evidence_refs=["evidence:ev_1"],
    )
    emitter.emit_verification_failed(
        project_id=pid,
        task_id=tid,
        attempt=1,
        actor=actor_sys,
        auditor="evidence_auditor",
        reason="Assertion failed",
        finding_ids=["find_1"],
    )
    emitter.emit_attempt_retry(
        project_id=pid,
        task_id=tid,
        previous_attempt=1,
        new_attempt=2,
        actor=actor_sys,
        agent="implementation",
        reason="Rework",
    )
    emitter.emit_task_status_changed(
        project_id=pid,
        task_id=tid,
        actor=actor_sys,
        from_status=TaskStatus.PLANNED,
        to_status=TaskStatus.READY,
    )
    emitter.emit_task_next_selected(
        project_id=pid,
        actor=actor_sys,
        selected_task_id=tid,
        rationale="Highest priority ready task",
    )
    emitter.emit_change_detected(
        project_id=pid,
        actor=actor_user,
        source="workspace_monitor",
        changes=[
            {
                "change_id": "chg_1",
                "path": "src/app.py",
                "change_type": "modified",
                "task_id": tid,
                "association_evidence": "task_scope",
                "conflict_detected": False,
            }
        ],
    )
    emitter.emit_approval_requested(
        project_id=pid,
        actor=actor_sys,
        approval_id="app_1",
        action_type="apply_patch",
        subject_ref="task:task_cov_1",
        diff_ref="artifact:diff_1",
        summary="Apply patch",
        task_id=tid,
        attempt=1,
    )
    emitter.emit_approval_recorded(
        project_id=pid,
        actor=actor_user,
        approval_id="app_1",
        subject_ref="task:task_cov_1",
        decision=ApprovalDecision.APPROVE,
        task_id=tid,
        attempt=1,
    )
    emitter.emit_plan_revised(
        project_id=pid,
        actor=actor_sys,
        plan_version=2,
        revision_kind="task_added",
        summary="Added follow-up task",
        affected_task_ids=[tid],
    )

    events = log.list_events(pid)
    emitted_types = {e.type for e in events}
    assert emitted_types == set(EventType) - {EventType.EVIDENCE_SUBMITTED}
    assert [e.sequence for e in events] == list(range(1, 17))


def test_multi_project_concurrent_load_and_gap_free_resume(tmp_path: Path) -> None:
    db_file = tmp_path / "phase6_load.db"
    engine = create_db_engine(f"sqlite+pysqlite:///{db_file}")
    Base.metadata.create_all(engine)
    factory = create_session_factory(engine)
    mgr = ProjectStateManager()
    actor = Actor(kind=ActorKind.SYSTEM, name="load-test")

    project_ids = ["proj_load_a", "proj_load_b", "proj_load_c"]
    with factory() as session:
        for pid in project_ids:
            mgr.create_project(session, project_id=pid, name=pid, owner="user_load")
        session.commit()

    def _emit_batch(pid: str, count: int) -> None:
        for idx in range(count):
            with factory() as session:
                append_event(
                    session,
                    project_id=pid,
                    event_type=EventType.PLAN_REVISED,
                    actor=actor,
                    payload={
                        "plan_version": idx + 1,
                        "revision_kind": "task_updated",
                        "summary": f"Load rev {idx}",
                        "affected_task_ids": [f"task_{pid}_{idx}"],
                    },
                )
                session.commit()

    threads = [threading.Thread(target=_emit_batch, args=(pid, 10)) for pid in project_ids]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    with factory() as session:
        for pid in project_ids:
            seqs = list(
                session.execute(
                    select(EventORM.sequence)
                    .where(EventORM.project_id == pid)
                    .order_by(EventORM.sequence.asc())
                ).scalars()
            )
            assert seqs == list(range(1, 11))
            replayed = query_events_after(session, pid, "4")
            assert [r.sequence for r in replayed] == list(range(5, 11))

    engine.dispose()


async def test_p6_05_high_churn_subscribers_and_gap_free_resume(tmp_path: Path) -> None:
    """P6-05: Measure gap-free resume and isolation under multi-project & subscriber churn."""
    db_file = tmp_path / "phase6_churn.db"
    engine = create_db_engine(f"sqlite+pysqlite:///{db_file}")
    Base.metadata.create_all(engine)
    factory = create_session_factory(engine)
    mgr = ProjectStateManager()
    broadcaster = EventBroadcaster(default_max_queue_size=16)
    actor = Actor(kind=ActorKind.SYSTEM, name="churn-load")

    projects = [f"proj_churn_{i}" for i in range(5)]
    with factory() as session:
        for pid in projects:
            mgr.create_project(session, project_id=pid, name=pid, owner="user_churn")
        session.commit()

    # Subscribe multiple clients per project, including churning clients that disconnect early
    active_queues = {pid: broadcaster.subscribe(pid, max_queue_size=64) for pid in projects}
    churn_queues = {pid: broadcaster.subscribe(pid, max_queue_size=4) for pid in projects}

    events_per_project = 25
    for seq_idx in range(events_per_project):
        for pid in projects:
            with factory() as session:
                row = append_event(
                    session,
                    project_id=pid,
                    event_type=EventType.PLAN_REVISED,
                    actor=actor,
                    payload={
                        "plan_version": seq_idx + 1,
                        "revision_kind": "task_updated",
                        "summary": f"Churn load {seq_idx}",
                        "affected_task_ids": [f"task_{seq_idx}"],
                    },
                )
                session.commit()
                broadcaster.publish(
                    pid,
                    {
                        "id": row.id,
                        "project_id": pid,
                        "sequence": row.sequence,
                        "type": row.type,
                    },
                )
        # Churn: disconnect half way through and reconnect with Last-Event-ID
        if seq_idx == 10:
            for pid in projects:
                broadcaster.unsubscribe(pid, churn_queues[pid])
                churn_queues[pid] = broadcaster.subscribe(pid, max_queue_size=64)
        await asyncio.sleep(0)

    # Verify every project has contiguous 1..25 sequences and churning client resumes gap-free
    with factory() as session:
        for pid in projects:
            live_received: list[int] = []
            while not active_queues[pid].empty():
                live_received.append(int(active_queues[pid].get_nowait()["sequence"]))
            assert live_received == list(range(1, events_per_project + 1))

            # Simulate reconnect from sequence 10
            missed = query_events_after(session, pid, "10")
            assert [m.sequence for m in missed] == list(range(11, events_per_project + 1))

    for pid in projects:
        broadcaster.unsubscribe(pid, active_queues[pid])
        broadcaster.unsubscribe(pid, churn_queues[pid])
    engine.dispose()


async def test_redis_event_broadcaster_implements_interface_and_publishes() -> None:
    published_calls: list[tuple[str, str]] = []

    class _FakeRedis:
        async def publish(self, channel: str, message: str) -> int:
            published_calls.append((channel, message))
            return 1

    redis_broadcaster = RedisEventBroadcaster(redis_client=_FakeRedis())
    assert isinstance(redis_broadcaster, EventFanOutBackend)

    q = redis_broadcaster.subscribe("proj_redis_1")
    await redis_broadcaster.publish_async(
        "proj_redis_1",
        {"id": "evt_r1", "project_id": "proj_redis_1", "sequence": 1, "type": "plan.revised"},
    )
    assert len(published_calls) == 1
    assert published_calls[0][0] == "qag:events:proj_redis_1"
    assert q.get_nowait()["id"] == "evt_r1"
