"""Shared helpers and registration for MVP and Post-MVP Unified Tool Registry adapters."""

from __future__ import annotations

import posixpath
import sys

from core.contracts import AgentIdentifier, Severity
from core.contracts.scope import normalize_relative_path
from core.execution_worker import ExecutionJob, ExecutionResult
from core.tool_registry import ToolInvocationContext, ToolRegistry

_SEVERITY_ALIASES: dict[str, Severity] = {
    "critical": Severity.CRITICAL,
    "error": Severity.HIGH,
    "serious": Severity.HIGH,
    "high": Severity.HIGH,
    "warning": Severity.MEDIUM,
    "moderate": Severity.MEDIUM,
    "medium": Severity.MEDIUM,
    "minor": Severity.LOW,
    "low": Severity.LOW,
    "info": Severity.INFO,
    "note": Severity.INFO,
    "unknown": Severity.LOW,
}


def map_severity(raw: str | None, *, default: Severity = Severity.MEDIUM) -> Severity:
    """Normalize tool-specific severity or impact labels onto Severity."""
    if not raw:
        return default
    return _SEVERITY_ALIASES.get(raw.strip().lower(), default)


def normalize_optional_path(raw: str | None) -> str | None:
    """Return workspace-relative path if valid, otherwise None."""
    if not raw or not isinstance(raw, str):
        return None
    try:
        return normalize_relative_path(raw)
    except ValueError:
        return None


def sandbox_python_executable() -> str:
    """Use the active Python interpreter locally or `python3` inside Docker containers."""
    return sys.executable


def build_node_artifact_command(
    npx_args: list[str],
    *,
    report_filename: str,
    is_docker: bool,
    output_flag: str | None = None,
    output_env_var: str | None = None,
) -> tuple[list[str], dict[str, str]]:
    """Build sandbox CLI command resolving QAG_SANDBOX_ARTIFACTS across Docker and local."""
    if is_docker:
        art_file = posixpath.join("/artifacts", report_filename)
        env: dict[str, str] = {}
        full_args = list(npx_args)
        if output_flag is not None:
            full_args.append(f"{output_flag}={art_file}")
        if output_env_var is not None:
            env[output_env_var] = art_file
        return ["npx", "--no-install", *full_args], env

    flag_js = (
        f"const outArg = `${{{output_flag!r}}}=${{outFile}}`; args.push(outArg);"
        if output_flag is not None
        else ""
    )
    env_js = (
        f"env[{output_env_var!r}] = outFile;"
        if output_env_var is not None
        else ""
    )
    runner_js = (
        "const { spawnSync } = require('node:child_process');"
        "const path = require('node:path');"
        "const art = process.env.QAG_SANDBOX_ARTIFACTS || '/artifacts';"
        f"const outFile = path.join(art, {report_filename!r});"
        "const env = { ...process.env };"
        f"{env_js}"
        "const args = ['--no-install', ...process.argv.slice(1)];"
        f"{flag_js}"
        "const r = spawnSync(process.platform === 'win32' ? 'npx.cmd' : 'npx', args, "
        "{ stdio: 'inherit', env, shell: process.platform === 'win32' });"
        "process.exit(r.status === null ? 1 : r.status);"
    )
    return ["node", "-e", runner_js, *npx_args], {}


def dispatch_sandbox_command(
    ctx: ToolInvocationContext,
    command: list[str],
    *,
    env_allowlist: dict[str, str] | None = None,
) -> ExecutionResult:
    """Create and execute an ExecutionJob on the configured ExecutionWorker."""
    raw_agent = ctx.agent_input.agent
    if isinstance(raw_agent, AgentIdentifier):
        agent_name = raw_agent.value
    elif isinstance(raw_agent, str) and raw_agent:
        agent_name = raw_agent
    else:
        agent_name = "system"
    job = ExecutionJob(
        project_id=ctx.project_id,
        task_id=ctx.task_id,
        attempt=ctx.attempt,
        attempt_id=ctx.attempt_id,
        agent=agent_name,
        command=command,
        workspace_dir=ctx.workspace_dir,
        scope=list(ctx.agent_input.scope),
        permissions=ctx.agent_input.permissions,
        limits=ctx.agent_input.limits,
        network_approved=ctx.agent_input.permissions.network,
        env_allowlist=env_allowlist or {},
    )
    return ctx.worker.run_job(job)


def register_mvp_tools(registry: ToolRegistry) -> ToolRegistry:
    """Register all Phase 4 MVP tools in `registry`."""
    from integrations.playwright_adapter.adapter import PLAYWRIGHT_TOOL
    from integrations.pytest_adapter.adapter import PYTEST_TOOL
    from integrations.vitest_adapter.adapter import VITEST_TOOL
    from integrations.workspace_tools.tools import (
        FS_READ_TOOL,
        PATCH_APPLY_TOOL,
        PATCH_PROPOSE_TOOL,
    )

    for tool in (
        FS_READ_TOOL,
        PATCH_PROPOSE_TOOL,
        PATCH_APPLY_TOOL,
        PYTEST_TOOL,
        VITEST_TOOL,
        PLAYWRIGHT_TOOL,
    ):
        registry.register(tool)
    return registry


def register_all_tools(registry: ToolRegistry) -> ToolRegistry:
    """Register both MVP and Post-MVP Phase 4 tools in `registry`."""
    register_mvp_tools(registry)
    from integrations.axe_adapter.adapter import AXE_CORE_TOOL
    from integrations.lighthouse_adapter.adapter import LIGHTHOUSE_TOOL
    from integrations.semgrep_adapter.adapter import SEMGREP_TOOL
    from integrations.storybook_adapter.adapter import STORYBOOK_TOOL
    from integrations.trivy_adapter.adapter import TRIVY_TOOL

    for tool in (
        SEMGREP_TOOL,
        TRIVY_TOOL,
        AXE_CORE_TOOL,
        STORYBOOK_TOOL,
        LIGHTHOUSE_TOOL,
    ):
        registry.register(tool)
    return registry
