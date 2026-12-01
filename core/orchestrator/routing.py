"""Centralized, capability-aware Model & Agent Routing Engine (M6)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.contracts import (
    Actor,
    ActorKind,
    AgentIdentifier,
    TaskStatus,
)
from core.decision_engine.dependency_graph import are_dependencies_verified
from core.decision_engine.scope_overlap import scopes_overlap
from core.model_router.provider import _GEMINI_PRICING_PER_1M
from core.project_state.event_log import new_id
from core.project_state.manager import ProjectStateManager
from core.project_state.models import (
    AgentSessionORM,
    AuditLogORM,
    DecisionORM,
    ModelUsageLogORM,
    ProjectORM,
    TaskDependencyORM,
    TaskORM,
)
from core.task_scheduler.scheduler import (
    _DEFAULT_TOOLS_BY_AGENT,
    _READ_ONLY_AGENTS,
    resolve_agent_identifier,
)

TaskType = Literal[
    "security",
    "testing",
    "architecture",
    "implementation",
    "requirements",
    "runtime",
    "design",
    "change_analysis",
]


@dataclass(frozen=True)
class ModelCapability:
    provider: str
    model_id: str
    host_compatibility: Literal["server_api", "vscode_lm"]
    available: bool
    unavailable_reason: str | None
    requires_consent: bool
    consent_granted: bool
    max_input_tokens: int | None
    cost_per_1m_in_out: tuple[float, float] | None
    historical_success_rate: float | None
    historical_avg_latency_ms: float | None
    sample_count: int


@dataclass(frozen=True)
class AgentCapability:
    agent_id: str
    kind: Literal["internal_specialist", "external_session"]
    environment: str
    available: bool
    supported_tools: list[str]
    read_only: bool
    leased_scope: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class TaskClassification:
    task_id: str
    task_type: TaskType
    complexity: Literal["low", "medium", "high"]
    risk_level: Literal["low", "medium", "high"]
    requires_write: bool
    requires_model: bool
    required_tools: list[str]
    confidence: float
    reasons: list[str]


@dataclass(frozen=True)
class RoutingCandidate:
    agent_id: str
    agent_kind: str
    provider: str | None
    model_id: str | None
    tools: list[str]
    score: float
    reasons: list[str]


@dataclass(frozen=True)
class RejectedCandidate:
    candidate: str
    reason: str


@dataclass(frozen=True)
class RoutingDecisionResult:
    decision_id: str
    project_id: str
    task_id: str
    classification: TaskClassification
    primary: RoutingCandidate
    fallback: RoutingCandidate | None
    rejected: list[RejectedCandidate]
    requires_human_approval: bool
    rationale: str


def _historical_model_stats(
    session: Session, provider: str, model_id: str
) -> tuple[float | None, float | None, int]:
    rows = list(
        session.execute(
            select(ModelUsageLogORM).where(
                ModelUsageLogORM.provider == provider,
                ModelUsageLogORM.model == model_id,
            )
        ).scalars()
    )
    if not rows:
        return None, None, 0
    ok = sum(1 for r in rows if r.success)
    avg_lat = sum(r.latency_ms for r in rows) / len(rows)
    return round(ok / len(rows), 3), round(avg_lat, 1), len(rows)


def build_capability_registry(
    session: Session, project: ProjectORM
) -> tuple[list[ModelCapability], list[AgentCapability]]:
    """Build real capability snapshot from env, project settings, ModelUsageLogORM, and AgentSessionORM."""
    settings = dict(project.settings_json or {})
    consent_granted = bool(settings.get("model_consent_granted", False))
    has_gemini_key = bool(
        os.environ.get("MODEL_API_KEY") or os.environ.get("GEMINI_API_KEY")
    )

    models: list[ModelCapability] = []
    for model_id, pricing in _GEMINI_PRICING_PER_1M.items():
        sr, lat, cnt = _historical_model_stats(session, "gemini", model_id)
        avail = has_gemini_key and consent_granted
        reason = None
        if not consent_granted:
            reason = "Project setting model_consent_granted is false."
        elif not has_gemini_key:
            reason = "Server-side Gemini API key is not configured."
        models.append(
            ModelCapability(
                provider="gemini",
                model_id=model_id,
                host_compatibility="server_api",
                available=avail,
                unavailable_reason=reason,
                requires_consent=True,
                consent_granted=consent_granted,
                max_input_tokens=None,
                cost_per_1m_in_out=pricing,
                historical_success_rate=sr,
                historical_avg_latency_ms=lat,
                sample_count=cnt,
            )
        )

    # Discover reported VS Code IDE models from active/recent sessions or audit logs
    sessions = list(
        session.execute(
            select(AgentSessionORM).where(
                AgentSessionORM.project_id == project.id,
                AgentSessionORM.status.in_(("active", "idle")),
            )
        ).scalars()
    )
    seen_ide_models: set[tuple[str, str]] = set()
    for sess in sessions:
        caps = (sess.metadata_json or {}).get("ide_capabilities")
        if isinstance(caps, dict) and caps.get("available"):
            for m in caps.get("models", []):
                if not isinstance(m, dict):
                    continue
                vendor = str(m.get("vendor", "vscode_lm"))
                mid = str(m.get("id", ""))
                if not mid or (vendor, mid) in seen_ide_models:
                    continue
                seen_ide_models.add((vendor, mid))
                sr, lat, cnt = _historical_model_stats(session, vendor, mid)
                models.append(
                    ModelCapability(
                        provider=vendor,
                        model_id=mid,
                        host_compatibility="vscode_lm",
                        available=True,
                        unavailable_reason=None,
                        requires_consent=bool(m.get("requires_user_consent", True)),
                        consent_granted=True,
                        max_input_tokens=int(m["max_input_tokens"])
                        if isinstance(m.get("max_input_tokens"), int)
                        else None,
                        cost_per_1m_in_out=None,
                        historical_success_rate=sr,
                        historical_avg_latency_ms=lat,
                        sample_count=cnt,
                    )
                )

    agents: list[AgentCapability] = []
    for agent_enum, tools in _DEFAULT_TOOLS_BY_AGENT.items():
        agents.append(
            AgentCapability(
                agent_id=agent_enum.value,
                kind="internal_specialist",
                environment="qag_sandbox",
                available=True,
                supported_tools=list(tools),
                read_only=agent_enum in _READ_ONLY_AGENTS,
            )
        )

    for sess in sessions:
        agents.append(
            AgentCapability(
                agent_id=f"session:{sess.id}",
                kind="external_session",
                environment=sess.environment,
                available=(sess.current_task_id is None),
                supported_tools=["mcp.qag_bridge"],
                read_only=False,
                leased_scope=list(sess.leased_scope_json or []),
            )
        )

    return models, agents


def classify_task(task: TaskORM, deps_count: int = 0) -> TaskClassification:
    """Classify a task deterministically from its metadata, scope, and criteria."""
    text = f"{task.name} {task.description or ''} {' '.join(task.acceptance_criteria_json or [])}".lower()
    reasons: list[str] = []

    task_type: TaskType = "implementation"
    if "security" in text or "auth" in text or "vuln" in text or task.owner == "security":
        task_type = "security"
        reasons.append("Security/auth keywords or security owner detected.")
    elif "test" in text or "pytest" in text or "vitest" in text or task.owner == "testing":
        task_type = "testing"
        reasons.append("Testing keywords or testing owner detected.")
    elif "architect" in text or task.owner == "architecture":
        task_type = "architecture"
        reasons.append("Architecture keywords or owner detected.")
    elif "requirement" in text or task.owner == "requirement_traceability":
        task_type = "requirements"
        reasons.append("Requirements traceability focus.")
    elif "playwright" in text or "runtime" in text or task.owner == "runtime_behaviour":
        task_type = "runtime"
        reasons.append("Runtime behaviour focus.")
    elif "design" in text or "ui" in text or "accessibility" in text:
        task_type = "design"
        reasons.append("UI/design/accessibility focus.")
    elif "diff" in text or "change" in text or task.owner == "change_intelligence":
        task_type = "change_analysis"
        reasons.append("Change intelligence focus.")
    else:
        reasons.append("Defaulted to implementation based on task metadata.")

    scope_len = len(list(task.scope_json or []))
    criteria_len = len(list(task.acceptance_criteria_json or []))
    if scope_len > 5 or criteria_len > 4 or deps_count >= 2:
        complexity: Literal["low", "medium", "high"] = "high"
    elif scope_len > 2 or criteria_len > 2 or deps_count == 1:
        complexity = "medium"
    else:
        complexity = "low"

    sensitive_kw = any(k in text for k in ("security", "auth", "token", "secret", "migration", "database"))
    if task.priority == "critical" or (task.priority == "high" and sensitive_kw):
        risk_level: Literal["low", "medium", "high"] = "high"
        reasons.append("High risk due to priority/security sensitivity.")
    elif task.priority == "high" or sensitive_kw:
        risk_level = "medium"
    else:
        risk_level = "low"

    resolved = resolve_agent_identifier(task.owner)
    requires_write = resolved not in _READ_ONLY_AGENTS and task_type == "implementation"
    required_tools = list(_DEFAULT_TOOLS_BY_AGENT.get(resolved, ["fs.read"]))
    requires_model = task_type in ("implementation", "architecture", "requirements")

    return TaskClassification(
        task_id=task.id,
        task_type=task_type,
        complexity=complexity,
        risk_level=risk_level,
        requires_write=requires_write,
        requires_model=requires_model,
        required_tools=required_tools,
        confidence=0.85,
        reasons=reasons,
    )


_TYPE_TO_AGENT: dict[TaskType, AgentIdentifier] = {
    "security": AgentIdentifier.SECURITY,
    "testing": AgentIdentifier.TESTING,
    "architecture": AgentIdentifier.ARCHITECTURE,
    "implementation": AgentIdentifier.IMPLEMENTATION,
    "requirements": AgentIdentifier.REQUIREMENT_TRACEABILITY,
    "runtime": AgentIdentifier.RUNTIME_BEHAVIOUR,
    "design": AgentIdentifier.DESIGN_INTELLIGENCE_SUPERVISOR,
    "change_analysis": AgentIdentifier.CHANGE_INTELLIGENCE,
}


class CapabilityRouter:
    """Deterministic, policy-controlled router selecting agent, model, and tools."""

    def __init__(self, state_manager: ProjectStateManager | None = None) -> None:
        self.state_manager = state_manager or ProjectStateManager()

    def route_task(
        self,
        session: Session,
        *,
        project_id: str,
        task_id: str,
        actor: Actor | None = None,
    ) -> RoutingDecisionResult:
        project = self.state_manager.get_project(session, project_id)
        task = self.state_manager.get_task(session, project_id, task_id)
        deps = list(
            session.execute(
                select(TaskDependencyORM).where(TaskDependencyORM.task_id == task.id)
            ).scalars()
        )
        classification = classify_task(task, deps_count=len(deps))
        models, agents = build_capability_registry(session, project)

        settings = dict(project.settings_json or {})
        requires_human_approval = (
            classification.risk_level == "high"
            or (classification.requires_write and not bool(settings.get("allow_auto_apply_patches", False)))
        )

        rejected: list[RejectedCandidate] = []
        eligible_models: list[ModelCapability] = []
        for m in models:
            if not m.available:
                rejected.append(
                    RejectedCandidate(
                        candidate=f"{m.provider}:{m.model_id}",
                        reason=m.unavailable_reason or "Provider unavailable.",
                    )
                )
            else:
                eligible_models.append(m)

        # Score models transparently
        def _score_model(m: ModelCapability) -> tuple[float, list[str]]:
            score = 15.0  # consent & auth satisfied
            m_reasons = ["Consent and provider auth satisfied."]
            if classification.risk_level == "high" and "pro" in m.model_id:
                score += 10.0
                m_reasons.append("Higher-capacity model preferred for high-risk task.")
            elif classification.risk_level != "high" and "flash" in m.model_id:
                score += 10.0
                m_reasons.append("Low-latency model preferred for low/medium-risk task.")
            if m.historical_success_rate is not None:
                score += round(15.0 * m.historical_success_rate, 2)
                m_reasons.append(
                    f"Historical success rate {m.historical_success_rate:.0%} ({m.sample_count} samples)."
                )
            return score, m_reasons

        scored_models = sorted(
            ((m, *_score_model(m)) for m in eligible_models),
            key=lambda x: x[1],
            reverse=True,
        )

        target_agent = _TYPE_TO_AGENT[classification.task_type]
        candidates: list[RoutingCandidate] = []

        for ag in agents:
            if not ag.available:
                rejected.append(
                    RejectedCandidate(candidate=ag.agent_id, reason="Agent session is busy.")
                )
                continue
            if ag.kind == "internal_specialist":
                score = 50.0 if ag.agent_id == target_agent.value else 20.0
                ag_reasons = [
                    f"Specialist match for {classification.task_type}."
                    if ag.agent_id == target_agent.value
                    else f"General specialist fallback ({ag.agent_id})."
                ]
                tool_overlap = [t for t in classification.required_tools if t in ag.supported_tools]
                if tool_overlap:
                    score += 20.0
                    ag_reasons.append(f"Supports required tools: {', '.join(tool_overlap)}.")
                best_model = scored_models[0] if (scored_models and classification.requires_model) else None
                if best_model:
                    m, m_score, m_reasons = best_model
                    candidates.append(
                        RoutingCandidate(
                            agent_id=ag.agent_id,
                            agent_kind=ag.kind,
                            provider=m.provider,
                            model_id=m.model_id,
                            tools=ag.supported_tools,
                            score=score + m_score,
                            reasons=ag_reasons + m_reasons,
                        )
                    )
                else:
                    candidates.append(
                        RoutingCandidate(
                            agent_id=ag.agent_id,
                            agent_kind=ag.kind,
                            provider=None,
                            model_id=None,
                            tools=ag.supported_tools,
                            score=score,
                            reasons=ag_reasons
                            + (
                                ["No external LLM needed; deterministic tool execution."]
                                if not classification.requires_model
                                else ["No LLM available; deterministic fallback path."]
                            ),
                        )
                    )
            else:
                # External session (Antigravity / VS Code)
                if ag.leased_scope and scopes_overlap(ag.leased_scope, list(task.scope_json or [])):
                    rejected.append(
                        RejectedCandidate(
                            candidate=ag.agent_id,
                            reason="External session leased scope overlaps task scope.",
                        )
                    )
                    continue
                candidates.append(
                    RoutingCandidate(
                        agent_id=ag.agent_id,
                        agent_kind=ag.kind,
                        provider=ag.environment,
                        model_id=None,
                        tools=ag.supported_tools,
                        score=35.0,
                        reasons=[f"Connected {ag.environment} session available via MCP bridge."],
                    )
                )

        candidates.sort(key=lambda c: c.score, reverse=True)
        primary = candidates[0]
        fallback = candidates[1] if len(candidates) > 1 else None

        # If a secondary model exists and primary used a model, prefer secondary model as fallback
        if len(scored_models) > 1 and primary.model_id is not None:
            m2, m2_score, m2_reasons = scored_models[1]
            fallback = RoutingCandidate(
                agent_id=primary.agent_id,
                agent_kind=primary.agent_kind,
                provider=m2.provider,
                model_id=m2.model_id,
                tools=primary.tools,
                score=primary.score - scored_models[0][1] + m2_score,
                reasons=["Fallback model if primary provider fails."] + m2_reasons,
            )

        rationale = (
            f"Selected {primary.agent_id}"
            + (f" with {primary.provider}:{primary.model_id}" if primary.model_id else " (deterministic)")
            + f" for {classification.task_type} task {task.id} (score={primary.score})."
            + (
                f" Fallback: {fallback.agent_id}"
                + (f"/{fallback.model_id}" if fallback.model_id else "")
                if fallback
                else ""
            )
        )

        dec = DecisionORM(
            id=new_id("dec"),
            project_id=project_id,
            task_id=task.id,
            kind="provider_selected",
            rationale=rationale,
            evidence_refs_json=[f"task:{task.id}"],
            created_at=datetime.now(UTC),
        )
        session.add(dec)
        session.add(
            AuditLogORM(
                id=new_id("aud"),
                project_id=project_id,
                actor_json=(actor or Actor(kind=ActorKind.SYSTEM, name="capability-router")).model_dump(
                    mode="json"
                ),
                action="orchestrator.routing_decided",
                target=f"task:{task.id}",
                details_json={
                    "decision_id": dec.id,
                    "primary": primary.agent_id,
                    "model": f"{primary.provider}:{primary.model_id}" if primary.model_id else None,
                    "rejected_count": len(rejected),
                    "requires_human_approval": requires_human_approval,
                },
                created_at=datetime.now(UTC),
            )
        )
        session.flush()

        return RoutingDecisionResult(
            decision_id=dec.id,
            project_id=project_id,
            task_id=task.id,
            classification=classification,
            primary=primary,
            fallback=fallback,
            rejected=rejected,
            requires_human_approval=requires_human_approval,
            rationale=rationale,
        )

    def select_parallel_tasks(self, session: Session, project_id: str) -> list[TaskORM]:
        """Select dependency-satisfied Ready tasks with mutually disjoint scopes."""
        all_tasks = list(
            session.execute(
                select(TaskORM)
                .where(TaskORM.project_id == project_id, TaskORM.archived_at.is_(None))
                .order_by(TaskORM.id.asc())
            ).scalars()
        )
        tasks_by_id = {t.id: t for t in all_tasks}
        edges = (
            list(
                session.execute(
                    select(TaskDependencyORM).where(TaskDependencyORM.task_id.in_(list(tasks_by_id)))
                ).scalars()
            )
            if tasks_by_id
            else []
        )
        deps_map: dict[str, list[str]] = {tid: [] for tid in tasks_by_id}
        for e in edges:
            deps_map.setdefault(e.task_id, []).append(e.depends_on_task_id)

        active = [
            t
            for t in all_tasks
            if t.status
            in (
                TaskStatus.ASSIGNED.value,
                TaskStatus.IN_PROGRESS.value,
                TaskStatus.VERIFICATION.value,
            )
        ]
        selected: list[TaskORM] = []
        for t in all_tasks:
            if t.status != TaskStatus.READY.value:
                continue
            if not are_dependencies_verified(t.id, tasks_by_id, deps_map):
                continue
            scope = list(t.scope_json or [])
            if any(scopes_overlap(scope, list(a.scope_json or [])) for a in active + selected):
                continue
            selected.append(t)
        return selected
