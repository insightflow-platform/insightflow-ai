"""Controlled exception types. Each carries a category so the classifier never has to guess."""
from __future__ import annotations


class ReliabilityError(Exception):
    category: str = "unknown"
    retryable: bool | None = None       # None = use the category default

    def __init__(self, message: str = "", *, retry_after: float | None = None, status: int | None = None):
        super().__init__(message)
        self.retry_after = retry_after
        self.status = status


class ServiceUnavailable(ReliabilityError):
    """A dependency (or all providers of a capability) is down. Controlled: callers return a clean message."""
    category = "timeout"


class CircuitOpen(ServiceUnavailable):
    category = "timeout"
    retryable = False                   # the breaker is the retry gate; do not hammer an open circuit

    def __init__(self, service: str):
        super().__init__(f"circuit open for {service}")
        self.service = service


class InvalidAIOutput(ReliabilityError):
    category = "invalid_ai_output"


class SecurityViolation(ReliabilityError):
    category = "sql_security"
    retryable = False


class UnknownState(ReliabilityError):
    """An action may or may not have been applied (crash / timeout after send). Never retried automatically."""
    category = "workflow"
    retryable = False


class ValidationFailure(ReliabilityError):
    category = "schema_change"
    retryable = False


class ProcessKilled(BaseException):     # noqa: N818 - BaseException on purpose: simulates a hard kill, not catchable by `except Exception`
    """Used by fault injection to simulate the process dying mid-step."""
