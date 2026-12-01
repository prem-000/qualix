"""Scope-restricted workspace tools: fs.read, patch.propose, and approval-gated patch.apply."""

from __future__ import annotations

import difflib
import hashlib
import json
from typing import Any

from core.contracts import EvidenceResult, EvidenceType
from core.contracts.helpers import ApprovalActionType
from core.contracts.scope import resolve_within_workspace
from core.tool_registry import ToolDefinition, ToolInvocationContext, ToolRawResult


def _handle_fs_read(ctx: ToolInvocationContext, args: dict[str, Any]) -> ToolRawResult:
    if ctx.workspace_dir is None:
        raise ValueError("workspace_dir is required for fs.read")
    rel_path = str(args["path"])
    target = resolve_within_workspace(ctx.workspace_dir, rel_path)
    if not target.is_file():
        raise FileNotFoundError(f"Workspace file not found: {rel_path}")
    text = target.read_text(encoding="utf-8", errors="replace")
    max_chars = int(args.get("max_chars", 16000))
    truncated = len(text) > max_chars
    content = text[:max_chars]
    return ToolRawResult(
        exit_code=0,
        summary=f"Read {len(content)} chars from {rel_path}",
        data={"path": rel_path, "content": content, "truncated": truncated},
    )


def _handle_patch_propose(ctx: ToolInvocationContext, args: dict[str, Any]) -> ToolRawResult:
    if ctx.workspace_dir is None:
        raise ValueError("workspace_dir is required for patch.propose")
    rel_path = str(args["path"])
    new_content = str(args["new_content"])
    target = resolve_within_workspace(ctx.workspace_dir, rel_path)

    if target.is_file():
        raw_bytes = target.read_bytes()
        old_content = raw_bytes.decode("utf-8", errors="replace")
        change_type = "modified"
        base_sha = hashlib.sha256(raw_bytes).hexdigest()
    else:
        old_content = ""
        change_type = "added"
        base_sha = hashlib.sha256(b"").hexdigest()

    diff_lines = list(
        difflib.unified_diff(
            old_content.splitlines(keepends=True),
            new_content.splitlines(keepends=True),
            fromfile=f"a/{rel_path}",
            tofile=f"b/{rel_path}",
        )
    )
    diff_text = "".join(diff_lines)
    patch_bundle = {
        "path": rel_path,
        "change_type": change_type,
        "base_sha256": base_sha,
        "new_content": new_content,
        "unified_diff": diff_text,
    }
    artifact = ctx.artifact_store.store_json(
        patch_bundle,
        filename=f"patch-{ctx.task_id}-a{ctx.attempt}.json",
        metadata={"path": rel_path, "change_type": change_type},
    )
    evidence = ctx.artifact_store.create_evidence(
        project_id=ctx.project_id,
        task_id=ctx.task_id,
        attempt_id=ctx.attempt_id,
        attempt=ctx.attempt,
        evidence_type=EvidenceType.DIFF,
        artifact=artifact,
        result=EvidenceResult.INFO,
        tool="patch.propose",
        summary=f"Proposed {change_type} patch for {rel_path}",
    )
    return ToolRawResult(
        exit_code=0,
        summary=f"Proposed patch {artifact.artifact_ref} for {rel_path}",
        data={
            "path": rel_path,
            "change_type": change_type,
            "patch_ref": artifact.artifact_ref,
            "diff_summary": diff_text[:4000],
            "requires_approval": True,
        },
        evidence=[evidence],
    )


