"""
Healvia Backend Event-Driven Email Notification Service (Gmail OAuth 2.0 REST API)
Enforces strict event-to-recipient separation and SQLite EmailNotificationLog idempotency:
  1. PAYMENT_SUCCESS        -> Patient ONLY (Payment Acknowledgement / Receipt)
  2. APPOINTMENT_CONFIRMED  -> Patient + Doctor (strictly after DB confirmation; no payment receipt to doctor)
  3. PAYMENT_FAILED         -> Patient ONLY
  4. APPOINTMENT_CANCELLED  -> Patient + Doctor
  5. REFUND_PROCESSED       -> Patient ONLY
"""

import base64
import hashlib
import json
import logging
import os
import smtplib
import ssl
import time
import uuid
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.header import Header
from email.utils import formatdate, make_msgid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote_plus

import requests

try:
    from backend.app.db.database import SessionLocal
    from backend.app.db.models import (
        Appointment,
        AppointmentDocumentShare,
        DoctorVerificationApplication,
        EmailNotificationLog,
        MedicalDocument,
        OAuthToken,
        Order,
        PatientProfile,
        Payment,
        User,
    )
except ImportError:
    from app.db.database import SessionLocal
    from app.db.models import (
        Appointment,
        AppointmentDocumentShare,
        DoctorVerificationApplication,
        EmailNotificationLog,
        MedicalDocument,
        OAuthToken,
        Order,
        PatientProfile,
        Payment,
        User,
    )

logger = logging.getLogger("healvia.email")
logger.setLevel(logging.INFO)

try:
    from backend.app.config import settings as _app_settings
    _TOKEN_FILE = _app_settings.TOKENS_DIR / "gmail_oauth.json"
except ImportError:
    try:
        from app.config import settings as _app_settings
        _TOKEN_FILE = _app_settings.TOKENS_DIR / "gmail_oauth.json"
    except ImportError:
        _SERVICE_DIR = Path(__file__).resolve().parent
        _TOKEN_FILE = _SERVICE_DIR.parent.parent / "storage" / "tokens" / "gmail_oauth.json"


_LAST_OAUTH_ERROR: Optional[str] = None


def _get_smtp_config() -> Optional[Dict[str, Any]]:
    """
    Returns SMTP fallback configuration when explicit SMTP_* vars or GMAIL_APP_PASSWORD
    is configured in the runtime environment. Never simulates delivery when unset.
    """
    smtp_pass = (
        os.getenv("SMTP_PASS")
        or os.getenv("SMTP_PASSWORD")
        or os.getenv("GMAIL_APP_PASSWORD")
        or ""
    ).strip()
    if not smtp_pass:
        return None

    smtp_user = (
        os.getenv("SMTP_USER")
        or os.getenv("GMAIL_SENDER_EMAIL")
        or os.getenv("GMAIL_USER")
        or os.getenv("ADMIN_NOTIFICATION_EMAIL")
        or "adminhealthcare4@gmail.com"
    ).strip()
    if not smtp_user or "@" not in smtp_user:
        return None

    smtp_host = (os.getenv("SMTP_HOST") or "smtp.gmail.com").strip()
    try:
        smtp_port = int((os.getenv("SMTP_PORT") or "465").strip())
    except ValueError:
        smtp_port = 465
    use_ssl = (os.getenv("SMTP_USE_SSL") or ("true" if smtp_port == 465 else "false")).strip().lower() in (
        "1",
        "true",
        "yes",
    )
    return {
        "host": smtp_host,
        "port": smtp_port,
        "user": smtp_user,
        "password": smtp_pass,
        "sender_email": (os.getenv("GMAIL_SENDER_EMAIL") or smtp_user).strip(),
        "use_ssl": use_ssl,
    }


def _get_app_url() -> str:
    url = (
        os.getenv("NEXT_PUBLIC_APP_URL")
        or os.getenv("FRONTEND_URL")
        or ""
    ).strip().rstrip("/")
    is_prod = (
        (os.getenv("ENVIRONMENT") or "").lower().strip() == "production"
        or bool(os.getenv("RENDER_SERVICE_ID") or os.getenv("RENDER"))
    )
    if url:
        if is_prod and ("localhost" in url or "127.0.0.1" in url or not url.startswith("https://")):
            return "https://healthcare-doctor-consultation.vercel.app"
        return url
    return "https://healthcare-doctor-consultation.vercel.app" if is_prod else "http://localhost:3000"


def _get_google_oauth_client() -> tuple[str, str]:
    client_id = (os.getenv("GOOGLE_CLIENT_ID") or os.getenv("GMAIL_CLIENT_ID") or "").strip()
    client_secret = (os.getenv("GOOGLE_CLIENT_SECRET") or os.getenv("GMAIL_CLIENT_SECRET") or "").strip()
    return client_id, client_secret


def _get_google_redirect_uri() -> str:
    explicit = (os.getenv("GOOGLE_REDIRECT_URI") or os.getenv("GMAIL_REDIRECT_URI") or "").strip()
    is_prod = (
        (os.getenv("ENVIRONMENT") or "").lower().strip() == "production"
        or bool(os.getenv("RENDER_SERVICE_ID") or os.getenv("RENDER"))
    )
    if explicit:
        if is_prod and ("localhost" in explicit or "127.0.0.1" in explicit or not explicit.startswith("https://")):
            return f"{_get_app_url()}/api/auth/callback/google"
        return explicit
    return f"{_get_app_url()}/api/auth/callback/google"


def _load_gmail_oauth_credentials() -> Optional[Dict[str, Any]]:
    """Loads Gmail OAuth credentials primarily from persistent DB `oauth_tokens`, then disk/env."""
    db = SessionLocal()
    try:
        tok = db.query(OAuthToken).filter_by(id="gmail").first()
        if tok and (tok.refresh_token or tok.access_token):
            expires_ms = int(tok.expires_at or 0)
            if expires_ms and expires_ms < 10_000_000_000:
                expires_ms = expires_ms * 1000
            return {
                "account_email": tok.account_email or os.getenv("GMAIL_SENDER_EMAIL", "adminhealthcare4@gmail.com"),
                "access_token": tok.access_token,
                "refresh_token": tok.refresh_token,
                "scope": tok.scope or "https://www.googleapis.com/auth/gmail.send",
                "expires_at_ms": expires_ms,
                "storage_backend": "database",
            }
    except Exception:
        logger.debug("[Email] Failed reading oauth_tokens table.")
    finally:
        db.close()

    if _TOKEN_FILE.exists():
        try:
            data = json.loads(_TOKEN_FILE.read_text(encoding="utf-8"))
            if data.get("refresh_token") or data.get("access_token"):
                expires_ms = int(data.get("expires_at") or 0)
                if expires_ms and expires_ms < 10_000_000_000:
                    expires_ms = expires_ms * 1000
                return {
                    "account_email": data.get("account_email") or os.getenv("GMAIL_SENDER_EMAIL", "adminhealthcare4@gmail.com"),
                    "access_token": data.get("access_token"),
                    "refresh_token": data.get("refresh_token"),
                    "scope": data.get("scope") or "https://www.googleapis.com/auth/gmail.send",
                    "expires_at_ms": expires_ms,
                    "storage_backend": "file",
                }
        except Exception:
            pass

    env_refresh = (os.getenv("GMAIL_REFRESH_TOKEN") or os.getenv("GOOGLE_REFRESH_TOKEN") or "").strip()
    env_access = (os.getenv("GMAIL_ACCESS_TOKEN") or os.getenv("GOOGLE_OAUTH_ACCESS_TOKEN") or "").strip()
    if env_refresh or env_access:
        return {
            "account_email": (os.getenv("GMAIL_SENDER_EMAIL") or os.getenv("GMAIL_USER") or "adminhealthcare4@gmail.com").strip(),
            "access_token": env_access or None,
            "refresh_token": env_refresh or None,
            "scope": "https://www.googleapis.com/auth/gmail.send",
            "expires_at_ms": int(time.time() * 1000) + 300_000 if env_access else 0,
            "storage_backend": "environment",
        }
    return None


