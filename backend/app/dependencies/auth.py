# -*- coding: utf-8 -*-
"""
Authentication dependency utilities for FastAPI.
Provides a `get_current_user` function that resolves a user from the
Authorization header (Bearer token) using the existing auth service.
"""

from typing import Optional, Dict, Any
from fastapi import Header, HTTPException, Depends

# Import the existing token resolution logic from payments module (shared).
# This avoids circular imports; the function is pure and can be reused.
from backend.app.api.v1.payments import _resolve_authenticated_user

def get_current_user(authorization: Optional[str] = Header(None)) -> Dict[str, Any]:
    """Resolve and return the authenticated user.

    Raises:
        HTTPException 401 – if no valid token is supplied.
        HTTPException 403 – if the token does not correspond to a known user.
    """
    user = _resolve_authenticated_user(authorization)
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")
    return user