def _handle_patch_apply(ctx: ToolInvocationContext, args: dict[str, Any]) -> ToolRawResult:
    if ctx.workspace_dir is None:
        raise ValueError("workspace_dir is required for patch.apply")
    rel_path = str(args["path"])
    patch_ref = str(args["patch_ref"])
    target = resolve_within_workspace(ctx.workspace_dir, rel_path)

    bundle = json.loads(ctx.artifact_store.read_text(patch_ref))
    if bundle["path"] != rel_path:
        raise ValueError(
            f"Patch path mismatch: requested {rel_path!r}, artifact targets {bundle['path']!r}"
        )

    current_bytes = target.read_bytes() if target.is_file() else b""
    current_sha = hashlib.sha256(current_bytes).hexdigest()
    if current_sha != bundle["base_sha256"]:
        raise RuntimeError(
            f"Conflict detected applying {patch_ref} to {rel_path}: base file modified"
        )

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(bundle["new_content"].encode("utf-8"))

    applied_art = ctx.artifact_store.store_text(
        bundle["unified_diff"] or f"Applied {rel_path}",
        filename=f"applied-{ctx.task_id}-a{ctx.attempt}.diff",
        metadata={"patch_ref": patch_ref, "path": rel_path},
    )
    evidence = ctx.artifact_store.create_evidence(
        project_id=ctx.project_id,
        task_id=ctx.task_id,
        attempt_id=ctx.attempt_id,
        attempt=ctx.attempt,
        evidence_type=EvidenceType.DIFF,
        artifact=applied_art,
        result=EvidenceResult.PASS,
        tool="patch.apply",
        summary=f"Applied approved patch {patch_ref} to {rel_path}",
    )
    return ToolRawResult(
        exit_code=0,
        summary=f"Applied patch {patch_ref} to {rel_path}",
        data={
            "path": rel_path,
            "patch_ref": patch_ref,
            "applied": True,
            "evidence_ref": applied_art.artifact_ref,
        },
        evidence=[evidence],
    )


FS_READ_TOOL = ToolDefinition(
    name="fs.read",
    version="1.0.0",
    adapter="library",
    description="Read a scope-permitted workspace file",
    input_schema={
        "type": "object",
        "additionalProperties": False,
        "required": ["path"],
        "properties": {
            "path": {"type": "string", "minLength": 1},
            "max_chars": {"type": "integer", "minimum": 1, "maximum": 100000},
        },
    },
    output_schema={
        "type": "object",
        "additionalProperties": False,
        "required": ["path", "content", "truncated"],
        "properties": {
            "path": {"type": "string"},
            "content": {"type": "string"},
            "truncated": {"type": "boolean"},
        },
    },
    handler=_handle_fs_read,
    filesystem_mode="workspace:read",
    requires_approval=False,
    path_arg_fields=("path",),
)

PATCH_PROPOSE_TOOL = ToolDefinition(
    name="patch.propose",
    version="1.0.0",
    adapter="library",
    description="Generate a unified diff patch stored in ProtectedArtifactStore",
    input_schema={
        "type": "object",
        "additionalProperties": False,
        "required": ["path", "new_content"],
        "properties": {
            "path": {"type": "string", "minLength": 1},
            "new_content": {"type": "string"},
        },
    },
    output_schema={
        "type": "object",
        "additionalProperties": False,
        "required": ["path", "change_type", "patch_ref", "diff_summary", "requires_approval"],
        "properties": {
            "path": {"type": "string"},
            "change_type": {"type": "string", "enum": ["added", "modified"]},
            "patch_ref": {"type": "string"},
            "diff_summary": {"type": "string"},
            "requires_approval": {"type": "boolean"},
        },
    },
    handler=_handle_patch_propose,
    filesystem_mode="workspace:read",
    requires_approval=False,
    path_arg_fields=("path",),
)

PATCH_APPLY_TOOL = ToolDefinition(
    name="patch.apply",
    version="1.0.0",
    adapter="library",
    description="Apply an approved patch_ref to a scope-permitted workspace file",
    input_schema={
        "type": "object",
        "additionalProperties": False,
        "required": ["path", "patch_ref"],
        "properties": {
            "path": {"type": "string", "minLength": 1},
            "patch_ref": {"type": "string", "minLength": 3},
            "evidence_refs": {"type": "array", "items": {"type": "string"}},
        },
    },
    output_schema={
        "type": "object",
        "additionalProperties": False,
        "required": ["path", "patch_ref", "applied", "evidence_ref"],
        "properties": {
            "path": {"type": "string"},
            "patch_ref": {"type": "string"},
            "applied": {"type": "boolean"},
            "evidence_ref": {"type": "string"},
        },
    },
    handler=_handle_patch_apply,
    filesystem_mode="scope:write",
    requires_approval=True,
    approval_action_type=ApprovalActionType.APPLY_PATCH,
    path_arg_fields=("path",),
    max_retries=0,
)