def get_gmail_oauth_status() -> Dict[str, Any]:
    """Returns non-sensitive Gmail OAuth configuration & authorization status. Never leaks tokens or secrets."""
    client_id, client_secret = _get_google_oauth_client()
    is_configured = bool(client_id and client_secret)
    creds = _load_gmail_oauth_credentials()
    has_refresh = bool(creds and creds.get("refresh_token"))
    expires_ms = int(creds.get("expires_at_ms") or 0) if creds else 0
    now_ms = int(time.time() * 1000)
    token_expired = bool(expires_ms and expires_ms <= now_ms)
    smtp_configured = _get_smtp_config() is not None

    # Detect persistent refresh failure across restarts when no valid access_token is available
    persisted_error: Optional[str] = _LAST_OAUTH_ERROR
    if not persisted_error and creds and (token_expired or not creds.get("access_token")):
        db = SessionLocal()
        try:
            tok_row = db.query(OAuthToken).filter_by(id="gmail").first()
            latest_log = (
                db.query(EmailNotificationLog)
                .filter_by(delivery_provider="gmail_api")
                .order_by(EmailNotificationLog.sent_at.desc())
                .first()
            )
            if latest_log and latest_log.status == "failed":
                log_ts = latest_log.sent_at or latest_log.created_at
                tok_ts = tok_row.updated_at if tok_row else None
                if not tok_ts or not log_ts or log_ts >= tok_ts:
                    err_txt = latest_log.error_message or ""
                    if any(
                        marker in err_txt.lower()
                        for marker in ("expired or revoked", "invalid_grant", "bad request", "oauth", "unavailable")
                    ):
                        persisted_error = err_txt
        except Exception:
            pass
        finally:
            db.close()

    access_valid = bool(creds and creds.get("access_token") and not token_expired)
    needs_reauth = bool(
        (not creds)
        or (not access_valid and not has_refresh)
        or (not access_valid and persisted_error is not None)
    )
    is_authorized = bool(creds and (access_valid or (has_refresh and persisted_error is None)))
    expires_iso = (
        datetime.utcfromtimestamp(expires_ms / 1000.0).isoformat() + "Z"
        if expires_ms > 0
        else None
    )
    return {
        "isConfigured": is_configured,
        "isAuthorized": is_authorized,
        "accountEmail": (creds.get("account_email") if creds else None) or (os.getenv("GMAIL_SENDER_EMAIL") or None),
        "scope": creds.get("scope") if creds else None,
        "expiresAt": expires_iso,
        "hasRefreshToken": has_refresh,
        "tokenExpired": token_expired,
        "needsReauthorization": needs_reauth,
        "lastError": persisted_error,
        "smtpConfigured": smtp_configured,
        "redirectUri": _get_google_redirect_uri(),
        "storageBackend": creds.get("storage_backend") if creds else "none",
    }


