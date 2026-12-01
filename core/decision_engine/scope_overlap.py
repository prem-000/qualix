"""Scope-overlap conflict check between tasks and workspace paths (P3-17)."""

from __future__ import annotations

import fnmatch
from dataclasses import dataclass

from core.project_state.models import TaskORM


def _normalize_glob(pattern: str) -> str:
    return pattern.replace("\\", "/").strip().lstrip("./")


def _static_prefix(pattern: str) -> str:
    parts = _normalize_glob(pattern).split("/")
    prefix: list[str] = []
    for part in parts:
        if any(ch in part for ch in ("*", "?", "[")):
            break
        prefix.append(part)
    return "/".join(prefix)


def patterns_may_overlap(pat_a: str, pat_b: str) -> bool:
    """Conservative, deterministic check whether two workspace scope globs can intersect."""
    a = _normalize_glob(pat_a)
    b = _normalize_glob(pat_b)
    if a == b:
        return True
    if fnmatch.fnmatch(a, b) or fnmatch.fnmatch(b, a):
        return True

    # Treat trailing /** or /* as subtree patterns
    a_no_star = a.removesuffix("/**").removesuffix("/*")
    b_no_star = b.removesuffix("/**").removesuffix("/*")
    if a.endswith(("/**", "/*")) and (b == a_no_star or b.startswith(a_no_star + "/")):
        return True
    if b.endswith(("/**", "/*")) and (a == b_no_star or a.startswith(b_no_star + "/")):
        return True

    pref_a = _static_prefix(a)
    pref_b = _static_prefix(b)
    if not pref_a or not pref_b:
        # Global wildcard like '**/*.py' could overlap any matching path
        if "*" in a and "*" not in b:
            return fnmatch.fnmatch(b, a) or fnmatch.fnmatch(b, a.replace("**/", ""))
        if "*" in b and "*" not in a:
            return fnmatch.fnmatch(a, b) or fnmatch.fnmatch(a, b.replace("**/", ""))
        return True

    if pref_a == pref_b:
        return True
    # Only a subtree prefix overlap if the shorter pattern actually contains a wildcard at/below its prefix
    if pref_a.startswith(pref_b + "/") and "*" in b:
        return True
    if pref_b.startswith(pref_a + "/") and "*" in a:
        return True
    return False


def scopes_overlap(scope_a: list[str], scope_b: list[str]) -> list[tuple[str, str]]:
    """Return overlapping (pattern_a, pattern_b) pairs between two task scopes."""
    overlaps: list[tuple[str, str]] = []
    for pa in scope_a:
        for pb in scope_b:
            if patterns_may_overlap(pa, pb):
                overlaps.append((pa, pb))
    return overlaps


@dataclass(frozen=True)
class ScopeConflict:
    """Detected scope overlap between a candidate task and an active task."""

    conflicting_task_id: str
    overlapping_patterns: list[tuple[str, str]]


def find_active_scope_conflicts(
    candidate_task: TaskORM,
    active_tasks: list[TaskORM],
) -> list[ScopeConflict]:
    """Identify concurrently active tasks whose scopes overlap `candidate_task`."""
    conflicts: list[ScopeConflict] = []
    for active in active_tasks:
        if active.id == candidate_task.id:
            continue
        pairs = scopes_overlap(list(candidate_task.scope_json), list(active.scope_json))
        if pairs:
            conflicts.append(
                ScopeConflict(conflicting_task_id=active.id, overlapping_patterns=pairs)
            )
    return conflicts


def path_matches_scope(path: str, scope: list[str]) -> bool:
    """Return True if a concrete relative file path falls within `scope`."""
    norm = _normalize_glob(path)
    for raw_pat in scope:
        pat = _normalize_glob(raw_pat)
        if norm == pat or fnmatch.fnmatch(norm, pat):
            return True
        if pat.endswith("/**"):
            base = pat[:-3]
            if norm == base or norm.startswith(base + "/"):
                return True
        if pat.startswith("**/") and fnmatch.fnmatch(norm, pat[3:]):
            return True
    return False
