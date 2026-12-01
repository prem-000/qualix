"""Immutable, transactionally consistent per-project Event Log and live stream bus."""

from __future__ import annotations

import asyncio
import json
import os
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol, runtime_checkable

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from core.contracts import Actor, EventEnvelope, EventType, validate_against_schema
from core.project_state.models import EventORM, ProjectORM


def _format_ts(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


def new_id(prefix: str) -> str:
    """Generate a URL-safe EntityId with a deterministic prefix."""
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


@dataclass
class BroadcasterMetrics:
    """Observability counters for live event fan-out and backpressure."""

    published_count: int = 0
    coalesced_count: int = 0
    dropped_count: int = 0
    active_subscribers: int = 0


@runtime_checkable
class EventFanOutBackend(Protocol):
    """Abstract fan-out interface (in-process for Phase 2/6, swappable for Redis in scale-out)."""

    def subscribe(
        self, project_id: str, *, max_queue_size: int | None = None
    ) -> asyncio.Queue[dict[str, Any]]: ...

    def unsubscribe(self, project_id: str, queue: asyncio.Queue[dict[str, Any]]) -> None: ...

    def publish(self, project_id: str, event_dict: dict[str, Any]) -> None: ...

    def get_metrics(self, project_id: str | None = None) -> BroadcasterMetrics: ...


class EventBroadcaster:
    """In-process pub/sub fan-out for SSE subscribers with bounded queues & coalescing."""

    COALESCABLE_TYPES = frozenset({"change.detected"})

    def __init__(
        self,
        *,
        default_max_queue_size: int = 256,
        coalesce_threshold_ratio: float = 0.75,
    ) -> None:
        self._default_max_queue_size = max(1, default_max_queue_size)
        self._coalesce_threshold_ratio = coalesce_threshold_ratio
        self._subscribers: dict[str, set[asyncio.Queue[dict[str, Any]]]] = defaultdict(set)
        self._published: dict[str, int] = defaultdict(int)
        self._coalesced: dict[str, int] = defaultdict(int)
        self._dropped: dict[str, int] = defaultdict(int)

    def subscribe(
        self, project_id: str, *, max_queue_size: int | None = None
    ) -> asyncio.Queue[dict[str, Any]]:
        size = max(1, max_queue_size or self._default_max_queue_size)
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=size)
        self._subscribers[project_id].add(queue)
        return queue

    def unsubscribe(self, project_id: str, queue: asyncio.Queue[dict[str, Any]]) -> None:
        self._subscribers[project_id].discard(queue)

    def _try_coalesce(
        self, queue: asyncio.Queue[dict[str, Any]], event_dict: dict[str, Any]
    ) -> bool:
        """Under high queue pressure, replace an unconsumed coalescable event of the same type."""
        etype = event_dict.get("type")
        if etype not in self.COALESCABLE_TYPES or queue.maxsize <= 1:
            return False
        if queue.qsize() < int(queue.maxsize * self._coalesce_threshold_ratio):
            return False

        # Access underlying deque safely on the event-loop thread to coalesce trailing burst items
        internal_q = getattr(queue, "_queue", None)
        if internal_q is None:
            return False
        for idx in range(len(internal_q) - 1, -1, -1):
            if internal_q[idx].get("type") == etype:
                internal_q[idx] = event_dict
                return True
        return False

    def publish(self, project_id: str, event_dict: dict[str, Any]) -> None:
        self._published[project_id] += 1
        for queue in list(self._subscribers.get(project_id, ())):
            if self._try_coalesce(queue, event_dict):
                self._coalesced[project_id] += 1
                continue
            try:
                queue.put_nowait(event_dict)
            except asyncio.QueueFull:
                # Drop oldest buffered live item under extreme slow-consumer backpressure;
                # client can always resume gap-free using Last-Event-ID.
                try:
                    queue.get_nowait()
                    self._dropped[project_id] += 1
                    queue.put_nowait(event_dict)
                except asyncio.QueueEmpty:
                    pass

    def get_metrics(self, project_id: str | None = None) -> BroadcasterMetrics:
        if project_id is not None:
            return BroadcasterMetrics(
                published_count=self._published.get(project_id, 0),
                coalesced_count=self._coalesced.get(project_id, 0),
                dropped_count=self._dropped.get(project_id, 0),
                active_subscribers=len(self._subscribers.get(project_id, ())),
            )
        return BroadcasterMetrics(
            published_count=sum(self._published.values()),
            coalesced_count=sum(self._coalesced.values()),
            dropped_count=sum(self._dropped.values()),
            active_subscribers=sum(len(qs) for qs in self._subscribers.values()),
        )


_BROADCASTER = EventBroadcaster()