def save_gmail_oauth_token(payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    Persists Gmail OAuth credentials cleanly in backend SQLite `oauth_tokens` table.
    Preserves existing refresh_token if a subsequent consent payload omits it.
    Never returns raw tokens or secrets.
    """
    access_token = (payload.get("access_token") or "").strip() or None
    refresh_token = (payload.get("refresh_token") or "").strip() or None
    account_email = (payload.get("account_email") or os.getenv("GMAIL_SENDER_EMAIL") or "").strip() or None
    scope = (payload.get("scope") or "https://www.googleapis.com/auth/gmail.send").strip()
    token_type = (payload.get("token_type") or "Bearer").strip()

    raw_exp = payload.get("expires_at") or payload.get("expires_at_ms")
    exp_sec: Optional[int] = None
    if raw_exp is not None:
        try:
            exp_val = int(raw_exp)
            exp_sec = exp_val // 1000 if exp_val > 10_000_000_000 else exp_val
        except (ValueError, TypeError):
            exp_sec = None
    if exp_sec is None and payload.get("expires_in"):
        try:
            exp_sec = int(time.time()) + int(payload["expires_in"])
        except (ValueError, TypeError):
            exp_sec = int(time.time()) + 3600

    db = SessionLocal()
    try:
        tok = db.query(OAuthToken).filter_by(id="gmail").first()
        if not tok:
            tok = OAuthToken(
                id="gmail",
                provider=payload.get("provider") or "google",
                created_at=datetime.utcnow(),
            )
            db.add(tok)
        if account_email:
            tok.account_email = account_email
        if access_token:
            tok.access_token = access_token
        if refresh_token:
            tok.refresh_token = refresh_token
        if scope:
            tok.scope = scope
        tok.token_type = token_type
        if exp_sec:
            tok.expires_at = exp_sec
        tok.updated_at = datetime.utcnow()
        db.commit()

        final_refresh = tok.refresh_token
        final_access = tok.access_token
        final_email = tok.account_email
        final_exp_sec = tok.expires_at
        final_scope = tok.scope
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    # Best-effort mirror to persistent backend token directory (never required on Vercel)
    try:
        _TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
        _TOKEN_FILE.write_text(
            json.dumps({
                "id": "gmail",
                "provider": "google",
                "account_email": final_email,
                "access_token": final_access,
                "refresh_token": final_refresh,
                "scope": final_scope,
                "token_type": token_type,
                "expires_at": (final_exp_sec * 1000) if final_exp_sec else None,
                "updated_at": datetime.utcnow().isoformat(),
            }),
            encoding="utf-8",
        )
    except Exception:
        pass

    global _LAST_OAUTH_ERROR
    _LAST_OAUTH_ERROR = None
    return {"success": True, "status": get_gmail_oauth_status()}


def refresh_gmail_oauth_token(force: bool = True) -> Dict[str, Any]:
    """Refreshes stored Gmail OAuth access token via Google OAuth2 and persists it in SQLite."""
    global _LAST_OAUTH_ERROR
    creds = _load_gmail_oauth_credentials()
    if not creds:
        _LAST_OAUTH_ERROR = "No Gmail OAuth credentials stored."
        return {"success": False, "error": _LAST_OAUTH_ERROR}

    now_ms = int(time.time() * 1000)
    if not force and creds.get("access_token") and int(creds.get("expires_at_ms") or 0) > now_ms + 120_000:
        _LAST_OAUTH_ERROR = None
        return {"success": True, "status": get_gmail_oauth_status(), "refreshed": False}

    refresh_token = creds.get("refresh_token")
    env_refresh = (os.getenv("GMAIL_REFRESH_TOKEN") or os.getenv("GOOGLE_REFRESH_TOKEN") or "").strip()
    if not refresh_token and env_refresh:
        refresh_token = env_refresh
    if not refresh_token:
        _LAST_OAUTH_ERROR = "No refresh token available. Re-authorize Gmail OAuth."
        return {"success": False, "error": _LAST_OAUTH_ERROR}

    client_id, client_secret = _get_google_oauth_client()
    if not client_id or not client_secret:
        _LAST_OAUTH_ERROR = "GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET are not configured on backend."
        return {"success": False, "error": _LAST_OAUTH_ERROR}

    candidates = [refresh_token]
    if env_refresh and env_refresh != refresh_token:
        candidates.append(env_refresh)

    last_err_detail = "OAuth token refresh failed."
    for candidate_token in candidates:
        try:
            resp = requests.post(
                "https://oauth2.googleapis.com/token",
                data={
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "refresh_token": candidate_token,
                    "grant_type": "refresh_token",
                },
                timeout=10,
            )
            tok_json = resp.json() if resp.content else {}
            if resp.status_code != 200 or tok_json.get("error"):
                err_code = str(tok_json.get("error") or "").strip()
                err_desc = str(tok_json.get("error_description") or "").strip()
                if err_code and err_desc and err_code.lower() not in err_desc.lower():
                    last_err_detail = f"{err_code}: {err_desc}"
                else:
                    last_err_detail = err_desc or err_code or f"HTTP {resp.status_code}"
                logger.warning(f"[Email] OAuth token refresh rejected by Google: {last_err_detail}")
                continue

            new_access = tok_json.get("access_token")
            if not new_access:
                last_err_detail = "Google token endpoint did not return an access_token."
                continue

            save_res = save_gmail_oauth_token({
                "account_email": creds.get("account_email"),
                "access_token": new_access,
                "refresh_token": tok_json.get("refresh_token") or candidate_token,
                "scope": tok_json.get("scope") or creds.get("scope"),
                "expires_in": tok_json.get("expires_in") or 3600,
            })
            _LAST_OAUTH_ERROR = None
            return {"success": True, "refreshed": True, "status": save_res["status"]}
        except Exception as exc:
            last_err_detail = f"Token refresh network error: {type(exc).__name__}"
            logger.warning(f"[Email] OAuth token refresh failed: {type(exc).__name__}")

    _LAST_OAUTH_ERROR = last_err_detail
    return {"success": False, "error": last_err_detail}


def _get_valid_gmail_access_token_with_error() -> Tuple[Optional[Dict[str, str]], Optional[str]]:
    """Returns ({'access_token': ..., 'sender_email': ...}, None) or (None, detailed_error)."""
    creds = _load_gmail_oauth_credentials()
    if not creds:
        return None, _LAST_OAUTH_ERROR or "No Gmail OAuth credentials stored. Authorize Gmail OAuth at /api/auth/google."

    now_ms = int(time.time() * 1000)
    access_token = creds.get("access_token")
    expires_ms = int(creds.get("expires_at_ms") or 0)
    sender_email = creds.get("account_email") or os.getenv("GMAIL_SENDER_EMAIL") or "adminhealthcare4@gmail.com"

    if access_token and expires_ms > now_ms + 120_000:
        return {"access_token": access_token, "sender_email": sender_email}, None

    env_refresh = (os.getenv("GMAIL_REFRESH_TOKEN") or os.getenv("GOOGLE_REFRESH_TOKEN") or "").strip()
    if creds.get("refresh_token") or env_refresh:
        ref_res = refresh_gmail_oauth_token(force=True)
        if ref_res.get("success"):
            updated = _load_gmail_oauth_credentials()
            if updated and updated.get("access_token"):
                return {
                    "access_token": updated["access_token"],
                    "sender_email": updated.get("account_email") or sender_email,
                }, None
        refresh_error = ref_res.get("error") or "OAuth token refresh failed."
    else:
        refresh_error = "Stored Gmail OAuth access token expired and no refresh token is available."

    if access_token and (not expires_ms or expires_ms > now_ms):
        return {"access_token": access_token, "sender_email": sender_email}, None
    return None, refresh_error


def _get_valid_gmail_access_token() -> Optional[Dict[str, str]]:
    """Returns {'access_token': ..., 'sender_email': ...}, refreshing via Google OAuth2 if needed."""
    token_info, _ = _get_valid_gmail_access_token_with_error()
    return token_info


def _is_email_already_sent(idempotency_key: str) -> Optional[EmailNotificationLog]:
    if not idempotency_key:
        return None
    db = SessionLocal()
    try:
        return (
            db.query(EmailNotificationLog)
            .filter_by(idempotency_key=idempotency_key, status="sent")
            .first()
        )
    finally:
        db.close()


def _infer_notification_type(recipient_role: str, idempotency_key: str) -> str:
    key = (idempotency_key or "").lower()
    if key.startswith("appointment-confirmation-patient"):
        return "patient_confirmation"
    if key.startswith("appointment-notification-doctor"):
        return "doctor_notification"
    if key.startswith("payment-success"):
        return "payment_receipt"
    if key.startswith("payment-failed"):
        return "payment_failed"
    if key.startswith("refund-processed"):
        return "refund_processed"
    if key.startswith("appointment-cancelled"):
        return f"appointment_cancelled_{recipient_role}"
    if key.startswith("doctor-docs-shared"):
        return "documents_shared"
    if key.startswith("test-email"):
        return "admin_test"
    return f"{(recipient_role or 'system').lower()}_notification"


def _record_email_log(
    *,
    appointment_id: Optional[str],
    recipient_email: str,
    recipient_role: str,
    recipient_name: str,
    subject: str,
    html_content: str,
    text_content: str,
    idempotency_key: str,
    status: str,
    notification_type: Optional[str] = None,
    delivery_provider: str = "gmail_api",
    message_id: Optional[str] = None,
    error_message: Optional[str] = None,
    retry_count: int = 0,
    increment_retry_on_retry: bool = False,
) -> Dict[str, Any]:
    eff_type = notification_type or _infer_notification_type(recipient_role, idempotency_key)
    db = SessionLocal()
    try:
        now = datetime.utcnow()
        if idempotency_key:
            existing = db.query(EmailNotificationLog).filter_by(idempotency_key=idempotency_key).first()
            if existing:
                if existing.status == "sent":
                    return {"id": existing.id, "status": "duplicate", "message_id": existing.message_id}
                existing.recipient_email = recipient_email
                existing.recipient_role = recipient_role
                existing.recipient_name = recipient_name
                existing.notification_type = eff_type
                existing.subject = subject
                existing.body_html = html_content
                existing.body_text = text_content
                existing.status = status
                existing.delivery_provider = delivery_provider
                if message_id:
                    existing.message_id = message_id
                existing.error_message = error_message
                if increment_retry_on_retry:
                    existing.retry_count = int(existing.retry_count or 0) + 1
                elif retry_count > int(existing.retry_count or 0):
                    existing.retry_count = retry_count
                if status == "sent":
                    existing.sent_at = now
                existing.updated_at = now
                db.commit()
                return {"id": existing.id, "status": status, "retry_count": existing.retry_count}

        item = EmailNotificationLog(
            id=f"eml-{uuid.uuid4().hex[:12]}",
            appointment_id=appointment_id,
            recipient_email=recipient_email,
            recipient_role=recipient_role,
            recipient_name=recipient_name,
            notification_type=eff_type,
            subject=subject,
            body_html=html_content,
            body_text=text_content,
            idempotency_key=idempotency_key,
            status=status,
            delivery_provider=delivery_provider,
            message_id=message_id,
            error_message=error_message,
            retry_count=retry_count,
            sent_at=now if status == "sent" else None,
            created_at=now,
            updated_at=now,
        )
        db.add(item)
        db.commit()
        return {"id": item.id, "status": status, "retry_count": retry_count}
    except Exception as exc:
        db.rollback()
        logger.warning(f"[Email] Failed writing EmailNotificationLog: {exc}")
        return {"status": status}
    finally:
        db.close()


def _is_placeholder_email(email_addr: Optional[str]) -> bool:
    clean = (email_addr or "").strip().lower()
    if not clean or "@" not in clean:
        return True
    return clean.endswith("@mediverse.org") or clean.endswith("@healvia.org") or clean == "patient@example.com"


def _resolve_doctor_recipient_email(db, doctor_id: Optional[str], candidate_email: Optional[str] = None) -> str:
    """Resolves a doctor's genuine registered email from User -> DoctorVerificationApplication (never admin fallback)."""
    if doctor_id:
        doc_user = db.query(User).filter_by(doctor_id=doctor_id).first()
        if doc_user and doc_user.email and not _is_placeholder_email(doc_user.email):
            return doc_user.email.strip()
        try:
            app_row = (
                db.query(DoctorVerificationApplication)
                .filter_by(doctor_id=doctor_id)
                .order_by(DoctorVerificationApplication.created_at.desc())
                .first()
            )
            if app_row and isinstance(app_row.personal_info, dict):
                app_email = (app_row.personal_info.get("email") or "").strip()
                if app_email and not _is_placeholder_email(app_email):
                    return app_email
        except Exception:
            pass
    cand = (candidate_email or "").strip()
    if cand and not _is_placeholder_email(cand):
        return cand
    return ""


def _resolve_patient_recipient_email(db, db_apt: Appointment, candidate_email: Optional[str] = None) -> str:
    """Resolves a patient's genuine registered email from User/PatientProfile/Appointment."""
    pat_profile = None
    if db_apt.patient_id:
        pat_profile = (
            db.query(PatientProfile)
            .filter((PatientProfile.id == db_apt.patient_id) | (PatientProfile.user_id == db_apt.patient_id))
            .first()
        )
        if pat_profile and pat_profile.user_id:
            pat_user = db.query(User).filter_by(id=pat_profile.user_id).first()
            if pat_user and pat_user.email and not _is_placeholder_email(pat_user.email):
                return pat_user.email.strip()
        else:
            pat_user = db.query(User).filter_by(id=db_apt.patient_id).first()
            if pat_user and pat_user.email and not _is_placeholder_email(pat_user.email):
                return pat_user.email.strip()
    if db_apt.payment_id:
        pay_row = db.query(Payment).filter_by(id=db_apt.payment_id).first()
        if pay_row and pay_row.user_id:
            pay_user = db.query(User).filter_by(id=pay_row.user_id).first()
            if pay_user and pay_user.email and not _is_placeholder_email(pay_user.email):
                return pay_user.email.strip()
    if pat_profile and pat_profile.email and not _is_placeholder_email(pat_profile.email):
        return pat_profile.email.strip()
    if db_apt.patient_email and not _is_placeholder_email(db_apt.patient_email):
        return db_apt.patient_email.strip()
    cand = (candidate_email or "").strip()
    if cand and not _is_placeholder_email(cand):
        return cand
    return ""


def _build_mime_message(
    *,
    sender_email: str,
    recipient_email: str,
    subject: str,
    html_content: str,
    text_content: str,
) -> MIMEMultipart:
    msg_domain = sender_email.split("@")[-1].strip() if "@" in (sender_email or "") else "gmail.com"
    msg = MIMEMultipart("alternative")
    msg["From"] = f'"HEALVIA Healthcare Team" <{sender_email}>'
    msg["To"] = recipient_email
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=msg_domain)
    msg["Subject"] = str(Header(subject, "utf-8"))
    msg.attach(MIMEText(text_content, "plain", "utf-8"))
    msg.attach(MIMEText(html_content, "html", "utf-8"))
    return msg


