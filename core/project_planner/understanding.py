"""Project Understanding Engine v1 (P3-08) building sanitized context from stored state."""

from __future__ import annotations

import json
import re

from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from core.contracts.generated import ContractModel
from core.model_router.prompt_hygiene import (
    PromptEnvelope,
    UntrustedBlock,
    parse_and_validate_json,
)
from core.model_router.router import ModelRouter
from core.project_state.errors import ProjectNotFoundError
from core.project_state.models import ChangeRecordORM, ProjectORM, RequirementORM, TaskORM

_IGNORED_PATH_RE = re.compile(
    r"(^|/)(\.env(\..*)?|\.git|node_modules|__pycache__|\.venv|.*\.pem|.*\.key)$",
    re.IGNORECASE,
)


class RequirementSummary(ContractModel):
    id: str
    text: str
    source: str
    status: str


class ProjectContextSummary(ContractModel):
    """Structured, data-minimized understanding of a project's requirements and workspace."""

    project_id: str
    project_name: str
    repository_url: str | None = None
    requirements: list[RequirementSummary] = Field(default_factory=list)
    doc_paths: list[str] = Field(default_factory=list)
    workspace_paths: list[str] = Field(default_factory=list)
    components: list[str] = Field(default_factory=list)
    architecture_summary: str
    existing_task_count: int = 0


class _ModelUnderstandingPayload(ContractModel):
    components: list[str] = Field(default_factory=list)
    architecture_summary: str = Field(min_length=1, max_length=4000)


def _filter_safe_paths(paths: list[str]) -> list[str]:
    safe: list[str] = []
    seen: set[str] = set()
    for raw in paths:
        norm = raw.replace("\\", "/").strip().lstrip("./")
        if not norm or norm in seen:
            continue
        if _IGNORED_PATH_RE.search(norm):
            continue
        seen.add(norm)
        safe.append(norm)
    return sorted(safe)


def _infer_components(paths: list[str]) -> list[str]:
    roots: set[str] = set()
    for p in paths:
        parts = p.split("/")
        if len(parts) >= 3:
            roots.add(f"{parts[0]}/{parts[1]}")
        elif parts:
            roots.add(parts[0])
    return sorted(roots)


class ProjectUnderstandingEngine:
    """Builds ProjectContextSummary from stored requirements, docs, and workspace paths."""

    def __init__(self, model_router: ModelRouter | None = None) -> None:
        self.model_router = model_router

    def build_context(
        self,
        session: Session,
        project_id: str,
        *,
        workspace_paths: list[str] | None = None,
        doc_paths: list[str] | None = None,
        use_model: bool = False,
    ) -> ProjectContextSummary:
        project = session.get(ProjectORM, project_id)
        if project is None:
            raise ProjectNotFoundError(f"Project {project_id!r} not found")

        reqs = list(
            session.execute(
                select(RequirementORM).where(RequirementORM.project_id == project_id)
            ).scalars()
        )
        changes = list(
            session.execute(
                select(ChangeRecordORM).where(ChangeRecordORM.project_id == project_id)
            ).scalars()
        )
        existing_tasks = list(
            session.execute(
                select(TaskORM.id).where(
                    TaskORM.project_id == project_id, TaskORM.archived_at.is_(None)
                )
            ).scalars()
        )

        combined_paths = _filter_safe_paths(
            list(workspace_paths or []) + [c.path for c in changes]
        )
        inferred_docs = _filter_safe_paths(
            list(doc_paths or [])
            + [p for p in combined_paths if p.endswith(".md") or p.startswith("docs/")]
        )
        components = _infer_components(combined_paths)

        req_summaries = [
            RequirementSummary(id=r.id, text=r.text, source=r.source, status=r.status)
            for r in reqs
        ]

        summary_text = (
            f"Project '{project.name}' has {len(req_summaries)} stored requirement(s), "
            f"{len(inferred_docs)} documentation path(s), and {len(combined_paths)} observed "
            f"workspace path(s) across components: {', '.join(components) or 'root'}."
        )

        if use_model and self.model_router is not None:
            envelope = PromptEnvelope(
                system_instructions=(
                    "Summarize the project architecture and components as strict JSON matching "
                    '{"components": ["..."], "architecture_summary": "..."}.'
                ),
                task_instruction="Analyze the project requirements and workspace structure below.",
                untrusted_blocks=[
                    UntrustedBlock(
                        source="requirements",
                        content=json.dumps([r.model_dump() for r in req_summaries], indent=2),
                    ),
                    UntrustedBlock(
                        source="workspace_paths",
                        content=json.dumps(combined_paths[:200]),
                    ),
                    UntrustedBlock(
                        source="doc_paths",
                        content=json.dumps(inferred_docs[:100]),
                    ),
                ],
            )
            resp = self.model_router.invoke(
                session,
                project_id=project_id,
                envelope=envelope,
                purpose="project_understanding",
            )
            parsed = parse_and_validate_json(resp.text, _ModelUnderstandingPayload)
            if parsed.components:
                components = parsed.components
            summary_text = parsed.architecture_summary

        return ProjectContextSummary(
            project_id=project.id,
            project_name=project.name,
            repository_url=project.repository_url,
            requirements=req_summaries,
            doc_paths=inferred_docs,
            workspace_paths=combined_paths,
            components=components,
            architecture_summary=summary_text,
            existing_task_count=len(existing_tasks),
        )
