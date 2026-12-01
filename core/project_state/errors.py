"""Domain exceptions raised by the Project State Manager and Decision Engine."""

from __future__ import annotations


class QAGDomainError(Exception):
    """Base domain error with machine-readable error code."""

    code: str = "conflict"

    def __init__(self, message: str, *, field: str | None = None) -> None:
        self.message = message
        self.field = field
        super().__init__(message)


class ResourceNotFoundError(QAGDomainError):
    code = "resource_not_found"


class ProjectNotFoundError(ResourceNotFoundError):
    code = "project_not_found"


class TaskNotFoundError(ResourceNotFoundError):
    code = "task_not_found"


class StaleVersionError(QAGDomainError):
    code = "conflict"


class InvalidTransitionError(QAGDomainError):
    code = "invalid_state_transition"


class PlanningValidationError(QAGDomainError):
    code = "validation_error"


class UnauthorizedVerificationError(QAGDomainError):
    code = "forbidden"


class DependencyCycleError(QAGDomainError):
    code = "validation_error"


class PlanApprovalRequiredError(QAGDomainError):
    code = "conflict"


class ModelConsentRequiredError(QAGDomainError):
    code = "forbidden"


class ModelRouterError(QAGDomainError):
    code = "internal_error"


class PlanGenerationError(QAGDomainError):
    code = "validation_error"


class ScopeConflictError(QAGDomainError):
    code = "conflict"
