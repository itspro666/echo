"""Domain errors and the handlers that turn them into JSON responses."""

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse

from app.core.logging import get_logger

logger = get_logger(__name__)


class EchoError(Exception):
    """Base class for expected, user-facing failures."""

    status_code = status.HTTP_400_BAD_REQUEST
    code = "echo_error"

    def __init__(self, message: str, *, details: dict | None = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}


class NotFoundError(EchoError):
    status_code = status.HTTP_404_NOT_FOUND
    code = "not_found"


class PermissionDeniedError(EchoError):
    status_code = status.HTTP_403_FORBIDDEN
    code = "permission_denied"


class AuthenticationError(EchoError):
    status_code = status.HTTP_401_UNAUTHORIZED
    code = "authentication_failed"


class ConflictError(EchoError):
    status_code = status.HTTP_409_CONFLICT
    code = "conflict"


class RateLimitError(EchoError):
    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    code = "rate_limited"


class ProviderError(EchoError):
    """The AI provider failed; the message never contains user content."""

    status_code = status.HTTP_502_BAD_GATEWAY
    code = "provider_error"


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(EchoError)
    async def _handle_echo_error(request: Request, exc: EchoError) -> JSONResponse:
        logger.warning(
            "request failed: %s", exc.message, extra={"extra_fields": {"code": exc.code}}
        )
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": exc.code, "message": exc.message, "details": exc.details}},
        )