def _send_via_smtp(
    *,
    smtp_cfg: Dict[str, Any],
    recipient_email: str,
    subject: str,
    html_content: str,
    text_content: str,
) -> Tuple[bool, Optional[str], Optional[str]]:
    """Sends MIME email over configured SMTP / Gmail App Password fallback."""
    sender_email = smtp_cfg["sender_email"]
    msg = _build_mime_message(
        sender_email=sender_email,
        recipient_email=recipient_email,
        subject=subject,
        html_content=html_content,
        text_content=text_content,
    )
    context = ssl.create_default_context()
    try:
        if smtp_cfg["use_ssl"]:
            with smtplib.SMTP_SSL(smtp_cfg["host"], smtp_cfg["port"], timeout=15, context=context) as server:
                server.login(smtp_cfg["user"], smtp_cfg["password"])
                server.sendmail(sender_email, [recipient_email], msg.as_string())
        else:
            with smtplib.SMTP(smtp_cfg["host"], smtp_cfg["port"], timeout=15) as server:
                server.ehlo()
                server.starttls(context=context)
                server.login(smtp_cfg["user"], smtp_cfg["password"])
                server.sendmail(sender_email, [recipient_email], msg.as_string())
        return True, f"smtp-{uuid.uuid4().hex[:12]}", None
    except Exception as exc:
        return False, None, f"SMTP error: {exc}"


def send_notification_email(
    *,
    appointment_id: Optional[str],
    recipient_email: str,
    recipient_role: str,
    recipient_name: str,
    subject: str,
    html_content: str,
    text_content: str,
    idempotency_key: str,
    notification_type: Optional[str] = None,
) -> Dict[str, Any]:
    """Dispatches a single notification email via Gmail REST API (with optional SMTP fallback) and idempotency protection."""
    eff_type = notification_type or _infer_notification_type(recipient_role, idempotency_key)
    existing = _is_email_already_sent(idempotency_key)
    if existing:
        return {
            "recipient_role": recipient_role,
            "recipient_email": existing.recipient_email or (recipient_email or "").strip(),
            "notification_type": eff_type,
            "success": True,
            "status": "duplicate",
            "message_id": existing.message_id or existing.id,
        }

    clean_to = (recipient_email or "").strip()
    if not clean_to or "@" not in clean_to or _is_placeholder_email(clean_to):
        err_msg = f"Missing or invalid {recipient_role} recipient email address."
        _record_email_log(
            appointment_id=appointment_id,
            recipient_email=clean_to or "",
            recipient_role=recipient_role,
            recipient_name=recipient_name,
            subject=subject,
            html_content=html_content,
            text_content=text_content,
            idempotency_key=idempotency_key,
            notification_type=eff_type,
            status="failed",
            error_message=err_msg,
        )
        return {
            "recipient_role": recipient_role,
            "recipient_email": clean_to,
            "notification_type": eff_type,
            "success": False,
            "status": "failed",
            "error": err_msg,
        }

    # Record initial Pending state before attempting external mail delivery
    _record_email_log(
        appointment_id=appointment_id,
        recipient_email=clean_to,
        recipient_role=recipient_role,
        recipient_name=recipient_name,
        subject=subject,
        html_content=html_content,
        text_content=text_content,
        idempotency_key=idempotency_key,
        notification_type=eff_type,
        status="pending",
        error_message=None,
        increment_retry_on_retry=True,
    )

    token_info, auth_error = _get_valid_gmail_access_token_with_error()
    if not token_info:
        smtp_cfg = _get_smtp_config()
        if smtp_cfg:
            smtp_ok, smtp_msg_id, smtp_err = _send_via_smtp(
                smtp_cfg=smtp_cfg,
                recipient_email=clean_to,
                subject=subject,
                html_content=html_content,
                text_content=text_content,
            )
            if smtp_ok:
                _record_email_log(
                    appointment_id=appointment_id,
                    recipient_email=clean_to,
                    recipient_role=recipient_role,
                    recipient_name=recipient_name,
                    subject=subject,
                    html_content=html_content,
                    text_content=text_content,
                    idempotency_key=idempotency_key,
                    notification_type=eff_type,
                    status="sent",
                    delivery_provider="smtp",
                    message_id=smtp_msg_id,
                )
                return {
                    "recipient_role": recipient_role,
                    "recipient_email": clean_to,
                    "notification_type": eff_type,
                    "success": True,
                    "status": "sent",
                    "delivery_provider": "smtp",
                    "message_id": smtp_msg_id,
                }
            err_msg = f"Gmail OAuth unavailable ({auth_error}); SMTP fallback failed ({smtp_err})."
        else:
            err_msg = (
                f"Gmail OAuth unavailable: {auth_error}"
                if auth_error
                else "Gmail OAuth access token unavailable in this runtime."
            )
        _record_email_log(
            appointment_id=appointment_id,
            recipient_email=clean_to,
            recipient_role=recipient_role,
            recipient_name=recipient_name,
            subject=subject,
            html_content=html_content,
            text_content=text_content,
            idempotency_key=idempotency_key,
            notification_type=eff_type,
            status="failed",
            error_message=err_msg,
        )
        return {
            "recipient_role": recipient_role,
            "recipient_email": clean_to,
            "notification_type": eff_type,
            "success": False,
            "status": "failed",
            "error": err_msg,
        }

    sender_email = token_info["sender_email"]
    msg = _build_mime_message(
        sender_email=sender_email,
        recipient_email=clean_to,
        subject=subject,
        html_content=html_content,
        text_content=text_content,
    )
    raw_b64 = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii").rstrip("=")

    last_error = None
    for attempt in range(1, 3):
        try:
            resp = requests.post(
                "https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
                headers={
                    "Authorization": f"Bearer {token_info['access_token']}",
                    "Content-Type": "application/json",
                },
                json={"raw": raw_b64},
                timeout=12,
            )
            if resp.ok:
                resp_json = resp.json() if resp.content else {}
                msg_id = (resp_json.get("id") or "").strip() if isinstance(resp_json, dict) else ""
                if msg_id:
                    logger.info(
                        "[Email] Gmail API delivered role=%s type=%s recipient=%s appointment=%s message_id=%s",
                        recipient_role,
                        eff_type,
                        clean_to,
                        appointment_id,
                        msg_id,
                    )
                    _record_email_log(
                        appointment_id=appointment_id,
                        recipient_email=clean_to,
                        recipient_role=recipient_role,
                        recipient_name=recipient_name,
                        subject=subject,
                        html_content=html_content,
                        text_content=text_content,
                        idempotency_key=idempotency_key,
                        notification_type=eff_type,
                        status="sent",
                        message_id=msg_id,
                        error_message=None,
                    )
                    return {
                        "recipient_role": recipient_role,
                        "recipient_email": clean_to,
                        "notification_type": eff_type,
                        "success": True,
                        "status": "sent",
                        "message_id": msg_id,
                    }
                last_error = "Gmail API accepted response without returning a confirmed message ID."
            elif resp.status_code == 401 and attempt == 1:
                # Cached/env access_token was rejected; force-refresh via OAuth2 before retrying
                ref_res = refresh_gmail_oauth_token(force=True)
                if ref_res.get("success"):
                    refreshed_creds = _load_gmail_oauth_credentials()
                    if refreshed_creds and refreshed_creds.get("access_token"):
                        token_info["access_token"] = refreshed_creds["access_token"]
                        continue
                last_error = f"Gmail API {resp.status_code}: {resp.text[:300]}"
            else:
                last_error = f"Gmail API {resp.status_code}: {resp.text[:300]}"
        except Exception as exc:
            last_error = str(exc)

    _record_email_log(
        appointment_id=appointment_id,
        recipient_email=clean_to,
        recipient_role=recipient_role,
        recipient_name=recipient_name,
        subject=subject,
        html_content=html_content,
        text_content=text_content,
        idempotency_key=idempotency_key,
        notification_type=eff_type,
        status="failed",
        error_message=last_error,
    )
    return {
        "recipient_role": recipient_role,
        "recipient_email": clean_to,
        "notification_type": eff_type,
        "success": False,
        "status": "failed",
        "error": last_error,
    }


