"""
Phase 6 Gmail OAuth 2.0 Persistence, Redirect URI & Notification Delivery Test Suite.
Tests with synthetic OAuth tokens and mocked Google OAuth / Gmail REST HTTP calls
inside isolated temporary SQLite databases (zero real tokens/secrets printed or leaked).
"""

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_gmail_oauth_static_security_and_redirect_uri():
    gmail_auth_text = (REPO_ROOT / "src" / "lib" / "gmailAuth.ts").read_text(encoding="utf-8")
    email_svc_text = (REPO_ROOT / "src" / "lib" / "emailService.ts").read_text(encoding="utf-8")

    # Never default to localhost in production deployment paths or leak secrets in NEXT_PUBLIC_
    assert "TMP_TOKEN_PATH" not in gmail_auth_text
    assert "NEXT_PUBLIC_GOOGLE_CLIENT_SECRET" not in gmail_auth_text
    assert "NEXT_PUBLIC_GMAIL" not in gmail_auth_text
    assert "sankeerthana2905@gmail.com" not in email_svc_text
    assert "koletisankeerthana@gmail.com" not in email_svc_text


def test_phase6_backend_oauth_storage_refresh_and_email_rules(tmp_path: Path):
    db_path = tmp_path / "phase6_email_test.db"
    storage_dir = tmp_path / "storage" / "documents"
    creds_dir = tmp_path / "storage" / "doctor_credentials"
    tokens_dir = tmp_path / "storage" / "tokens"
    for d in (storage_dir, creds_dir, tokens_dir):
        d.mkdir(parents=True)

    env = os.environ.copy()
    for k in ("RENDER", "RENDER_SERVICE_ID", "ENVIRONMENT", "DATABASE_URL"):
        env.pop(k, None)
    for k in ("GMAIL_REFRESH_TOKEN", "GOOGLE_REFRESH_TOKEN", "GMAIL_ACCESS_TOKEN", "GOOGLE_OAUTH_ACCESS_TOKEN"):
        env[k] = ""
    env["SQLITE_DB_PATH"] = str(db_path)
    env["STORAGE_DIR"] = str(storage_dir)
    env["DOCTOR_CREDENTIALS_DIR"] = str(creds_dir)
    env["TOKENS_DIR"] = str(tokens_dir)
    env["STRICT_DB_PERSISTENCE"] = "true"
    env["ALLOW_NEW_PRODUCTION_DB"] = "true"
    env["PAYMENT_MODE"] = "mock"
    env["SECRET_KEY"] = "test-phase6-secret-key-0123456789abcdef"
    env["GOOGLE_CLIENT_ID"] = "synthetic-client-id.apps.googleusercontent.com"
    env["GOOGLE_CLIENT_SECRET"] = "synthetic_google_client_secret_never_leak"
    env["ADMIN_NOTIFICATION_EMAIL"] = "admin.p6@healvia.test"

    script = r'''
import json
import os
import time
import uuid
from datetime import datetime, timedelta
from unittest.mock import patch, MagicMock
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.db.database import SessionLocal
from backend.app.db.models import (
    User,
    UserSession,
    PatientProfile,
    DoctorProfile,
    Appointment,
    Payment,
    Order,
    EmailNotificationLog,
    OAuthToken,
)
from backend.app.services.auth_service import hash_password
from backend.app.services.email_service import (
    _get_google_redirect_uri,
    dispatch_payment_success_email,
    dispatch_appointment_confirmed_emails,
)

# 1. Verify production redirect URI NEVER defaults to localhost even if GOOGLE_REDIRECT_URI is mis-set
os.environ["ENVIRONMENT"] = "production"
os.environ["GOOGLE_REDIRECT_URI"] = "http://localhost:3000/api/auth/callback/google"
prod_uri = _get_google_redirect_uri()
assert prod_uri == "https://healthcare-doctor-consultation.vercel.app/api/auth/callback/google", prod_uri
os.environ.pop("ENVIRONMENT", None)
os.environ.pop("GOOGLE_REDIRECT_URI", None)

db = SessionLocal()
try:
    def mk_user(uid, email, role, doctor_id=None, name="Test"):
        db.add(User(
            id=uid, email=email, phone=f"+9199000{uuid.uuid4().hex[:5]}",
            password_hash=hash_password("Pass@2026"), role=role, full_name=name,
            is_active=True, is_verified=True, doctor_id=doctor_id
        ))
        tok = uuid.uuid4().hex + uuid.uuid4().hex
        db.add(UserSession(
            id=f"sess-{uuid.uuid4().hex[:8]}", user_id=uid, session_token=tok, role=role,
            is_revoked=False, expires_at=datetime.utcnow() + timedelta(days=2)
        ))
        return tok

    tok_adm = mk_user("usr-p6-adm", "admin.p6@healvia.test", "admin", name="Admin P6")
    tok_pat = mk_user("usr-p6-pat", "patient.p6@healvia.test", "patient", name="Patient P6")

    db.add(DoctorProfile(
        id="doc-p6-1", name="Dr Phase Six", title="MD", specialty="General Medicine",
        specialty_slug="general-medicine", qualifications=["MBBS"], consultation_types=["online"],
        languages=["English"], expertise=["General Medicine"], registration_number="REG-P6",
        consultation_fee=300.0, verified=True
    ))
    db.flush()
    db.add(PatientProfile(id="pat-p6-1", user_id="usr-p6-pat", full_name="Patient P6", email="patient.p6@healvia.test"))

    # Confirmed paid appointment vs unpaid pending appointment in DB
    db.add(Order(
        id="ord-p6-paid", order_reference="ORD-P6-PAID", user_id="usr-p6-pat", payment_mode="cashfree",
        service_type="doctor_consultation", items=[], subtotal=300.0,
        total_amount=310.0, currency="INR", payment_status="SUCCESS", order_status="confirmed",
        cf_order_id="cf_ord_p6_paid", metadata_json={"platform_fee": 10.0}
    ))
    db.flush()
    db.add(Payment(
        id="pay-p6-paid", user_id="usr-p6-pat", order_id="ord-p6-paid", booking_id="apt-p6-paid",
        payment_mode="cashfree", cf_order_id="cf_ord_p6_paid", cf_payment_id="cf_pay_p6_paid",
        amount=310.0, amount_paise=31000, currency="INR", payment_status="SUCCESS", signature_verified=True
    ))
    db.add(Appointment(
        id="apt-p6-paid", appointment_reference="APT-P6-PAID", patient_id="pat-p6-1",
        patient_name="Patient P6", patient_email="patient.p6@healvia.test",
        doctor_id="doc-p6-1", doctor_name="Dr Phase Six", doctor_specialty="General Medicine",
        date="2026-12-28", time="10:00 AM", start_time="10:00", end_time="10:30", type="online",
        status="confirmed", payment_id="pay-p6-paid", payment_status="SUCCESS"
    ))

    db.add(Appointment(
        id="apt-p6-unpaid", appointment_reference="APT-P6-UNPAID", patient_id="pat-p6-1",
        patient_name="Patient P6", patient_email="patient.p6@healvia.test",
        doctor_id="doc-p6-1", doctor_name="Dr Phase Six", doctor_specialty="General Medicine",
        date="2026-12-29", time="11:00 AM", start_time="11:00", end_time="11:30", type="online",
        status="pending_payment", payment_status="PENDING"
    ))
    db.commit()
finally:
    db.close()

client = TestClient(app)
adm_hdrs = {"Authorization": f"Bearer {tok_adm}"}
pat_hdrs = {"Authorization": f"Bearer {tok_pat}"}

# 2. Enforce Admin-only access on /email/oauth/* & /email/test
assert client.get("/api/v1/email/oauth/status").status_code == 401
assert client.get("/api/v1/email/oauth/status", headers=pat_hdrs).status_code == 403
assert client.post("/api/v1/email/oauth/token", headers=pat_hdrs, json={"access_token": "x"}).status_code == 403

# 3. Initial status is configured, not yet authorized
st0 = client.get("/api/v1/email/oauth/status", headers=adm_hdrs)
assert st0.status_code == 200
assert st0.json()["isConfigured"] is True
assert st0.json()["isAuthorized"] is False
assert st0.json()["hasRefreshToken"] is False

# Failure test when unconfigured/no token -> logs failure cleanly without secret leakage
fail_res = client.post("/api/v1/email/test", headers=adm_hdrs, json={"recipient": "admin.p6@healvia.test"})
assert fail_res.status_code == 400
assert "synthetic_google_client_secret" not in fail_res.text

# 4. Save synthetic exchanged OAuth tokens persistently to DB (never returning raw tokens)
SYNTH_ACCESS = "ya29.synthetic_initial_access_token"
SYNTH_REFRESH = "1//0synthetic_persistent_refresh_token"
save_res = client.post(
    "/api/v1/email/oauth/token",
    headers=adm_hdrs,
    json={
        "account_email": "clinic-sender@healvia.test",
        "access_token": SYNTH_ACCESS,
        "refresh_token": SYNTH_REFRESH,
        "scope": "https://www.googleapis.com/auth/gmail.send",
        "expires_at": int(time.time()) - 120,  # already expired to exercise refresh!
    },
)
assert save_res.status_code == 200, save_res.text
save_json = save_res.json()
assert save_json["success"] is True
assert save_json["status"]["isAuthorized"] is True
assert save_json["status"]["hasRefreshToken"] is True
assert save_json["status"]["accountEmail"] == "clinic-sender@healvia.test"
assert SYNTH_ACCESS not in json.dumps(save_json)
assert SYNTH_REFRESH not in json.dumps(save_json)
assert "synthetic_google_client_secret" not in json.dumps(save_json)

# 5. Token Refresh test (mocked Google /token endpoint) -> updates DB access token while keeping refresh_token
SYNTH_REFRESHED_ACCESS = "ya29.synthetic_refreshed_access_token"
def mock_post(url, data=None, headers=None, json=None, timeout=None):
    resp = MagicMock()
    if "oauth2.googleapis.com/token" in url:
        assert data["refresh_token"] == SYNTH_REFRESH
        assert data["grant_type"] == "refresh_token"
        resp.status_code = 200
        resp.ok = True
        resp.content = b"{}"
        resp.json.return_value = {
            "access_token": SYNTH_REFRESHED_ACCESS,
            "expires_in": 3600,
            "token_type": "Bearer",
        }
        return resp
    if "gmail.googleapis.com/gmail/v1/users/me/messages/send" in url:
        assert headers["Authorization"] == f"Bearer {SYNTH_REFRESHED_ACCESS}"
        resp.status_code = 200
        resp.ok = True
        resp.json.return_value = {"id": f"gmail_msg_{uuid.uuid4().hex[:8]}"}
        return resp
    raise AssertionError(f"Unexpected HTTP call: {url}")

sent_payloads = []
orig_mock_post = mock_post
def recording_post(url, data=None, headers=None, json=None, timeout=None):
    if "gmail.googleapis.com" in url:
        import base64
        raw = json["raw"]
        padded = raw + "=" * ((4 - len(raw) % 4) % 4)
        decoded = base64.urlsafe_b64decode(padded).decode("utf-8", errors="ignore")
        sent_payloads.append(decoded)
    return orig_mock_post(url, data=data, headers=headers, json=json, timeout=timeout)

with patch("backend.app.services.email_service.requests.post", side_effect=recording_post):
    ref_res = client.post("/api/v1/email/oauth/refresh", headers=adm_hdrs)
    assert ref_res.status_code == 200, ref_res.text
    assert SYNTH_REFRESHED_ACCESS not in ref_res.text
    assert SYNTH_REFRESH not in ref_res.text

    # Safe Admin Test Email
    test_em = client.post("/api/v1/email/test", headers=adm_hdrs, json={"recipient": "admin.p6@healvia.test"})
    assert test_em.status_code == 200, test_em.text
    assert test_em.json()["success"] is True

    # Unpaid / Pending Appointment MUST NOT send booking confirmation emails
    unpaid_res = dispatch_appointment_confirmed_emails({
        "id": "apt-p6-unpaid",
        "patient_name": "Patient P6",
        "patient_email": "patient.p6@healvia.test",
        "doctor_name": "Dr Phase Six",
        "doctor_email": "doctor.p6@healvia.test",
    })
    assert unpaid_res["patient"]["success"] is False
    assert unpaid_res["doctor"]["success"] is False

    # Verified Paid + Confirmed Appointment: Payment Receipt -> Patient ONLY; Booking Conf -> Patient + Doctor
    pay_em = dispatch_payment_success_email(
        payment={"id": "pay-p6-paid", "amount": 310.0, "cf_order_id": "cf_ord_p6_paid", "cf_payment_id": "cf_pay_p6_paid", "currency": "INR"},
        order={"id": "ord-p6-paid", "order_reference": "ORD-P6-PAID", "subtotal": 300.0, "platform_fee": 10.0, "total_amount": 310.0},
        patient_name="Patient P6",
        patient_email="patient.p6@healvia.test",
        doctor_name="Dr Phase Six",
        appointment_reference="APT-P6-PAID",
        appointment_id="apt-p6-paid",
    )
    assert pay_em["success"] is True and pay_em["status"] == "sent"

    apt_em = dispatch_appointment_confirmed_emails({
        "id": "apt-p6-paid",
        "reference": "APT-P6-PAID",
        "doctor_id": "doc-p6-1",
        "doctor_name": "Dr Phase Six",
        "doctor_email": "doctor.p6@healvia.test",
        "patient_name": "Patient P6",
        "patient_email": "patient.p6@healvia.test",
        "date": "2026-12-28",
        "time": "10:00 AM",
        "type": "online",
    })
    assert apt_em["patient"]["success"] is True and apt_em["patient"]["status"] == "sent"
    assert apt_em["doctor"]["success"] is True and apt_em["doctor"]["status"] == "sent"

    # Duplicate replay MUST suppress duplicate email sends
    count_before_replay = len(sent_payloads)
    dup_pay = dispatch_payment_success_email(
        payment={"id": "pay-p6-paid", "amount": 310.0, "cf_order_id": "cf_ord_p6_paid", "cf_payment_id": "cf_pay_p6_paid", "currency": "INR"},
        order={"id": "ord-p6-paid", "order_reference": "ORD-P6-PAID", "subtotal": 300.0, "platform_fee": 10.0, "total_amount": 310.0},
        patient_name="Patient P6",
        patient_email="patient.p6@healvia.test",
        doctor_name="Dr Phase Six",
        appointment_reference="APT-P6-PAID",
        appointment_id="apt-p6-paid",
    )
    dup_apt = dispatch_appointment_confirmed_emails({
        "id": "apt-p6-paid",
        "doctor_email": "doctor.p6@healvia.test",
        "patient_email": "patient.p6@healvia.test",
    })
    assert dup_pay["status"] == "duplicate"
    assert dup_apt["patient"]["status"] == "duplicate"
    assert dup_apt["doctor"]["status"] == "duplicate"
    assert len(sent_payloads) == count_before_replay

# Verify recipient separation in decoded MIME dispatches (Admin test=1, Pay receipt=1 to patient ONLY, Apt conf=2)
import email as _email
from email.header import decode_header as _decode_header

def _decode_mime(raw_msg: str):
    msg = _email.message_from_string(raw_msg)
    subj_parts = _decode_header(msg["Subject"] or "")
    subj = "".join(
        part.decode(enc or "utf-8") if isinstance(part, bytes) else part
        for part, enc in subj_parts
    )
    body = ""
    for part in msg.walk():
        if part.get_content_maintype() != "multipart":
            payload = part.get_payload(decode=True)
            if payload:
                body += payload.decode(part.get_content_charset() or "utf-8", errors="ignore") + "\n"
    return msg["To"] or "", subj, body

assert len(sent_payloads) == 4
to0, subj0, body0 = _decode_mime(sent_payloads[0])
to1, subj1, body1 = _decode_mime(sent_payloads[1])
to2, subj2, body2 = _decode_mime(sent_payloads[2])
to3, subj3, body3 = _decode_mime(sent_payloads[3])

assert "admin.p6@healvia.test" in to0
assert "patient.p6@healvia.test" in to1 and "Payment Receipt" in (subj1 + body1)
assert "patient.p6@healvia.test" in to2 and "Booking Confirmation" in (subj2 + body2)
assert "doctor.p6@healvia.test" in to3 and "Payment Receipt" not in (subj3 + body3)

print("PHASE6_BACKEND_OAUTH_EMAIL_PASSED")
'''

    res = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
    assert "PHASE6_BACKEND_OAUTH_EMAIL_PASSED" in res.stdout


