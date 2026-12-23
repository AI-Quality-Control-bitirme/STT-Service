import uuid
from contextvars import ContextVar

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

CORRELATION_HEADER = "X-Correlation-ID"

request_correlation_id: ContextVar[str] = ContextVar(
    "request_correlation_id", default="-"
)


def correlation_id_from_header(raw: str | None) -> str:
    if raw is None or not raw.strip():
        return "-"
    try:
        return str(uuid.UUID(raw.strip()))
    except ValueError:
        return "-"


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Bind X-Correlation-ID to logging for the whole request."""

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        token = request_correlation_id.set(
            correlation_id_from_header(request.headers.get(CORRELATION_HEADER))
        )
        try:
            return await call_next(request)
        finally:
            request_correlation_id.reset(token)