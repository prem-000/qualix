"""Runtime Behaviour Agent (P4-23): validates runtime UI and console journeys via Playwright."""

from __future__ import annotations

from typing import Any

from agents.base import AgentRuntimeContext, BaseAgent
from core.contracts import (
    AgentError,
    AgentIdentifier,
    AgentInput,
    AgentOutput,
    EvidenceAttachment,
    HandoffRequest,
)
from core.contracts.helpers import AgentStatus


class RuntimeBehaviourAgent(BaseAgent):
    """Executes Playwright journeys in the sandbox and captures screenshots/traces/logs."""

    agent_id = AgentIdentifier.RUNTIME_BEHAVIOUR

    def _execute(self, agent_input: AgentInput, ctx: AgentRuntimeContext) -> AgentOutput:
        if "browser.playwright" not in agent_input.allowed_tools:
            return AgentOutput(
                project_id=ctx.project_id,
                task_id=agent_input.task_id,
                attempt=agent_input.attempt,
                attempt_id=ctx.attempt_id,
                agent=self.agent_id,
                status=AgentStatus.BLOCKED.value,
                summary="browser.playwright is not permitted by allowed_tools",
                changes=[],
                findings=[],
                evidence=[],
                claims=[],
                error=AgentError(
                    code="no_runtime_tool_allowed",
                    message="RuntimeBehaviourAgent requires browser.playwright in allowed_tools",
                    retryable=False,
                ),
            )

        args: dict[str, Any] = {}
        if ctx.extras.get("e2e_paths"):
            args["paths"] = [str(p) for p in ctx.extras["e2e_paths"]]
        if ctx.extras.get("target_url"):
            args["target_url"] = str(ctx.extras["target_url"])

        res = self.invoke_tool(
            tool_name="browser.playwright",
            arguments=args,
            agent_input=agent_input,
            ctx=ctx,
        )
        evidences = [
            EvidenceAttachment(
                type=ev.type,
                ref=ev.artifact_ref,
                result=ev.result,
                tool=ev.tool,
                summary=ev.summary,
            )
            for ev in res.evidence
        ]

        if res.status == "error" and res.data.get("exit_code") is None:
            return AgentOutput(
                project_id=ctx.project_id,
                task_id=agent_input.task_id,
                attempt=agent_input.attempt,
                attempt_id=ctx.attempt_id,
                agent=self.agent_id,
                status=AgentStatus.TIMED_OUT.value,
                summary=res.summary,
                changes=[],
                findings=res.findings,
                evidence=evidences,
                claims=["Runtime browser validation timed out"],
                error=AgentError(
                    code="runtime_check_timeout",
                    message="Playwright sandbox execution timed out",
                    retryable=True,
                ),
            )

        return AgentOutput(
            project_id=ctx.project_id,
            task_id=agent_input.task_id,
            attempt=agent_input.attempt,
            attempt_id=ctx.attempt_id,
            agent=self.agent_id,
            status=AgentStatus.COMPLETED_UNVERIFIED.value,
            summary=res.summary,
            changes=[],
            findings=res.findings,
            evidence=evidences,
            claims=[f"Runtime check completed with {len(res.findings)} finding(s) (unverified)"],
            handoff_requests=[
                HandoffRequest(
                    target_agent=AgentIdentifier.EVIDENCE_AUDITOR,
                    reason="Runtime browser evidence captured for independent audit",
                    context_refs=[e.ref for e in evidences],
                )
            ],
        )
