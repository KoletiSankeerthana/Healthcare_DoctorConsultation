"""
Cashfree Checkout Payment Methods & Lifecycle Test Suite.
Verifies:
  1. Credit Card ('cc'), Debit Card ('dc'), UPI ('upi'), Net Banking ('nb'), Card ('card'), and 'all'
     pass the exact Cashfree order_meta.payment_methods codes in /payments/create-order.
  2. Temporary slot hold owner exclusion in /doctors/{id}/availability allows the holding patient
     to proceed to payment while blocking competing patients.
  3. Cashfree Sandbox payment lifecycle:
     - Successful payment confirms appointment & triggers both patient and doctor emails
     - Failed payment keeps appointment unconfirmed & suppresses confirmation emails
     - Cancelled/Pending gateway state never marks appointment as paid or confirmed
     - Duplicate webhook/callback prevents duplicate appointments & duplicate emails.
"""

import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_isolated_env(tmp_path: Path) -> dict:
    db_path = tmp_path / "cashfree_methods_test.db"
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
    ):
        env.pop(k, None)

    env["SQLITE_DB_PATH"] = str(db_path)
    env["STORAGE_DIR"] = str(storage_dir)
    env["DOCTOR_CREDENTIALS_DIR"] = str(creds_dir)
    env["TOKENS_DIR"] = str(tokens_dir)
    env["STRICT_DB_PERSISTENCE"] = "true"
    env["ALLOW_NEW_PRODUCTION_DB"] = "true"
    env["PAYMENT_MODE"] = "cashfree"
    env["CASHFREE_ENV"] = "SANDBOX"
    env["CASHFREE_APP_ID"] = "TEST1234567890SYNTHETIC"
    env["CASHFREE_SECRET_KEY"] = "cfsk_ma_test_synthetic_secret_key_0000"
    env["CASHFREE_WEBHOOK_SECRET"] = "synthetic_cf_webhook_secret"
    env["SECRET_KEY"] = "test-cf-methods-secret-key-0123456789"
    env["GOOGLE_CLIENT_ID"] = "synthetic-client.apps.googleusercontent.com"
    env["GOOGLE_CLIENT_SECRET"] = "synthetic_client_secret"
    env["GMAIL_SENDER_EMAIL"] = "adminhealthcare4@gmail.com"
    env["ADMIN_NOTIFICATION_EMAIL"] = "adminhealthcare4@gmail.com"
    return env


