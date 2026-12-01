"""Shared workspace-relative path normalization and scope-glob matching."""

from __future__ import annotations

import re
from pathlib import Path, PurePosixPath

_FORBIDDEN_SEGMENT_PREFIXES = (".env",)
_FORBIDDEN_DIRS = {".git", ".ssh", ".aws", ".gnupg"}


def normalize_relative_path(raw_path: str) -> str:
    """Validate and normalize a workspace-relative POSIX path, rejecting escapes."""
    if not raw_path or "\x00" in raw_path:
        raise ValueError("Path must be non-empty without null bytes")
    posix = raw_path.replace("\\", "/")
    if posix.startswith("/") or re.match(r"^[A-Za-z]:", posix):
        raise ValueError(f"Absolute paths are forbidden: {raw_path!r}")
    parts = [p for p in posix.split("/") if p not in ("", ".")]
    if not parts:
        raise ValueError(f"Empty normalized path: {raw_path!r}")
    if any(p == ".." for p in parts):
        raise ValueError(f"Parent traversal ('..') is forbidden: {raw_path!r}")
    return "/".join(parts)


def is_sensitive_host_path(rel_path: str) -> bool:
    """Return True for credential files or VCS/host paths that must never be mounted or read."""
    norm = normalize_relative_path(rel_path)
    parts = norm.split("/")
    for part in parts:
        lower = part.lower()
        if lower in _FORBIDDEN_DIRS:
            return True
        if any(lower == p or lower.startswith(f"{p}.") for p in _FORBIDDEN_SEGMENT_PREFIXES):
            return True
    return False


def _glob_to_regex(glob_pattern: str) -> re.Pattern[str]:
    norm = glob_pattern.replace("\\", "/").lstrip("./")
    if not norm or norm.startswith("/") or ".." in norm.split("/"):
        raise ValueError(f"Invalid scope glob: {glob_pattern!r}")
    # Convert glob syntax (** / * / ?) into an anchored POSIX regex.
    i = 0
    n = len(norm)
    out = ["^"]
    while i < n:
        if norm[i : i + 3] == "**/":
            out.append("(?:.+/)?")
            i += 3
        elif norm[i : i + 2] == "**":
            out.append(".*")
            i += 2
        elif norm[i] == "*":
            out.append("[^/]*")
            i += 1
        elif norm[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(norm[i]))
            i += 1
    out.append("$")
    return re.compile("".join(out))


def matches_scope(rel_path: str, scope_globs: list[str]) -> bool:
    """Return True if normalized `rel_path` matches at least one `scope_globs` entry."""
    norm = normalize_relative_path(rel_path)
    for pattern in scope_globs:
        if _glob_to_regex(pattern).match(norm):
            return True
    return False


def resolve_within_workspace(workspace_root: Path, rel_path: str) -> Path:
    """Resolve `rel_path` inside `workspace_root` while guarding against symlink escapes."""
    root = workspace_root.resolve()
    norm = normalize_relative_path(rel_path)
    candidate = (root / PurePosixPath(norm)).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"Path {rel_path!r} escapes workspace root") from exc
    return candidate
