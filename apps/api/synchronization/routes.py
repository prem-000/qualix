"""POST /projects/{id}/changes idempotent workspace sync with evidence-backed linkage."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.authentication.security import (
    get_current_user,
    get_db,
    require_project_access,
    user_to_actor,
)
from apps.api.idempotency import (
    check_idempotent_replay,
    require_idempotency_key,
    store_idempotency_record,
)
from core.contracts import (
    ChangeListResponse,
    EventType,
    SyncChangesRequest,
    SyncChangesResponse,
    TaskStatus,
)
from core.decision_engine.scope_overlap import path_matches_scope
from core.project_state.event_log import append_event, new_id
from core.project_state.manager import to_change_record_model
from core.project_state.models import ChangeRecordORM, ProjectORM, TaskORM, UserORM

router = APIRouter(prefix="/projects", tags=["Sync"])


@router.get("/{id}/changes", response_model=ChangeListResponse)
def list_workspace_changes(
    project: ProjectORM = Depends(require_project_access),
    session: Session = Depends(get_db),
) -> JSONResponse:
    rows = list(
        session.execute(
            select(ChangeRecordORM)
            .where(ChangeRecordORM.project_id == project.id)
            .order_by(ChangeRecordORM.detected_at.desc(), ChangeRecordORM.id.asc())
        ).scalars()
    )
    resp = ChangeListResponse(
        project_id=project.id,
        changes=[to_change_record_model(r) for r in rows],
        total=len(rows),
    )
    return JSONResponse(status_code=200, content=resp.model_dump_contract())


@router.post("/{id}/changes", response_model=SyncChangesResponse)
def sync_workspace_changes(
    request: Request,
    body: SyncChangesRequest,
    idempotency_key: str = Depends(require_idempotency_key),
    project: ProjectORM = Depends(require_project_access),
    current_user: UserORM = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> JSONResponse:
    raw_body = body.model_dump(mode="json")
    replay = check_idempotent_replay(
        session, request=request, idempotency_key=idempotency_key, payload=raw_body
    )
    if replay is not None:
        return replay

    tasks = list(
        session.execute(
            select(TaskORM).where(
                TaskORM.project_id == project.id, TaskORM.archived_at.is_(None)
            )
        ).scalars()
    )
    tasks_by_id = {t.id: t for t in tasks}
    active_tasks = [
        t
        for t in tasks
        if t.status
        in (
            TaskStatus.ASSIGNED.value,
            TaskStatus.IN_PROGRESS.value,
            TaskStatus.VERIFICATION.value,
        )
    ]

    persisted: list[ChangeRecordORM] = []
    conflicts: list[dict[str, object]] = []

    for item in body.changes:
        matching_active = [
            t.id for t in active_tasks if path_matches_scope(item.path, list(t.scope_json))
        ]
        conflict_detected = len(matching_active) > 1
        if conflict_detected:
            conflicts.append(
                {
                    "path": item.path,
                    "conflicting_task_ids": matching_active,
                    "reason": "Path overlaps multiple concurrently active task scopes.",
                }
            )

        linked_task_id: str | None = None
        evidence_kind: str = "unassigned"

        if (
            item.suggested_task_id
            and item.suggested_task_id in tasks_by_id
            and item.association_evidence in ("task_scope", "branch_name", "developer_selected")
        ):
            if item.association_evidence != "task_scope" or path_matches_scope(
                item.path, list(tasks_by_id[item.suggested_task_id].scope_json)
            ):
                linked_task_id = item.suggested_task_id
                evidence_kind = item.association_evidence
        elif len(matching_active) == 1:
            linked_task_id = matching_active[0]
            evidence_kind = "task_scope"

        rec = ChangeRecordORM(
            id=new_id("chg"),
            project_id=project.id,
            task_id=linked_task_id,
            path=item.path,
            previous_path=item.previous_path,
            change_type=item.change_type.value,
            association_evidence=evidence_kind,
            source=body.source,
            diff_summary=item.diff_summary,
            branch=body.branch,
            commit_sha=body.commit_sha,
            conflict_detected=conflict_detected,
            detected_at=item.detected_at,
        )
        session.add(rec)
        persisted.append(rec)

    session.flush()

    event_payload: dict[str, object] = {
        "source": body.source,
        "batch_id": body.batch_id,
        "changes": [
            {
                "change_id": r.id,
                "path": r.path,
                "change_type": r.change_type,
                "task_id": r.task_id,
                "association_evidence": r.association_evidence,
                "conflict_detected": r.conflict_detected,
            }
            for r in persisted
        ],
    }
    if body.branch:
        event_payload["branch"] = body.branch
    if body.commit_sha:
        event_payload["commit_sha"] = body.commit_sha

    append_event(
        session,
        project_id=project.id,
        event_type=EventType.CHANGE_DETECTED,
        actor=user_to_actor(current_user),
        payload=event_payload,
    )

    resp = SyncChangesResponse(
        batch_id=body.batch_id,
        idempotent_replay=False,
        accepted_count=len(persisted),
        records=[to_change_record_model(r) for r in persisted],
        conflicts=conflicts,  # type: ignore[arg-type]
    )
    content = resp.model_dump_contract()
    store_idempotency_record(
        session,
        request=request,
        idempotency_key=idempotency_key,
        payload=raw_body,
        status_code=200,
        response_body=content,
        project_id=project.id,
    )
    return JSONResponse(status_code=200, content=content)
