"""Demo roles (BRIEF › Access control; ADR 0044): no login; a role switcher sets a
signed cookie. The server maps role → ACL scopes; scopes go into SQL as a pre-filter
(ADR 0003) and are never seen or set by a model.

Cookie value: "<role>.<hex HMAC-SHA256(SESSION_SECRET, role)>". A missing, unknown,
unsigned or tampered cookie means "public". Without SESSION_SECRET only the public
role exists (switching is refused).
"""

from __future__ import annotations

import hashlib
import hmac
from typing import Annotated

from fastapi import Depends, Request

from tieout.config import get_settings

ROLE_SCOPES: dict[str, tuple[str, ...]] = {
    "public": ("public",),
    "analyst": ("public", "analyst"),
    "internal": ("public", "analyst", "internal"),
}
COOKIE = "tieout_role"
DEFAULT_ROLE = "public"


def _mac(role: str, secret: str) -> str:
    return hmac.new(secret.encode(), role.encode(), hashlib.sha256).hexdigest()


def sign(role: str, secret: str) -> str:
    if role not in ROLE_SCOPES:
        raise ValueError(f"unknown role {role!r}")
    return f"{role}.{_mac(role, secret)}"


def verify(value: str | None, secret: str | None) -> str:
    """The role in a signed cookie, or the default role if anything is off."""
    if not value or not secret or "." not in value:
        return DEFAULT_ROLE
    role, mac = value.rsplit(".", 1)
    if role in ROLE_SCOPES and hmac.compare_digest(mac, _mac(role, secret)):
        return role
    return DEFAULT_ROLE


def current_role(request: Request) -> str:
    return verify(request.cookies.get(COOKIE), get_settings().session_secret)


def current_scopes(role: Annotated[str, Depends(current_role)]) -> tuple[str, ...]:
    return ROLE_SCOPES[role]


Role = Annotated[str, Depends(current_role)]
Scopes = Annotated[tuple[str, ...], Depends(current_scopes)]
