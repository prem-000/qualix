"""Security Agent (P4-22): coordinates Semgrep/Trivy scans and triages findings."""

from __future__ import annotations

from agents.base import AgentRuntimeContext, BaseAgent
from core.contracts import (
    AgentError,
    AgentIdentifier,
    AgentInput,
    AgentOutput,
    EvidenceAttachment,
    HandoffRequest,
    NormalizedToolFinding,
    Severity,
)
from core.contracts.helpers import AgentStatus


class SecurityAgent(BaseAgent):
    """Runs sandboxed Semgrep and Trivy security scans via ToolRegistry and triages findings."""

    agent_id = AgentIdentifier.SECURITY

    def _execute(self, agent_input: AgentInput, ctx: AgentRuntimeContext) -> AgentOutput:
        selected = [
            t for t in ("scan.semgrep", "scan.trivy") if t in agent_input.allowed_tools
        ]
        if not selected:
            return AgentOutput(
                project_id=ctx.project_id,
                task_id=agent_input.task_id,
                attempt=agent_input.attempt,
                attempt_id=ctx.attempt_id,
                agent=self.agent_id,
                status=AgentStatus.BLOCKED.value,
                summary="No allowed security scanner tool (scan.semgrep / scan.trivy)",
                changes=[],
                findings=[],
                evidence=[],
                claims=[],
                error=AgentError(
                    code="no_security_tool_allowed",
                    message="allowed_tools does not permit scan.semgrep or scan.trivy",
                    retryable=False,
                ),
            )

        evidences: list[EvidenceAttachment] = []
        raw_findings: list[NormalizedToolFinding] = []
        scan_paths = [str(p) for p in list(ctx.extras.get("scan_paths", []))]
        timed_out = False

        for tool_name in selected:
            args = {"paths": scan_paths} if scan_paths else {}
            res = self.invoke_tool(
                tool_name=tool_name,
                arguments=args,
                agent_input=agent_input,
                ctx=ctx,
            )
            raw_findings.extend(res.findings)
            for ev in res.evidence:
                evidences.append(
                    EvidenceAttachment(
                        type=ev.type,
                        ref=ev.artifact_ref,
                        result=ev.result,
                        tool=ev.tool,
                        summary=ev.summary,
                    )
                )
            if res.status == "error" and res.data.get("exit_code") is None:
                timed_out = True

        if timed_out:
            return AgentOutput(
                project_id=ctx.project_id,
                task_id=agent_input.task_id,
                attempt=agent_input.attempt,
                attempt_id=ctx.attempt_id,
                agent=self.agent_id,
                status=AgentStatus.TIMED_OUT.value,
                summary="Security scan timed out; partial evidence preserved",
                changes=[],
                findings=raw_findings,
                evidence=evidences,
                claims=["Security scan timed out"],
                error=AgentError(
                    code="security_scan_timeout",
                    message="Sandbox security scan timed out",
                    retryable=True,
                ),
            )

        deduped: list[NormalizedToolFinding] = []
        seen_keys: set[tuple[str, str | None, str | None, int | None]] = set()
        for f in raw_findings:
            key = (f.tool, f.rule_id, f.file, f.line)
            if key not in seen_keys:
                seen_keys.add(key)
                deduped.append(f)

        high_or_crit = sum(
            1 for f in deduped if f.severity in (Severity.CRITICAL, Severity.HIGH)
        )
        handoff_target = (
            AgentIdentifier.IMPLEMENTATION
            if high_or_crit > 0
            else AgentIdentifier.EVIDENCE_AUDITOR
        )
        handoff_reason = (
            f"Security triage found {high_or_crit} high/critical issue(s) requiring patch"
            if high_or_crit > 0
            else "Security scans completed; submit evidence for independent verification"
        )
        return AgentOutput(
            project_id=ctx.project_id,
            task_id=agent_input.task_id,
            attempt=agent_input.attempt,
            attempt_id=ctx.attempt_id,
            agent=self.agent_id,
            status=AgentStatus.COMPLETED_UNVERIFIED.value,
            summary=(
                f"security: ran {', '.join(selected)}; "
                f"{len(deduped)} triaged finding(s) ({high_or_crit} high/critical)"
            ),
            changes=[],
            findings=deduped,
            evidence=evidences,
            claims=[f"Triaged {len(deduped)} security finding(s) from sandboxed scanners"],
            handoff_requests=[
                HandoffRequest(
                    target_agent=handoff_target,
                    reason=handoff_reason,
                    context_refs=[e.ref for e in evidences],
                )
            ],
        )
