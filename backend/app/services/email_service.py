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
import time
import uuid
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.header import Header
from pathlib import Path
from typing import Any, Dict, Optional

import requests

try:
    from backend.app.db.database import SessionLocal
    from backend.app.db.models import EmailNotificationLog, OAuthToken
except ImportError:
    from app.db.database import SessionLocal
    from app.db.models import EmailNotificationLog, OAuthToken

logger = logging.getLogger("healvia.email")
logger.setLevel(logging.INFO)

_SERVICE_DIR = Path(__file__).resolve().parent
_TOKEN_FILE = _SERVICE_DIR.parent.parent / "storage" / "tokens" / "gmail_oauth.json"


def _get_app_url() -> str:
    return (
        os.getenv("NEXT_PUBLIC_APP_URL")
        or os.getenv("FRONTEND_URL")
        or "https://healthcare-doctor-consultation.vercel.app"
    ).rstrip("/")


def _load_gmail_oauth_credentials() -> Optional[Dict[str, Any]]:
    """Loads Gmail OAuth tokens from DB, local token file, or environment variables."""
    db = SessionLocal()
    try:
        tok = db.query(OAuthToken).filter_by(id="gmail").first()
        if tok and (tok.refresh_token or tok.access_token):
            expires_ms = tok.expires_at or 0
            if expires_ms and expires_ms < 10_000_000_000:
                expires_ms = expires_ms * 1000
            return {
                "account_email": tok.account_email or os.getenv("GMAIL_SENDER_EMAIL", "adminhealthcare4@gmail.com"),
                "access_token": tok.access_token,
                "refresh_token": tok.refresh_token,
                "expires_at_ms": expires_ms,
            }
    except Exception as exc:
        logger.debug(f"[Email] Could not inspect oauth_tokens table: {exc}")
    finally:
        db.close()

    if _TOKEN_FILE.exists():
        try:
            data = json.loads(_TOKEN_FILE.read_text(encoding="utf-8"))
            if data.get("refresh_token") or data.get("access_token"):
                return {
                    "account_email": data.get("account_email") or os.getenv("GMAIL_SENDER_EMAIL", "adminhealthcare4@gmail.com"),
                    "access_token": data.get("access_token"),
                    "refresh_token": data.get("refresh_token"),
                    "expires_at_ms": int(data.get("expires_at") or 0),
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
            "expires_at_ms": int(time.time() * 1000) + 300_000 if env_access else 0,
        }
    return None


