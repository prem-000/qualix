"""Trivy dependency and misconfiguration scan adapter (P4-11)."""

from integrations.trivy_adapter.adapter import TRIVY_TOOL, parse_trivy_json

__all__ = ["TRIVY_TOOL", "parse_trivy_json"]
