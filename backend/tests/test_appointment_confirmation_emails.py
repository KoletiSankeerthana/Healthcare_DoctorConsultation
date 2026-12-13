"""
Comprehensive Appointment Confirmation & Notification Email Test Suite.
Covers all required scenarios against isolated SQLite databases with mocked Gmail responses:
  1. Successful appointment payment -> both patient and doctor receive confirmation emails
  2. Failed payment -> no appointment confirmation email is sent
  3. Duplicate webhook -> no duplicate confirmation emails
  4. Patient email failure -> doctor email is still sent (and safe retry recovers only patient)
  5. Doctor email failure -> patient email is still sent (and safe retry recovers only doctor)
  6. Missing recipient email -> records clear failure without crashing booking
  7. Local bridge path & FastAPI deployed Cashfree path -> both trigger notifications, track Pending->Sent/Failed
  8. Admin Live Test Email remains operational and unaffected; Gmail 200 without message_id does not falsely mark Sent.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_isolated_env(tmp_path: Path, payment_mode: str = "cashfree") -> dict:
    db_path = tmp_path / "appointment_emails_test.db"
    storage_dir = tmp_path / "storage" / "documents"
    creds_dir = tmp_path / "storage" / "doctor_credentials"
    tokens_dir = tmp_path / "storage" / "tokens"
    for d in (storage_dir, creds_dir, tokens_dir):
        d.mkdir(parents=True, exist_ok=True)

    env = os.environ.copy()
    for k in (
        "RENDER",
        "RENDER_SERVICE_ID",
        "ENVIRONMENT",
        "DATABASE_URL",
        "GMAIL_REFRESH_TOKEN",
        "GOOGLE_REFRESH_TOKEN",
        "GMAIL_ACCESS_TOKEN",
        "GOOGLE_OAUTH_ACCESS_TOKEN",
        "SMTP_PASS",
        "SMTP_PASSWORD",
        "GMAIL_APP_PASSWORD",
        "SMTP_USER",
        "SMTP_HOST",
    ):
        env.pop(k, None)

    env["SQLITE_DB_PATH"] = str(db_path)
    env["STORAGE_DIR"] = str(storage_dir)
    env["DOCTOR_CREDENTIALS_DIR"] = str(creds_dir)
    env["TOKENS_DIR"] = str(tokens_dir)
    env["STRICT_DB_PERSISTENCE"] = "true"
    env["ALLOW_NEW_PRODUCTION_DB"] = "true"
    env["PAYMENT_MODE"] = payment_mode
    env["CASHFREE_ENV"] = "SANDBOX"
    env["CASHFREE_APP_ID"] = "TEST1234567890SYNTHETIC"
    env["CASHFREE_SECRET_KEY"] = "cfsk_ma_test_synthetic_secret_key_0000"
    env["CASHFREE_WEBHOOK_SECRET"] = "synthetic_webhook_secret"
    env["SECRET_KEY"] = "test-apt-email-secret-key-0123456789abcdef"
    env["GOOGLE_CLIENT_ID"] = "synthetic-client.apps.googleusercontent.com"
    env["GOOGLE_CLIENT_SECRET"] = "synthetic_client_secret"
    env["GMAIL_SENDER_EMAIL"] = "adminhealthcare4@gmail.com"
    env["ADMIN_NOTIFICATION_EMAIL"] = "adminhealthcare4@gmail.com"
    return env


def test_appointment_confirmation_all_payment_webhook_and_failure_scenarios(tmp_path: Path):
    env = _make_isolated_env(tmp_path, payment_mode="cashfree")

    script = r'''
import base64
import hashlib
import hmac
import json
import runpy
import time
import uuid
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.db.database import SessionLocal
from backend.app.db.models import (
    Appointment,
    DoctorAvailability,
    DoctorDateAvailability,
    DoctorProfile,
    DoctorVerificationApplication,
    EmailNotificationLog,
    OAuthToken,
    PatientProfile,
    User,
    UserSession,
)
from backend.app.services.auth_service import hash_password
from backend.app.services.email_service import (
    dispatch_appointment_confirmed_emails,
    retry_appointment_emails,
)

def next_weekday_str():
    d = datetime.utcnow().date() + timedelta(days=2)
    while d.weekday() == 6:  # skip Sunday
        d += timedelta(days=1)
    return d.strftime("%Y-%m-%d")

target_date = next_weekday_str()

db = SessionLocal()
try:
    db.add(User(
        id="usr-adm-t", email="admin.scen@healvia.test", phone="+919777000001",
        password_hash=hash_password("Pass@2026"), role="admin", full_name="Admin User",
        is_active=True, is_verified=True,
    ))
    db.add(User(
        id="usr-doc-t", email="doctor.real@healvia.test", phone="+919777000002",
        password_hash=hash_password("Pass@2026"), role="doctor", full_name="Dr Real Specialist",
        is_active=True, is_verified=True, doctor_id="doc-real-1",
    ))
    db.add(DoctorProfile(
        id="doc-real-1", name="Dr Real Specialist", title="Cardiologist",
        specialty="Cardiology", specialty_slug="cardiology",
        qualifications=["MBBS", "DM"], consultation_types=["online", "in-person"],
        languages=["English"], expertise=["Cardiology"], registration_number="REG-REAL-1",
        experience_years=12, consultation_fee=750.0, verified=True, clinic_name="Healvia Heart Center",
    ))
    db.flush()
    db.add(DoctorVerificationApplication(
        id="dva-real-1", doctor_id="doc-real-1", application_reference="DVA-REAL-1",
        status="approved", personal_info={"fullName": "Dr Real Specialist", "email": "doctor.real@healvia.test"},
        professional_info={"specialty": "Cardiology"},
        registration_info={"registrationNumber": "REG-REAL-1"},
    ))
    for wd in range(6):
        db.add(DoctorAvailability(
            id=f"dav-real-{wd}", doctor_id="doc-real-1", weekday=wd,
            start_time="09:00", end_time="17:00", consultation_duration=30,
            buffer_duration=5, timezone="Asia/Kolkata", is_active=True,
            consultation_modes=["online", "in-person"],
        ))
    db.add(DoctorDateAvailability(
        id="dda-real-t", doctor_id="doc-real-1", availability_date=target_date,
        start_time="09:00", end_time="17:00", appointment_duration=30,
        buffer_duration=0, availability_status="available", consultation_modes=["online", "in-person"],
    ))

    # Doctor with NO registered email anywhere (missing email scenario)
    db.add(DoctorProfile(
        id="doc-noemail-1", name="Dr No Email", title="Physician",
        specialty="General Physician", specialty_slug="general-physician",
        qualifications=["MBBS"], consultation_types=["online", "in-person"],
        languages=["English"], expertise=["General Physician"], registration_number="REG-NOEMAIL-1",
        experience_years=6, consultation_fee=400.0, verified=True, clinic_name="Healvia General Clinic",
    ))
    db.flush()
    db.add(DoctorVerificationApplication(
        id="dva-noemail-1", doctor_id="doc-noemail-1", application_reference="DVA-NOEMAIL-1",
        status="approved", personal_info={"fullName": "Dr No Email"},
        professional_info={"specialty": "General Physician"},
        registration_info={"registrationNumber": "REG-NOEMAIL-1"},
    ))
    for wd in range(6):
        db.add(DoctorAvailability(
            id=f"dav-noemail-{wd}", doctor_id="doc-noemail-1", weekday=wd,
            start_time="09:00", end_time="17:00", consultation_duration=30,
            buffer_duration=5, timezone="Asia/Kolkata", is_active=True,
            consultation_modes=["online", "in-person"],
        ))

    db.add(User(
        id="usr-pat-t", email="patient.real@healvia.test", phone="+919777000003",
        password_hash=hash_password("Pass@2026"), role="patient", full_name="Real Patient",
        is_active=True, is_verified=True,
    ))
    db.flush()
    db.add(PatientProfile(
        id="pat-real-1", user_id="usr-pat-t", full_name="Real Patient",
        email="patient.real@healvia.test", phone="+919777000003",
    ))

    # Patient with NO email anywhere (for missing-patient-email test)
    db.add(User(
        id="usr-pat-nomail", email="", phone="+919777000004",
        password_hash=hash_password("Pass@2026"), role="patient", full_name="NoMail Patient",
        is_active=True, is_verified=True,
    ))
    db.flush()
    db.add(PatientProfile(
        id="pat-nomail-1", user_id="usr-pat-nomail", full_name="NoMail Patient",
        email="", phone="+919777000004",
    ))

    db.add(OAuthToken(
        id="gmail", provider="google", account_email="adminhealthcare4@gmail.com",
        access_token="ya29.valid_test_token", refresh_token="1//0valid_refresh",
        scope="https://www.googleapis.com/auth/gmail.send", token_type="Bearer",
        expires_at=int(time.time()) + 3600,
    ))

    tok_adm = f"tok-adm-{uuid.uuid4().hex}"
    tok_pat = f"tok-pat-{uuid.uuid4().hex}"
    db.add(UserSession(id="sess-adm", session_token=tok_adm, user_id="usr-adm-t", role="admin", is_revoked=False, expires_at=datetime.utcnow() + timedelta(days=1)))
    db.add(UserSession(id="sess-pat", session_token=tok_pat, user_id="usr-pat-t", role="patient", is_revoked=False, expires_at=datetime.utcnow() + timedelta(days=1)))
    db.commit()
finally:
    db.close()

client = TestClient(app)
adm_hdrs = {"Authorization": f"Bearer {tok_adm}"}
pat_hdrs = {"Authorization": f"Bearer {tok_pat}"}

# Track mocked Gmail API calls and recorded status transitions
sent_records = []
recorded_status_history = []

from backend.app.services import email_service as _email_svc
orig_record_log = _email_svc._record_email_log
def spy_record_log(**kwargs):
    recorded_status_history.append((kwargs.get("idempotency_key"), kwargs.get("status"), kwargs.get("notification_type")))
    return orig_record_log(**kwargs)

def decode_gmail_body(raw_b64: str) -> tuple[str, str]:
    import email as _em
    padded = raw_b64 + "=" * ((4 - len(raw_b64) % 4) % 4)
    raw_str = base64.urlsafe_b64decode(padded).decode("utf-8", errors="ignore")
    msg = _em.message_from_string(raw_str)
    text_body = ""
    for part in msg.walk():
        if part.get_content_maintype() != "multipart":
            pl = part.get_payload(decode=True)
            if pl:
                text_body += pl.decode("utf-8", errors="ignore") + "\n"
    return (msg["To"] or ""), text_body

def make_cashfree_create_order_mock(cf_order_id: str, amount: float):
    resp = MagicMock()
    resp.status_code = 200
    resp.ok = True
    resp.json.return_value = {
        "cf_order_id": cf_order_id,
        "payment_session_id": f"sess_{cf_order_id}",
        "order_amount": amount,
        "order_currency": "INR",
    }
    return resp

# -------------------------------------------------------------------------
# Scenario 1 & 3: Successful Cashfree Payment + Webhook Duplicate Prevention
# -------------------------------------------------------------------------
with patch("backend.app.services.payment_service.requests.post") as cf_post:
    cf_post.return_value = make_cashfree_create_order_mock("cf_order_scen1", 760.0)
    ord1 = client.post("/api/v1/payments/create-order", headers=pat_hdrs, json={
        "doctor_id": "doc-real-1",
        "service_type": "doctor_consultation",
        "metadata": {
            "booking_payload": {
                "doctor_id": "doc-real-1",
                "date": target_date,
                "time": "10:00 AM - 10:30 AM",
                "start_time": "10:00",
                "end_time": "10:30",
                "type": "online",
                "symptoms": "Chest tightness",
                "notes": "Recent ECG attached",
            }
        }
    })
    assert ord1.status_code == 200, ord1.text
    ord1_json = ord1.json()

def mock_cf_get_paid(url, headers=None, timeout=None):
    r = MagicMock()
    r.status_code = 200
    r.ok = True
    if "/payments" in url:
        r.json.return_value = [{
            "cf_payment_id": "cf_pay_scen1",
            "payment_status": "SUCCESS",
            "payment_amount": 760.0,
            "payment_currency": "INR",
            "payment_group": "upi",
            "payment_completion_time": "2026-12-14T10:00:00+05:30",
        }]
    else:
        r.json.return_value = {
            "cf_order_id": ord1_json["cf_order_id"],
            "order_status": "PAID",
            "order_amount": 760.0,
            "order_currency": "INR",
        }
    return r

def mock_gmail_ok(url, data=None, headers=None, json=None, timeout=None):
    to_hdr, body = decode_gmail_body(json["raw"])
    msg_id = f"gmail_{uuid.uuid4().hex[:10]}"
    sent_records.append({"to": to_hdr, "body": body, "message_id": msg_id})
    resp = MagicMock()
    resp.status_code = 200
    resp.ok = True
    resp.content = b'{"id": "' + msg_id.encode() + b'"}'
    resp.json.return_value = {"id": msg_id}
    return resp

with patch("backend.app.services.payment_service.requests.get", side_effect=mock_cf_get_paid), \
     patch("backend.app.services.email_service.requests.post", side_effect=mock_gmail_ok), \
     patch("backend.app.services.email_service._record_email_log", side_effect=spy_record_log):
    ver1 = client.post("/api/v1/payments/verify", headers=pat_hdrs, json={
        "cf_order_id": ord1_json["cf_order_id"],
        "order_id": ord1_json["order_id"],
        "payment_method": "upi",
    })
    assert ver1.status_code == 200, ver1.text
    ver1_json = ver1.json()
    assert ver1_json["success"] is True
    apt1_id = ver1_json["appointment"]["id"]

    # Check Pending -> Sent transitions were recorded
    pat_conf_transitions = [s for k, s, t in recorded_status_history if k == f"appointment-confirmation-patient-{apt1_id}"]
    doc_conf_transitions = [s for k, s, t in recorded_status_history if k == f"appointment-notification-doctor-{apt1_id}"]
    assert "pending" in pat_conf_transitions and "sent" in pat_conf_transitions, pat_conf_transitions
    assert "pending" in doc_conf_transitions and "sent" in doc_conf_transitions, doc_conf_transitions

    # Check Gmail dispatches: 1 payment receipt + 1 patient conf + 1 doctor conf = 3 emails
    assert len(sent_records) == 3, sent_records
    doc_sends = [r for r in sent_records if "doctor.real@healvia.test" in r["to"]]
    pat_conf_sends = [r for r in sent_records if "patient.real@healvia.test" in r["to"] and "Booking Status: Confirmed" in r["body"]]
    assert len(doc_sends) == 1
    assert len(pat_conf_sends) == 1
    assert "Patient Phone: +919777000003" in doc_sends[0]["body"]
    assert "Chief Concern: Chest tightness" in doc_sends[0]["body"]
    assert "Patient Notes: Recent ECG attached" in doc_sends[0]["body"]
    assert "Payment Receipt" not in doc_sends[0]["body"]
    assert "Amount Paid: INR 760.00" in pat_conf_sends[0]["body"]

    # Admin test email remains functional
    test_em = client.post("/api/v1/email/test", headers=adm_hdrs, json={"recipient": "adminhealthcare4@gmail.com"})
    assert test_em.status_code == 200 and test_em.json()["success"] is True

    # Scenario 3: Duplicate Cashfree Webhook replay -> NO duplicate confirmation emails
    wh_payload = {
        "type": "PAYMENT_SUCCESS_WEBHOOK",
        "data": {
            "order": {"order_id": ord1_json["cf_order_id"], "order_amount": 760.0, "order_currency": "INR"},
            "payment": {"cf_payment_id": "cf_pay_scen1", "payment_status": "SUCCESS", "payment_amount": 760.0, "payment_currency": "INR", "payment_group": "upi"},
        }
    }
    raw_wh = json.dumps(wh_payload).encode("utf-8")
    ts_wh = str(int(time.time()))
    sig_wh = base64.b64encode(hmac.new(b"synthetic_webhook_secret", ts_wh.encode() + raw_wh, hashlib.sha256).digest()).decode()
    count_before_wh = len(sent_records)
    wh1 = client.post("/api/v1/payments/webhook", content=raw_wh, headers={"x-webhook-signature": sig_wh, "x-webhook-timestamp": ts_wh, "content-type": "application/json"})
    wh2 = client.post("/api/v1/payments/webhook", content=raw_wh, headers={"x-webhook-signature": sig_wh, "x-webhook-timestamp": ts_wh, "content-type": "application/json"})
    assert wh1.status_code == 200 and wh2.status_code == 200
    assert len(sent_records) == count_before_wh, "Duplicate webhook triggered duplicate emails!"

# Verify Admin /email/logs reports notification_type and status='sent' and Gmail message_id
logs_res = client.get(f"/api/v1/email/logs?appointment_id={apt1_id}", headers=adm_hdrs)
assert logs_res.status_code == 200
logs_list = logs_res.json()["logs"]
assert {l["notification_type"] for l in logs_list} >= {"patient_confirmation", "doctor_notification", "payment_receipt"}
assert all(l["status"] == "sent" and l["message_id"] for l in logs_list)

# -------------------------------------------------------------------------
# Scenario 2: Failed payment -> NO appointment confirmation email sent
# -------------------------------------------------------------------------
with patch("backend.app.services.payment_service.requests.post") as cf_post:
    cf_post.return_value = make_cashfree_create_order_mock("cf_order_fail", 760.0)
    ord_fail = client.post("/api/v1/payments/create-order", headers=pat_hdrs, json={
        "doctor_id": "doc-real-1",
        "service_type": "doctor_consultation",
        "metadata": {
            "booking_payload": {
                "doctor_id": "doc-real-1",
                "date": target_date,
                "time": "11:00 AM - 11:30 AM",
                "start_time": "11:00",
                "end_time": "11:30",
                "type": "online",
            }
        }
    }).json()

sent_before_fail = len(sent_records)
wh_fail_payload = {
    "type": "PAYMENT_FAILED_WEBHOOK",
    "data": {
        "order": {"order_id": ord_fail["cf_order_id"], "order_amount": 760.0},
        "payment": {"cf_payment_id": "cf_pay_fail1", "payment_status": "FAILED", "payment_message": "Insufficient funds"},
    }
}
raw_fail = json.dumps(wh_fail_payload).encode("utf-8")
ts_fail = str(int(time.time()))
sig_fail = base64.b64encode(hmac.new(b"synthetic_webhook_secret", ts_fail.encode() + raw_fail, hashlib.sha256).digest()).decode()
with patch("backend.app.services.email_service.requests.post", side_effect=mock_gmail_ok):
    wh_f = client.post("/api/v1/payments/webhook", content=raw_fail, headers={"x-webhook-signature": sig_fail, "x-webhook-timestamp": ts_fail, "content-type": "application/json"})
    assert wh_f.status_code == 200
# Only payment-failed notice to patient; NEVER appointment confirmation to patient or doctor
assert all("Booking Status: Confirmed" not in r["body"] for r in sent_records[sent_before_fail:])

# -------------------------------------------------------------------------
# Scenario 4: Patient email failure -> Doctor email still sent + safe retry
# -------------------------------------------------------------------------
db = SessionLocal()
db.add(Appointment(
    id="apt-scen4", appointment_reference="APT-SCEN4",
    doctor_id="doc-real-1", doctor_name="Dr Real Specialist", doctor_specialty="Cardiology",
    patient_id="pat-real-1", patient_name="Real Patient", patient_email="patient.real@healvia.test",
    patient_phone="+919876543210", date=target_date, time="12:00 PM - 12:30 PM",
    start_time="12:00", end_time="12:30", type="online", status="confirmed", payment_status="SUCCESS",
))
db.commit()
db.close()

def mock_fail_patient_only(url, data=None, headers=None, json=None, timeout=None):
    to_hdr, body = decode_gmail_body(json["raw"])
    resp = MagicMock()
    if "patient.real@healvia.test" in to_hdr:
        resp.status_code = 500
        resp.ok = False
        resp.text = "Transient Gmail 500 for patient"
        return resp
    msg_id = f"gmail_doc_{uuid.uuid4().hex[:8]}"
    sent_records.append({"to": to_hdr, "body": body, "message_id": msg_id})
    resp.status_code = 200
    resp.ok = True
    resp.content = b'{"id": "' + msg_id.encode() + b'"}'
    resp.json.return_value = {"id": msg_id}
    return resp

with patch("backend.app.services.email_service.requests.post", side_effect=mock_fail_patient_only):
    r4 = dispatch_appointment_confirmed_emails({"id": "apt-scen4"})
    assert r4["patient"]["success"] is False and r4["patient"]["status"] == "failed"
    assert r4["doctor"]["success"] is True and r4["doctor"]["status"] == "sent"

# Safe retry when Gmail recovers -> patient succeeds, doctor returns duplicate (NOT re-sent!)
before_retry4 = len(sent_records)
with patch("backend.app.services.email_service.requests.post", side_effect=mock_gmail_ok):
    retry4 = client.post("/api/v1/email/retry/apt-scen4", headers=adm_hdrs)
    assert retry4.status_code == 200
    ed4 = retry4.json()["email_dispatch"]
    assert ed4["patient"]["success"] is True and ed4["patient"]["status"] == "sent"
    assert ed4["doctor"]["status"] == "duplicate"
    assert len(sent_records) == before_retry4 + 1

# -------------------------------------------------------------------------
# Scenario 5: Doctor email failure -> Patient email still sent + safe retry
# -------------------------------------------------------------------------
db = SessionLocal()
db.add(Appointment(
    id="apt-scen5", appointment_reference="APT-SCEN5",
    doctor_id="doc-real-1", doctor_name="Dr Real Specialist", doctor_specialty="Cardiology",
    patient_id="pat-real-1", patient_name="Real Patient", patient_email="patient.real@healvia.test",
    patient_phone="+919876543210", date=target_date, time="01:00 PM - 01:30 PM",
    start_time="13:00", end_time="13:30", type="online", status="confirmed", payment_status="SUCCESS",
))
db.commit()
db.close()

def mock_fail_doctor_only(url, data=None, headers=None, json=None, timeout=None):
    to_hdr, body = decode_gmail_body(json["raw"])
    resp = MagicMock()
    if "doctor.real@healvia.test" in to_hdr:
        resp.status_code = 503
        resp.ok = False
        resp.text = "Transient Gmail 503 for doctor"
        return resp
    msg_id = f"gmail_pat_{uuid.uuid4().hex[:8]}"
    sent_records.append({"to": to_hdr, "body": body, "message_id": msg_id})
    resp.status_code = 200
    resp.ok = True
    resp.content = b'{"id": "' + msg_id.encode() + b'"}'
    resp.json.return_value = {"id": msg_id}
    return resp

with patch("backend.app.services.email_service.requests.post", side_effect=mock_fail_doctor_only):
    r5 = dispatch_appointment_confirmed_emails({"id": "apt-scen5"})
    assert r5["patient"]["success"] is True and r5["patient"]["status"] == "sent"
    assert r5["doctor"]["success"] is False and r5["doctor"]["status"] == "failed"

before_retry5 = len(sent_records)
with patch("backend.app.services.email_service.requests.post", side_effect=mock_gmail_ok):
    retry5 = retry_appointment_emails("apt-scen5")
    assert retry5["patient"]["status"] == "duplicate"
    assert retry5["doctor"]["success"] is True and retry5["doctor"]["status"] == "sent"
    assert len(sent_records) == before_retry5 + 1

# -------------------------------------------------------------------------
# Scenario 6: Missing recipient email -> records clear failure without crashing
# -------------------------------------------------------------------------
db = SessionLocal()
db.add(Appointment(
    id="apt-scen6-nodoc", appointment_reference="APT-SCEN6A",
    doctor_id="doc-noemail-1", doctor_name="Dr No Email", doctor_specialty="General Physician",
    patient_id="pat-real-1", patient_name="Real Patient", patient_email="patient.real@healvia.test",
    date=target_date, time="02:00 PM", start_time="14:00", end_time="14:30",
    type="online", status="confirmed", payment_status="SUCCESS",
))
db.add(Appointment(
    id="apt-scen6-nopat", appointment_reference="APT-SCEN6B",
    doctor_id="doc-real-1", doctor_name="Dr Real Specialist", doctor_specialty="Cardiology",
    patient_id="pat-nomail-1", patient_name="NoMail Patient", patient_email="",
    date=target_date, time="02:30 PM", start_time="14:30", end_time="15:00",
    type="online", status="confirmed", payment_status="SUCCESS",
))
db.commit()
db.close()

with patch("backend.app.services.email_service.requests.post", side_effect=mock_gmail_ok):
    r6a = dispatch_appointment_confirmed_emails({"id": "apt-scen6-nodoc"})
    assert r6a["patient"]["success"] is True and r6a["patient"]["status"] == "sent"
    assert r6a["doctor"]["success"] is False and r6a["doctor"]["status"] == "failed"
    assert "Missing or invalid doctor recipient email" in r6a["doctor"]["error"]

    r6b = dispatch_appointment_confirmed_emails({"id": "apt-scen6-nopat"})
    assert r6b["patient"]["success"] is False and r6b["patient"]["status"] == "failed"
    assert "Missing or invalid patient recipient email" in r6b["patient"]["error"]
    assert r6b["doctor"]["success"] is True and r6b["doctor"]["status"] == "sent"

# Verify Gmail 200 OK without 'id' is NOT marked sent
db = SessionLocal()
db.add(Appointment(
    id="apt-noid", appointment_reference="APT-NOID",
    doctor_id="doc-real-1", doctor_name="Dr Real Specialist", doctor_specialty="Cardiology",
    patient_id="pat-real-1", patient_name="Real Patient", patient_email="patient.real@healvia.test",
    date=target_date, time="03:00 PM", start_time="15:00", end_time="15:30",
    type="online", status="confirmed", payment_status="SUCCESS",
))
db.commit()
db.close()

def mock_gmail_200_no_id(url, data=None, headers=None, json=None, timeout=None):
    resp = MagicMock()
    resp.status_code = 200
    resp.ok = True
    resp.content = b"{}"
    resp.json.return_value = {}
    return resp

with patch("backend.app.services.email_service.requests.post", side_effect=mock_gmail_200_no_id):
    rnoid = dispatch_appointment_confirmed_emails({"id": "apt-noid"})
    assert rnoid["patient"]["success"] is False and rnoid["patient"]["status"] == "failed"
    assert rnoid["doctor"]["success"] is False and rnoid["doctor"]["status"] == "failed"

# -------------------------------------------------------------------------
# Scenario 7: Direct booking path (/doctors/{id}/book) & payment status recovery
# -------------------------------------------------------------------------
with patch("backend.app.services.email_service.requests.post", side_effect=mock_gmail_ok):
    direct_res = client.post("/api/v1/doctors/doc-real-1/book", headers=pat_hdrs, json={
        "doctor_id": "doc-real-1",
        "date": target_date,
        "time": "03:30 PM - 04:00 PM",
        "start_time": "15:30",
        "end_time": "16:00",
        "type": "online",
        "symptoms": "Follow-up visit",
    })
    assert direct_res.status_code == 200, direct_res.text
    djson = direct_res.json()
    assert djson["email_dispatch"]["patient"]["status"] == "sent"
    assert djson["email_dispatch"]["doctor"]["status"] == "sent"

print("ALL_7_SCENARIOS_PASSED")
'''

    res = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
    assert "ALL_7_SCENARIOS_PASSED" in res.stdout


def test_local_db_bridge_booking_dispatches_confirmation_emails(tmp_path: Path):
    """Scenario 7b: Verify local Python db_bridge.py book_appointment path records & triggers email dispatch."""
    env = _make_isolated_env(tmp_path, payment_mode="mock")

    seed_script = r'''
import json
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch
from backend.app.main import app
from backend.app.db.database import SessionLocal
from backend.app.db.models import DoctorAvailability, DoctorDateAvailability, DoctorProfile, DoctorVerificationApplication, OAuthToken, PatientProfile, User, EmailNotificationLog
from backend.app.services.auth_service import hash_password
import time

d = datetime.utcnow().date() + timedelta(days=3)
while d.weekday() == 6:
    d += timedelta(days=1)
target_date = d.strftime("%Y-%m-%d")

db = SessionLocal()
db.add(User(id="usr-doc-b", email="doc.bridge@healvia.test", phone="+919777001111", password_hash=hash_password("Pass@2026"), role="doctor", full_name="Dr Bridge", is_active=True, is_verified=True, doctor_id="doc-bridge-1"))
db.add(DoctorProfile(id="doc-bridge-1", name="Dr Bridge", title="Consultant", specialty="General Physician", specialty_slug="general-physician", qualifications=["MBBS"], consultation_types=["online"], languages=["English"], expertise=["General Physician"], registration_number="REG-BRIDGE-1", experience_years=8, consultation_fee=300.0, verified=True))
db.flush()
db.add(DoctorVerificationApplication(
    id="dva-b-1", doctor_id="doc-bridge-1", application_reference="DVA-B-1", status="approved",
    personal_info={"fullName": "Dr Bridge", "email": "doc.bridge@healvia.test"},
    professional_info={"specialty": "General Physician"},
    registration_info={"registrationNumber": "REG-BRIDGE-1"},
))
for wd in range(6):
    db.add(DoctorAvailability(id=f"dav-b-{wd}", doctor_id="doc-bridge-1", weekday=wd, start_time="09:00", end_time="17:00", consultation_duration=30, buffer_duration=5, timezone="Asia/Kolkata", is_active=True, consultation_modes=["online"]))
db.add(DoctorDateAvailability(
    id="dda-b-t", doctor_id="doc-bridge-1", availability_date=target_date,
    start_time="09:00", end_time="17:00", appointment_duration=30,
    buffer_duration=0, availability_status="available", consultation_modes=["online"],
))
db.add(User(id="usr-pat-b", email="pat.bridge@healvia.test", phone="+919777001112", password_hash=hash_password("Pass@2026"), role="patient", full_name="Patient Bridge", is_active=True, is_verified=True))
db.flush()
db.add(PatientProfile(id="pat-bridge-1", user_id="usr-pat-b", full_name="Patient Bridge", email="pat.bridge@healvia.test", phone="+919777001112"))
db.add(OAuthToken(id="gmail", provider="google", account_email="adminhealthcare4@gmail.com", access_token="ya29.tok", refresh_token="1//ref", scope="https://www.googleapis.com/auth/gmail.send", token_type="Bearer", expires_at=int(time.time()) + 3600))
db.commit()
db.close()

print("TARGET_DATE=" + target_date)
'''
    r_seed = subprocess.run([sys.executable, "-c", seed_script], cwd=str(REPO_ROOT), env=env, capture_output=True, text=True)
    assert r_seed.returncode == 0, f"STDERR:\n{r_seed.stderr}"
    target_date = [line.split("=", 1)[1].strip() for line in r_seed.stdout.splitlines() if line.startswith("TARGET_DATE=")][0]

    # Run db_bridge book_appointment in a subprocess with patched requests.post
    bridge_script = f'''
import io, json, runpy, sys
from unittest.mock import MagicMock, patch

def mock_ok(url, data=None, headers=None, json=None, timeout=None):
    r = MagicMock()
    r.status_code = 200
    r.ok = True
    r.content = b'{{"id": "gmail_bridge_msg_1"}}'
    r.json.return_value = {{"id": "gmail_bridge_msg_1"}}
    return r

payload = {{
    "doctor_id": "doc-bridge-1",
    "patient_id": "pat-bridge-1",
    "patient_name": "Patient Bridge",
    "patient_email": "pat.bridge@healvia.test",
    "patient_phone": "+919777001112",
    "date": "{target_date}",
    "time": "10:00 AM - 10:30 AM",
    "start_time": "10:00",
    "end_time": "10:30",
    "type": "online",
}}
sys.argv = ["db_bridge.py", "book_appointment"]
sys.stdin = io.StringIO(json.dumps(payload))
with patch("requests.post", side_effect=mock_ok):
    runpy.run_module("backend.app.services.db_bridge", run_name="__main__")
'''
    r_bridge = subprocess.run([sys.executable, "-c", bridge_script], cwd=str(REPO_ROOT), env=env, capture_output=True, text=True)
    assert r_bridge.returncode == 0, f"STDOUT:\n{r_bridge.stdout}\nSTDERR:\n{r_bridge.stderr}"
    out_json = json.loads(r_bridge.stdout.strip().splitlines()[-1])
    assert out_json["success"] is True
    assert out_json["email_dispatch"]["patient"]["status"] == "sent"
    assert out_json["email_dispatch"]["doctor"]["status"] == "sent"
    assert out_json["email_dispatch"]["patient"]["recipient_email"] == "pat.bridge@healvia.test"
    assert out_json["email_dispatch"]["doctor"]["recipient_email"] == "doc.bridge@healvia.test"
