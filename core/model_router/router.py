"""Model Router enforcing model_consent_granted and logging token usage & cost (P3-06)."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy.orm import Session

from core.model_router.prompt_hygiene import PromptEnvelope
from core.model_router.provider import GeminiProvider, ModelProvider, ModelRequest, ModelResponse
from core.project_state.errors import (
    ModelConsentRequiredError,
    ModelRouterError,
    ProjectNotFoundError,
)
from core.project_state.event_log import new_id
from core.project_state.models import ModelUsageLogORM, ProjectORM


class ModelRouter:
    """Routes server-side model calls with consent checks and persistent usage/cost logging."""

    def __init__(self, providers: dict[str, ModelProvider] | None = None) -> None:
        self._providers: dict[str, ModelProvider] = dict(providers or {"gemini": GeminiProvider()})

    def register_provider(self, name: str, provider: ModelProvider) -> None:
        self._providers[name] = provider

    def get_provider(self, name: str) -> ModelProvider:
        if name not in self._providers:
            raise ModelRouterError(f"Unsupported or unregistered model provider: {name!r}.")
        return self._providers[name]

    def invoke(
        self,
        session: Session,
        *,
        project_id: str,
        envelope: PromptEnvelope,
        purpose: str,
        task_id: str | None = None,
        model: str | None = None,
        temperature: float = 0.2,
    ) -> ModelResponse:
        """Enforce model consent, execute provider call, and persist ModelUsageLogORM."""
        project = session.get(ProjectORM, project_id)
        if project is None:
            raise ProjectNotFoundError(f"Project {project_id!r} not found")

        settings = dict(project.settings_json or {})
        provider_name = str(settings.get("model_provider", "gemini"))
        consent_granted = bool(settings.get("model_consent_granted", False))

        if not consent_granted:
            session.add(
                ModelUsageLogORM(
                    id=new_id("mlog"),
                    project_id=project_id,
                    task_id=task_id,
                    provider=provider_name,
                    model=model or "unknown",
                    purpose=purpose,
                    input_tokens=0,
                    output_tokens=0,
                    total_tokens=0,
                    estimated_cost_usd=0.0,
                    latency_ms=0,
                    success=False,
                    error_message="model_consent_granted is false",
                    created_at=datetime.now(UTC),
                )
            )
            session.flush()
            raise ModelConsentRequiredError(
                "Project setting 'model_consent_granted' must be true before calling a model provider."
            )

        provider = self.get_provider(provider_name)
        req = ModelRequest(
            system_instruction=envelope.render_system_instruction(),
            user_prompt=envelope.render_user_prompt(),
            purpose=purpose,
            model=model,
            temperature=temperature,
        )

        try:
            response = provider.generate(req)
        except Exception as exc:
            session.add(
                ModelUsageLogORM(
                    id=new_id("mlog"),
                    project_id=project_id,
                    task_id=task_id,
                    provider=provider.provider_name,
                    model=model or provider.default_model,
                    purpose=purpose,
                    input_tokens=0,
                    output_tokens=0,
                    total_tokens=0,
                    estimated_cost_usd=0.0,
                    latency_ms=0,
                    success=False,
                    error_message=str(exc)[:2000],
                    created_at=datetime.now(UTC),
                )
            )
            session.flush()
            raise

        session.add(
            ModelUsageLogORM(
                id=new_id("mlog"),
                project_id=project_id,
                task_id=task_id,
                provider=response.provider,
                model=response.model,
                purpose=purpose,
                input_tokens=response.input_tokens,
                output_tokens=response.output_tokens,
                total_tokens=response.total_tokens,
                estimated_cost_usd=response.estimated_cost_usd,
                latency_ms=response.latency_ms,
                success=True,
                error_message=None,
                created_at=datetime.now(UTC),
            )
        )
        session.flush()
        return response
