"""Pinned-version MCP client wrapper registering tools through ToolRegistry (P4-13)."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from core.contracts import EvidenceResult, EvidenceType, NormalizedToolFinding
from core.contracts.helpers import ApprovalActionType
from core.tool_registry import (
    ToolDefinition,
    ToolInvocationContext,
    ToolPermissionError,
    ToolRawResult,
    ToolRegistry,
)

_PINNED_SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:-[A-Za-z0-9.-]+)?$")
_SHA256_RE = re.compile(r"^[a-f0-9]{64}$")


@dataclass(frozen=True)
class PinnedMcpServer:
    """Immutable pinned MCP server descriptor forbidding unpinned ranges or 'latest'."""

    server_id: str
    version: str
    checksum_sha256: str
    transport: Literal["stdio", "sse", "in_memory"] = "in_memory"
    endpoint: str = ""

    def __post_init__(self) -> None:
        if not self.server_id or self.version in {"", "latest", "*"}:
            raise ValueError("MCP server version must be explicitly pinned")
        if not _PINNED_SEMVER_RE.fullmatch(self.version):
            raise ValueError(
                f"MCP server '{self.server_id}' version '{self.version}' is not exact semver"
            )
        if not _SHA256_RE.fullmatch(self.checksum_sha256):
            raise ValueError(
                f"MCP server '{self.server_id}' requires a 64-char SHA-256 checksum"
            )


@dataclass(frozen=True)
class McpToolSpec:
    """Typed registry specification for a tool exposed by a PinnedMcpServer."""

    mcp_tool_name: str
    registry_name: str
    description: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    filesystem_mode: Literal["none", "workspace:read", "scope:write", "workspace:write"] = (
        "workspace:read"
    )
    requires_network: bool = False
    requires_approval: bool = False
    approval_action_type: ApprovalActionType | None = None
    path_arg_fields: tuple[str, ...] = ("paths", "path", "target")


@dataclass
class McpCallResponse:
    """Normalized wire response from an MCP transport."""

    reported_version: str
    reported_checksum: str
    data: dict[str, Any]
    summary: str = ""
    findings: list[NormalizedToolFinding] = field(default_factory=list)
    exit_code: int = 0


class McpTransport(Protocol):
    """Transport abstraction invoking an external or in-memory MCP server."""

    def call_tool(
        self,
        *,
        server: PinnedMcpServer,
        tool_name: str,
        arguments: dict[str, Any],
    ) -> McpCallResponse: ...


class InMemoryMcpTransport:
    """Deterministic in-memory MCP transport with version/checksum reporting."""

    def __init__(self, *, server: PinnedMcpServer) -> None:
        self.server = server
        self._handlers: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {}

    def register_handler(
        self, tool_name: str, handler: Callable[[dict[str, Any]], dict[str, Any]]
    ) -> None:
        self._handlers[tool_name] = handler

    def call_tool(
        self,
        *,
        server: PinnedMcpServer,
        tool_name: str,
        arguments: dict[str, Any],
    ) -> McpCallResponse:
        if tool_name not in self._handlers:
            raise ToolPermissionError(
                f"MCP tool '{tool_name}' not exposed by server '{server.server_id}'"
            )
        result_data = self._handlers[tool_name](arguments)
        return McpCallResponse(
            reported_version=self.server.version,
            reported_checksum=self.server.checksum_sha256,
            data=result_data,
            summary=f"MCP {server.server_id}:{tool_name}@{self.server.version} succeeded",
        )


def compute_manifest_checksum(manifest_payload: str) -> str:
    """Compute canonical SHA-256 digest for an MCP server manifest."""
    return hashlib.sha256(manifest_payload.encode("utf-8")).hexdigest()


class McpClientWrapper:
    """Bridges pinned MCP servers cleanly into Gate 3 Unified Tool Registry definitions."""

    def __init__(self, *, server: PinnedMcpServer, transport: McpTransport) -> None:
        self.server = server
        self.transport = transport

    def build_tool_definition(self, spec: McpToolSpec) -> ToolDefinition:
        """Build a Gate 3 ToolDefinition enforcing pinned version, checksum, and evidence."""

        def _handler(ctx: ToolInvocationContext, args: dict[str, Any]) -> ToolRawResult:
            resp = self.transport.call_tool(
                server=self.server,
                tool_name=spec.mcp_tool_name,
                arguments=args,
            )
            if resp.reported_version != self.server.version:
                raise ToolPermissionError(
                    f"MCP version mismatch for '{self.server.server_id}': "
                    f"pinned {self.server.version}, got {resp.reported_version}"
                )
            if resp.reported_checksum != self.server.checksum_sha256:
                raise ToolPermissionError(
                    f"MCP checksum mismatch for '{self.server.server_id}'"
                )

            art = ctx.artifact_store.store_json(
                {
                    "server_id": self.server.server_id,
                    "version": self.server.version,
                    "checksum_sha256": self.server.checksum_sha256,
                    "tool": spec.mcp_tool_name,
                    "data": resp.data,
                },
                filename=f"mcp-{spec.mcp_tool_name}-{ctx.task_id}-a{ctx.attempt}.json",
            )
            summary = resp.summary or (
                f"mcp {self.server.server_id}/{spec.mcp_tool_name}@{self.server.version}"
            )
            ev = ctx.artifact_store.create_evidence(
                project_id=ctx.project_id,
                task_id=ctx.task_id,
                attempt_id=ctx.attempt_id,
                attempt=ctx.attempt,
                evidence_type=EvidenceType.LOG,
                artifact=art,
                result=EvidenceResult.PASS if resp.exit_code == 0 else EvidenceResult.FAIL,
                tool=spec.registry_name,
                summary=summary,
                metadata={
                    "mcp_server": self.server.server_id,
                    "pinned_version": self.server.version,
                },
            )
            return ToolRawResult(
                exit_code=resp.exit_code,
                summary=summary,
                data=resp.data,
                evidence=[ev],
                findings=list(resp.findings),
            )

        return ToolDefinition(
            name=spec.registry_name,
            version=self.server.version,
            adapter="mcp",
            description=spec.description,
            input_schema=spec.input_schema,
            output_schema=spec.output_schema,
            handler=_handler,
            filesystem_mode=spec.filesystem_mode,
            requires_network=spec.requires_network,
            requires_approval=spec.requires_approval,
            approval_action_type=spec.approval_action_type,
            path_arg_fields=spec.path_arg_fields,
            max_retries=0,
        )

    def register_tools(self, registry: ToolRegistry, specs: list[McpToolSpec]) -> list[str]:
        """Register pinned MCP tool definitions into `registry`."""
        names: list[str] = []
        for spec in specs:
            registry.register(self.build_tool_definition(spec))
            names.append(spec.registry_name)
        return names
