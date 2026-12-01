"""Sandboxed Semgrep CLI adapter returning normalized findings (P4-10)."""

from __future__ import annotations

import json
import sys
from typing import Any

from core.contracts import (
    EvidenceResult,
    EvidenceType,
    FindingCategory,
    NormalizedToolFinding,
    Severity,
)
from core.tool_registry import ToolDefinition, ToolInvocationContext, ToolRawResult
from infrastructure.sandbox import DockerSandboxRunner
from integrations.common import dispatch_sandbox_command, map_severity, normalize_optional_path

SEMGREP_INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "paths": {"type": "array", "items": {"type": "string", "minLength": 1}, "default": []},
        "ruleset": {"type": "string", "minLength": 1, "maxLength": 128, "default": "auto"},
    },
}

SEMGREP_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["findings_count", "errors_count", "exit_code", "summary"],
    "properties": {
        "findings_count": {"type": "integer", "minimum": 0},
        "errors_count": {"type": "integer", "minimum": 0},
        "exit_code": {"type": ["integer", "null"]},
        "summary": {"type": "string", "minLength": 1},
    },
}


def parse_semgrep_json(
    raw_json: bytes | str, *, evidence_ref: str
) -> tuple[dict[str, int], list[NormalizedToolFinding]]:
    """Parse Semgrep JSON output into summary counts and NormalizedToolFindings."""
    payload = json.loads(raw_json.decode("utf-8") if isinstance(raw_json, bytes) else raw_json)
    results = list(payload.get("results", []))
    errors = list(payload.get("errors", []))
    findings: list[NormalizedToolFinding] = []

    for item in results:
        extra = item.get("extra", {}) or {}
        meta = extra.get("metadata", {}) or {}
        raw_cat = str(meta.get("category", "security")).lower()
        category = (
            FindingCategory.COMPLIANCE
            if raw_cat == "compliance"
            else FindingCategory.ARCHITECTURE
            if raw_cat in {"maintainability", "architecture"}
            else FindingCategory.SECURITY
        )
        start = item.get("start", {}) or {}
        end = item.get("end", {}) or {}
        rel_file = normalize_optional_path(item.get("path"))
        check_id = str(item.get("check_id", "semgrep::rule"))[:256]
        fix_text = extra.get("fix")
        findings.append(
            NormalizedToolFinding(
                tool="semgrep",
                severity=map_severity(extra.get("severity"), default=Severity.MEDIUM),
                category=category,
                message=str(extra.get("message") or f"Semgrep matched rule {check_id}")[:4000],
                rule_id=check_id,
                file=rel_file,
                line=start.get("line") if isinstance(start.get("line"), int) else None,
                column=start.get("col") if isinstance(start.get("col"), int) else None,
                end_line=end.get("line") if isinstance(end.get("line"), int) else None,
                end_column=end.get("col") if isinstance(end.get("col"), int) else None,
                evidence_ref=evidence_ref,
                reproducible=True,
                reproduction_steps=[f"semgrep scan --json {rel_file or '.'}".strip()],
                proposed_fix=(
                    str(fix_text)[:4000] if isinstance(fix_text, str) and fix_text else None
                ),
            )
        )

    counts = {"findings_count": len(findings), "errors_count": len(errors)}
    return counts, findings


def _run_semgrep_in_sandbox(ctx: ToolInvocationContext, args: dict[str, Any]) -> ToolRawResult:
    paths = [str(p) for p in args.get("paths", [])] or ["."]
    ruleset = str(args.get("ruleset", "auto"))
    if any(bad in ruleset for bad in (";", "&&", "|", "`", "$(")):
        raise ValueError(f"Disallowed shell metacharacter in ruleset: {ruleset!r}")

    runner_py = (
        "import os, subprocess, sys; "
        "art = os.environ.get('QAG_SANDBOX_ARTIFACTS', '/artifacts'); "
        "out = os.path.join(art, 'semgrep.json'); "
        "cmd = ['semgrep', 'scan', '--json', '--config', sys.argv[1], '--output', out, "
        "*sys.argv[2:]]; "
        "raise SystemExit(subprocess.call(cmd))"
    )
    py_exe = "python3" if isinstance(ctx.worker.runner, DockerSandboxRunner) else sys.executable
    exec_res = dispatch_sandbox_command(ctx, [py_exe, "-c", runner_py, ruleset, *paths])

    report_art = exec_res.artifacts.get("semgrep.json")
    log_art = exec_res.artifacts["_execution.log"]
    primary = report_art or log_art

    if report_art is not None:
        raw = ctx.artifact_store.read_bytes(report_art.artifact_ref)
        counts, findings = parse_semgrep_json(raw, evidence_ref=report_art.artifact_ref)
    else:
        counts = {"findings_count": 0, "errors_count": 1}
        findings = [
            NormalizedToolFinding(
                tool="semgrep",
                severity=Severity.HIGH,
                category=FindingCategory.SECURITY,
                message=f"Semgrep did not produce JSON report (exit_code={exec_res.exit_code})",
                rule_id="semgrep::execution_error",
                evidence_ref=log_art.artifact_ref,
                reproducible=True,
            )
        ]

    ok = (
        exec_res.status == "completed"
        and exec_res.exit_code in (0, 1)
        and counts["errors_count"] == 0
    )
    if ok and counts["findings_count"] > 0:
        ev_res = EvidenceResult.FAIL
    elif ok:
        ev_res = EvidenceResult.PASS
    else:
        ev_res = EvidenceResult.ERROR

    summary = (
        f"semgrep: {counts['findings_count']} finding(s), "
        f"{counts['errors_count']} scan error(s)"
    )
    evidence = ctx.artifact_store.create_evidence(
        project_id=ctx.project_id,
        task_id=ctx.task_id,
        attempt_id=ctx.attempt_id,
        attempt=ctx.attempt,
        evidence_type=EvidenceType.SECURITY_SCAN,
        artifact=primary,
        result=ev_res,
        tool="semgrep",
        summary=summary,
        metadata={"exit_code": exec_res.exit_code, "ruleset": ruleset, **counts},
    )
    return ToolRawResult(
        exit_code=exec_res.exit_code,
        summary=summary,
        data={**counts, "exit_code": exec_res.exit_code, "summary": summary},
        evidence=[evidence],
        findings=findings,
        error_code="timeout" if exec_res.status == "timed_out" else None,
    )


SEMGREP_TOOL = ToolDefinition(
    name="scan.semgrep",
    version="1.0.0",
    adapter="cli",
    description="Run Semgrep static analysis inside the sandbox and return normalized findings",
    input_schema=SEMGREP_INPUT_SCHEMA,
    output_schema=SEMGREP_OUTPUT_SCHEMA,
    handler=_run_semgrep_in_sandbox,
    filesystem_mode="workspace:read",
    requires_approval=False,
    path_arg_fields=("paths",),
    max_retries=0,
)
