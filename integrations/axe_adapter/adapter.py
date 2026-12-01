"""Sandboxed axe-core accessibility audit adapter (P4-12)."""

from __future__ import annotations

import json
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
from integrations.common import (
    build_node_artifact_command,
    dispatch_sandbox_command,
    map_severity,
)

AXE_INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "target_url": {"type": "string", "minLength": 1, "maxLength": 512},
        "paths": {"type": "array", "items": {"type": "string", "minLength": 1}, "default": []},
    },
}

AXE_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["violations_count", "passes_count", "exit_code", "summary"],
    "properties": {
        "violations_count": {"type": "integer", "minimum": 0},
        "passes_count": {"type": "integer", "minimum": 0},
        "exit_code": {"type": ["integer", "null"]},
        "summary": {"type": "string", "minLength": 1},
    },
}


def parse_axe_json(
    raw_json: bytes | str, *, evidence_ref: str
) -> tuple[dict[str, int], list[NormalizedToolFinding]]:
    """Parse axe-core JSON output into violation/pass counts and NormalizedToolFindings."""
    payload = json.loads(raw_json.decode("utf-8") if isinstance(raw_json, bytes) else raw_json)
    reports = payload if isinstance(payload, list) else [payload]
    findings: list[NormalizedToolFinding] = []
    violations_count = 0
    passes_count = 0

    for rep in reports:
        passes_count += len(rep.get("passes", []) or [])
        for viol in list(rep.get("violations", []) or []):
            violations_count += 1
            rule_id = str(viol.get("id", "axe::violation"))[:256]
            help_text = str(viol.get("help") or viol.get("description") or rule_id)
            nodes = list(viol.get("nodes", []) or [])
            selector = (nodes[0].get("target", ["document"])[0]) if nodes else "document"
            findings.append(
                NormalizedToolFinding(
                    tool="axe-core",
                    severity=map_severity(viol.get("impact"), default=Severity.HIGH),
                    category=FindingCategory.ACCESSIBILITY,
                    message=f"{help_text} (selector: {selector})"[:4000],
                    rule_id=rule_id,
                    evidence_ref=evidence_ref,
                    reproducible=True,
                    reproduction_steps=[f"Run axe-core check on {rep.get('url', 'target page')}"],
                    proposed_fix=(
                        str(viol.get("helpUrl")) if viol.get("helpUrl") else None
                    ),
                )
            )

    return {"violations_count": violations_count, "passes_count": passes_count}, findings


def _run_axe_in_sandbox(ctx: ToolInvocationContext, args: dict[str, Any]) -> ToolRawResult:
    target = str(args.get("target_url") or "http://127.0.0.1:3000")
    cmd, env_extra = build_node_artifact_command(
        ["@axe-core/cli", target, "--save"],
        report_filename="axe-report.json",
        is_docker=isinstance(ctx.worker.runner, DockerSandboxRunner),
        output_env_var="QAG_AXE_OUTPUT",
    )
    exec_res = dispatch_sandbox_command(ctx, cmd, env_allowlist=env_extra)
    report_art = exec_res.artifacts.get("axe-report.json")
    log_art = exec_res.artifacts["_execution.log"]
    primary = report_art or log_art

    if report_art is not None:
        raw = ctx.artifact_store.read_bytes(report_art.artifact_ref)
        counts, findings = parse_axe_json(raw, evidence_ref=report_art.artifact_ref)
    else:
        counts = {"violations_count": 0, "passes_count": 0}
        findings = [
            NormalizedToolFinding(
                tool="axe-core",
                severity=Severity.HIGH,
                category=FindingCategory.ACCESSIBILITY,
                message=f"axe-core did not produce JSON report (exit_code={exec_res.exit_code})",
                rule_id="axe-core::execution_error",
                evidence_ref=log_art.artifact_ref,
                reproducible=True,
            )
        ]

    ok = (
        exec_res.status == "completed"
        and counts["violations_count"] == 0
        and not findings
    )
    summary = (
        f"axe-core: {counts['violations_count']} violation(s), "
        f"{counts['passes_count']} passing rule(s)"
    )
    evidence = ctx.artifact_store.create_evidence(
        project_id=ctx.project_id,
        task_id=ctx.task_id,
        attempt_id=ctx.attempt_id,
        attempt=ctx.attempt,
        evidence_type=EvidenceType.ACCESSIBILITY_AUDIT,
        artifact=primary,
        result=EvidenceResult.PASS if ok else EvidenceResult.FAIL,
        tool="axe-core",
        summary=summary,
        metadata={"exit_code": exec_res.exit_code, **counts},
    )
    return ToolRawResult(
        exit_code=exec_res.exit_code,
        summary=summary,
        data={**counts, "exit_code": exec_res.exit_code, "summary": summary},
        evidence=[evidence],
        findings=findings,
        error_code="timeout" if exec_res.status == "timed_out" else None,
    )


AXE_CORE_TOOL = ToolDefinition(
    name="audit.axe_core",
    version="1.0.0",
    adapter="cli",
    description="Run axe-core WCAG accessibility audit inside sandbox",
    input_schema=AXE_INPUT_SCHEMA,
    output_schema=AXE_OUTPUT_SCHEMA,
    handler=_run_axe_in_sandbox,
    filesystem_mode="workspace:read",
    requires_approval=False,
    path_arg_fields=("paths",),
    max_retries=0,
)
