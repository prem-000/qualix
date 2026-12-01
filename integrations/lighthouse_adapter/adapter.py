"""Sandboxed Lighthouse quality and performance audit adapter (P4-12)."""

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
from integrations.common import build_node_artifact_command, dispatch_sandbox_command

_CATEGORY_MAP: dict[str, FindingCategory] = {
    "performance": FindingCategory.PERFORMANCE,
    "accessibility": FindingCategory.ACCESSIBILITY,
    "best-practices": FindingCategory.RUNTIME,
    "seo": FindingCategory.DESIGN,
}

LIGHTHOUSE_INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "target_url": {"type": "string", "minLength": 1, "maxLength": 512},
        "min_score": {"type": "number", "minimum": 0.0, "maximum": 1.0, "default": 0.8},
    },
}

LIGHTHOUSE_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["scores", "failing_categories", "exit_code", "summary"],
    "properties": {
        "scores": {"type": "object"},
        "failing_categories": {"type": "array", "items": {"type": "string"}},
        "exit_code": {"type": ["integer", "null"]},
        "summary": {"type": "string", "minLength": 1},
    },
}


def parse_lighthouse_json(
    raw_json: bytes | str, *, evidence_ref: str, min_score: float = 0.8
) -> tuple[dict[str, float], list[str], list[NormalizedToolFinding]]:
    """Parse Lighthouse LHR JSON into category scores and threshold findings."""
    payload = json.loads(raw_json.decode("utf-8") if isinstance(raw_json, bytes) else raw_json)
    categories = dict(payload.get("categories", {}) or {})
    scores: dict[str, float] = {}
    failing: list[str] = []
    findings: list[NormalizedToolFinding] = []

    for cat_key, cat_data in sorted(categories.items()):
        raw_score = cat_data.get("score")
        if not isinstance(raw_score, int | float):
            continue
        score = float(raw_score)
        scores[cat_key] = round(score, 3)
        if score < min_score:
            failing.append(cat_key)
            findings.append(
                NormalizedToolFinding(
                    tool="lighthouse",
                    severity=Severity.HIGH if score < 0.5 else Severity.MEDIUM,
                    category=_CATEGORY_MAP.get(cat_key, FindingCategory.PERFORMANCE),
                    message=(
                        f"Lighthouse '{cat_key}' score {score:.2f} below threshold {min_score:.2f}"
                    ),
                    rule_id=f"lighthouse::{cat_key}",
                    evidence_ref=evidence_ref,
                    reproducible=True,
                    reproduction_steps=[
                        f"lighthouse {payload.get('finalDisplayedUrl', '')}".strip()
                    ],
                )
            )

    return scores, failing, findings


def _run_lighthouse_in_sandbox(ctx: ToolInvocationContext, args: dict[str, Any]) -> ToolRawResult:
    target = str(args.get("target_url") or "http://127.0.0.1:3000")
    min_score = float(args.get("min_score", 0.8))
    cmd, env_extra = build_node_artifact_command(
        ["lighthouse", target, "--output=json", "--chrome-flags=--headless"],
        report_filename="lighthouse-report.json",
        is_docker=isinstance(ctx.worker.runner, DockerSandboxRunner),
        output_flag="--output-path",
    )
    exec_res = dispatch_sandbox_command(ctx, cmd, env_allowlist=env_extra)
    report_art = exec_res.artifacts.get("lighthouse-report.json")
    log_art = exec_res.artifacts["_execution.log"]
    primary = report_art or log_art

    if report_art is not None:
        raw = ctx.artifact_store.read_bytes(report_art.artifact_ref)
        scores, failing, findings = parse_lighthouse_json(
            raw, evidence_ref=report_art.artifact_ref, min_score=min_score
        )
    else:
        scores = {}
        failing = ["execution"]
        findings = [
            NormalizedToolFinding(
                tool="lighthouse",
                severity=Severity.HIGH,
                category=FindingCategory.PERFORMANCE,
                message=f"Lighthouse did not produce JSON report (exit_code={exec_res.exit_code})",
                rule_id="lighthouse::execution_error",
                evidence_ref=log_art.artifact_ref,
                reproducible=True,
            )
        ]

    ok = exec_res.status == "completed" and not failing and not findings
    summary = (
        f"lighthouse: {len(scores)} category score(s), "
        f"{len(failing)} below {min_score:.2f}"
    )
    evidence = ctx.artifact_store.create_evidence(
        project_id=ctx.project_id,
        task_id=ctx.task_id,
        attempt_id=ctx.attempt_id,
        attempt=ctx.attempt,
        evidence_type=EvidenceType.MEASUREMENT,
        artifact=primary,
        result=EvidenceResult.PASS if ok else EvidenceResult.FAIL,
        tool="lighthouse",
        summary=summary,
        metadata={"exit_code": exec_res.exit_code, "scores": scores, "min_score": min_score},
    )
    return ToolRawResult(
        exit_code=exec_res.exit_code,
        summary=summary,
        data={
            "scores": scores,
            "failing_categories": failing,
            "exit_code": exec_res.exit_code,
            "summary": summary,
        },
        evidence=[evidence],
        findings=findings,
        error_code="timeout" if exec_res.status == "timed_out" else None,
    )


LIGHTHOUSE_TOOL = ToolDefinition(
    name="audit.lighthouse",
    version="1.0.0",
    adapter="cli",
    description="Run Lighthouse web performance and quality audit in sandbox",
    input_schema=LIGHTHOUSE_INPUT_SCHEMA,
    output_schema=LIGHTHOUSE_OUTPUT_SCHEMA,
    handler=_run_lighthouse_in_sandbox,
    filesystem_mode="workspace:read",
    requires_approval=False,
    max_retries=0,
)
