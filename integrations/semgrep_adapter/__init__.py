"""Semgrep static analysis adapter (P4-10)."""

from integrations.semgrep_adapter.adapter import SEMGREP_TOOL, parse_semgrep_json

__all__ = ["SEMGREP_TOOL", "parse_semgrep_json"]
