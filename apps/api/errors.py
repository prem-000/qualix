"""Typed ErrorResponse formatting, request ID middleware, and domain error handlers."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from core.contracts import ErrorResponse, SchemaValidationError
from core.project_state.errors import (
    DependencyCycleError,
    InvalidTransitionError,
    ModelConsentRequiredError,
    PlanApprovalRequiredError,
    PlanGenerationError,
    PlanningValidationError,
    ProjectNotFoundError,
    QAGDomainError,
    ResourceNotFoundError,
    ScopeConflictError,
    StaleVersionError,
    TaskNotFoundError,
    UnauthorizedVerificationError,
)

logger = logging.getLogger("qag.api")


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Attach X-Request-Id to every request/response and emit structured access logs."""

    async def dispatch(self, request: Request, call_next: Any) -> Any:
        request_id = request.headers.get("X-Request-Id") or f"req_{uuid.uuid4().hex[:12]}"
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["X-Request-Id"] = request_id
        logger.info(
            "http_request method=%s path=%s status=%s request_id=%s",
            request.method,
            request.url.path,
            response.status_code,
            request_id,
        )
        return response


def build_error_response(
    request: Request,
    *,
    status_code: int,
    code: str,
    message: str,
    details: list[dict[str, str]] | None = None,
) -> JSONResponse:
    req_id = getattr(request.state, "request_id", None) or f"req_{uuid.uuid4().hex[:12]}"
    payload = ErrorResponse.model_validate(
        {
            "code": code,
            "message": message[:2000] or "Request failed",
            "details": [
                {"field": d["field"][:256] or "body", "reason": d["reason"][:1000]}
                for d in (details or [])
            ],
            "request_id": req_id,
            "timestamp": datetime.now(UTC),
        }
    )
    return JSONResponse(status_code=status_code, content=payload.model_dump(mode="json"))


class ApiHttpError(Exception):
    """Structured HTTP error carrying canonical ErrorResponse code."""

    def __init__(
        self,
        *,
        status_code: int,
        code: str,
        message: str,
        details: list[dict[str, str]] | None = None,
    ) -> None:
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or []
        super().__init__(message)


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiHttpError)
    async def _handle_api_http_error(request: Request, exc: ApiHttpError) -> JSONResponse:
        return build_error_response(
            request,
            status_code=exc.status_code,
            code=exc.code,
            message=exc.message,
            details=exc.details,
        )

    @app.exception_handler(QAGDomainError)
    async def _handle_domain_error(request: Request, exc: QAGDomainError) -> JSONResponse:
        status_map: dict[type[QAGDomainError], int] = {
            ProjectNotFoundError: 404,
            TaskNotFoundError: 404,
            ResourceNotFoundError: 404,
            StaleVersionError: 409,
            InvalidTransitionError: 409,
            PlanApprovalRequiredError: 409,
            ScopeConflictError: 409,
            UnauthorizedVerificationError: 403,
            ModelConsentRequiredError: 403,
            PlanningValidationError: 422,
            DependencyCycleError: 422,
            PlanGenerationError: 422,
        }
        status_code = status_map.get(type(exc), 400)
        details = [{"field": exc.field, "reason": exc.message}] if exc.field else []
        return build_error_response(
            request,
            status_code=status_code,
            code=exc.code,
            message=exc.message,
            details=details,
        )

    @app.exception_handler(SchemaValidationError)
    async def _handle_schema_error(request: Request, exc: SchemaValidationError) -> JSONResponse:
        return build_error_response(
            request,
            status_code=422,
            code="validation_error",
            message=str(exc),
            details=[{"field": "body", "reason": err} for err in exc.errors[:10]],
        )

    @app.exception_handler(RequestValidationError)
    async def _handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        details = []
        for err in exc.errors():
            loc = ".".join(str(x) for x in err.get("loc", [])) or "body"
            details.append({"field": loc, "reason": str(err.get("msg", "Invalid value"))})
        return build_error_response(
            request,
            status_code=422,
            code="validation_error",
            message="Request failed validation.",
            details=details,
        )

    @app.exception_handler(HTTPException)
    async def _handle_http_exc(request: Request, exc: HTTPException) -> JSONResponse:
        code_map = {
            401: "authentication_required",
            403: "forbidden",
            404: "resource_not_found",
            409: "conflict",
            422: "validation_error",
            429: "rate_limited",
        }
        return build_error_response(
            request,
            status_code=exc.status_code,
            code=code_map.get(exc.status_code, "internal_error"),
            message=str(exc.detail),
        )
