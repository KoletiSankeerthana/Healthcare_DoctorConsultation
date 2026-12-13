"""
Phase 12 Consultation Confirmation Email Delivery, Doctor Email DB Fallback,
OAuth Revocation Diagnostics, .env Refresh Healing & SMTP Fallback Test Suite.
All tests run against isolated temporary SQLite databases with mocked HTTP/SMTP.
"""

import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_isolated_env(tmp_path: Path) -> dict:
    db_path = tmp_path / "phase12_email_test.db"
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
    env["PAYMENT_MODE"] = "mock"
    env["SECRET_KEY"] = "test-phase12-secret-key-0123456789abcdef"
    env["GOOGLE_CLIENT_ID"] = "synthetic-p12-client.apps.googleusercontent.com"
    env["GOOGLE_CLIENT_SECRET"] = "synthetic_p12_secret_never_leak"
    env["GMAIL_SENDER_EMAIL"] = "clinic-sender@healvia.test"
    env["ADMIN_NOTIFICATION_EMAIL"] = "admin.p12@healvia.test"
    return env


def test_phase12_doctor_db_lookup_revoked_diagnostics_env_heal_and_smtp_fallback(tmp_path: Path):
    env = _make_isolated_env(tmp_path)

    script = r'''
import os
import time
import uuid
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

from backend.app.main import app
from backend.app.main import app  # initializes schema on isolated tmp_path DB
from backend.app.db.database import SessionLocal
from backend.app.db.models import (
    Appointment,
    DoctorProfile,
    EmailNotificationLog,
    OAuthToken,
    PatientProfile,
    Payment,
    User,
    UserSession,
)
from backend.app.services.auth_service import hash_password
from backend.app.services.email_service import (
    dispatch_appointment_confirmed_emails,
    get_gmail_oauth_status,
)
from backend.app.services.scheduling_service import log_email_dispatch

db = SessionLocal()
try:
    db.add(User(
        id="usr-p12-doc",
        email="doctor.p12@healvia.test",
        phone="+919900012001",
        password_hash=hash_password("Pass@2026"),
        role="doctor",
        full_name="Dr Phase Twelve",
        is_active=True,
        is_verified=True,
        doctor_id="doc-p12-1",
    ))
    db.add(User(
        id="usr-p12-pat",
        email="patient.p12@healvia.test",
        phone="+919900012002",
        password_hash=hash_password("Pass@2026"),
        role="patient",
        full_name="Patient Twelve",
        is_active=True,
        is_verified=True,
    ))
    db.add(DoctorProfile(
        id="doc-p12-1",
        name="Dr Phase Twelve",
        title="MD",
        specialty="Cardiology",
        specialty_slug="cardiology",
        qualifications=["MBBS", "MD"],
        consultation_types=["online"],
        languages=["English"],
        expertise=["Cardiology"],
        registration_number="REG-P12",
        consultation_fee=1.0,
        verified=True,
    ))
    db.flush()
    db.add(PatientProfile(
        id="pat-p12-1",
        user_id="usr-p12-pat",
        full_name="Patient Twelve",
        email="patient.p12@healvia.test",
    ))
    db.add(Payment(
        id="pay-p12-1",
        user_id="usr-p12-pat",
        booking_id="apt-p12-1",
        payment_mode="cashfree",
        cf_order_id="cf_ord_p12_1",
        cf_payment_id="cf_pay_p12_1",
        amount=11.0,
        amount_paise=1100,
        currency="INR",
        payment_status="SUCCESS",
        signature_verified=True,
    ))
    db.add(Appointment(
        id="apt-p12-1",
        appointment_reference="APT-P12-001",
        doctor_id="doc-p12-1",
        doctor_name="Dr Phase Twelve",
        doctor_specialty="Cardiology",
        patient_id="pat-p12-1",
        patient_name="Patient Twelve",
        patient_email="patient.p12@healvia.test",
        date="2026-12-30",
        time="11:00 AM - 11:30 AM",
        start_time="11:00",
        end_time="11:30",
        type="online",
        status="confirmed",
        payment_id="pay-p12-1",
        payment_status="SUCCESS",
        meeting_room_id="room-p12-001",
    ))
    # Expired access + revoked refresh token in DB (mirrors production failure)
    db.add(OAuthToken(
        id="gmail",
        provider="google",
        account_email="clinic-sender@healvia.test",
        access_token="ya29.expired_old_tok",
        refresh_token="1//0revoked_db_refresh_token",
        scope="https://www.googleapis.com/auth/gmail.send",
        token_type="Bearer",
        expires_at=int(time.time()) - 3600,
    ))
    db.commit()
finally:
    db.close()

# 1. Revoked Google refresh token surfaces real error and sets needsReauthorization=True
def mock_revoked_post(url, data=None, headers=None, json=None, timeout=None):
    resp = MagicMock()
    resp.status_code = 400
    resp.ok = False
    resp.content = b'{"error": "invalid_grant", "error_description": "Token has been expired or revoked."}'
    resp.json.return_value = {"error": "invalid_grant", "error_description": "Token has been expired or revoked."}
    return resp

with patch("backend.app.services.email_service.requests.post", side_effect=mock_revoked_post):
    # Deliberately omit doctor_email in dict to verify DB User.email fallback!
    res_fail = dispatch_appointment_confirmed_emails({"id": "apt-p12-1"})

assert res_fail["patient"]["success"] is False
assert res_fail["doctor"]["success"] is False
assert res_fail["doctor"]["recipient_email"] == "doctor.p12@healvia.test", res_fail["doctor"]
assert "Token has been expired or revoked." in res_fail["patient"]["error"], res_fail["patient"]
assert "Token has been expired or revoked." in res_fail["doctor"]["error"], res_fail["doctor"]

st = get_gmail_oauth_status()
assert st["tokenExpired"] is True
assert st["needsReauthorization"] is True
assert st["isAuthorized"] is False
assert "Token has been expired or revoked." in (st["lastError"] or "")

# 2. Verify log_email_dispatch (used by db_bridge fallback) allows retry transition failed -> sent
log_retry = log_email_dispatch({
    "appointment_id": "apt-p12-1",
    "recipient_email": "patient.p12@healvia.test",
    "recipient_role": "patient",
    "recipient_name": "Patient Twelve",
    "subject": "Appointment Booking Confirmation – Healvia",
    "idempotency_key": "appointment-confirmation-patient-apt-p12-1",
    "status": "sent",
    "delivery_provider": "smtp",
})
assert log_retry["success"] is True and log_retry["status"] == "sent", log_retry
assert log_retry.get("duplicate") is not True

# Reset apt-p12-1 patient/doctor logs back to failed to test next fallback mechanisms cleanly
db = SessionLocal()
db.query(EmailNotificationLog).filter_by(appointment_id="apt-p12-1").update({"status": "failed"})
db.commit()
db.close()

# 3. Verify SMTP App-Password fallback when Gmail OAuth is still revoked
os.environ["GMAIL_APP_PASSWORD"] = "synthetic-16char-app-pass"
smtp_sent = []

class DummySMTPSSL:
    def __init__(self, host, port, timeout=None, context=None):
        self.host = host
        self.port = port
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False
    def login(self, user, password):
        assert user == "clinic-sender@healvia.test"
        assert password == "synthetic-16char-app-pass"
    def sendmail(self, sender, recipients, msg_str):
        smtp_sent.append((sender, recipients, msg_str))

with patch("backend.app.services.email_service.requests.post", side_effect=mock_revoked_post), \
     patch("backend.app.services.email_service.smtplib.SMTP_SSL", DummySMTPSSL):
    res_smtp = dispatch_appointment_confirmed_emails({"id": "apt-p12-1"})

assert res_smtp["patient"]["success"] is True and res_smtp["patient"]["delivery_provider"] == "smtp", res_smtp
assert res_smtp["doctor"]["success"] is True and res_smtp["doctor"]["delivery_provider"] == "smtp", res_smtp
assert len(smtp_sent) == 2
assert smtp_sent[0][1] == ["patient.p12@healvia.test"]
assert smtp_sent[1][1] == ["doctor.p12@healvia.test"]

# 4. Verify .env GMAIL_REFRESH_TOKEN automatically heals stale DB refresh token on second appointment
os.environ.pop("GMAIL_APP_PASSWORD", None)
db = SessionLocal()
db.add(Appointment(
    id="apt-p12-2",
    appointment_reference="APT-P12-002",
    doctor_id="doc-p12-1",
    doctor_name="Dr Phase Twelve",
    doctor_specialty="Cardiology",
    patient_id="pat-p12-1",
    patient_name="Patient Twelve",
    patient_email="patient.p12@healvia.test",
    date="2026-12-31",
    time="12:00 PM - 12:30 PM",
    start_time="12:00",
    end_time="12:30",
    type="online",
    status="confirmed",
    payment_status="SUCCESS",
    meeting_room_id="room-p12-002",
))
db.commit()
db.close()

os.environ["GMAIL_REFRESH_TOKEN"] = "1//0fresh_env_refresh_token"
gmail_dispatched = []

def mock_env_heal_post(url, data=None, headers=None, json=None, timeout=None):
    resp = MagicMock()
    if "oauth2.googleapis.com/token" in url:
        if data["refresh_token"] == "1//0revoked_db_refresh_token":
            resp.status_code = 400
            resp.ok = False
            resp.content = b'{"error": "invalid_grant", "error_description": "Token has been expired or revoked."}'
            resp.json.return_value = {"error": "invalid_grant", "error_description": "Token has been expired or revoked."}
            return resp
        if data["refresh_token"] == "1//0fresh_env_refresh_token":
            resp.status_code = 200
            resp.ok = True
            resp.content = b"{}"
            resp.json.return_value = {
                "access_token": "ya29.healed_access_token",
                "expires_in": 3600,
                "token_type": "Bearer",
            }
            return resp
    if "gmail.googleapis.com/gmail/v1/users/me/messages/send" in url:
        assert headers["Authorization"] == "Bearer ya29.healed_access_token"
        gmail_dispatched.append(headers["Authorization"])
        resp.status_code = 200
        resp.ok = True
        resp.json.return_value = {"id": f"msg_{uuid.uuid4().hex[:6]}"}
        return resp
    raise AssertionError(f"Unexpected request: {url}")

with patch("backend.app.services.email_service.requests.post", side_effect=mock_env_heal_post):
    res_healed = dispatch_appointment_confirmed_emails({"id": "apt-p12-2"})

assert res_healed["patient"]["success"] is True and res_healed["patient"]["status"] == "sent", res_healed
assert res_healed["doctor"]["success"] is True and res_healed["doctor"]["status"] == "sent", res_healed
assert len(gmail_dispatched) == 2

db = SessionLocal()
tok_after = db.query(OAuthToken).filter_by(id="gmail").first()
assert tok_after is not None and tok_after.refresh_token == "1//0fresh_env_refresh_token"
db.close()

st_after = get_gmail_oauth_status()
assert st_after["isAuthorized"] is True
assert st_after["needsReauthorization"] is False
assert st_after["lastError"] is None

print("PHASE12_EMAIL_NOTIFICATIONS_PASSED")
'''

    res = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
    assert "PHASE12_EMAIL_NOTIFICATIONS_PASSED" in res.stdout


