"""Model provider abstraction, Gemini SDK adapter, and deterministic mock provider (P3-06)."""

from __future__ import annotations

import os
import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass

from core.project_state.errors import ModelRouterError


@dataclass(frozen=True)
class ModelRequest:
    """Normalized provider-agnostic generation request."""

    system_instruction: str
    user_prompt: str
    purpose: str
    model: str | None = None
    temperature: float = 0.2
    max_output_tokens: int = 4096
    response_mime_type: str = "application/json"


@dataclass(frozen=True)
class ModelResponse:
    """Normalized provider response with token usage and estimated USD cost."""

    text: str
    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    total_tokens: int
    estimated_cost_usd: float
    latency_ms: int


# Conservative USD per 1M token estimates for usage telemetry
_GEMINI_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gemini-2.5-flash": (0.15, 0.60),
    "gemini-2.5-pro": (1.25, 10.00),
    "gemini-2.0-flash": (0.10, 0.40),
}


class ModelProvider(ABC):
    """Uniform interface implemented by every model provider."""

    provider_name: str
    default_model: str

    @abstractmethod
    def generate(self, request: ModelRequest) -> ModelResponse:
        """Execute a model generation call and return normalized text + usage metrics."""

    def estimate_cost(self, model: str, input_tokens: int, output_tokens: int) -> float:
        in_rate, out_rate = _GEMINI_PRICING_PER_1M.get(model, (0.15, 0.60))
        return round((input_tokens * in_rate + output_tokens * out_rate) / 1_000_000, 8)


class GeminiProvider(ModelProvider):
    """Server-side Google Gemini provider using google-genai SDK."""

    provider_name = "gemini"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        default_model: str | None = None,
    ) -> None:
        self._api_key = api_key
        self.default_model = default_model or os.environ.get("MODEL_NAME", "gemini-2.5-flash")

    def _resolve_api_key(self) -> str:
        key = self._api_key or os.environ.get("MODEL_API_KEY") or os.environ.get("GEMINI_API_KEY")
        if not key:
            raise ModelRouterError(
                "Server-side Gemini API key is not configured (MODEL_API_KEY / GEMINI_API_KEY)."
            )
        return key

    def generate(self, request: ModelRequest) -> ModelResponse:
        from google import genai
        from google.genai import types

        model_name = request.model or self.default_model
        api_key = self._resolve_api_key()
        client = genai.Client(api_key=api_key)

        started = time.perf_counter()
        try:
            config = types.GenerateContentConfig(
                system_instruction=request.system_instruction,
                temperature=request.temperature,
                max_output_tokens=request.max_output_tokens,
                response_mime_type=request.response_mime_type,
            )
            resp = client.models.generate_content(
                model=model_name,
                contents=request.user_prompt,
                config=config,
            )
        except Exception as exc:
            raise ModelRouterError(f"Gemini provider call failed: {exc}") from exc

        latency_ms = max(1, int((time.perf_counter() - started) * 1000))
        usage = getattr(resp, "usage_metadata", None)
        input_tokens = int(getattr(usage, "prompt_token_count", 0) or 0)
        output_tokens = int(getattr(usage, "candidates_token_count", 0) or 0)
        total_tokens = int(
            getattr(usage, "total_token_count", input_tokens + output_tokens)
            or (input_tokens + output_tokens)
        )
        cost = self.estimate_cost(model_name, input_tokens, output_tokens)
        text = getattr(resp, "text", None) or ""
        return ModelResponse(
            text=text,
            provider=self.provider_name,
            model=model_name,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
            estimated_cost_usd=cost,
            latency_ms=latency_ms,
        )


class MockModelProvider(ModelProvider):
    """Deterministic in-process provider for tests and offline verification."""

    provider_name = "gemini"

    def __init__(
        self,
        responder: Callable[[ModelRequest], str] | list[str] | str,
        *,
        default_model: str = "gemini-2.5-flash",
        provider_name: str = "gemini",
    ) -> None:
        self.provider_name = provider_name
        self.default_model = default_model
        self._responder = responder
        self.calls: list[ModelRequest] = []
        self._index = 0

    def generate(self, request: ModelRequest) -> ModelResponse:
        self.calls.append(request)
        if callable(self._responder):
            text = self._responder(request)
        elif isinstance(self._responder, list):
            idx = min(self._index, len(self._responder) - 1)
            text = self._responder[idx]
            self._index += 1
        else:
            text = self._responder

        in_tokens = max(1, len(request.user_prompt) // 4)
        out_tokens = max(1, len(text) // 4)
        model_name = request.model or self.default_model
        return ModelResponse(
            text=text,
            provider=self.provider_name,
            model=model_name,
            input_tokens=in_tokens,
            output_tokens=out_tokens,
            total_tokens=in_tokens + out_tokens,
            estimated_cost_usd=self.estimate_cost(model_name, in_tokens, out_tokens),
            latency_ms=5,
        )
