"""Antigravity lifecycle hook handler for QUALIX Universal Agent Bridge.

Reads camelCase JSON from stdin (SessionStart, PreToolUse, PostToolUse, Stop),
coordinates with the QAG Backend API when configured, and writes JSON to stdout.
Never stores or logs credentials.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Any

import httpx

_STATE_DIR = Path(tempfile.gettempdir()) / "qag_antigravity_sessions"


def _session_file(conversation_id: str) -> Path:
    safe_id = "".join(ch for ch in conversation_id if ch.isalnum() or ch in "-_") or "default"
    return _STATE_DIR / f"{safe_id}.json"


def _load_session_id(conversation_id: str) -> str | None:
    path = _session_file(conversation_id)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        sid = data.get("session_id")
        return str(sid) if sid else None
    except Exception:
        return None


def _save_session_id(conversation_id: str, session_id: str) -> None:
    _STATE_DIR.mkdir(parents=True, exist_ok=True)
    _session_file(conversation_id).write_text(
        json.dumps({"session_id": session_id}), encoding="utf-8"
    )


def _clear_session_id(conversation_id: str) -> None:
    path = _session_file(conversation_id)
    if path.is_file():
        path.unlink(missing_ok=True)


def _extract_relative_path(args: dict[str, Any], cwd: str) -> str | None:
    raw = args.get("TargetFile") or args.get("AbsolutePath") or args.get("path")
    if not isinstance(raw, str) or not raw.strip():
        return None
    p = Path(raw)
    if p.is_absolute() and cwd:
        try:
            return p.resolve().relative_to(Path(cwd).resolve()).as_posix()
        except ValueError:
            return None
    norm = raw.replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    return norm


def handle_hook_event(
    payload: dict[str, Any],
    *,
    base_url: str | None = None,
    access_token: str | None = None,
    project_id: str | None = None,
    http_client: Any | None = None,
) -> dict[str, Any]:
    """Process an Antigravity hook payload and return the hook JSON response."""
    event_name = str(payload.get("hookEventName", ""))
    conv_id = str(payload.get("conversationId", "default"))
    cwd = str(payload.get("cwd") or "")

    url_base = (base_url or os.environ.get("QAG_SERVER_URL", "http://127.0.0.1:8000/api/v1")).rstrip("/")
    token = access_token if access_token is not None else os.environ.get("QAG_ACCESS_TOKEN", "")
    pid = project_id if project_id is not None else os.environ.get("QAG_PROJECT_ID", "")

    if not token or not pid:
        return {"decision": "allow"} if event_name == "PreToolUse" else {}

    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }

    def _call(
        method: str, path: str, body: dict[str, Any] | None = None, idem: bool = False
    ) -> httpx.Response:
        req_headers = dict(headers)
        if idem:
            req_headers["Idempotency-Key"] = f"hook_{uuid.uuid4().hex[:20]}"
        target = f"{url_base}{path}" if http_client is None else f"/api/v1{path}"
        if http_client is not None:
            return http_client.request(method, target, json=body, headers=req_headers)
        with httpx.Client(timeout=5.0) as client:
            return client.request(method, target, json=body, headers=req_headers)

    try:
        if event_name == "SessionStart":
            resp = _call(
                "POST",
                f"/projects/{pid}/agents/register",
                {
                    "agent_name": "antigravity",
                    "environment": "antigravity",
                    "client_kind": "hook",
                    "metadata": {"conversation_id": conv_id},
                },
                idem=True,
            )
            if resp.status_code in (200, 201):
                sid = resp.json().get("id")
                if sid:
                    _save_session_id(conv_id, sid)
            return {}

        if event_name == "PreToolUse":
            tool_call = payload.get("toolCall") or {}
            args = tool_call.get("args") or {}
            rel_path = _extract_relative_path(args, cwd)
            if not rel_path:
                return {"decision": "allow"}
            sid = _load_session_id(conv_id)
            resp = _call(
                "POST",
                f"/projects/{pid}/agents/scope-check",
                {"session_id": sid, "paths": [rel_path]},
            )
            if resp.status_code == 403:
                return {
                    "decision": "deny",
                    "reason": f"QAG security policy blocks access to {rel_path}.",
                }
            if resp.status_code == 200 and not resp.json().get("allowed", True):
                conflicts = resp.json().get("conflicts", [])
                labels = ", ".join(c.get("conflicting_label", "unknown") for c in conflicts[:3])
                return {
                    "decision": "ask",
                    "reason": f"QAG scope conflict on {rel_path} with: {labels}.",
                }
            return {"decision": "allow"}

        if event_name == "PostToolUse":
            tool_call = payload.get("toolCall") or {}
            args = tool_call.get("args") or {}
            rel_path = _extract_relative_path(args, cwd)
            if rel_path:
                _call(
                    "POST",
                    f"/projects/{pid}/changes",
                    {
                        "batch_id": f"hook_{uuid.uuid4().hex[:12]}",
                        "source": "workspace_monitor",
                        "changes": [
                            {
                                "path": rel_path,
                                "change_type": "modified",
                                "detected_at": "2026-11-30T00:00:00Z",
                            }
                        ],
                    },
                    idem=True,
                )
            return {}

        if event_name == "Stop":
            sid = _load_session_id(conv_id)
            if sid:
                _call("POST", f"/projects/{pid}/agents/{sid}/close")
                _clear_session_id(conv_id)
            return {}
    except Exception:
        # Fail open on backend disconnect/timeout so IDE operations are not bricked
        return {"decision": "allow"} if event_name == "PreToolUse" else {}

    return {}


def main() -> None:
    raw = sys.stdin.read().strip()
    payload = json.loads(raw) if raw else {}
    result = handle_hook_event(payload)
    sys.stdout.write(json.dumps(result) + "\n")
    sys.stdout.flush()


if __name__ == "__main__":
    main()
