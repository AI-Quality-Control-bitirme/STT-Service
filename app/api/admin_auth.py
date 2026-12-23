import logging
import secrets
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request, status

from app.core.config import Settings, get_settings
from app.core.request_context import request_correlation_id

logger = logging.getLogger(__name__)

ADMIN_API_KEY_HEADER = "X-Admin-Api-Key"


def _expected_key(settings: Settings) -> str | None:
    if settings.admin_api_key is None:
        return None
    value = settings.admin_api_key.get_secret_value().strip()
    return value or None


def require_admin_api_key(
    request: Request,
    x_admin_api_key: Annotated[str | None, Header(alias=ADMIN_API_KEY_HEADER)] = None,
    settings: Settings = Depends(get_settings),
) -> None:
    expected = _expected_key(settings)
    if expected is None:
        logger.error(
            "ADMIN_API_KEY is not configured; rejecting %s %s",
            request.method,
            request.url.path,
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="STT admin authentication is not configured",
        )

    provided = (x_admin_api_key or "").strip()
    if not provided or not secrets.compare_digest(provided, expected):
        logger.warning(
            "Rejected unauthenticated request %s %s",
            request.method,
            request.url.path,
            extra={"correlation_id": request_correlation_id.get()},
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Admin API key required",
        )