class RedisEventBroadcaster(EventBroadcaster):
    """Redis Pub/Sub-backed EventFanOutBackend for multi-instance SSE fan-out (ADR P1-19)."""

    def __init__(
        self,
        *,
        redis_url: str | None = None,
        redis_client: Any | None = None,
        channel_prefix: str = "qag:events:",
        default_max_queue_size: int = 256,
    ) -> None:
        super().__init__(default_max_queue_size=default_max_queue_size)
        self._redis_url = redis_url or os.environ.get("REDIS_URL") or "redis://localhost:6379/0"
        self._redis_client = redis_client
        self._channel_prefix = channel_prefix

    def channel_for(self, project_id: str) -> str:
        return f"{self._channel_prefix}{project_id}"

    def _get_client(self) -> Any:
        if self._redis_client is not None:
            return self._redis_client
        import redis.asyncio as aioredis  # type: ignore[import-not-found]

        self._redis_client = aioredis.from_url(self._redis_url, decode_responses=True)
        return self._redis_client

    async def publish_async(self, project_id: str, event_dict: dict[str, Any]) -> None:
        client = self._get_client()
        await client.publish(self.channel_for(project_id), json.dumps(event_dict))
        super().publish(project_id, event_dict)

    def publish(self, project_id: str, event_dict: dict[str, Any]) -> None:
        super().publish(project_id, event_dict)
        if self._redis_client is not None:
            try:
                loop = asyncio.get_running_loop()
                loop.create_task(
                    self._redis_client.publish(self.channel_for(project_id), json.dumps(event_dict))
                )
            except RuntimeError:
                pass


def get_broadcaster() -> EventBroadcaster:
    """Return process-wide SSE EventBroadcaster (or RedisEventBroadcaster when REDIS_URL is set)."""
    if os.environ.get("QAG_ENABLE_REDIS_FANOUT") == "1" and os.environ.get("REDIS_URL"):
        return RedisEventBroadcaster()
    return _BROADCASTER


def event_orm_to_dict(row: EventORM) -> dict[str, Any]:
    """Serialize EventORM into canonical EventEnvelope dict."""
    return {
        "id": row.id,
        "project_id": row.project_id,
        "sequence": row.sequence,
        "type": row.type,
        "occurred_at": _format_ts(row.occurred_at),
        "task_id": row.task_id,
        "attempt": row.attempt,
        "actor": row.actor_json,
        "payload": row.payload_json,
        "schema_version": row.schema_version,
    }


def append_event(
    session: Session,
    *,
    project_id: str,
    event_type: EventType | str,
    actor: Actor | dict[str, Any],
    payload: dict[str, Any],
    task_id: str | None = None,
    attempt: int | None = None,
    occurred_at: datetime | None = None,
    event_id: str | None = None,
    schema_version: int = 1,
) -> EventORM:
    """Append an event atomically inside the caller's transaction after schema validation.

    Locks the parent Project row on supporting backends so per-project sequences are
    strictly monotonic with zero gaps.
    """
    etype = event_type.value if isinstance(event_type, EventType) else event_type
    actor_dict = (
        actor.model_dump(exclude_none=True, mode="json")
        if isinstance(actor, Actor)
        else dict(actor)
    )
    ts = occurred_at or datetime.now(UTC)
    eid = event_id or new_id("evt")

    # Lock parent project row where supported (PostgreSQL FOR UPDATE); SQLite serializes writers.
    proj_stmt = select(ProjectORM.id).where(ProjectORM.id == project_id).with_for_update()
    session.execute(proj_stmt).scalar_one_or_none()

    max_seq = session.execute(
        select(func.coalesce(func.max(EventORM.sequence), 0)).where(
            EventORM.project_id == project_id
        )
    ).scalar_one()
    next_seq = int(max_seq) + 1

    envelope: dict[str, Any] = {
        "id": eid,
        "project_id": project_id,
        "sequence": next_seq,
        "type": etype,
        "occurred_at": _format_ts(ts),
        "task_id": task_id,
        "attempt": attempt,
        "actor": actor_dict,
        "payload": payload,
        "schema_version": schema_version,
    }

    # Validate against canonical discriminated union event.schema.json BEFORE storing.
    validate_against_schema(envelope, "event-schemas/schemas/event.schema.json")
    EventEnvelope.model_validate(envelope)

    row = EventORM(
        id=eid,
        project_id=project_id,
        task_id=task_id,
        sequence=next_seq,
        type=etype,
        attempt=attempt,
        actor_json=actor_dict,
        payload_json=payload,
        schema_version=schema_version,
        occurred_at=ts,
    )
    session.add(row)
    session.flush()
    pending = session.info.setdefault("_pending_events", [])
    pending.append((project_id, envelope))
    return row


def query_events_after(
    session: Session,
    project_id: str,
    last_event_marker: str | int | None = None,
) -> list[EventORM]:
    """Replay events strictly after `last_event_marker` (event ID or sequence string/int)."""
    after_seq = 0
    if last_event_marker is not None and str(last_event_marker).strip() != "":
        marker_str = str(last_event_marker).strip()
        if marker_str.isdigit():
            after_seq = int(marker_str)
        else:
            existing_seq = session.execute(
                select(EventORM.sequence).where(
                    EventORM.project_id == project_id,
                    EventORM.id == marker_str,
                )
            ).scalar_one_or_none()
            if existing_seq is not None:
                after_seq = int(existing_seq)

    rows = session.execute(
        select(EventORM)
        .where(EventORM.project_id == project_id, EventORM.sequence > after_seq)
        .order_by(EventORM.sequence.asc())
    ).scalars()
    return list(rows)