def test_phase12_mock_booking_e2e_headers_message_id_and_placeholder_guards(tmp_path: Path):
    env = _make_isolated_env(tmp_path)

    script = r'''
import base64
import email as _email
import time
import uuid
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

from backend.app.main import app  # initializes schema on isolated tmp_path DB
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
)
from backend.app.services.auth_service import hash_password
from backend.app.services.email_service import dispatch_appointment_confirmed_emails
from backend.app.services.payment_service import create_payment_order, verify_and_confirm_payment

db = SessionLocal()
try:
    db.add(User(
        id="usr-p12m-doc",
        email="doc.mock@healvia.test",
        phone="+919900012101",
        password_hash=hash_password("Pass@2026"),
        role="doctor",
        full_name="Dr Mock Flow",
        is_active=True,
        is_verified=True,
        doctor_id="doc-p12m-1",
    ))
    db.add(User(
        id="usr-p12m-pat",
        email="pat.mock@healvia.test",
        phone="+919900012102",
        password_hash=hash_password("Pass@2026"),
        role="patient",
        full_name="Pat Mock",
        is_active=True,
        is_verified=True,
    ))
    db.add(DoctorProfile(
        id="doc-p12m-1",
        name="Dr Mock Flow",
        title="MD",
        specialty="Dermatology",
        specialty_slug="dermatology",
        qualifications=["MBBS", "MD"],
        consultation_types=["online"],
        languages=["English"],
        expertise=["Dermatology"],
        registration_number="REG-P12M-1",
        consultation_fee=100.0,
        verified=True,
    ))
    db.add(DoctorProfile(
        id="doc-p12m-unlinked",
        name="Dr DVA Fallback",
        title="MD",
        specialty="ENT",
        specialty_slug="ent",
        qualifications=["MBBS"],
        consultation_types=["online"],
        languages=["English"],
        expertise=["ENT"],
        registration_number="REG-P12M-2",
        consultation_fee=150.0,
        verified=True,
    ))
    db.flush()
    db.add(DoctorVerificationApplication(
        id="dva-p12m-1",
        doctor_id="doc-p12m-unlinked",
        application_reference="APP-P12M-1",
        status="approved",
        personal_info={"fullName": "Dr DVA Fallback", "email": "dva.doctor@healvia.test"},
        professional_info={"specialty": "ENT"},
        registration_info={"registrationNumber": "REG-P12M-2"},
    ))
    db.add(PatientProfile(
        id="pat-p12m-1",
        user_id="usr-p12m-pat",
        full_name="Pat Mock",
        email="pat.mock@healvia.test",
    ))
    target_dt = datetime.utcnow() + timedelta(days=3)
    target_date = target_dt.strftime("%Y-%m-%d")
    db.add(DoctorDateAvailability(
        id="dda-p12m-1",
        doctor_id="doc-p12m-1",
        availability_date=target_date,
        start_time="10:00",
        end_time="12:00",
        appointment_duration=30,
        buffer_duration=0,
        availability_status="available",
        consultation_modes=["online"],
    ))
    db.add(OAuthToken(
        id="gmail",
        provider="google",
        account_email="clinic-sender@healvia.test",
        access_token="ya29.valid_mock_access",
        refresh_token="1//0valid_mock_refresh",
        scope="https://www.googleapis.com/auth/gmail.send",
        token_type="Bearer",
        expires_at=int(time.time()) + 3600,
    ))
    db.commit()
finally:
    db.close()

sent_raw = []
def mock_gmail_post(url, data=None, headers=None, json=None, timeout=None):
    assert "gmail.googleapis.com/gmail/v1/users/me/messages/send" in url
    raw_b64 = json["raw"]
    raw_bytes = base64.urlsafe_b64decode(raw_b64 + "=" * ((4 - len(raw_b64) % 4) % 4))
    sent_raw.append(raw_bytes.decode("utf-8", errors="ignore"))
    resp = MagicMock()
    resp.status_code = 200
    resp.ok = True
    resp.content = b"{}"
    resp.json.return_value = {"id": f"gmail_msg_p12_{len(sent_raw)}"}
    return resp

with patch("backend.app.services.email_service.requests.post", side_effect=mock_gmail_post):
    ord_res = create_payment_order(
        user_id="usr-p12m-pat",
        payload={
            "service_type": "doctor_consultation",
            "doctor_id": "doc-p12m-1",
            "patient_name": "Pat Mock",
            "patient_email": "pat.mock@healvia.test",
            "payment_mode": "mock",
            "metadata": {
                "booking_payload": {
                    "doctor_id": "doc-p12m-1",
                    "patient_id": "pat-p12m-1",
                    "patient_name": "Pat Mock",
                    "patient_email": "patient@healvia.org",  # placeholder should resolve to pat.mock@healvia.test!
                    "date": target_date,
                    "start_time": "10:00",
                    "end_time": "10:30",
                    "time": "10:00 AM - 10:30 AM",
                    "type": "online",
                    "symptoms": "Skin rash follow-up",
                }
            },
        },
    )
    assert ord_res["success"] is True, ord_res

    ver_res = verify_and_confirm_payment(
        user_id="usr-p12m-pat",
        payload={
            "order_id": ord_res["order_id"],
            "cf_order_id": ord_res["cf_order_id"],
            "payment_mode": "mock",
            "payment_method": "mock",
        },
    )
    assert ver_res["success"] is True, ver_res
    er = ver_res["email_results"]
    assert er["payment_receipt_patient"]["success"] is True
    assert er["appointment_confirmation"]["patient"]["success"] is True
    assert er["appointment_confirmation"]["doctor"]["success"] is True
    assert er["appointment_confirmation"]["patient"]["recipient_email"] == "pat.mock@healvia.test"
    assert er["appointment_confirmation"]["doctor"]["recipient_email"] == "doc.mock@healvia.test"

    # Re-verify idempotently -> duplicate suppression prevents extra sends
    re_ver = verify_and_confirm_payment(
        user_id="usr-p12m-pat",
        payload={
            "order_id": ord_res["order_id"],
            "cf_order_id": ord_res["cf_order_id"],
            "payment_mode": "mock",
        },
    )
    assert re_ver["email_results"]["appointment_confirmation"]["patient"]["status"] == "duplicate"
    assert re_ver["email_results"]["appointment_confirmation"]["doctor"]["status"] == "duplicate"
    assert len(sent_raw) == 3

# Verify RFC 5322 headers (Date, Message-ID, Reply-To) & persisted message_id in SQLite
for raw_msg in sent_raw:
    parsed = _email.message_from_string(raw_msg)
    assert parsed["Date"]
    assert parsed["Message-ID"] and "healvia.test" in parsed["Message-ID"]

assert er["appointment_confirmation"]["patient"]["status"] == "sent"
assert er["appointment_confirmation"]["doctor"]["status"] == "sent"

db = SessionLocal()
logs = db.query(EmailNotificationLog).filter_by(appointment_id=ver_res["appointment"]["id"]).all()
assert len(logs) == 3
assert all(l.status == "sent" and l.message_id and l.message_id.startswith("gmail_msg_p12_") for l in logs)
pat_conf_log = [l for l in logs if l.recipient_role == "patient" and "Confirmed" in (l.subject or "")]
doc_conf_log = [l for l in logs if l.recipient_role == "doctor"]
assert len(pat_conf_log) == 1 and pat_conf_log[0].subject == "Your Appointment Has Been Confirmed – HEALVIA"
assert len(doc_conf_log) == 1 and doc_conf_log[0].subject == "New Patient Appointment Confirmed – HEALVIA"
assert "Payment Status: Paid" in (pat_conf_log[0].body_text or "")
assert "Booking Status: Confirmed" in (pat_conf_log[0].body_text or "")
assert "Patient Email: pat.mock@healvia.test" in (doc_conf_log[0].body_text or "")
assert "Booking Status: Confirmed" in (doc_conf_log[0].body_text or "")

# Verify unlinked doctor falls back to DoctorVerificationApplication email and rejects @mediverse.org
db.add(Appointment(
    id="apt-p12m-dva",
    appointment_reference="APT-P12M-DVA",
    doctor_id="doc-p12m-unlinked",
    doctor_name="Dr DVA Fallback",
    doctor_specialty="ENT",
    patient_id="pat-p12m-1",
    patient_name="Pat Mock",
    patient_email="patient@example.com",  # placeholder should resolve to usr-p12m-pat
    date=target_date,
    time="11:00 AM",
    type="online",
    status="confirmed",
    payment_status="SUCCESS",
))
db.commit()
db.close()

with patch("backend.app.services.email_service.requests.post", side_effect=mock_gmail_post):
    dva_res = dispatch_appointment_confirmed_emails({
        "id": "apt-p12m-dva",
        "doctor_email": "doc-p12m-unlinked@mediverse.org",
    })
assert dva_res["patient"]["success"] is True
assert dva_res["patient"]["recipient_email"] == "pat.mock@healvia.test"
assert dva_res["doctor"]["success"] is True
assert dva_res["doctor"]["recipient_email"] == "dva.doctor@healvia.test"

print("PHASE12_MOCK_AND_PLACEHOLDER_PASSED")
'''

    res = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
    assert "PHASE12_MOCK_AND_PLACEHOLDER_PASSED" in res.stdout

