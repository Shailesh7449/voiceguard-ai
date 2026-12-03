"""Security primitives: PII redaction, API key authentication, and basic RBAC."""

import hmac
import re
from enum import Enum
from typing import Callable

from fastapi import Depends, Header, HTTPException, Request, status
from pydantic import BaseModel

from app.config import Settings, get_settings


class Role(str, Enum):
    """Supported authorization roles."""

    ADMIN = "admin"
    AUDITOR = "auditor"
    INGEST = "ingest"
    VIEWER = "viewer"


class Principal(BaseModel):
    """Authenticated caller identity."""

    role: Role
    key_hint: str


_SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_CARD_RE = re.compile(r"\b(?:\d[ -]*?){13,19}\b")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"(?<!\w)(?:\+?\d{1,3}[\s.-]?)?(?:\(?\d{3}\)?[\s.-]?)\d{3}[\s.-]?\d{4}\b")
_SECRET_CODE_RE = re.compile(
    r"(?i)\b(otp|pin|cvv|passcode|password|ssn)\s*(?:is|:|=)?\s*[A-Za-z0-9-]{3,12}\b"
)
_API_KEY_RE = re.compile(r"\b(?:AIza[0-9A-Za-z_-]{20,}|vg-[A-Za-z0-9_-]{8,})\b")


def redact_pii(text: str) -> str:
    """Redact common PII, payment numbers, and secret tokens from text for safe logging."""
    if not text:
        return text
    redacted = _API_KEY_RE.sub("[REDACTED_KEY]", text)
    redacted = _SSN_RE.sub("[REDACTED_SSN]", redacted)
    redacted = _EMAIL_RE.sub("[REDACTED_EMAIL]", redacted)
    redacted = _CARD_RE.sub("[REDACTED_CARD]", redacted)
    redacted = _PHONE_RE.sub("[REDACTED_PHONE]", redacted)
    redacted = _SECRET_CODE_RE.sub(lambda m: f"{m.group(1)}: [REDACTED_SECRET]", redacted)
    return redacted


def _extract_api_key(
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> str | None:
    if x_api_key:
        return x_api_key.strip()
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return None


def _match_role(token: str, settings: Settings) -> Role | None:
    candidates: list[tuple[Role, str]] = [
        (Role.ADMIN, settings.api_key_admin),
        (Role.AUDITOR, settings.api_key_auditor),
        (Role.INGEST, settings.api_key_ingest),
        (Role.VIEWER, settings.api_key_viewer),
    ]
    for role, configured_key in candidates:
        if configured_key and hmac.compare_digest(token, configured_key):
            return role
    return None


def _resolve_settings(request: Request) -> Settings:
    app_settings = getattr(request.app.state, "settings", None)
    return app_settings if isinstance(app_settings, Settings) else get_settings()


def get_current_principal(
    request: Request,
    api_key: str | None = Depends(_extract_api_key),
) -> Principal:
    """Validate API key and resolve caller role."""
    settings = _resolve_settings(request)
    if not settings.api_auth_enabled:
        return Principal(role=Role.ADMIN, key_hint="auth-disabled")

    if not api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing API credentials. Provide X-API-Key or Bearer token.",
        )

    role = _match_role(api_key, settings)
    if role is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid API key.",
        )

    hint = f"{api_key[:4]}..." if len(api_key) >= 4 else "***"
    return Principal(role=role, key_hint=hint)


def require_roles(*allowed_roles: Role) -> Callable[[Principal], Principal]:
    """FastAPI dependency enforcing role-based access control."""
    allowed = set(allowed_roles)

    def _checker(principal: Principal = Depends(get_current_principal)) -> Principal:
        if principal.role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{principal.role.value}' is not permitted for this operation.",
            )
        return principal

    return _checker
