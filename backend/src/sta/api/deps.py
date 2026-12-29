"""FastAPI dependencies (Bearer token auth & DB session)."""

from __future__ import annotations

import secrets

from fastapi import Depends, HTTPException, Query, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from sta.config import Settings, get_settings

_bearer = HTTPBearer(auto_error=False)


def require_api_token(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    token: str | None = Query(default=None),
    settings: Settings = Depends(get_settings),
) -> str:
    """Verify personal API token via Authorization: Bearer header or ?token= query param."""
    expected = settings.sta_api_token
    provided = credentials.credentials if credentials else token
    if not provided or not secrets.compare_digest(provided, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing API token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return provided
