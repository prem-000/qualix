"""Tool Registry adapters (MVP + Post-MVP P4-08..P4-13)."""

from integrations.axe_adapter.adapter import AXE_CORE_TOOL, parse_axe_json
from integrations.common import register_all_tools, register_mvp_tools
from integrations.lighthouse_adapter.adapter import LIGHTHOUSE_TOOL, parse_lighthouse_json
from integrations.mcp_client.wrapper import (
    InMemoryMcpTransport,
    McpClientWrapper,
    McpToolSpec,
    PinnedMcpServer,
)
from integrations.playwright_adapter.adapter import (
    PLAYWRIGHT_TOOL,
    parse_playwright_artifacts,
)
from integrations.pytest_adapter.adapter import PYTEST_TOOL, parse_pytest_junit_xml
from integrations.semgrep_adapter.adapter import SEMGREP_TOOL, parse_semgrep_json
from integrations.storybook_adapter.adapter import STORYBOOK_TOOL, parse_storybook_json
from integrations.trivy_adapter.adapter import TRIVY_TOOL, parse_trivy_json
from integrations.vitest_adapter.adapter import VITEST_TOOL, parse_vitest_json
from integrations.workspace_tools.tools import (
    FS_READ_TOOL,
    PATCH_APPLY_TOOL,
    PATCH_PROPOSE_TOOL,
)

__all__ = [
    "AXE_CORE_TOOL",
    "FS_READ_TOOL",
    "InMemoryMcpTransport",
    "LIGHTHOUSE_TOOL",
    "McpClientWrapper",
    "McpToolSpec",
    "PATCH_APPLY_TOOL",
    "PATCH_PROPOSE_TOOL",
    "PLAYWRIGHT_TOOL",
    "PYTEST_TOOL",
    "PinnedMcpServer",
    "SEMGREP_TOOL",
    "STORYBOOK_TOOL",
    "TRIVY_TOOL",
    "VITEST_TOOL",
    "parse_axe_json",
    "parse_lighthouse_json",
    "parse_playwright_artifacts",
    "parse_pytest_junit_xml",
    "parse_semgrep_json",
    "parse_storybook_json",
    "parse_trivy_json",
    "parse_vitest_json",
    "register_all_tools",
    "register_mvp_tools",
]
