"""Optional access control.

When ADMIN_TOKEN is set, teacher/administrator actions (task bank changes, test generation, AI providers,
manual module runs) require `Authorization: Bearer <token>` (or `X-Admin-Token`). Practice stays open.
Without ADMIN_TOKEN everything is open — fine for a local single-user installation.
"""
from __future__ import annotations

import hmac
from typing import Optional

from fastapi import Header, HTTPException

from app.config import settings


def token_valid(authorization: Optional[str], x_admin_token: Optional[str]) -> bool:
    if not settings.admin_token:
        return True
    supplied = x_admin_token or ""
    if authorization and authorization.lower().startswith("bearer "):
        supplied = authorization[7:].strip()
    return bool(supplied) and hmac.compare_digest(supplied, settings.admin_token)


def require_admin(authorization: Optional[str] = Header(None), x_admin_token: Optional[str] = Header(None)) -> None:
    if not token_valid(authorization, x_admin_token):
        raise HTTPException(401, {"message": "Нужен токен администратора", "admin_required": True})
