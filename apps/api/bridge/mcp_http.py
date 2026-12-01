"""Streamable HTTP MCP endpoint (POST /api/v1/mcp) backed by QagMcpBridge."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse, Response
from fastapi.testclient import TestClient

from apps.api.authentication.security import get_current_user
from core.project_state.models import UserORM
from integrations.qag_mcp.server import QagMcpBridge

router = APIRouter(tags=["MCP"])


@router.post("/mcp")
def mcp_streamable_http(
    request: Request,
    body: dict[str, Any],
    authorization: str | None = Header(default=None),
    x_qag_project_id: str | None = Header(default=None, alias="X-QAG-Project-Id"),
    _current_user: UserORM = Depends(get_current_user),
) -> Response:
    """Handle MCP JSON-RPC 2.0 requests over Streamable HTTP."""
    token = ""
    if authorization and authorization.startswith("Bearer "):
        token = authorization[len("Bearer ") :].strip()

    with TestClient(request.app, raise_server_exceptions=False) as internal_client:
        bridge = QagMcpBridge(
            access_token=token,
            default_project_id=x_qag_project_id or "",
            http_client=internal_client,
        )
        result = bridge.handle_message(body)

    if result is None:
        return Response(status_code=202)
    return JSONResponse(status_code=200, content=result)
