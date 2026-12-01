"""Intelligent Project Phase Reassessment Engine (M4)."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.contracts import (
    Actor,
    ActorKind,
    ApprovalDecision,
    EventType,
    Priority,
    ProjectPhase,
    TaskStatus,
)
from core.contracts.scope import is_sensitive_host_path
from core.decision_engine.dependency_graph import (
    promote_unblocked_planned_tasks,
    validate_dependency_graph,
)
from core.decision_engine.scope_overlap import path_matches_scope, scopes_overlap
from core.decision_engine.state_machine import create_planned_task
from core.project_planner.versioning import build_plan_snapshot, record_plan_revision
from core.project_state.errors import (
    InvalidTransitionError,
    ProjectNotFoundError,
)
from core.project_state.event_log import append_event, new_id
from core.project_state.manager import ProjectStateManager
from core.project_state.models import (
    ApprovalORM,
    AttemptORM,
    ChangeRecordORM,
    DecisionORM,
    EvidenceORM,
    FindingORM,
    PhaseReassessmentORM,
    ProjectORM,
    RequirementORM,
    TaskDependencyORM,
    TaskORM,
)

MaturityStatus = Literal[
    "Completed",
    "Partially Completed",
    "Not Started",
    "Blocked",
    "Needs Rework",
    "Cannot Determine",
]

_IGNORED_DIRS = frozenset({".git", ".venv", "node_modules", "__pycache__", "dist", ".next"})
_PHASE_ORDER = (
    ProjectPhase.RESEARCH_VALIDATION.value,
    ProjectPhase.EXTENSION_BACKEND.value,
    ProjectPhase.DECISION_ENGINE.value,
    ProjectPhase.AGENTS_TOOLS.value,
    ProjectPhase.WEBSITE.value,
    ProjectPhase.LIVE_VISUALIZATION.value,
    ProjectPhase.END_TO_END_VALIDATION.value,
)
_ENGINE_ACTOR = Actor(kind=ActorKind.SYSTEM, name="phase-assessment-engine")


@dataclass
class CollectedEvidence:
    """Sanitized project evidence collected from DB and optional workspace."""

    project: ProjectORM
    requirements: list[RequirementORM]
    tasks: list[TaskORM]
    deps_map: dict[str, list[str]]
    changes: list[ChangeRecordORM]
    evidence: list[EvidenceORM]
    findings: list[FindingORM]
    decisions: list[DecisionORM]
    attempts: list[AttemptORM]
    workspace_files: list[str] = field(default_factory=list)
    doc_files: list[str] = field(default_factory=list)
    schema_files: list[str] = field(default_factory=list)
    contract_files: list[str] = field(default_factory=list)
    ui_files: list[str] = field(default_factory=list)
    test_files: list[str] = field(default_factory=list)
    git_commits: list[str] = field(default_factory=list)


def _scan_workspace(workspace_dir: Path | None) -> tuple[list[str], list[str]]:
    if workspace_dir is None or not workspace_dir.is_dir():
        return [], []
    files: list[str] = []
    for item in workspace_dir.rglob("*"):
        if len(files) >= 1000:
            break
        if not item.is_file():
            continue
        rel = item.relative_to(workspace_dir).as_posix()
        parts = rel.split("/")
        if any(p in _IGNORED_DIRS for p in parts):
            continue
        try:
            if is_sensitive_host_path(rel):
                continue
        except ValueError:
            continue
        if rel.endswith((".pem", ".key", ".p12", ".pfx")):
            continue
        files.append(rel)

    commits: list[str] = []
    if (workspace_dir / ".git").exists():
        try:
            res = subprocess.run(
                ["git", "log", "-n", "10", "--oneline"],
                cwd=str(workspace_dir),
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            if res.returncode == 0:
                commits = [ln.strip() for ln in res.stdout.splitlines() if ln.strip()]
        except Exception:
            commits = []
    return sorted(files), commits


def collect_project_evidence(
    session: Session,
    project_id: str,
    *,
    workspace_dir: Path | None = None,
) -> CollectedEvidence:
    """Collect authoritative DB state and sanitized workspace evidence."""
    project = session.get(ProjectORM, project_id)
    if project is None:
        raise ProjectNotFoundError(f"Project {project_id!r} not found")

    tasks = list(
        session.execute(
            select(TaskORM)
            .where(TaskORM.project_id == project_id, TaskORM.archived_at.is_(None))
            .order_by(TaskORM.id.asc())
        ).scalars()
    )
    task_ids = [t.id for t in tasks]
    deps_map: dict[str, list[str]] = {tid: [] for tid in task_ids}
    if task_ids:
        for edge in session.execute(
            select(TaskDependencyORM).where(TaskDependencyORM.task_id.in_(task_ids))
        ).scalars():
            deps_map.setdefault(edge.task_id, []).append(edge.depends_on_task_id)

    requirements = list(
        session.execute(select(RequirementORM).where(RequirementORM.project_id == project_id)).scalars()
    )
    changes = list(
        session.execute(
            select(ChangeRecordORM)
            .where(ChangeRecordORM.project_id == project_id)
            .order_by(ChangeRecordORM.detected_at.desc())
        ).scalars()
    )
    evidence = list(
        session.execute(
            select(EvidenceORM)
            .where(EvidenceORM.project_id == project_id)
            .order_by(EvidenceORM.created_at.desc())
        ).scalars()
    )
    findings = list(
        session.execute(
            select(FindingORM)
            .where(FindingORM.project_id == project_id)
            .order_by(FindingORM.created_at.desc())
        ).scalars()
    )
    decisions = list(
        session.execute(
            select(DecisionORM)
            .where(DecisionORM.project_id == project_id)
            .order_by(DecisionORM.created_at.desc())
        ).scalars()
    )
    attempts = (
        list(
            session.execute(
                select(AttemptORM).where(AttemptORM.task_id.in_(task_ids))
            ).scalars()
        )
        if task_ids
        else []
    )

    ws_files, git_commits = _scan_workspace(workspace_dir)
    if not ws_files and changes:
        ws_files = sorted({c.path for c in changes})

    doc_files = [p for p in ws_files if p.lower().endswith(".md") or p.lower().startswith("docs/")]
    schema_files = [
        p
        for p in ws_files
        if "models.py" in p or "alembic" in p or p.endswith(".sql") or "schema" in p.lower()
    ]
    contract_files = [
        p
        for p in ws_files
        if "openapi" in p.lower() or p.endswith(".schema.json") or "contracts" in p.lower()
    ]
    ui_files = [
        p
        for p in ws_files
        if p.startswith("apps/web/") or p.endswith((".tsx", ".jsx", ".css"))
    ]
    test_files = [
        p
        for p in ws_files
        if p.startswith("tests/") or "/__tests__/" in p or ".test." in p or "test_" in p
    ]

    return CollectedEvidence(
        project=project,
        requirements=requirements,
        tasks=tasks,
        deps_map=deps_map,
        changes=changes,
        evidence=evidence,
        findings=findings,
        decisions=decisions,
        attempts=attempts,
        workspace_files=ws_files,
        doc_files=doc_files,
        schema_files=schema_files,
        contract_files=contract_files,
        ui_files=ui_files,
        test_files=test_files,
        git_commits=git_commits,
    )


def _classify_task_maturity(
    task: TaskORM,
    ev: CollectedEvidence,
    ev_by_task: dict[str, list[EvidenceORM]],
    fnd_by_task: dict[str, list[FindingORM]],
) -> tuple[MaturityStatus, list[str]]:
    refs: list[str] = []
    task_evs = ev_by_task.get(task.id, [])
    task_fnds = fnd_by_task.get(task.id, [])
    open_severe = [
        f
        for f in task_fnds
        if f.status in ("open", "confirmed", "rework_requested")
        and f.severity in ("critical", "high")
    ]
    failed_evs = [e for e in task_evs if e.result == "fail"]
    passing_evs = [e for e in task_evs if e.result == "pass"]

    for e in passing_evs[:2]:
        refs.append(f"evidence:{e.id}")
    for f in open_severe[:2]:
        refs.append(f"finding:{f.id}")

    # Only Verified + evidence is Completed
    if task.status == TaskStatus.VERIFIED.value and task.evidence_count >= 1:
        return "Completed", refs or [f"task:{task.id}"]
    if task.status == TaskStatus.REWORK.value or open_severe or failed_evs:
        return "Needs Rework", refs or [f"task:{task.id}"]
    if task.status == TaskStatus.BLOCKED.value:
        return "Blocked", refs or [f"task:{task.id}"]

    scope = list(task.scope_json or [])
    if not scope:
        return "Cannot Determine", [f"task:{task.id}"]

    matched_files = [p for p in ev.workspace_files if path_matches_scope(p, scope)]
    if matched_files:
        refs.append(f"files:{len(matched_files)}")
    if (
        task.status in (TaskStatus.ASSIGNED.value, TaskStatus.IN_PROGRESS.value, TaskStatus.VERIFICATION.value)
        or matched_files
        or task_evs
    ):
        return "Partially Completed", refs or [f"task:{task.id}"]

    return "Not Started", [f"task:{task.id}"]


def _aggregate_phase_maturity(statuses: list[MaturityStatus]) -> MaturityStatus:
    if not statuses:
        return "Not Started"
    if all(s == "Completed" for s in statuses):
        return "Completed"
    if any(s == "Needs Rework" for s in statuses):
        return "Needs Rework"
    if any(s == "Blocked" for s in statuses) and not any(
        s in ("Partially Completed", "Completed") for s in statuses
    ):
        return "Blocked"
    if any(s in ("Partially Completed", "Completed") for s in statuses):
        return "Partially Completed"
    if all(s == "Cannot Determine" for s in statuses):
        return "Cannot Determine"
    return "Not Started"


def _build_assessment(
    ev: CollectedEvidence,
) -> tuple[
    dict[str, Any],
    list[dict[str, Any]],
    list[dict[str, Any]],
    dict[str, Any],
    float,
    list[str],
    str,
]:
    ev_by_task: dict[str, list[EvidenceORM]] = {}
    for e in ev.evidence:
        ev_by_task.setdefault(e.task_id, []).append(e)
    fnd_by_task: dict[str, list[FindingORM]] = {}
    for f in ev.findings:
        if f.task_id:
            fnd_by_task.setdefault(f.task_id, []).append(f)

    task_maturity: dict[str, dict[str, Any]] = {}
    phase_buckets: dict[str, list[MaturityStatus]] = {}
    for task in ev.tasks:
        m_status, refs = _classify_task_maturity(task, ev, ev_by_task, fnd_by_task)
        phase_key = task.phase or ev.project.current_phase or ProjectPhase.DECISION_ENGINE.value
        phase_buckets.setdefault(phase_key, []).append(m_status)
        task_maturity[task.id] = {
            "task_id": task.id,
            "name": task.name,
            "phase": phase_key,
            "task_status": task.status,
            "maturity": m_status,
            "evidence_count": task.evidence_count,
            "evidence_refs": refs,
        }

    phase_maturity = {
        phase: _aggregate_phase_maturity(statuses)
        for phase, statuses in phase_buckets.items()
    }

    inconsistencies: list[dict[str, Any]] = []
    proposed_changes: list[dict[str, Any]] = []
    change_idx = 1

    def _next_cid() -> str:
        nonlocal change_idx
        cid = f"chg_{change_idx:03d}"
        change_idx += 1
        return cid

    tasks_by_id = {t.id: t for t in ev.tasks}

    # 1. Missing verification evidence on implemented/in-progress tasks
    for t in ev.tasks:
        tm = task_maturity[t.id]
        if tm["maturity"] == "Partially Completed" and t.evidence_count == 0:
            inc = {
                "kind": "missing_verification_evidence",
                "severity": "medium",
                "task_id": t.id,
                "message": (
                    f"Task {t.id} ({t.name}) has implementation activity without verification evidence."
                ),
                "evidence_refs": tm["evidence_refs"],
            }
            inconsistencies.append(inc)
            if not ev.test_files and t.owner != "testing":
                proposed_changes.append(
                    {
                        "change_id": _next_cid(),
                        "action": "add_corrective_task",
                        "target_phase": ProjectPhase.END_TO_END_VALIDATION.value,
                        "target_task_ids": [t.id],
                        "reason": f"Add verification/test coverage for {t.id} before marking complete.",
                        "evidence_refs": tm["evidence_refs"],
                        "risks": ["Unverified code may regress without automated tests."],
                        "benefits": ["Establishes immutable test evidence for CompletionEvaluator."],
                        "new_tasks": [
                            {
                                "id": f"TASK-VER-{t.id[-3:]}",
                                "name": f"Verify {t.name}",
                                "description": f"Run tests and collect verification evidence for {t.id}.",
                                "phase": ProjectPhase.END_TO_END_VALIDATION.value,
                                "priority": "high",
                                "owner": "testing",
                                "scope": list(t.scope_json or ["tests/**"]),
                                "acceptance_criteria": [
                                    f"Automated verification evidence recorded for {t.id}"
                                ],
                                "depends_on": [t.id],
                            }
                        ],
                        "dependency_updates": [],
                        "status": "pending",
                    }
                )

    # 2. Dependency violations (dependent started before prerequisite Completed)
    for t in ev.tasks:
        if t.status in (TaskStatus.IN_PROGRESS.value, TaskStatus.VERIFICATION.value):
            for dep_id in ev.deps_map.get(t.id, []):
                dep_task = tasks_by_id.get(dep_id)
                if dep_task and dep_task.status != TaskStatus.VERIFIED.value:
                    inconsistencies.append(
                        {
                            "kind": "dependency_violation",
                            "severity": "high",
                            "task_id": t.id,
                            "message": (
                                f"Task {t.id} is {t.status} while prerequisite {dep_id} is {dep_task.status}."
                            ),
                            "evidence_refs": [f"task:{t.id}", f"task:{dep_id}"],
                        }
                    )

    # 3. Out-of-sequence UI/API implementation before requirements or contracts
    if ev.ui_files and not ev.requirements:
        inconsistencies.append(
            {
                "kind": "premature_ui_without_requirements",
                "severity": "medium",
                "task_id": None,
                "message": "UI files exist in workspace without recorded Requirements in QAG.",
                "evidence_refs": [f"file:{p}" for p in ev.ui_files[:3]],
            }
        )
        proposed_changes.append(
            {
                "change_id": _next_cid(),
                "action": "add_corrective_task",
                "target_phase": ProjectPhase.RESEARCH_VALIDATION.value,
                "target_task_ids": [],
                "reason": "Backfill requirements traceability for existing UI implementation.",
                "evidence_refs": [f"file:{p}" for p in ev.ui_files[:3]],
                "risks": ["UI behaviour may diverge from unverified user requirements."],
                "benefits": ["Aligns UI implementation with authoritative requirements."],
                "new_tasks": [
                    {
                        "id": "TASK-REQ-BACKFILL",
                        "name": "Document and link UI requirements",
                        "description": "Capture missing requirements for existing UI components.",
                        "phase": ProjectPhase.RESEARCH_VALIDATION.value,
                        "priority": "high",
                        "owner": "requirement_traceability",
                        "scope": ["README.md", "docs/**"],
                        "acceptance_criteria": ["Requirements recorded and linked to UI tasks."],
                        "depends_on": [],
                    }
                ],
                "dependency_updates": [],
                "status": "pending",
            }
        )

    # 4. Oversized tasks (scope > 8 globs)
    for t in ev.tasks:
        if t.status != TaskStatus.VERIFIED.value and len(list(t.scope_json or [])) > 8:
            scope_list = list(t.scope_json or [])
            mid = len(scope_list) // 2
            proposed_changes.append(
                {
                    "change_id": _next_cid(),
                    "action": "split_task",
                    "target_phase": t.phase or ProjectPhase.DECISION_ENGINE.value,
                    "target_task_ids": [t.id],
                    "reason": f"Task {t.id} spans {len(scope_list)} scope patterns; split for safer parallel execution.",
                    "evidence_refs": [f"task:{t.id}"],
                    "risks": ["Large scope increases merge conflicts and rework."],
                    "benefits": ["Enables smaller verifiable increments."],
                    "new_tasks": [
                        {
                            "id": f"{t.id}-A",
                            "name": f"{t.name} (Part A)",
                            "description": t.description or t.name,
                            "phase": t.phase or ProjectPhase.DECISION_ENGINE.value,
                            "priority": t.priority,
                            "owner": t.owner,
                            "scope": scope_list[:mid],
                            "acceptance_criteria": list(t.acceptance_criteria_json or ["Verified"]),
                            "depends_on": list(ev.deps_map.get(t.id, [])),
                        },
                        {
                            "id": f"{t.id}-B",
                            "name": f"{t.name} (Part B)",
                            "description": t.description or t.name,
                            "phase": t.phase or ProjectPhase.DECISION_ENGINE.value,
                            "priority": t.priority,
                            "owner": t.owner,
                            "scope": scope_list[mid:],
                            "acceptance_criteria": list(t.acceptance_criteria_json or ["Verified"]),
                            "depends_on": [f"{t.id}-A"],
                        },
                    ],
                    "dependency_updates": [],
                    "status": "pending",
                }
            )

    # 5. Parallelizable ready/planned tasks with disjoint scopes
    parallel_candidates: list[str] = []
    ready_like = [
        t for t in ev.tasks if t.status in (TaskStatus.PLANNED.value, TaskStatus.READY.value)
    ]
    for candidate in ready_like:
        if not any(
            scopes_overlap(list(candidate.scope_json or []), list(other.scope_json or []))
            for other in ready_like
            if other.id != candidate.id
        ):
            parallel_candidates.append(candidate.id)

    original_tasks: list[dict[str, Any]] = [
        {
            "id": t.id,
            "name": t.name,
            "phase": t.phase,
            "status": t.status,
            "owner": t.owner,
            "scope": list(t.scope_json or []),
            "depends_on": list(ev.deps_map.get(t.id, [])),
        }
        for t in ev.tasks
    ]

    proposed_tasks: list[dict[str, Any]] = [dict(t) for t in original_tasks]
    for chg in proposed_changes:
        for nt in chg.get("new_tasks", []):
            if not any(pt["id"] == nt["id"] for pt in proposed_tasks):
                proposed_tasks.append(
                    {
                        "id": nt["id"],
                        "name": nt["name"],
                        "phase": nt["phase"],
                        "status": "Planned",
                        "owner": nt["owner"],
                        "scope": nt["scope"],
                        "depends_on": nt["depends_on"],
                    }
                )

    proposed_plan = {
        "base_plan_version": ev.project.plan_version,
        "current_phase": ev.project.current_phase,
        "parallelizable_task_ids": parallel_candidates,
        "tasks": proposed_tasks,
    }

    uncertainties: list[str] = []
    if not ev.workspace_files:
        uncertainties.append("No workspace directory or synced file records available.")
    if not ev.evidence:
        uncertainties.append("No immutable verification evidence recorded yet.")
    if not ev.requirements:
        uncertainties.append("No formal requirements stored in QAG database.")

    confidence = round(max(0.25, 0.95 - 0.2 * len(uncertainties)), 2)
    observed_state = {
        "workspace_file_count": len(ev.workspace_files),
        "doc_files": ev.doc_files[:20],
        "schema_files": ev.schema_files[:20],
        "contract_files": ev.contract_files[:20],
        "ui_files": ev.ui_files[:20],
        "test_files": ev.test_files[:20],
        "git_commits": ev.git_commits,
        "phase_maturity": phase_maturity,
        "task_maturity": list(task_maturity.values()),
        "parallelizable_task_ids": parallel_candidates,
    }
    summary = (
        f"Assessed {len(ev.tasks)} task(s) across {len(phase_maturity)} phase(s): "
        f"{len(inconsistencies)} inconsistency(ies), {len(proposed_changes)} proposed change(s)."
    )
    return (
        observed_state,
        inconsistencies,
        proposed_changes,
        proposed_plan,
        confidence,
        uncertainties,
        summary,
    )


class PhaseReassessmentEngine:
    """Evaluates actual project maturity and manages approval-gated plan reassessment."""

    def __init__(self, state_manager: ProjectStateManager | None = None) -> None:
        self.state_manager = state_manager or ProjectStateManager()

    def reassess_project(
        self,
        session: Session,
        *,
        project_id: str,
        workspace_dir: Path | None = None,
        actor: Actor | None = None,
    ) -> PhaseReassessmentORM:
        """Inspect project evidence and store a pending reassessment proposal."""
        ev = collect_project_evidence(session, project_id, workspace_dir=workspace_dir)
        original_plan = build_plan_snapshot(session, project_id)
        (
            observed_state,
            inconsistencies,
            proposed_changes,
            proposed_plan,
            confidence,
            uncertainties,
            summary,
        ) = _build_assessment(ev)

        act = actor or _ENGINE_ACTOR
        row = PhaseReassessmentORM(
            id=new_id("reas"),
            project_id=project_id,
            base_plan_version=ev.project.plan_version,
            applied_plan_version=None,
            status="pending_approval",
            responsible_agent=act.name,
            confidence=confidence,
            uncertainties_json=uncertainties,
            summary=summary,
            observed_state_json=observed_state,
            inconsistencies_json=inconsistencies,
            proposed_changes_json=proposed_changes,
            original_plan_json=original_plan,
            proposed_plan_json=proposed_plan,
            created_at=datetime.now(UTC),
        )
        session.add(row)
        session.flush()

        self.state_manager.record_audit_log(
            session,
            project_id=project_id,
            actor=act,
            action="plan.reassessment_proposed",
            target=f"reassessment:{row.id}",
            details={
                "base_plan_version": row.base_plan_version,
                "inconsistencies": len(inconsistencies),
                "proposed_changes": len(proposed_changes),
            },
        )
        append_event(
            session,
            project_id=project_id,
            event_type=EventType.APPROVAL_REQUESTED,
            actor=act,
            payload={
                "approval_id": row.id,
                "action_type": "plan_approval",
                "subject_ref": f"plan:{project_id}-v{ev.project.plan_version}",
                "summary": summary,
            },
        )
        return row

    def decide_reassessment(
        self,
        session: Session,
        *,
        project_id: str,
        reassessment_id: str,
        decision: Literal["approve", "reject", "partial"],
        actor: Actor,
        approved_change_ids: list[str] | None = None,
        comment: str | None = None,
    ) -> PhaseReassessmentORM:
        """Apply approved changes (or reject) while preserving verified work and plan history."""
        row = session.get(PhaseReassessmentORM, reassessment_id)
        if row is None or row.project_id != project_id:
            raise InvalidTransitionError(
                f"Reassessment {reassessment_id!r} not found in project {project_id!r}."
            )
        if row.status != "pending_approval":
            raise InvalidTransitionError(
                f"Reassessment {reassessment_id!r} already decided ({row.status!r})."
            )

        project = self.state_manager.get_project(session, project_id)
        now = datetime.now(UTC)
        changes = [dict(c) for c in row.proposed_changes_json]

        if decision == "reject":
            for c in changes:
                c["status"] = "rejected"
            row.status = "rejected"
            row.proposed_changes_json = changes
            row.decision_comment = comment
            row.decided_by_json = actor.model_dump(mode="json")
            row.decided_at = now
            session.add(
                ApprovalORM(
                    id=new_id("appr"),
                    project_id=project_id,
                    subject_ref=f"plan:{project_id}-v{project.plan_version}",
                    action_type="plan_rework",
                    decision=ApprovalDecision.REJECT.value,
                    actor_json=actor.model_dump(mode="json"),
                    comment=comment,
                    created_at=now,
                )
            )
            session.add(
                DecisionORM(
                    id=new_id("dec"),
                    project_id=project_id,
                    task_id=None,
                    kind="conflict_reconciliation",
                    rationale=comment or f"Developer rejected proposed phase reassessment {row.id}.",
                    evidence_refs_json=[f"plan:{project_id}-v{project.plan_version}"],
                    created_at=now,
                )
            )
            session.flush()
            return row

        selected_ids = (
            set(approved_change_ids or [])
            if decision == "partial"
            else {c["change_id"] for c in changes}
        )
        affected_task_ids: list[str] = []
        existing_tasks = {
            t.id: t
            for t in session.execute(
                select(TaskORM).where(TaskORM.project_id == project_id, TaskORM.archived_at.is_(None))
            ).scalars()
        }

        for c in changes:
            if c["change_id"] not in selected_ids:
                c["status"] = "rejected"
                continue
            c["status"] = "approved"
            for nt in c.get("new_tasks", []):
                tid = str(nt["id"])
                if tid in existing_tasks:
                    continue
                valid_deps = [d for d in nt.get("depends_on", []) if d in existing_tasks]
                created = create_planned_task(
                    session,
                    project_id=project_id,
                    task_id=tid,
                    name=str(nt["name"]),
                    description=str(nt.get("description", "")),
                    phase=ProjectPhase(nt["phase"]) if nt.get("phase") else None,
                    priority=Priority(nt.get("priority", "medium")),
                    owner=str(nt["owner"]),
                    scope=list(nt["scope"]),
                    acceptance_criteria=list(nt["acceptance_criteria"]),
                    depends_on=valid_deps,
                    actor=actor,
                )
                existing_tasks[tid] = created
                affected_task_ids.append(tid)

            for tid in c.get("target_task_ids", []):
                if tid in existing_tasks and tid not in affected_task_ids:
                    affected_task_ids.append(tid)

        # Validate full dependency graph after applying approved changes
        all_edges = list(
            session.execute(
                select(TaskDependencyORM).where(TaskDependencyORM.task_id.in_(list(existing_tasks)))
            ).scalars()
        ) if existing_tasks else []
        deps_map: dict[str, list[str]] = {tid: [] for tid in existing_tasks}
        for e in all_edges:
            deps_map.setdefault(e.task_id, []).append(e.depends_on_task_id)
        if existing_tasks:
            validate_dependency_graph(set(existing_tasks.keys()), deps_map)

        dec_row = DecisionORM(
            id=new_id("dec"),
            project_id=project_id,
            task_id=None,
            kind="plan_revised",
            rationale=comment or f"Applied {decision} reassessment {row.id}.",
            evidence_refs_json=[f"plan:{project_id}-v{project.plan_version}"],
            created_at=now,
        )
        session.add(dec_row)
        session.flush()

        if affected_task_ids:
            record_plan_revision(
                session,
                project=project,
                revision_kind="reconciliation_added",
                summary=f"Applied {decision} reassessment {row.id}: {row.summary}",
                affected_task_ids=affected_task_ids,
                actor=actor,
                decision_id=dec_row.id,
            )
            if project.plan_status == "active":
                promote_unblocked_planned_tasks(session, project_id=project_id, actor=actor)

        row.status = "partially_approved" if decision == "partial" else "approved"
        row.applied_plan_version = project.plan_version
        row.proposed_changes_json = changes
        row.decision_comment = comment
        row.decided_by_json = actor.model_dump(mode="json")
        row.decided_at = now
        session.add(
            ApprovalORM(
                id=new_id("appr"),
                project_id=project_id,
                subject_ref=f"plan:{project_id}-v{project.plan_version}",
                action_type="plan_approval",
                decision=ApprovalDecision.APPROVE.value,
                actor_json=actor.model_dump(mode="json"),
                comment=comment,
                created_at=now,
            )
        )
        session.flush()
        return row
