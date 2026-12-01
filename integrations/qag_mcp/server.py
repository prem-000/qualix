"""QAG Universal Agent Bridge MCP Server (JSON-RPC 2.0 over stdio and Streamable HTTP)."""

from __future__ import annotations

import json
import os
import sys
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx

MCP_PROTOCOL_VERSION = "2025-03-26"


@dataclass(frozen=True)
class McpToolDef:
    name: str
    description: str
    input_schema: dict[str, Any]


TOOLS: tuple[McpToolDef, ...] = (
    McpToolDef(
        name="qag_register_agent",
        description="Register an AI coding agent session with QAG and optionally lease workspace scope.",
        input_schema={
            "type": "object",
            "properties": {
                "project_id": {"type": "string"},
                "agent_name": {"type": "string"},
                "environment": {"type": "string", "enum": ["vscode", "antigravity", "cli", "other"]},
                "client_kind": {"type": "string", "enum": ["mcp", "extension", "hook", "sdk"]},
                "leased_scope": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["agent_name"],
        },
    ),
    McpToolDef(
        name="qag_get_context",
        description="Retrieve persistent QAG project memory: plan, tasks, requirements, open findings, recent changes, decisions, evidence, and active agent sessions.",
        input_schema={
            "type": "object",
            "properties": {"project_id": {"type": "string"}},
        },
    ),
    McpToolDef(
        name="qag_check_scope",
        description="Check whether target file paths conflict with active QAG tasks or other active agent leases before editing.",
        input_schema={
            "type": "object",
            "properties": {
                "project_id": {"type": "string"},
                "session_id": {"type": "string"},
                "paths": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["paths"],
        },
    ),
    McpToolDef(
        name="qag_claim_task",
        description="Claim an eligible Ready QAG task for the active agent session, acquiring its scope lease.",
        input_schema={
            "type": "object",
            "properties": {
                "project_id": {"type": "string"},
                "task_id": {"type": "string"},
                "session_id": {"type": "string"},
                "leased_scope": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["task_id", "session_id"],
        },
    ),
    McpToolDef(
        name="qag_update_task_status",
        description="Transition a claimed task status (e.g., InProgress -> Verification or Blocked). Agents cannot mark tasks Verified directly.",
        input_schema={
            "type": "object",
            "properties": {
                "project_id": {"type": "string"},
                "task_id": {"type": "string"},
                "session_id": {"type": "string"},
                "status": {"type": "string", "enum": ["InProgress", "Verification", "Blocked", "Ready"]},
                "summary": {"type": "string"},
                "blocked_reason": {"type": "string"},
                "rework_reason": {"type": "string"},
            },
            "required": ["task_id", "session_id", "status"],
        },
    ),
    McpToolDef(
        name="qag_sync_changes",
        description="Report modified/added/deleted workspace file paths to QAG for task linkage and conflict tracking.",
        input_schema={
            "type": "object",
            "properties": {
                "project_id": {"type": "string"},
                "changes": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "path": {"type": "string"},
                            "change_type": {"type": "string", "enum": ["added", "modified", "deleted", "renamed"]},
                            "diff_summary": {"type": "string"},
                            "suggested_task_id": {"type": "string"},
                        },
                        "required": ["path", "change_type"],
                    },
                },
                "branch": {"type": "string"},
                "commit_sha": {"type": "string"},
            },
            "required": ["changes"],
        },
    ),
    McpToolDef(
        name="qag_submit_evidence",
        description="Submit execution or verification evidence (test output, build log, lint report) for a task.",
        input_schema={
            "type": "object",
            "properties": {
                "project_id": {"type": "string"},
                "session_id": {"type": "string"},
                "task_id": {"type": "string"},
                "type": {"type": "string"},
                "artifact_ref": {"type": "string"},
                "result": {"type": "string", "enum": ["pass", "fail", "inconclusive"]},
                "tool": {"type": "string"},
                "summary": {"type": "string"},
            },
            "required": ["session_id", "task_id", "type", "artifact_ref", "result"],
        },
    ),
    McpToolDef(
        name="qag_submit_finding",
        description="Submit a code quality, security, or test finding backed by an existing evidence_id.",
        input_schema={
            "type": "object",
            "properties": {
                "project_id": {"type": "string"},
                "session_id": {"type": "string"},
                "task_id": {"type": "string"},
                "category": {"type": "string"},
                "severity": {"type": "string", "enum": ["critical", "high", "medium", "low", "info"]},
                "title": {"type": "string"},
                "message": {"type": "string"},
                "evidence_id": {"type": "string"},
                "tool": {"type": "string"},
                "rule_id": {"type": "string"},
            },
            "required": ["session_id", "category", "severity", "message", "evidence_id"],
        },
    ),
    McpToolDef(
        name="qag_record_decision",
        description="Record an engineering or architectural decision in QAG project memory.",
        input_schema={
            "type": "object",
            "properties": {
                "project_id": {"type": "string"},
                "session_id": {"type": "string"},
                "task_id": {"type": "string"},
                "kind": {"type": "string"},
                "rationale": {"type": "string"},
                "evidence_refs": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["session_id", "kind", "rationale"],
        },
    ),
    McpToolDef(
        name="qag_close_session",
        description="Close an active agent session and release its leased workspace scopes.",
        input_schema={
            "type": "object",
            "properties": {
                "project_id": {"type": "string"},
                "session_id": {"type": "string"},
            },
            "required": ["session_id"],
        },
    ),
)


class QagMcpBridge:
    """Stateless JSON-RPC 2.0 MCP handler delegating to QAG Backend API v1."""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        access_token: str | None = None,
        default_project_id: str | None = None,
        http_client: Any | None = None,
    ) -> None:
        self.base_url = (base_url or os.environ.get("QAG_SERVER_URL", "http://127.0.0.1:8000/api/v1")).rstrip("/")
        self.access_token = access_token or os.environ.get("QAG_ACCESS_TOKEN", "")
        self.default_project_id = default_project_id or os.environ.get("QAG_PROJECT_ID", "")
        self._client = http_client

    def _headers(self, *, idempotent: bool = False) -> dict[str, str]:
        headers: dict[str, str] = {"Content-Type": "application/json"}
        token = self.access_token or os.environ.get("QAG_ACCESS_TOKEN", "")
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if idempotent:
            headers["Idempotency-Key"] = f"mcp_{uuid.uuid4().hex[:24]}"
        return headers

    def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        idempotent: bool = False,
    ) -> dict[str, Any]:
        url = f"{self.base_url}{path}" if self._client is None else f"/api/v1{path}"
        headers = self._headers(idempotent=idempotent)
        try:
            if self._client is not None:
                resp = self._client.request(method, url, json=json_body, headers=headers)
            else:
                with httpx.Client(timeout=15.0) as client:
                    resp = client.request(method, url, json=json_body, headers=headers)
        except httpx.TimeoutException as exc:
            raise RuntimeError(f"QAG backend request timed out on {method} {path}") from exc
        except httpx.ConnectError as exc:
            raise RuntimeError(f"QAG backend unreachable at {self.base_url}") from exc
        except httpx.HTTPError as exc:
            raise RuntimeError(f"QAG HTTP transport error: {type(exc).__name__}") from exc

        if resp.status_code >= 400:
            raise RuntimeError(f"QAG API error {resp.status_code}: {resp.text[:500]}")
        return dict(resp.json())

    def _project_id(self, args: dict[str, Any]) -> str:
        pid = str(args.get("project_id") or self.default_project_id or "").strip()
        if not pid:
            raise ValueError("project_id is required (pass argument or set QAG_PROJECT_ID).")
        return pid

    def _dispatch_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        pid = self._project_id(args)
        handlers: dict[str, Callable[[], dict[str, Any]]] = {
            "qag_register_agent": lambda: self._request(
                "POST",
                f"/projects/{pid}/agents/register",
                json_body={
                    "agent_name": args["agent_name"],
                    "environment": args.get("environment", "other"),
                    "client_kind": args.get("client_kind", "mcp"),
                    "leased_scope": args.get("leased_scope", []),
                },
                idempotent=True,
            ),
            "qag_get_context": lambda: self._request("GET", f"/projects/{pid}/context"),
            "qag_check_scope": lambda: self._request(
                "POST",
                f"/projects/{pid}/agents/scope-check",
                json_body={"session_id": args.get("session_id"), "paths": args["paths"]},
            ),
            "qag_claim_task": lambda: self._request(
                "POST",
                f"/projects/{pid}/tasks/{args['task_id']}/claim",
                json_body={
                    "session_id": args["session_id"],
                    "leased_scope": args.get("leased_scope"),
                },
            ),
            "qag_update_task_status": lambda: self._request(
                "PATCH",
                f"/projects/{pid}/tasks/{args['task_id']}/status",
                json_body={
                    "session_id": args["session_id"],
                    "status": args["status"],
                    "summary": args.get("summary"),
                    "blocked_reason": args.get("blocked_reason"),
                    "rework_reason": args.get("rework_reason"),
                },
            ),
            "qag_sync_changes": lambda: self._request(
                "POST",
                f"/projects/{pid}/changes",
                json_body={
                    "batch_id": f"mcp_{uuid.uuid4().hex[:12]}",
                    "source": "workspace_monitor",
                    "branch": args.get("branch"),
                    "commit_sha": args.get("commit_sha"),
                    "changes": [
                        {
                            "path": c["path"],
                            "change_type": c["change_type"],
                            "diff_summary": c.get("diff_summary"),
                            "suggested_task_id": c.get("suggested_task_id"),
                            "detected_at": c.get("detected_at") or "2026-11-30T00:00:00Z",
                        }
                        for c in args["changes"]
                    ],
                },
                idempotent=True,
            ),
            "qag_submit_evidence": lambda: self._request(
                "POST",
                f"/projects/{pid}/evidence",
                json_body={
                    "session_id": args["session_id"],
                    "task_id": args["task_id"],
                    "type": args["type"],
                    "artifact_ref": args["artifact_ref"],
                    "result": args["result"],
                    "tool": args.get("tool"),
                    "summary": args.get("summary"),
                },
                idempotent=True,
            ),
            "qag_submit_finding": lambda: self._request(
                "POST",
                f"/projects/{pid}/findings",
                json_body={
                    "session_id": args["session_id"],
                    "task_id": args.get("task_id"),
                    "category": args["category"],
                    "severity": args["severity"],
                    "title": args.get("title"),
                    "message": args["message"],
                    "evidence_id": args["evidence_id"],
                    "tool": args.get("tool"),
                    "rule_id": args.get("rule_id"),
                },
                idempotent=True,
            ),
            "qag_record_decision": lambda: self._request(
                "POST",
                f"/projects/{pid}/decisions",
                json_body={
                    "session_id": args["session_id"],
                    "task_id": args.get("task_id"),
                    "kind": args["kind"],
                    "rationale": args["rationale"],
                    "evidence_refs": args.get("evidence_refs", []),
                },
                idempotent=True,
            ),
            "qag_close_session": lambda: self._request(
                "POST",
                f"/projects/{pid}/agents/{args['session_id']}/close",
            ),
        }
        if name not in handlers:
            raise KeyError(f"Unknown MCP tool: {name}")
        return handlers[name]()

    def handle_message(self, msg: dict[str, Any]) -> dict[str, Any] | None:
        req_id = msg.get("id")
        method = str(msg.get("method", ""))
        params = msg.get("params") or {}

        if req_id is None and method.startswith("notifications/"):
            return None

        try:
            if method == "initialize":
                result: Any = {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {"tools": {}, "resources": {}},
                    "serverInfo": {"name": "qag-universal-bridge", "version": "0.1.0"},
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {
                    "tools": [
                        {
                            "name": t.name,
                            "description": t.description,
                            "inputSchema": t.input_schema,
                        }
                        for t in TOOLS
                    ]
                }
            elif method == "tools/call":
                tool_name = str(params.get("name", ""))
                args = dict(params.get("arguments") or {})
                data = self._dispatch_tool(tool_name, args)
                result = {
                    "content": [{"type": "text", "text": json.dumps(data, indent=2)}],
                    "structuredContent": data,
                    "isError": False,
                }
            elif method == "resources/list":
                resources = []
                if self.default_project_id:
                    resources.append(
                        {
                            "uri": f"qag://project/{self.default_project_id}/context",
                            "name": "QAG Project Context",
                            "mimeType": "application/json",
                        }
                    )
                result = {"resources": resources}
            elif method == "resources/read":
                uri = str(params.get("uri", ""))
                if not uri.startswith("qag://project/") or not uri.endswith("/context"):
                    raise ValueError(f"Unsupported resource URI: {uri}")
                pid = uri[len("qag://project/") : -len("/context")]
                data = self._request("GET", f"/projects/{pid}/context")
                result = {
                    "contents": [
                        {
                            "uri": uri,
                            "mimeType": "application/json",
                            "text": json.dumps(data, indent=2),
                        }
                    ]
                }
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Method not found: {method}"},
                }

            return {"jsonrpc": "2.0", "id": req_id, "result": result}
        except KeyError as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": str(exc)},
            }
        except Exception as exc:
            if method == "tools/call":
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": str(exc)}],
                        "isError": True,
                    },
                }
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32000, "message": str(exc)},
            }


def run_stdio_server() -> None:
    """Run newline-delimited JSON-RPC 2.0 MCP server over stdin/stdout."""
    bridge = QagMcpBridge()
    for line in sys.stdin:
        raw = line.strip()
        if not raw:
            continue
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError as exc:
            sys.stdout.write(
                json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(exc)}})
                + "\n"
            )
            sys.stdout.flush()
            continue
        resp = bridge.handle_message(msg)
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    run_stdio_server()
