"""Planning-field validation rules (P3-03) and checkable-criteria diagnostics."""

from __future__ import annotations

import re

from core.project_state.errors import PlanningValidationError

_SCOPE_GLOB_RE = re.compile(
    r"^(?![A-Za-z]:)(?![/\\])(?!.*(^|[/\\])\.\.($|[/\\]))[^\x00]+$"
)
_VAGUE_CRITERIA_RE = re.compile(
    r"^(works|looks good|clean code|is fast|should be fine|improve it|make it better)\.?$",
    re.IGNORECASE,
)


def validate_planning_fields(
    *,
    owner: str | None,
    scope: list[str] | None,
    acceptance_criteria: list[str] | None,
) -> None:
    """Enforce P3-03 mandatory planning fields before a task leaves Planned."""
    if not isinstance(owner, str) or not owner.strip():
        raise PlanningValidationError(
            "Task must define a non-empty owner before leaving Planned.",
            field="owner",
        )
    if len(owner.strip()) > 128:
        raise PlanningValidationError("Task owner exceeds 128 characters.", field="owner")

    if not scope or len(scope) < 1:
        raise PlanningValidationError(
            "Task must define a non-empty scope before leaving Planned.",
            field="scope",
        )
    seen_scopes: set[str] = set()
    for item in scope:
        if not isinstance(item, str) or not item.strip():
            raise PlanningValidationError("Task scope entries must be non-empty.", field="scope")
        if not _SCOPE_GLOB_RE.match(item):
            raise PlanningValidationError(
                f"Task scope entry {item!r} must be a workspace-relative path or glob without '..'.",
                field="scope",
            )
        if item in seen_scopes:
            raise PlanningValidationError(
                f"Duplicate task scope entry {item!r}.",
                field="scope",
            )
        seen_scopes.add(item)

    if not acceptance_criteria or len(acceptance_criteria) < 1:
        raise PlanningValidationError(
            "Task must define at least one acceptance criterion before leaving Planned.",
            field="acceptance_criteria",
        )
    for idx, criterion in enumerate(acceptance_criteria):
        if not isinstance(criterion, str) or not criterion.strip():
            raise PlanningValidationError(
                f"Acceptance criterion #{idx + 1} must be non-empty.",
                field="acceptance_criteria",
            )
        if len(criterion) > 1000:
            raise PlanningValidationError(
                f"Acceptance criterion #{idx + 1} exceeds 1000 characters.",
                field="acceptance_criteria",
            )


def find_uncheckable_criteria(acceptance_criteria: list[str]) -> list[str]:
    """Identify potentially vague criteria that should be flagged for manual review."""
    flagged: list[str] = []
    for criterion in acceptance_criteria:
        trimmed = criterion.strip()
        if len(trimmed) < 10 or _VAGUE_CRITERIA_RE.match(trimmed):
            flagged.append(criterion)
    return flagged