def test_phase6_nextjs_admin_oauth_proxy_and_redirect_uri(tmp_path: Path):
    """
    Verifies Next.js /api/auth/google?status=1 and /api/admin/test-email running under VERCEL=1
    communicate cleanly with FastAPI persistent DB (never relying on local /tmp or callDbBridge).
    """
    db_path = tmp_path / "phase6_next_test.db"
    storage_dir = tmp_path / "storage" / "documents"
    creds_dir = tmp_path / "storage" / "doctor_credentials"
    tokens_dir = tmp_path / "storage" / "tokens"
    for d in (storage_dir, creds_dir, tokens_dir):
        d.mkdir(parents=True)

    env = os.environ.copy()
    for k in ("RENDER", "RENDER_SERVICE_ID", "ENVIRONMENT", "VERCEL", "VERCEL_ENV", "DATABASE_URL"):
        env.pop(k, None)
    env["SQLITE_DB_PATH"] = str(db_path)
    env["STORAGE_DIR"] = str(storage_dir)
    env["DOCTOR_CREDENTIALS_DIR"] = str(creds_dir)
    env["TOKENS_DIR"] = str(tokens_dir)
    env["STRICT_DB_PERSISTENCE"] = "true"
    env["ALLOW_NEW_PRODUCTION_DB"] = "true"
    env["PAYMENT_MODE"] = "mock"
    env["SECRET_KEY"] = "test-phase6-next-secret-0123456789abcdef"

    seed_code = """
import time
from backend.app.main import app
from backend.app.db.database import SessionLocal
from backend.app.db.models import User, UserSession, OAuthToken
from backend.app.services.auth_service import hash_password
from datetime import datetime, timedelta

db = SessionLocal()
db.add(User(id="usr-p6n-adm", email="admn.p6@healvia.test", phone="+919900066001", password_hash=hash_password("Pass@2026"), role="admin", full_name="Admin P6N", is_active=True, is_verified=True))
db.add(UserSession(id="sess-p6n-adm", user_id="usr-p6n-adm", session_token="adm_p6_tok_0123456789", role="admin", is_revoked=False, expires_at=datetime.utcnow() + timedelta(days=1)))
db.add(OAuthToken(
    id="gmail", provider="google", account_email="verified-clinic@healvia.test",
    access_token="ya29.synth_tok_hidden", refresh_token="1//0synth_refresh_hidden",
    scope="https://www.googleapis.com/auth/gmail.send", token_type="Bearer",
    expires_at=int(time.time()) + 3600
))
db.commit()
"""
    subprocess.run([sys.executable, "-c", seed_code], cwd=str(REPO_ROOT), env=env, capture_output=True, text=True, check=True)

    uv_env = env.copy()
    nx_env = env.copy()
    nx_env["BACKEND_API_URL"] = "http://127.0.0.1:18083/api/v1"
    nx_env["PORT"] = "13084"
    nx_env["VERCEL"] = "1"
    nx_env["VERCEL_ENV"] = "production"
    nx_env["GOOGLE_CLIENT_ID"] = "synth-vercel-client-id"
    nx_env["GOOGLE_CLIENT_SECRET"] = "synth_vercel_client_secret"
    nx_env["GOOGLE_REDIRECT_URI"] = "http://localhost:3000/api/auth/callback/google"

    uv = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "backend.app.main:app", "--host", "127.0.0.1", "--port", "18083"],
        cwd=str(REPO_ROOT),
        env=uv_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    nx = subprocess.Popen(
        ["npx.cmd" if os.name == "nt" else "npx", "next", "start", "-p", "13084"],
        cwd=str(REPO_ROOT),
        env=nx_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )

    try:
        ready = False
        for _ in range(45):
            try:
                urllib.request.urlopen("http://127.0.0.1:18083/health", timeout=2)
                urllib.request.urlopen("http://127.0.0.1:13084/api/payments/mode", timeout=2)
                ready = True
                break
            except Exception:
                time.sleep(0.5)
        assert ready, "Servers failed to become ready"

        req = urllib.request.Request(
            "http://127.0.0.1:13084/api/admin/test-email",
            headers={"Authorization": "Bearer adm_p6_tok_0123456789"},
        )
        with urllib.request.urlopen(req, timeout=15) as r:
            body = r.read().decode("utf-8")
            data = json.loads(body)
            assert r.status == 200
            assert data["isConfigured"] is True
            assert data["isAuthorized"] is True
            assert data["hasRefreshToken"] is True
            assert data["accountEmail"] == "verified-clinic@healvia.test"
            assert data["redirectUri"] == "https://healthcare-doctor-consultation.vercel.app/api/auth/callback/google"
            assert data["storageBackend"] == "database"
            # Secrets/tokens MUST NEVER be exposed in status payload
            assert "ya29.synth_tok_hidden" not in body
            assert "1//0synth_refresh_hidden" not in body
            assert "synth_vercel_client_secret" not in body

        req2 = urllib.request.Request(
            "http://127.0.0.1:13084/api/auth/google?status=1",
            headers={"Authorization": "Bearer adm_p6_tok_0123456789"},
        )
        with urllib.request.urlopen(req2, timeout=15) as r2:
            d2 = json.loads(r2.read().decode("utf-8"))
            assert r2.status == 200 and d2["isAuthorized"] is True and d2["hasRefreshToken"] is True
    finally:
        for p in (uv, nx):
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(timeout=5)
                except Exception:
                    p.kill()
