"""
FastAPI Router: Persistent Gmail OAuth 2.0 Token & Email Notification Controls.
Admin-only endpoints allowing Vercel serverless routes to store, inspect,
refresh, and test Gmail OAuth credentials without local disk/bridge reliance
and without ever returning raw tokens or OAuth secrets.
"""

from typing import Any, Dict, Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

try:
    from backend.app.dependencies.auth import require_admin
    from backend.app.services.email_service import (
        dispatch_admin_test_email,
        get_email_delivery_logs,
        get_gmail_oauth_status,
        refresh_gmail_oauth_token,
        retry_appointment_emails,
        save_gmail_oauth_token,
    )
except ImportError:
    from app.dependencies.auth import require_admin
    from app.services.email_service import (
        dispatch_admin_test_email,
        get_email_delivery_logs,
        get_gmail_oauth_status,
        refresh_gmail_oauth_token,
        retry_appointment_emails,
        save_gmail_oauth_token,
    )

router = APIRouter(prefix="/email", tags=["Email & Gmail OAuth"])


class SaveGmailTokenRequest(BaseModel):
    provider: Optional[str] = "google"
    account_email: Optional[str] = None
    access_token: Optional[str] = None
    refresh_token: Optional[str] = None
    scope: Optional[str] = "https://www.googleapis.com/auth/gmail.send"
    token_type: Optional[str] = "Bearer"
    expires_at: Optional[int] = None
    expires_at_ms: Optional[int] = None
    expires_in: Optional[int] = None


class AdminTestEmailRequest(BaseModel):
    recipient: Optional[str] = None


@router.get("/oauth/status")
def gmail_oauth_status_endpoint(
    auth_user: Dict[str, Any] = Depends(require_admin),
):
    """Returns non-sensitive Gmail OAuth configuration and authorization status."""
    return get_gmail_oauth_status()


@router.post("/oauth/token")
def save_gmail_oauth_token_endpoint(
    payload: SaveGmailTokenRequest,
    auth_user: Dict[str, Any] = Depends(require_admin),
):
    """Stores exchanged Gmail OAuth credentials in persistent backend DB (never returns raw tokens)."""
    if not payload.access_token and not payload.refresh_token:
        raise HTTPException(status_code=400, detail="Missing OAuth access or refresh token.")
    return save_gmail_oauth_token(payload.model_dump())


@router.post("/oauth/refresh")
def refresh_gmail_oauth_endpoint(
    auth_user: Dict[str, Any] = Depends(require_admin),
):
    """Refreshes stored Gmail OAuth access token using backend DB refresh_token."""
    res = refresh_gmail_oauth_token(force=True)
    if not res.get("success"):
        raise HTTPException(status_code=400, detail=res.get("error", "OAuth refresh failed."))
    return res


@router.post("/test")
def admin_test_email_endpoint(
    payload: AdminTestEmailRequest,
    auth_user: Dict[str, Any] = Depends(require_admin),
):
    """Dispatches a live verification test email via persisted Gmail OAuth credentials."""
    recipient = (payload.recipient or os_default_admin_email()).strip()
    if "@" not in recipient:
        raise HTTPException(status_code=400, detail="Invalid recipient email address.")
    res = dispatch_admin_test_email(recipient)
    if not res.get("success"):
        raise HTTPException(status_code=400, detail=res.get("error", "Failed to dispatch test email."))
    return {
        "success": True,
        "status": res.get("status"),
        "messageId": res.get("message_id"),
        "recipient": res.get("recipient_email"),
        "message": f"Live test email delivered to {res.get('recipient_email')} via Gmail REST API.",
    }


def os_default_admin_email() -> str:
    import os
    return os.getenv("ADMIN_NOTIFICATION_EMAIL") or "adminhealthcare4@gmail.com"


@router.get("/logs")
def get_email_logs_endpoint(
    appointment_id: Optional[str] = None,
    limit: int = 50,
    auth_user: Dict[str, Any] = Depends(require_admin),
):
    """Returns structured email notification audit logs (Pending / Sent / Failed) for admins."""
    logs = get_email_delivery_logs(appointment_id=appointment_id, limit=limit)
    return {"success": True, "count": len(logs), "logs": logs}


@router.post("/retry/{appointment_id}")
def retry_appointment_emails_endpoint(
    appointment_id: str,
    auth_user: Dict[str, Any] = Depends(require_admin),
):
    """Safely retries failed or unsent patient/doctor confirmation emails without duplicating sent emails."""
    res = retry_appointment_emails(appointment_id)
    return {
        "success": bool(res.get("patient", {}).get("success") or res.get("doctor", {}).get("success")),
        "appointment_id": appointment_id,
        "email_dispatch": res,
    }
