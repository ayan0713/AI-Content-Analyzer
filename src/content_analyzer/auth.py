"""Capture-token auth (ADR-006). Tokens are random, shown once, and stored only as SHA-256."""

import hashlib
import secrets
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from content_analyzer.db import get_session
from content_analyzer.models import CaptureToken

TOKEN_PREFIX = "cap_"  # noqa: S105 - a public prefix, not a secret


def new_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def hash_token(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def require_capture_token(
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> int:
    """Return the capture token's id, or raise 401. Never says why a token was rejected."""
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="invalid or missing token",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if not authorization or not authorization.startswith("Bearer "):
        raise unauthorized
    token = authorization.removeprefix("Bearer ").strip()
    token_row = session.execute(
        select(CaptureToken).where(
            CaptureToken.token_hash == hash_token(token), CaptureToken.revoked_at.is_(None)
        )
    ).scalar_one_or_none()
    if token_row is None:
        raise unauthorized
    token_row.last_used_at = datetime.now(UTC)
    return token_row.id