def dispatch_payment_success_email(
    *,
    payment: Dict[str, Any],
    order: Dict[str, Any],
    patient_name: str,
    patient_email: str,
    doctor_name: str,
    appointment_reference: Optional[str] = None,
    appointment_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    EVENT: PAYMENT_SUCCESS -> Recipient: PATIENT ONLY.
    Sends official payment acknowledgement & itemized receipt strictly to the patient.
    """
    app_url = _get_app_url()
    pay_id = payment.get("id") or ""
    cf_order_id = payment.get("cf_order_id") or order.get("cf_order_id") or ""
    cf_payment_id = payment.get("cf_payment_id") or pay_id
    order_ref = order.get("order_reference") or cf_order_id
    apt_ref = appointment_reference or order_ref
    total_amt = float(payment.get("amount") or order.get("total_amount") or 0)
    subtotal_amt = float(order.get("subtotal") or (order.get("metadata") or {}).get("subtotal") or total_amt)
    platform_fee = float(order.get("platform_fee") or (order.get("metadata") or {}).get("platform_fee") or 0)
    paid_at = payment.get("payment_completion_time") or payment.get("updated_at") or datetime.utcnow().isoformat()

    subject = "Payment Receipt & Acknowledgement – Healvia"
    html = f"""<!DOCTYPE html>
<html><body style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Arial,sans-serif;background:#EDF5FA;padding:24px;color:#163B63;">
<div style="max-width:600px;margin:0 auto;background:#fff;border-radius:20px;border:1px solid #D5E4EF;overflow:hidden;">
  <div style="background:linear-gradient(135deg,#123D68,#163B63);color:#fff;padding:28px;">
    <span style="display:inline-block;padding:4px 12px;background:rgba(32,184,173,0.2);color:#20B8AD;border-radius:999px;font-size:11px;font-weight:700;text-transform:uppercase;">Payment Receipt</span>
    <h1 style="margin:10px 0 4px;font-size:22px;">Payment Acknowledgement – Healvia</h1>
    <p style="margin:0;font-size:13px;opacity:0.85;">Verified Cashfree Transaction Receipt</p>
  </div>
  <div style="padding:28px;font-size:13.5px;line-height:1.6;">
    <p>Dear <strong>{patient_name}</strong>,</p>
    <p>We have received and verified your payment of <strong>INR {total_amt:.2f}</strong> via Cashfree Payments.</p>
    <div style="background:#F8FBFE;border:1px solid #DCECF8;border-radius:14px;padding:16px;margin:18px 0;">
      <div><strong>Patient Name:</strong> {patient_name}</div>
      <div><strong>Doctor:</strong> {doctor_name}</div>
      <div><strong>Consultation Fee:</strong> INR {subtotal_amt:.2f}</div>
      <div><strong>Platform Fee:</strong> INR {platform_fee:.2f}</div>
      <div><strong>Total Paid:</strong> INR {total_amt:.2f} ({payment.get("currency", "INR")})</div>
      <div><strong>Payment Status:</strong> SUCCESS</div>
      <div><strong>Payment Reference (Cashfree ID):</strong> {cf_payment_id}</div>
      <div><strong>Order ID / Reference:</strong> {cf_order_id} ({order_ref})</div>
      <div><strong>Appointment Reference:</strong> {apt_ref}</div>
      <div><strong>Payment Date:</strong> {paid_at}</div>
    </div>
    <p><a href="{app_url}/patient/payments" style="display:inline-block;padding:12px 24px;background:#258FE5;color:#fff;text-decoration:none;border-radius:999px;font-weight:600;">View Payment History &rarr;</a></p>
  </div>
</div></body></html>"""

    text = (
        f"Healvia Payment Receipt & Acknowledgement\n\n"
        f"Dear {patient_name},\n"
        f"Your payment has been verified with Cashfree.\n\n"
        f"- Payment Status: SUCCESS\n"
        f"- Consultation Fee: INR {subtotal_amt:.2f}\n"
        f"- Platform Fee: INR {platform_fee:.2f}\n"
        f"- Total Payment Amount: INR {total_amt:.2f}\n"
        f"- Payment Reference: {cf_payment_id}\n"
        f"- Order ID: {cf_order_id} ({order_ref})\n"
        f"- Payment Date: {paid_at}\n"
        f"- Doctor Name: {doctor_name}\n"
        f"- Appointment Reference: {apt_ref}\n\n"
        f"View receipts: {app_url}/patient/payments\n"
    )

    return send_notification_email(
        appointment_id=appointment_id or order.get("id") or pay_id,
        recipient_email=patient_email,
        recipient_role="patient",
        recipient_name=patient_name,
        subject=subject,
        html_content=html,
        text_content=text,
        idempotency_key=f"payment-success-patient-{pay_id}",
    )


def dispatch_appointment_confirmed_emails(appointment: Dict[str, Any]) -> Dict[str, Any]:
    """
    EVENT: APPOINTMENT_CONFIRMED -> Recipients: Patient AND Doctor.
    Strictly verifies actual database Appointment + linked Payment status before dispatching.
    Doctor receives appointment details ONLY (NO patient payment receipt).
    """
    app_url = _get_app_url()
    apt_id = appointment.get("id") or ""
    if not apt_id:
        return {"patient": {"success": False, "status": "failed", "error": "Missing appointment ID"}, "doctor": {"success": False, "status": "failed", "error": "Missing appointment ID"}}

    # Verify authoritative Appointment and Payment status in database
    db = SessionLocal()
    try:
        db_apt = db.query(Appointment).filter_by(id=apt_id).first()
        if not db_apt:
            err = "Appointment record not found in database; refusing unverified confirmation email."
            return {"patient": {"success": False, "status": "failed", "error": err}, "doctor": {"success": False, "status": "failed", "error": err}}
        if (db_apt.status or "").lower() not in ("confirmed", "upcoming", "completed"):
            err = f"Appointment status '{db_apt.status}' is not confirmed; confirmation email suppressed."
            return {"patient": {"success": False, "status": "failed", "error": err}, "doctor": {"success": False, "status": "failed", "error": err}}
        db_pay = None
        if db_apt.payment_id:
            db_pay = db.query(Payment).filter_by(id=db_apt.payment_id).first()
            if db_pay and (db_pay.payment_status or "").upper() not in ("SUCCESS", "TEST_SUCCESS", "PAID"):
                err = f"Linked payment status '{db_pay.payment_status}' is not verified paid; confirmation email suppressed."
                return {"patient": {"success": False, "status": "failed", "error": err}, "doctor": {"success": False, "status": "failed", "error": err}}
            raw_pay_status = (db_pay.payment_status if db_pay else db_apt.payment_status) or "Paid"
        elif (db_apt.payment_status or "").upper() in ("FAILED", "PENDING", "CANCELLED", "REFUNDED"):
            err = f"Appointment payment status '{db_apt.payment_status}' is not paid; confirmation email suppressed."
            return {"patient": {"success": False, "status": "failed", "error": err}, "doctor": {"success": False, "status": "failed", "error": err}}
        else:
            raw_pay_status = db_apt.payment_status or appointment.get("payment_status") or "Paid"

        verified_payment_status = (
            "Paid"
            if str(raw_pay_status).strip().upper() in ("SUCCESS", "TEST_SUCCESS", "PAID")
            else str(raw_pay_status).strip().title()
        )
        verified_amount = (
            float(db_pay.amount)
            if (db_pay and db_pay.amount is not None)
            else float(db_apt.total_amount if db_apt.total_amount is not None else (db_apt.fee or appointment.get("fee") or 0.0))
        )
        verified_currency = (db_pay.currency if db_pay and db_pay.currency else "INR")
        verified_pay_ref = (
            (db_pay.cf_payment_id if db_pay else None)
            or db_apt.payment_reference
            or (db_pay.cf_order_id if db_pay else None)
            or db_apt.cf_order_id
            or appointment.get("payment_reference")
            or "Verified"
        )
        verified_patient_name = db_apt.patient_name or appointment.get("patient_name") or "Patient"
        verified_patient_email = _resolve_patient_recipient_email(db, db_apt, appointment.get("patient_email"))
        verified_patient_phone = (db_apt.patient_phone or appointment.get("patient_phone") or "").strip() or "Not provided"
        verified_doctor_name = db_apt.doctor_name or appointment.get("doctor_name") or "Consulting Doctor"
        verified_doctor_spec = db_apt.doctor_specialty or appointment.get("doctor_specialty") or "General Physician"
        verified_date = db_apt.date or appointment.get("date")
        verified_time = db_apt.time or appointment.get("time")
        verified_type = db_apt.type or appointment.get("type") or "online"
        verified_ref = db_apt.appointment_reference or appointment.get("reference") or appointment.get("appointment_reference") or apt_id
        verified_room_id = db_apt.meeting_room_id or appointment.get("meeting_room_id")
        verified_clinic = db_apt.clinic_name or appointment.get("clinic_name") or "Healvia Clinic"
        verified_symptoms = db_apt.symptoms or appointment.get("symptoms") or "General clinical consultation"
        verified_notes = (db_apt.notes or appointment.get("notes") or "").strip()
        shared_report_titles: List[str] = []
        try:
            share_rows = (
                db.query(AppointmentDocumentShare, MedicalDocument)
                .join(MedicalDocument, AppointmentDocumentShare.document_id == MedicalDocument.id)
                .filter(
                    AppointmentDocumentShare.appointment_id == apt_id,
                    AppointmentDocumentShare.status == "active",
                    AppointmentDocumentShare.consent_given.is_(True),
                    AppointmentDocumentShare.revoked_at.is_(None),
                )
                .all()
            )
            shared_report_titles = [
                (doc.title or doc.original_filename or "Medical Document")
                for _, doc in share_rows
            ]
        except Exception:
            shared_report_titles = []
        verified_doctor_email = _resolve_doctor_recipient_email(db, db_apt.doctor_id, appointment.get("doctor_email"))
    finally:
        db.close()

    ref_code = verified_ref
    is_online = str(verified_type).lower() == "online"
    mode_label = "Online" if is_online else "In-person"
    patient_name = verified_patient_name
    patient_email = verified_patient_email
    patient_phone = verified_patient_phone
    doctor_name = verified_doctor_name
    doctor_salutation = doctor_name if doctor_name.lower().startswith("dr") else f"Dr. {doctor_name}"
    doctor_email = verified_doctor_email
    doctor_spec = verified_doctor_spec
    room_id = verified_room_id
    pat_url = f"{app_url}/consultation/{room_id}?role=patient&name={quote_plus(patient_name)}" if (is_online and room_id) else f"{app_url}/patient/appointments"
    doc_url = f"{app_url}/consultation/{room_id}?role=doctor&name={quote_plus(doctor_name)}" if (is_online and room_id) else f"{app_url}/doctor/dashboard"
    payment_amount_display = f"{verified_currency} {verified_amount:.2f}" if verified_amount > 0 else "Verified"
    shared_docs_summary = (
        f"{len(shared_report_titles)} shared ({', '.join(shared_report_titles[:5])})"
        if shared_report_titles
        else "None shared yet"
    )

    pat_subject = "Your Appointment Has Been Confirmed – HEALVIA"
    pat_html = f"""<!DOCTYPE html>
<html><body style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Arial,sans-serif;background:#EDF5FA;padding:24px;color:#163B63;">
<div style="max-width:600px;margin:0 auto;background:#fff;border-radius:20px;border:1px solid #D5E4EF;overflow:hidden;">
  <div style="background:linear-gradient(135deg,#123D68,#163B63);color:#fff;padding:28px;">
    <span style="display:inline-block;padding:4px 12px;background:rgba(32,184,173,0.2);color:#20B8AD;border-radius:999px;font-size:11px;font-weight:700;text-transform:uppercase;">Appointment Booking Confirmation</span>
    <h1 style="margin:10px 0 4px;font-size:22px;">Your Appointment Has Been Confirmed</h1>
  </div>
  <div style="padding:28px;font-size:13.5px;line-height:1.6;">
    <p>Dear <strong>{patient_name}</strong>,</p>
    <p>Your appointment has been successfully booked through HEALVIA.</p>
    <p style="margin-bottom:8px;"><strong>Here are your appointment details:</strong></p>
    <div style="background:#F8FBFE;border:1px solid #DCECF8;border-radius:14px;padding:16px;margin:14px 0;">
      <div><strong>Patient Name:</strong> {patient_name}</div>
      <div><strong>Doctor Name:</strong> {doctor_name}</div>
      <div><strong>Doctor Specialization:</strong> {doctor_spec}</div>
      <div><strong>Appointment Date:</strong> {verified_date}</div>
      <div><strong>Appointment Time:</strong> {verified_time} (IST)</div>
      <div><strong>Consultation Type:</strong> {mode_label}</div>
      <div><strong>Appointment ID:</strong> {apt_id}</div>
      <div><strong>Booking Reference:</strong> {ref_code}</div>
      <div><strong>Payment Status:</strong> {verified_payment_status}</div>
      <div><strong>Amount Paid:</strong> {payment_amount_display}</div>
      <div><strong>Payment Reference:</strong> {verified_pay_ref}</div>
      <div><strong>Booking Status:</strong> <strong style="color:#059669;">Confirmed</strong></div>
      {"<div><strong>Clinic:</strong> " + str(verified_clinic) + "</div>" if not is_online else ""}
    </div>
    <p>Your appointment has been successfully scheduled with the selected doctor.<br/>Please log in to your HEALVIA account to view your appointment details.</p>
    <p><a href="{pat_url}" style="display:inline-block;padding:12px 24px;background:#258FE5;color:#fff;text-decoration:none;border-radius:999px;font-weight:600;">{"Join Video Consultation Room" if is_online else "View Appointment Details"} &rarr;</a></p>
    <p>Thank you for choosing HEALVIA.<br/>Regards,<br/><strong>HEALVIA Healthcare Team</strong></p>
  </div>
</div></body></html>"""

    pat_text = (
        f"HEALVIA Appointment Booking Confirmation\n\n"
        f"Dear {patient_name},\n\n"
        f"Your appointment has been successfully booked through HEALVIA.\n\n"
        f"Here are your appointment details:\n"
        f"Patient Name: {patient_name}\n"
        f"Doctor Name: {doctor_name}\n"
        f"Doctor Specialization: {doctor_spec}\n"
        f"Appointment Date: {verified_date}\n"
        f"Appointment Time: {verified_time} (IST)\n"
        f"Consultation Type: {mode_label}\n"
        f"Appointment ID: {apt_id}\n"
        f"Booking Reference: {ref_code}\n"
        f"Payment Status: {verified_payment_status}\n"
        f"Amount Paid: {payment_amount_display}\n"
        f"Payment Reference: {verified_pay_ref}\n"
        f"Booking Status: Confirmed\n"
        f"{'Clinic: ' + str(verified_clinic) + chr(10) if not is_online else ''}\n"
        f"Your appointment has been successfully scheduled with the selected doctor.\n"
        f"Please log in to your HEALVIA account to view your appointment details.\n"
        f"Access Link: {pat_url}\n\n"
        f"Thank you for choosing HEALVIA.\n\n"
        f"Regards,\n"
        f"HEALVIA Healthcare Team\n"
    )

    doc_subject = "New Patient Appointment Confirmed – HEALVIA"
    doc_html = f"""<!DOCTYPE html>
<html><body style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Arial,sans-serif;background:#EDF5FA;padding:24px;color:#163B63;">
<div style="max-width:600px;margin:0 auto;background:#fff;border-radius:20px;border:1px solid #D5E4EF;overflow:hidden;">
  <div style="background:linear-gradient(135deg,#163B63,#123D68);color:#fff;padding:28px;">
    <span style="display:inline-block;padding:4px 12px;background:rgba(37,143,229,0.25);color:#8FD0FF;border-radius:999px;font-size:11px;font-weight:700;text-transform:uppercase;">Doctor Schedule Notice</span>
    <h1 style="margin:10px 0 4px;font-size:22px;">New Patient Appointment Confirmed</h1>
  </div>
  <div style="padding:28px;font-size:13.5px;line-height:1.6;">
    <p>Dear <strong>{doctor_salutation}</strong>,</p>
    <p>A new patient appointment has been successfully booked through HEALVIA.</p>
    <p style="margin-bottom:8px;"><strong>Appointment Details:</strong></p>
    <div style="background:#F8FBFE;border:1px solid #DCECF8;border-radius:14px;padding:16px;margin:14px 0;">
      <div><strong>Doctor Name:</strong> {doctor_name}</div>
      <div><strong>Patient Name:</strong> {patient_name}</div>
      <div><strong>Patient Email:</strong> {patient_email or "Not provided"}</div>
      <div><strong>Patient Phone:</strong> {patient_phone}</div>
      <div><strong>Appointment Date:</strong> {verified_date}</div>
      <div><strong>Appointment Time:</strong> {verified_time} (IST)</div>
      <div><strong>Consultation Type:</strong> {mode_label}</div>
      <div><strong>Chief Concern:</strong> {verified_symptoms}</div>
      {"<div><strong>Patient Notes:</strong> " + verified_notes + "</div>" if verified_notes else ""}
      <div><strong>Shared Medical Reports:</strong> {shared_docs_summary}</div>
      <div><strong>Appointment ID:</strong> {apt_id}</div>
      <div><strong>Booking Reference:</strong> {ref_code}</div>
      <div><strong>Booking Status:</strong> <strong style="color:#059669;">Confirmed</strong></div>
    </div>
    <p>Please log in to your HEALVIA Doctor Dashboard to view the appointment details and manage your schedule.</p>
    <p><a href="{doc_url}" style="display:inline-block;padding:12px 24px;background:#20B8AD;color:#fff;text-decoration:none;border-radius:999px;font-weight:600;">{"Open Consultation Video Room" if is_online else "Open Doctor Dashboard"} &rarr;</a></p>
    <p>Thank you for being part of HEALVIA.<br/>Regards,<br/><strong>HEALVIA Healthcare Team</strong></p>
  </div>
</div></body></html>"""

    doc_text = (
        f"HEALVIA New Patient Appointment Confirmed\n\n"
        f"Dear {doctor_salutation},\n\n"
        f"A new patient appointment has been successfully booked through HEALVIA.\n\n"
        f"Appointment Details:\n"
        f"Doctor Name: {doctor_name}\n"
        f"Patient Name: {patient_name}\n"
        f"Patient Email: {patient_email or 'Not provided'}\n"
        f"Patient Phone: {patient_phone}\n"
        f"Appointment Date: {verified_date}\n"
        f"Appointment Time: {verified_time} (IST)\n"
        f"Consultation Type: {mode_label}\n"
        f"Chief Concern: {verified_symptoms}\n"
        f"{'Patient Notes: ' + verified_notes + chr(10) if verified_notes else ''}"
        f"Shared Medical Reports: {shared_docs_summary}\n"
        f"Appointment ID: {apt_id}\n"
        f"Booking Reference: {ref_code}\n"
        f"Booking Status: Confirmed\n\n"
        f"Please log in to your HEALVIA Doctor Dashboard to view the appointment details and manage your schedule.\n"
        f"Portal: {doc_url}\n\n"
        f"Thank you for being part of HEALVIA.\n\n"
        f"Regards,\n"
        f"HEALVIA Healthcare Team\n"
    )

    try:
        pat_res = send_notification_email(
            appointment_id=apt_id,
            recipient_email=patient_email,
            recipient_role="patient",
            recipient_name=patient_name,
            subject=pat_subject,
            html_content=pat_html,
            text_content=pat_text,
            idempotency_key=f"appointment-confirmation-patient-{apt_id}",
            notification_type="patient_confirmation",
        )
    except Exception as pat_exc:
        logger.warning(f"[Email] Patient confirmation email error for {apt_id}: {pat_exc}")
        pat_res = {
            "recipient_role": "patient",
            "recipient_email": patient_email,
            "notification_type": "patient_confirmation",
            "success": False,
            "status": "failed",
            "error": str(pat_exc),
        }

    try:
        doc_res = send_notification_email(
            appointment_id=apt_id,
            recipient_email=doctor_email,
            recipient_role="doctor",
            recipient_name=doctor_name,
            subject=doc_subject,
            html_content=doc_html,
            text_content=doc_text,
            idempotency_key=f"appointment-notification-doctor-{apt_id}",
            notification_type="doctor_notification",
        )
    except Exception as doc_exc:
        logger.warning(f"[Email] Doctor notification email error for {apt_id}: {doc_exc}")
        doc_res = {
            "recipient_role": "doctor",
            "recipient_email": doctor_email,
            "notification_type": "doctor_notification",
            "success": False,
            "status": "failed",
            "error": str(doc_exc),
        }

    return {"patient": pat_res, "doctor": doc_res}


def dispatch_doctor_documents_shared_email(
    *,
    appointment_id: str,
    appointment_reference: str,
    doctor_name: str,
    doctor_email: str,
    patient_name: str,
    date_str: str,
    time_str: str,
    report_titles: List[str],
    batch_key: str,
) -> Dict[str, Any]:
    """
    EVENT: MEDICAL_REPORTS_SHARED -> Recipient: DOCTOR ONLY.
    Notifies consulting doctor when a patient explicitly shares medical reports
    for a confirmed consultation. Contains zero financial/payment data.
    """
    import hashlib
    if not doctor_email:
        return {"recipient_role": "doctor", "success": False, "status": "skipped", "error": "Doctor email unavailable"}

    app_url = _get_app_url()
    dash_url = f"{app_url}/doctor/dashboard"
    digest = hashlib.sha256(f"{appointment_id}:{batch_key}".encode("utf-8")).hexdigest()[:12]
    count = len(report_titles)
    safe_titles = "".join(f"<li>{t}</li>" for t in report_titles[:10])
    subject = f"Patient Shared Medical Reports ({count}) – Healvia"
    html_content = f"""<!DOCTYPE html>
<html><body style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Arial,sans-serif;background:#EDF5FA;padding:24px;color:#163B63;">
<div style="max-width:600px;margin:0 auto;background:#fff;border-radius:20px;border:1px solid #D5E4EF;overflow:hidden;">
  <div style="background:linear-gradient(135deg,#163B63,#123D68);color:#fff;padding:28px;">
    <span style="display:inline-block;padding:4px 12px;background:rgba(32,184,173,0.22);color:#20B8AD;border-radius:999px;font-size:11px;font-weight:700;text-transform:uppercase;">Clinical Records Update</span>
    <h1 style="margin:10px 0 4px;font-size:22px;">Medical Reports Shared for Consultation</h1>
  </div>
  <div style="padding:28px;font-size:13.5px;line-height:1.6;">
    <p>Dear <strong>{doctor_name}</strong>,</p>
    <p><strong>{patient_name}</strong> has authorized and shared {count} medical report(s) with you prior to your confirmed consultation.</p>
    <div style="background:#F8FBFE;border:1px solid #DCECF8;border-radius:14px;padding:16px;margin:18px 0;">
      <div><strong>Appointment Reference:</strong> {appointment_reference}</div>
      <div><strong>Scheduled Slot:</strong> {date_str} at {time_str} (IST)</div>
      <div style="margin-top:8px;"><strong>Shared Reports ({count}):</strong><ul style="margin:6px 0 0 18px;padding:0;">{safe_titles}</ul></div>
    </div>
    <p><a href="{dash_url}" style="display:inline-block;padding:12px 24px;background:#244C3B;color:#fff;text-decoration:none;border-radius:999px;font-weight:600;">Review Shared Medical Records &rarr;</a></p>
  </div>
</div></body></html>"""
    text_content = (
        f"Healvia Clinical Records Update\n\n"
        f"Dear {doctor_name},\n"
        f"{patient_name} shared {count} medical report(s) for appointment {appointment_reference} "
        f"({date_str} at {time_str} IST): {', '.join(report_titles[:10])}.\n"
        f"Open Doctor Dashboard: {dash_url}\n"
    )
    return send_notification_email(
        appointment_id=appointment_id,
        recipient_email=doctor_email,
        recipient_role="doctor",
        recipient_name=doctor_name,
        subject=subject,
        html_content=html_content,
        text_content=text_content,
        idempotency_key=f"doctor-docs-shared-{appointment_id}-{digest}",
    )


def dispatch_payment_failed_email(
    *,
    payment: Dict[str, Any],
    order: Dict[str, Any],
    patient_name: str,
    patient_email: str,
    doctor_name: str,
    reason: str,
) -> Dict[str, Any]:
    """EVENT: PAYMENT_FAILED -> Recipient: PATIENT ONLY."""
    app_url = _get_app_url()
    pay_id = payment.get("id") or ""
    cf_order_id = payment.get("cf_order_id") or order.get("cf_order_id") or ""
    amount = float(payment.get("amount") or order.get("total_amount") or 0)
    reason_hash = hashlib.sha256((reason or "failed").encode("utf-8")).hexdigest()[:8]

    subject = "Payment Failed – Healvia Consultation"
    html = f"""<!DOCTYPE html>
<html><body style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Arial,sans-serif;background:#EDF5FA;padding:24px;color:#163B63;">
<div style="max-width:600px;margin:0 auto;background:#fff;border-radius:20px;border:1px solid #FECACA;overflow:hidden;">
  <div style="background:#991B1B;color:#fff;padding:24px;">
    <h1 style="margin:0;font-size:20px;">Payment Could Not Be Completed</h1>
  </div>
  <div style="padding:24px;font-size:13.5px;line-height:1.6;">
    <p>Dear <strong>{patient_name}</strong>,</p>
    <p>Your payment of <strong>INR {amount:.2f}</strong> for consultation with <strong>{doctor_name}</strong> was not completed.</p>
    <div style="background:#FEF2F2;border:1px solid #FECACA;border-radius:12px;padding:14px;margin:14px 0;">
      <div><strong>Order ID:</strong> {cf_order_id}</div>
      <div><strong>Status:</strong> FAILED</div>
      <div><strong>Reason:</strong> {reason}</div>
    </div>
    <p>No appointment was confirmed for this failed attempt. You may retry checkout from your bookings or doctor profile.</p>
    <p><a href="{app_url}/checkout?order_id={cf_order_id}" style="display:inline-block;padding:12px 24px;background:#258FE5;color:#fff;text-decoration:none;border-radius:999px;font-weight:600;">Retry Payment &rarr;</a></p>
  </div>
</div></body></html>"""

    text = (
        f"Healvia Payment Failed Notice\n\n"
        f"Dear {patient_name},\n"
        f"Your payment of INR {amount:.2f} for {doctor_name} failed ({reason}).\n"
        f"Order ID: {cf_order_id}\nNo appointment was confirmed.\n"
        f"Retry here: {app_url}/checkout?order_id={cf_order_id}\n"
    )

    return send_notification_email(
        appointment_id=order.get("id") or pay_id,
        recipient_email=patient_email,
        recipient_role="patient",
        recipient_name=patient_name,
        subject=subject,
        html_content=html,
        text_content=text,
        idempotency_key=f"payment-failed-patient-{pay_id}-{reason_hash}",
    )


def dispatch_refund_processed_email(
    *,
    payment: Dict[str, Any],
    order: Dict[str, Any],
    patient_name: str,
    patient_email: str,
    refund_amount: float,
    refund_id: str,
    reason: str,
) -> Dict[str, Any]:
    """EVENT: REFUND_PROCESSED -> Recipient: PATIENT ONLY."""
    app_url = _get_app_url()
    pay_id = payment.get("id") or ""
    cf_order_id = payment.get("cf_order_id") or order.get("cf_order_id") or ""

    subject = "Refund Processed – Healvia"
    html = f"""<!DOCTYPE html>
<html><body style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Arial,sans-serif;background:#EDF5FA;padding:24px;color:#163B63;">
<div style="max-width:600px;margin:0 auto;background:#fff;border-radius:20px;border:1px solid #D5E4EF;overflow:hidden;">
  <div style="background:#163B63;color:#fff;padding:24px;">
    <h1 style="margin:0;font-size:20px;">Refund Initiated & Processed</h1>
  </div>
  <div style="padding:24px;font-size:13.5px;line-height:1.6;">
    <p>Dear <strong>{patient_name}</strong>,</p>
    <p>A refund of <strong>INR {refund_amount:.2f}</strong> has been processed via Cashfree back to your original payment method.</p>
    <div style="background:#F8FBFE;border:1px solid #DCECF8;border-radius:12px;padding:14px;margin:14px 0;">
      <div><strong>Refund Reference:</strong> {refund_id}</div>
      <div><strong>Order ID:</strong> {cf_order_id}</div>
      <div><strong>Amount Refunded:</strong> INR {refund_amount:.2f}</div>
      <div><strong>Reason:</strong> {reason}</div>
    </div>
    <p><a href="{app_url}/patient/payments">View Payment History</a></p>
  </div>
</div></body></html>"""

    text = (
        f"Healvia Refund Processed\n\n"
        f"Dear {patient_name},\n"
        f"Refund of INR {refund_amount:.2f} processed.\n"
        f"Refund ID: {refund_id}\nOrder ID: {cf_order_id}\nReason: {reason}\n"
    )

    return send_notification_email(
        appointment_id=payment.get("booking_id") or pay_id,
        recipient_email=patient_email,
        recipient_role="patient",
        recipient_name=patient_name,
        subject=subject,
        html_content=html,
        text_content=text,
        idempotency_key=f"refund-processed-patient-{pay_id}",
    )


def dispatch_appointment_cancelled_emails(appointment: Dict[str, Any], reason: str) -> Dict[str, Any]:
    """EVENT: APPOINTMENT_CANCELLED -> Recipients: Patient AND Doctor."""
    apt_id = appointment.get("id") or ""
    ref_code = appointment.get("reference") or appointment.get("appointment_reference") or apt_id
    patient_name = appointment.get("patient_name") or "Patient"
    patient_email = (appointment.get("patient_email") or "").strip()
    doctor_name = appointment.get("doctor_name") or "Consulting Doctor"
    doctor_email = (appointment.get("doctor_email") or "").strip()
    if (_is_placeholder_email(doctor_email) or _is_placeholder_email(patient_email)) and apt_id:
        db = SessionLocal()
        try:
            db_apt = db.query(Appointment).filter_by(id=apt_id).first()
            if db_apt:
                if _is_placeholder_email(patient_email):
                    patient_email = _resolve_patient_recipient_email(db, db_apt, patient_email)
                if _is_placeholder_email(doctor_email):
                    doctor_email = _resolve_doctor_recipient_email(db, db_apt.doctor_id, doctor_email)
        finally:
            db.close()

    pat_subject = "Appointment Cancelled – Healvia"
    pat_text = (
        f"Dear {patient_name},\n\n"
        f"Your consultation with {doctor_name} on {appointment.get('date')} at {appointment.get('time')} "
        f"(Ref: {ref_code}) has been cancelled.\nReason: {reason}\n"
    )
    pat_html = f"<p>Dear <strong>{patient_name}</strong>,</p><p>Your consultation with <strong>{doctor_name}</strong> on {appointment.get('date')} at {appointment.get('time')} (Ref: {ref_code}) has been cancelled.</p><p><strong>Reason:</strong> {reason}</p>"

    doc_subject = "Appointment Cancellation Notice – Healvia"
    doc_text = (
        f"Dear {doctor_name},\n\n"
        f"The consultation with {patient_name} on {appointment.get('date')} at {appointment.get('time')} "
        f"(Ref: {ref_code}) has been cancelled and the slot is released.\nReason: {reason}\n"
    )
    doc_html = f"<p>Dear <strong>{doctor_name}</strong>,</p><p>The consultation with <strong>{patient_name}</strong> on {appointment.get('date')} at {appointment.get('time')} (Ref: {ref_code}) has been cancelled and the slot is released.</p><p><strong>Reason:</strong> {reason}</p>"

    pat_res = send_notification_email(
        appointment_id=apt_id,
        recipient_email=patient_email,
        recipient_role="patient",
        recipient_name=patient_name,
        subject=pat_subject,
        html_content=pat_html,
        text_content=pat_text,
        idempotency_key=f"appointment-cancelled-patient-{apt_id}",
    )
    doc_res = send_notification_email(
        appointment_id=apt_id,
        recipient_email=doctor_email,
        recipient_role="doctor",
        recipient_name=doctor_name,
        subject=doc_subject,
        html_content=doc_html,
        text_content=doc_text,
        idempotency_key=f"appointment-cancelled-doctor-{apt_id}",
    )
    return {"patient": pat_res, "doctor": doc_res}


def dispatch_admin_test_email(recipient_email: str) -> Dict[str, Any]:
    """Dispatches a non-sensitive system verification email to an administrator address."""
    batch_id = f"test-{uuid.uuid4().hex[:8].upper()}"
    ts_str = datetime.utcnow().isoformat() + "Z"
    app_url = _get_app_url()
    subject = f"[Healvia Verification] Live Gmail OAuth 2.0 API Test ({batch_id})"
    html = (
        f"<html><body style='font-family:Arial,sans-serif;padding:20px;'>"
        f"<h2>Healvia Gmail OAuth 2.0 Verified</h2>"
        f"<p>Live delivery succeeded using persistent backend OAuth credentials.</p>"
        f"<ul><li><strong>Batch ID:</strong> {batch_id}</li>"
        f"<li><strong>Timestamp:</strong> {ts_str}</li>"
        f"<li><strong>Portal:</strong> {app_url}</li></ul>"
        f"</body></html>"
    )
    text = f"Healvia Gmail OAuth 2.0 Verified\nBatch ID: {batch_id}\nTimestamp: {ts_str}\nPortal: {app_url}\n"
    return send_notification_email(
        appointment_id=batch_id,
        recipient_email=recipient_email,
        recipient_role="admin",
        recipient_name="System Administrator",
        subject=subject,
        html_content=html,
        text_content=text,
        idempotency_key=f"test-email-{batch_id}",
        notification_type="admin_test",
    )


def retry_appointment_emails(appointment_id: str) -> Dict[str, Any]:
    """
    Safely retries any unsent or failed confirmation notifications for a confirmed appointment
    without duplicating already-sent emails.
    """
    return dispatch_appointment_confirmed_emails({"id": appointment_id})


def get_email_delivery_logs(
    appointment_id: Optional[str] = None,
    limit: int = 50,
) -> List[Dict[str, Any]]:
    """Returns structured email delivery audit logs including notification_type, status, message_id, and errors."""
    db = SessionLocal()
    try:
        query = db.query(EmailNotificationLog).order_by(EmailNotificationLog.created_at.desc())
        if appointment_id:
            query = query.filter_by(appointment_id=appointment_id)
        rows = query.limit(max(1, min(int(limit or 50), 200))).all()
        return [
            {
                "id": r.id,
                "appointment_id": r.appointment_id,
                "recipient_email": r.recipient_email,
                "recipient_role": r.recipient_role,
                "recipient_name": r.recipient_name,
                "notification_type": r.notification_type or _infer_notification_type(r.recipient_role or "", r.idempotency_key or ""),
                "subject": r.subject,
                "status": r.status,
                "delivery_provider": r.delivery_provider,
                "message_id": r.message_id,
                "error_message": r.error_message,
                "retry_count": r.retry_count or 0,
                "idempotency_key": r.idempotency_key,
                "sent_at": r.sent_at.isoformat() if r.sent_at else None,
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "updated_at": r.updated_at.isoformat() if r.updated_at else None,
            }
            for r in rows
        ]
    finally:
        db.close()