def _get_valid_gmail_access_token() -> Optional[Dict[str, str]]:
    """Returns {'access_token': ..., 'sender_email': ...}, refreshing via Google OAuth2 if needed."""
    creds = _load_gmail_oauth_credentials()
    if not creds:
        return None

    now_ms = int(time.time() * 1000)
    access_token = creds.get("access_token")
    expires_ms = int(creds.get("expires_at_ms") or 0)
    sender_email = creds.get("account_email") or "adminhealthcare4@gmail.com"

    if access_token and expires_ms > now_ms + 120_000:
        return {"access_token": access_token, "sender_email": sender_email}

    refresh_token = creds.get("refresh_token")
    client_id = (os.getenv("GOOGLE_CLIENT_ID") or os.getenv("GMAIL_CLIENT_ID") or "").strip()
    client_secret = (os.getenv("GOOGLE_CLIENT_SECRET") or os.getenv("GMAIL_CLIENT_SECRET") or "").strip()

    if refresh_token and client_id and client_secret:
        try:
            resp = requests.post(
                "https://oauth2.googleapis.com/token",
                data={
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "refresh_token": refresh_token,
                    "grant_type": "refresh_token",
                },
                timeout=10,
            )
            if resp.status_code == 200:
                tok_json = resp.json()
                new_access = tok_json.get("access_token")
                expires_in = int(tok_json.get("expires_in") or 3600)
                if new_access:
                    db = SessionLocal()
                    try:
                        rec = db.query(OAuthToken).filter_by(id="gmail").first()
                        exp_sec = int(time.time()) + expires_in
                        if rec:
                            rec.access_token = new_access
                            rec.expires_at = exp_sec
                            rec.updated_at = datetime.utcnow()
                        else:
                            db.add(
                                OAuthToken(
                                    id="gmail",
                                    provider="google",
                                    account_email=sender_email,
                                    access_token=new_access,
                                    refresh_token=refresh_token,
                                    scope=tok_json.get("scope", "https://www.googleapis.com/auth/gmail.send"),
                                    token_type="Bearer",
                                    expires_at=exp_sec,
                                    created_at=datetime.utcnow(),
                                    updated_at=datetime.utcnow(),
                                )
                            )
                        db.commit()
                    except Exception:
                        db.rollback()
                    finally:
                        db.close()
                    return {"access_token": new_access, "sender_email": sender_email}
        except Exception as exc:
            logger.warning(f"[Email] OAuth token refresh failed: {exc}")

    if access_token:
        return {"access_token": access_token, "sender_email": sender_email}
    return None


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
    error_message: Optional[str] = None,
    retry_count: int = 0,
) -> Dict[str, Any]:
    db = SessionLocal()
    try:
        if idempotency_key:
            existing = db.query(EmailNotificationLog).filter_by(idempotency_key=idempotency_key).first()
            if existing:
                if existing.status == "sent":
                    return {"id": existing.id, "status": "duplicate"}
                # Update previous failed attempt
                existing.recipient_email = recipient_email
                existing.recipient_role = recipient_role
                existing.recipient_name = recipient_name
                existing.subject = subject
                existing.body_html = html_content
                existing.body_text = text_content
                existing.status = status
                existing.error_message = error_message
                existing.retry_count = retry_count
                existing.sent_at = datetime.utcnow()
                db.commit()
                return {"id": existing.id, "status": status}

        item = EmailNotificationLog(
            id=f"eml-{uuid.uuid4().hex[:12]}",
            appointment_id=appointment_id,
            recipient_email=recipient_email,
            recipient_role=recipient_role,
            recipient_name=recipient_name,
            subject=subject,
            body_html=html_content,
            body_text=text_content,
            idempotency_key=idempotency_key,
            status=status,
            delivery_provider="gmail_api",
            error_message=error_message,
            retry_count=retry_count,
            sent_at=datetime.utcnow(),
        )
        db.add(item)
        db.commit()
        return {"id": item.id, "status": status}
    except Exception as exc:
        db.rollback()
        logger.warning(f"[Email] Failed writing EmailNotificationLog: {exc}")
        return {"status": status}
    finally:
        db.close()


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
) -> Dict[str, Any]:
    """Dispatches a single notification email via Gmail REST API with idempotency protection."""
    clean_to = (recipient_email or "").strip()
    if not clean_to or "@" not in clean_to:
        return {
            "recipient_role": recipient_role,
            "recipient_email": clean_to,
            "success": False,
            "status": "failed",
            "error": "Missing or invalid recipient email.",
        }

    existing = _is_email_already_sent(idempotency_key)
    if existing:
        return {
            "recipient_role": recipient_role,
            "recipient_email": clean_to,
            "success": True,
            "status": "duplicate",
            "message_id": existing.id,
        }

    token_info = _get_valid_gmail_access_token()
    if not token_info:
        err_msg = "Gmail OAuth access token unavailable in this runtime."
        _record_email_log(
            appointment_id=appointment_id,
            recipient_email=clean_to,
            recipient_role=recipient_role,
            recipient_name=recipient_name,
            subject=subject,
            html_content=html_content,
            text_content=text_content,
            idempotency_key=idempotency_key,
            status="failed",
            error_message=err_msg,
        )
        return {
            "recipient_role": recipient_role,
            "recipient_email": clean_to,
            "success": False,
            "status": "failed",
            "error": err_msg,
        }

    sender_email = token_info["sender_email"]
    msg = MIMEMultipart("alternative")
    msg["From"] = f"\"Healvia Healthcare Platform\" <{sender_email}>"
    msg["To"] = clean_to
    msg["Subject"] = str(Header(subject, "utf-8"))
    msg.attach(MIMEText(text_content, "plain", "utf-8"))
    msg.attach(MIMEText(html_content, "html", "utf-8"))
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
                msg_id = resp.json().get("id")
                _record_email_log(
                    appointment_id=appointment_id,
                    recipient_email=clean_to,
                    recipient_role=recipient_role,
                    recipient_name=recipient_name,
                    subject=subject,
                    html_content=html_content,
                    text_content=text_content,
                    idempotency_key=idempotency_key,
                    status="sent",
                    retry_count=attempt - 1,
                )
                return {
                    "recipient_role": recipient_role,
                    "recipient_email": clean_to,
                    "success": True,
                    "status": "sent",
                    "message_id": msg_id,
                }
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
        status="failed",
        error_message=last_error,
        retry_count=2,
    )
    return {
        "recipient_role": recipient_role,
        "recipient_email": clean_to,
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
    Strictly invoked ONLY AFTER Appointment is confirmed in DB.
    Doctor receives appointment details ONLY (NO patient payment receipt).
    """
    app_url = _get_app_url()
    apt_id = appointment.get("id") or ""
    ref_code = appointment.get("reference") or appointment.get("appointment_reference") or apt_id
    is_online = (appointment.get("type") or "online") == "online"
    mode_label = "Online Video Consultation" if is_online else "In-Person Clinical Visit"
    patient_name = appointment.get("patient_name") or "Patient"
    patient_email = appointment.get("patient_email") or ""
    doctor_name = appointment.get("doctor_name") or "Consulting Doctor"
    doctor_email = appointment.get("doctor_email") or ""
    doctor_spec = appointment.get("doctor_specialty") or "General Physician"
    room_id = appointment.get("meeting_room_id")
    pat_url = f"{app_url}/consultation/{room_id}?role=patient&name={patient_name}" if (is_online and room_id) else f"{app_url}/patient/appointments"
    doc_url = f"{app_url}/consultation/{room_id}?role=doctor&name={doctor_name}" if (is_online and room_id) else f"{app_url}/doctor/dashboard"

    pat_subject = "Appointment Booking Confirmation – Healvia"
    pat_html = f"""<!DOCTYPE html>
<html><body style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Arial,sans-serif;background:#EDF5FA;padding:24px;color:#163B63;">
<div style="max-width:600px;margin:0 auto;background:#fff;border-radius:20px;border:1px solid #D5E4EF;overflow:hidden;">
  <div style="background:linear-gradient(135deg,#123D68,#163B63);color:#fff;padding:28px;">
    <span style="display:inline-block;padding:4px 12px;background:rgba(32,184,173,0.2);color:#20B8AD;border-radius:999px;font-size:11px;font-weight:700;text-transform:uppercase;">Appointment Confirmed</span>
    <h1 style="margin:10px 0 4px;font-size:22px;">Your Consultation Is Confirmed</h1>
  </div>
  <div style="padding:28px;font-size:13.5px;line-height:1.6;">
    <p>Dear <strong>{patient_name}</strong>,</p>
    <p>Your appointment with <strong>{doctor_name}</strong> ({doctor_spec}) has been confirmed.</p>
    <div style="background:#F8FBFE;border:1px solid #DCECF8;border-radius:14px;padding:16px;margin:18px 0;">
      <div><strong>Doctor:</strong> {doctor_name} ({doctor_spec})</div>
      <div><strong>Date:</strong> {appointment.get("date")}</div>
      <div><strong>Time:</strong> {appointment.get("time")} (IST)</div>
      <div><strong>Consultation Type:</strong> {mode_label}</div>
      <div><strong>Booking Reference:</strong> {ref_code}</div>
      <div><strong>Appointment ID:</strong> {apt_id}</div>
      {"<div><strong>Clinic:</strong> " + str(appointment.get("clinic_name") or "Healvia Clinic") + "</div>" if not is_online else ""}
    </div>
    <p><a href="{pat_url}" style="display:inline-block;padding:12px 24px;background:#258FE5;color:#fff;text-decoration:none;border-radius:999px;font-weight:600;">{"Join Video Consultation Room" if is_online else "View Appointment Details"} &rarr;</a></p>
    <p style="font-size:12px;color:#64748B;">Joining Instructions: Join 5 minutes before your slot with camera/microphone ready and keep relevant medical reports handy.</p>
  </div>
</div></body></html>"""

    pat_text = (
        f"Healvia Appointment Booking Confirmation\n\n"
        f"Dear {patient_name},\n"
        f"Your consultation with {doctor_name} ({doctor_spec}) is confirmed.\n"
        f"- Date: {appointment.get('date')}\n"
        f"- Time: {appointment.get('time')} (IST)\n"
        f"- Mode: {mode_label}\n"
        f"- Booking Reference: {ref_code}\n"
        f"- Join/Manage: {pat_url}\n"
    )

    doc_subject = "New Appointment Booked – Healvia"
    doc_html = f"""<!DOCTYPE html>
<html><body style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Arial,sans-serif;background:#EDF5FA;padding:24px;color:#163B63;">
<div style="max-width:600px;margin:0 auto;background:#fff;border-radius:20px;border:1px solid #D5E4EF;overflow:hidden;">
  <div style="background:linear-gradient(135deg,#163B63,#123D68);color:#fff;padding:28px;">
    <span style="display:inline-block;padding:4px 12px;background:rgba(37,143,229,0.25);color:#8FD0FF;border-radius:999px;font-size:11px;font-weight:700;text-transform:uppercase;">Doctor Schedule Notice</span>
    <h1 style="margin:10px 0 4px;font-size:22px;">New Appointment Scheduled</h1>
  </div>
  <div style="padding:28px;font-size:13.5px;line-height:1.6;">
    <p>Dear <strong>{doctor_name}</strong>,</p>
    <p>A new patient consultation has been confirmed on your clinical calendar.</p>
    <div style="background:#F8FBFE;border:1px solid #DCECF8;border-radius:14px;padding:16px;margin:18px 0;">
      <div><strong>Patient Name:</strong> {patient_name}</div>
      <div><strong>Date:</strong> {appointment.get("date")}</div>
      <div><strong>Time:</strong> {appointment.get("time")} (IST)</div>
      <div><strong>Consultation Type:</strong> {mode_label}</div>
      <div><strong>Chief Concern:</strong> {appointment.get("symptoms") or "General clinical consultation"}</div>
      <div><strong>Booking Reference:</strong> {ref_code}</div>
      <div><strong>Appointment ID:</strong> {apt_id}</div>
    </div>
    <p><a href="{doc_url}" style="display:inline-block;padding:12px 24px;background:#20B8AD;color:#fff;text-decoration:none;border-radius:999px;font-weight:600;">{"Open Consultation Video Room" if is_online else "Open Doctor Dashboard"} &rarr;</a></p>
  </div>
</div></body></html>"""

    doc_text = (
        f"Healvia New Appointment Notification\n\n"
        f"Dear {doctor_name},\n"
        f"A new patient appointment is confirmed on your schedule:\n"
        f"- Patient: {patient_name}\n"
        f"- Date: {appointment.get('date')}\n"
        f"- Time: {appointment.get('time')} (IST)\n"
        f"- Mode: {mode_label}\n"
        f"- Symptoms: {appointment.get('symptoms') or 'General clinical consultation'}\n"
        f"- Booking Reference: {ref_code}\n"
        f"- Portal: {doc_url}\n"
    )

    pat_res = send_notification_email(
        appointment_id=apt_id,
        recipient_email=patient_email,
        recipient_role="patient",
        recipient_name=patient_name,
        subject=pat_subject,
        html_content=pat_html,
        text_content=pat_text,
        idempotency_key=f"appointment-confirmation-patient-{apt_id}",
    )

    doc_res = send_notification_email(
        appointment_id=apt_id,
        recipient_email=doctor_email,
        recipient_role="doctor",
        recipient_name=doctor_name,
        subject=doc_subject,
        html_content=doc_html,
        text_content=doc_text,
        idempotency_key=f"appointment-notification-doctor-{apt_id}",
    )
    return {"patient": pat_res, "doctor": doc_res}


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
    patient_email = appointment.get("patient_email") or ""
    doctor_name = appointment.get("doctor_name") or "Consulting Doctor"
    doctor_email = appointment.get("doctor_email") or ""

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