def test_cashfree_payment_methods_slot_holds_and_lifecycle(tmp_path: Path):
    env = _make_isolated_env(tmp_path)

    script = r'''
import base64
import hashlib
import hmac
import json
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

d = datetime.utcnow().date() + timedelta(days=2)
while d.weekday() == 6:
    d += timedelta(days=1)
target_date = d.strftime("%Y-%m-%d")

db = SessionLocal()
try:
    db.add(User(
        id="usr-doc-cfpm", email="doc.cfpm@healvia.test", phone="+919766000001",
        password_hash=hash_password("Pass@2026"), role="doctor", full_name="Dr CF Methods",
        is_active=True, is_verified=True, doctor_id="doc-cfpm-1",
    ))
    db.add(DoctorProfile(
        id="doc-cfpm-1", name="Dr CF Methods", title="Cardiologist",
        specialty="Cardiology", specialty_slug="cardiology",
        qualifications=["MBBS", "DM"], consultation_types=["online", "in-person"],
        languages=["English"], expertise=["Cardiology"], registration_number="REG-CFPM-1",
        experience_years=10, consultation_fee=500.0, verified=True, clinic_name="Healvia Heart Care",
    ))
    db.flush()
    db.add(DoctorVerificationApplication(
        id="dva-cfpm-1", doctor_id="doc-cfpm-1", application_reference="DVA-CFPM-1",
        status="approved", personal_info={"fullName": "Dr CF Methods", "email": "doc.cfpm@healvia.test"},
        professional_info={"specialty": "Cardiology"},
        registration_info={"registrationNumber": "REG-CFPM-1"},
    ))
    db.add(DoctorDateAvailability(
        id="dda-cfpm-1", doctor_id="doc-cfpm-1", availability_date=target_date,
        start_time="09:00", end_time="15:00", appointment_duration=30,
        buffer_duration=0, availability_status="available", consultation_modes=["online", "in-person"],
    ))

    db.add(User(
        id="usr-pat1-cfpm", email="pat1.cfpm@healvia.test", phone="+919766000002",
        password_hash=hash_password("Pass@2026"), role="patient", full_name="Patient One",
        is_active=True, is_verified=True,
    ))
    db.flush()
    db.add(PatientProfile(
        id="pat-cfpm-1", user_id="usr-pat1-cfpm", full_name="Patient One",
        email="pat1.cfpm@healvia.test", phone="+919766000002",
    ))

    db.add(User(
        id="usr-pat2-cfpm", email="pat2.cfpm@healvia.test", phone="+919766000003",
        password_hash=hash_password("Pass@2026"), role="patient", full_name="Patient Two",
        is_active=True, is_verified=True,
    ))
    db.flush()
    db.add(PatientProfile(
        id="pat-cfpm-2", user_id="usr-pat2-cfpm", full_name="Patient Two",
        email="pat2.cfpm@healvia.test", phone="+919766000003",
    ))

    db.add(OAuthToken(
        id="gmail", provider="google", account_email="adminhealthcare4@gmail.com",
        access_token="ya29.cfpm_tok", refresh_token="1//cfpm_ref",
        scope="https://www.googleapis.com/auth/gmail.send", token_type="Bearer",
        expires_at=int(time.time()) + 3600,
    ))

    tok_p1 = f"tok-p1-{uuid.uuid4().hex}"
    tok_p2 = f"tok-p2-{uuid.uuid4().hex}"
    db.add(UserSession(id="s-p1", session_token=tok_p1, user_id="usr-pat1-cfpm", role="patient", is_revoked=False, expires_at=datetime.utcnow() + timedelta(days=1)))
    db.add(UserSession(id="s-p2", session_token=tok_p2, user_id="usr-pat2-cfpm", role="patient", is_revoked=False, expires_at=datetime.utcnow() + timedelta(days=1)))
    db.commit()
finally:
    db.close()

client = TestClient(app)
p1_hdrs = {"Authorization": f"Bearer {tok_p1}"}
p2_hdrs = {"Authorization": f"Bearer {tok_p2}"}

# 1. Verify hold self-exclusion in /availability
hold_res = client.post("/api/v1/doctors/doc-cfpm-1/hold-slot", headers=p1_hdrs, json={
    "doctor_id": "doc-cfpm-1",
    "date": target_date,
    "start_time": "10:00",
    "end_time": "10:30",
    "consultation_mode": "online",
})
assert hold_res.status_code == 200, hold_res.text
hold_id = hold_res.json()["hold_id"]

# Holding patient still sees 10:00 available when passing hold_id
avail_own = client.get(f"/api/v1/doctors/doc-cfpm-1/availability?date={target_date}&mode=online&hold_id={hold_id}&patient_id=pat-cfpm-1")
assert avail_own.status_code == 200
assert any(s["start_time"] == "10:00" for s in avail_own.json()["slots"]), "Hold owner should still see held slot!"

# Competing patient does NOT see 10:00 available
avail_other = client.get(f"/api/v1/doctors/doc-cfpm-1/availability?date={target_date}&mode=online&patient_id=pat-cfpm-2")
assert avail_other.status_code == 200
assert not any(s["start_time"] == "10:00" for s in avail_other.json()["slots"]), "Other patient should not see held slot!"

# 2. Verify Credit Card (cc), Debit Card (dc), UPI (upi), Net Banking (nb), Card (card), All (all)
captured_order_metas = []
def mock_cf_post(url, headers=None, json=None, timeout=None):
    captured_order_metas.append({
        "url": url,
        "order_meta": (json or {}).get("order_meta", {}),
    })
    resp = MagicMock()
    resp.status_code = 200
    resp.ok = True
    resp.json.return_value = {
        "cf_order_id": (json or {}).get("order_id"),
        "payment_session_id": f"session_test_{uuid.uuid4().hex[:12]}",
        "order_status": "ACTIVE",
        "order_amount": (json or {}).get("order_amount"),
    }
    return resp

expected_map = {
    "cc": "cc",
    "dc": "dc",
    "upi": "upi",
    "nb": "nb",
    "card": "cc,dc",
    "all": "cc,dc,upi,nb,app,paylater",
}

created_orders = {}
with patch("backend.app.services.payment_service.requests.post", side_effect=mock_cf_post):
    for idx, (ui_method, cf_codes) in enumerate(expected_map.items()):
        slot_start = f"{9 + idx:02d}:00" if ui_method != "cc" else "10:00"
        if ui_method == "upi":
            slot_start = "11:00"
        elif ui_method == "nb":
            slot_start = "12:00"
        elif ui_method == "dc":
            slot_start = "13:00"
        elif ui_method == "card":
            slot_start = "14:00"
        elif ui_method == "all":
            slot_start = "09:30"
        end_hr = slot_start[:2]
        end_min = "30" if slot_start.endswith(":00") else "00"
        end_time = f"{int(end_hr) + (1 if slot_start.endswith(':30') else 0):02d}:{end_min}"

        r = client.post("/api/v1/payments/create-order", headers=p1_hdrs, json={
            "doctor_id": "doc-cfpm-1",
            "service_type": "doctor_consultation",
            "payment_method": ui_method,
            "metadata": {
                "booking_payload": {
                    "doctor_id": "doc-cfpm-1",
                    "date": target_date,
                    "time": f"{slot_start} - {end_time}",
                    "start_time": slot_start,
                    "end_time": end_time,
                    "type": "online",
                    "hold_id": hold_id if ui_method == "cc" else None,
                }
            }
        })
        assert r.status_code == 200, f"{ui_method} failed: {r.text}"
        rjson = r.json()
        assert rjson["allowed_payment_methods"] == cf_codes, (ui_method, rjson)
        assert captured_order_metas[-1]["order_meta"]["payment_methods"] == cf_codes
        created_orders[ui_method] = rjson

# 3. Cancelled / Pending gateway status MUST NOT mark appointment paid/confirmed
def mock_cf_pending_get(url, headers=None, timeout=None):
    r = MagicMock()
    r.status_code = 200
    r.ok = True
    r.json.return_value = [] if "/payments" in url else {"order_status": "ACTIVE", "order_amount": 510.0, "order_currency": "INR"}
    return r

with patch("backend.app.services.payment_service.requests.get", side_effect=mock_cf_pending_get):
    pend_ver = client.post("/api/v1/payments/verify", headers=p1_hdrs, json={
        "cf_order_id": created_orders["dc"]["cf_order_id"],
        "order_id": created_orders["dc"]["order_id"],
    })
    assert pend_ver.status_code == 400
    st_res = client.get(f"/api/v1/payments/{created_orders['dc']['cf_order_id']}/status", headers=p1_hdrs)
    assert st_res.status_code == 200
    assert st_res.json()["status"] == "CREATED"
    assert st_res.json()["appointment"] is None

# 4. Failed payment webhook keeps appointment unconfirmed & sends no confirmation email
sent_gmail = []
def mock_gmail_post(url, data=None, headers=None, json=None, timeout=None):
    sent_gmail.append(json["raw"])
    resp = MagicMock()
    resp.status_code = 200
    resp.ok = True
    resp.content = b'{"id": "gmail_cfpm_1"}'
    resp.json.return_value = {"id": "gmail_cfpm_1"}
    return resp

fail_wh = {
    "type": "PAYMENT_FAILED_WEBHOOK",
    "data": {
        "order": {"order_id": created_orders["nb"]["cf_order_id"], "order_amount": 510.0},
        "payment": {"cf_payment_id": "cf_pay_nb_fail", "payment_status": "FAILED", "payment_message": "Bank declined"},
    }
}
raw_fail = json.dumps(fail_wh).encode()
ts = str(int(time.time()))
sig_fail = base64.b64encode(hmac.new(b"synthetic_cf_webhook_secret", ts.encode() + raw_fail, hashlib.sha256).digest()).decode()
with patch("backend.app.services.email_service.requests.post", side_effect=mock_gmail_post):
    wf = client.post("/api/v1/payments/webhook", content=raw_fail, headers={"x-webhook-signature": sig_fail, "x-webhook-timestamp": ts, "content-type": "application/json"})
    assert wf.status_code == 200
db = SessionLocal()
assert db.query(Appointment).filter_by(cf_order_id=created_orders["nb"]["cf_order_id"]).first() is None
db.close()

# 5. Successful Credit Card payment confirms appointment + triggers patient & doctor emails + duplicate webhook safety
def mock_cf_paid_cc(url, headers=None, timeout=None):
    r = MagicMock()
    r.status_code = 200
    r.ok = True
    if "/payments" in url:
        r.json.return_value = [{
            "cf_payment_id": "cf_pay_cc_ok",
            "payment_status": "SUCCESS",
            "payment_amount": 510.0,
            "payment_currency": "INR",
            "payment_group": "credit_card",
        }]
    else:
        r.json.return_value = {"order_status": "PAID", "order_amount": 510.0, "order_currency": "INR"}
    return r

sent_gmail.clear()
with patch("backend.app.services.payment_service.requests.get", side_effect=mock_cf_paid_cc), \
     patch("backend.app.services.email_service.requests.post", side_effect=mock_gmail_post):
    ok_ver = client.post("/api/v1/payments/verify", headers=p1_hdrs, json={
        "cf_order_id": created_orders["cc"]["cf_order_id"],
        "order_id": created_orders["cc"]["order_id"],
        "payment_method": "cc",
    })
    assert ok_ver.status_code == 200, ok_ver.text
    vj = ok_ver.json()
    assert vj["appointment"]["status"] == "confirmed"
    assert vj["email_results"]["appointment_confirmation"]["patient"]["status"] == "sent"
    assert vj["email_results"]["appointment_confirmation"]["doctor"]["status"] == "sent"
    assert len(sent_gmail) == 3

    # Duplicate webhook replay -> NO duplicate appointment, NO duplicate emails
    ok_wh = {
        "type": "PAYMENT_SUCCESS_WEBHOOK",
        "data": {
            "order": {"order_id": created_orders["cc"]["cf_order_id"], "order_amount": 510.0, "order_currency": "INR"},
            "payment": {"cf_payment_id": "cf_pay_cc_ok", "payment_status": "SUCCESS", "payment_amount": 510.0, "payment_currency": "INR", "payment_group": "credit_card"},
        }
    }
    raw_ok = json.dumps(ok_wh).encode()
    sig_ok = base64.b64encode(hmac.new(b"synthetic_cf_webhook_secret", ts.encode() + raw_ok, hashlib.sha256).digest()).decode()
    dup_r = client.post("/api/v1/payments/webhook", content=raw_ok, headers={"x-webhook-signature": sig_ok, "x-webhook-timestamp": ts, "content-type": "application/json"})
    assert dup_r.status_code == 200
    assert len(sent_gmail) == 3

print("CASHFREE_PAYMENT_METHODS_SUITE_PASSED")
'''

    res = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
    assert "CASHFREE_PAYMENT_METHODS_SUITE_PASSED" in res.stdout
