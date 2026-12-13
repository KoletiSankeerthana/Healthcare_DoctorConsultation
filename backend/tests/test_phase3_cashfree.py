"""
Phase 3 Cashfree Production/Sandbox Parity, Validation & Security Test Suite.
Runs cleanly in an isolated temporary SQLite database with mocked Cashfree PG HTTP calls
and synthetic test fixtures only (zero real payments or real database mutations).
"""

import os
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_no_hardcoded_cashfree_secrets_or_public_secret_env(tmp_path: Path):
    # Pattern-based detection of any Cashfree secret key, encoded secret, or sandbox App ID literal
    # without embedding any actual credential value inside the test suite.
    forbidden_patterns = [
        ("raw_cashfree_secret", re.compile(r"(?:cfsk|fsk)_ma_(?:prod|test)_[0-9a-zA-Z_]{16,}")),
        ("base64_cashfree_secret", re.compile(r"Y2Zza19tYV9(?:0ZXN0|cHJvZ)[A-Za-z0-9+/=]{8,}")),
        ("sandbox_app_id_literal", re.compile(r"\bTEST[0-9a-f]{20,}\b", re.IGNORECASE)),
    ]
    checked_files = [
        REPO_ROOT / "backend" / "app" / "config.py",
        REPO_ROOT / "backend" / "app" / "services" / "payment_service.py",
        REPO_ROOT / "src" / "lib" / "cashfreeServer.ts",
        REPO_ROOT / "src" / "lib" / "cashfree.ts",
        REPO_ROOT / "src" / "lib" / "paymentConfig.ts",
        REPO_ROOT / "backend" / "tests" / "test_payment_booking_e2e.py",
    ]
    for path in checked_files:
        content = path.read_text(encoding="utf-8")
        for label, pattern in forbidden_patterns:
            assert not pattern.search(content), f"Hardcoded Cashfree credential pattern ({label}) found in {path}"

    # Configuration modules must never decode embedded base64 secret strings
    for cfg_path in [
        REPO_ROOT / "backend" / "app" / "config.py",
        REPO_ROOT / "src" / "lib" / "cashfreeServer.ts",
    ]:
        cfg_text = cfg_path.read_text(encoding="utf-8")
        assert "b64decode" not in cfg_text and "atob(" not in cfg_text, (
            f"Unexpected base64 decoding in Cashfree configuration module {cfg_path}"
        )

    # Environment-independent check: with Cashfree env vars explicitly blanked (preventing .env overrides),
    # backend config and payment service must yield empty credentials and UNCONFIGURED status (zero fallbacks).
    clean_env = os.environ.copy()
    for k in (
        "RENDER",
        "RENDER_SERVICE_ID",
        "ENVIRONMENT",
        "VERCEL_ENV",
        "NODE_ENV",
    ):
        clean_env.pop(k, None)
    for k in (
        "CASHFREE_ENV",
        "CASHFREE_MODE",
        "CASHFREE_APP_ID",
        "CASHFREE_SECRET_KEY",
        "CASHFREE_WEBHOOK_SECRET",
    ):
        clean_env[k] = ""
    clean_env["PYTHONPATH"] = str(REPO_ROOT)

    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import json; "
                "from backend.app.config import settings; "
                "from backend.app.services.payment_service import get_cashfree_config; "
                "cfg = get_cashfree_config(require_valid=False); "
                "print(json.dumps({"
                "'has_app_id': bool(settings.CASHFREE_APP_ID), "
                "'has_secret_key': bool(settings.CASHFREE_SECRET_KEY), "
                "'has_cfg_app_id': bool(cfg['app_id']), "
                "'has_cfg_secret_key': bool(cfg['secret_key']), "
                "'has_cfg_webhook_secret': bool(cfg['webhook_secret']), "
                "'valid': cfg['valid'], "
                "'env': cfg['environment']"
                "}))"
            ),
        ],
        cwd=str(tmp_path),
        env=clean_env,
        capture_output=True,
        text=True,
        check=True,
    )
    import json
    state = json.loads(probe.stdout.strip().splitlines()[-1])
    assert state["has_app_id"] is False
    assert state["has_secret_key"] is False
    assert state["has_cfg_app_id"] is False
    assert state["has_cfg_secret_key"] is False
    assert state["has_cfg_webhook_secret"] is False
    assert state["valid"] is False
    assert state["env"] == "UNCONFIGURED"

    # Ensure zero NEXT_PUBLIC_CASHFREE* variables expose Cashfree config/secrets to client JS
    for root in [REPO_ROOT / "src", REPO_ROOT / "backend" / "app"]:
        for f in root.rglob("*"):
            if f.is_file() and f.suffix in {".ts", ".tsx", ".py", ".js", ".jsx"} and "node_modules" not in f.parts:
                text = f.read_text(encoding="utf-8", errors="ignore")
                assert "NEXT_PUBLIC_CASHFREE" not in text, f"Forbidden NEXT_PUBLIC_CASHFREE reference in {f}"


def test_phase3_cashfree_validation_and_payment_flow(tmp_path: Path):
    db_path = tmp_path / "phase3_cashfree_test.db"
    storage_dir = tmp_path / "storage" / "documents"
    creds_dir = tmp_path / "storage" / "doctor_credentials"
    storage_dir.mkdir(parents=True)
    creds_dir.mkdir(parents=True)

    env = os.environ.copy()
    for k in (
        "RENDER",
        "RENDER_SERVICE_ID",
        "ENVIRONMENT",
        "VERCEL_ENV",
        "NODE_ENV",
        "DATABASE_URL",
        "CASHFREE_ENV",
        "CASHFREE_APP_ID",
        "CASHFREE_SECRET_KEY",
        "CASHFREE_WEBHOOK_SECRET",
    ):
        env.pop(k, None)

    env["SQLITE_DB_PATH"] = str(db_path)
    env["STORAGE_DIR"] = str(storage_dir)
    env["DOCTOR_CREDENTIALS_DIR"] = str(creds_dir)
    env["STRICT_DB_PERSISTENCE"] = "true"
    env["ALLOW_NEW_PRODUCTION_DB"] = "true"
    env["PAYMENT_MODE"] = "cashfree"
    env["SECRET_KEY"] = "test-phase3-secret-key-0123456789abcdef"

    script = r'''
import base64
import hashlib
import hmac
import json
import os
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
    DoctorDateAvailability,
    Appointment,
    AppointmentSlotHold,
    Order,
    Payment,
)
from backend.app.services.auth_service import hash_password
from backend.app.services.payment_service import (
    get_cashfree_config,
    get_cashfree_base_url,
    get_payment_diagnostics,
)

# 1. Verify strict failure when unconfigured or Production lacks credentials (NEVER downgrade to Sandbox)
os.environ.pop("CASHFREE_ENV", None)
os.environ.pop("CASHFREE_APP_ID", None)
os.environ.pop("CASHFREE_SECRET_KEY", None)

cfg_unconf = get_cashfree_config(require_valid=False)
assert not cfg_unconf["valid"]
assert cfg_unconf["environment"] == "UNCONFIGURED"

# Unknown CASHFREE_ENV must fail loudly as INVALID (NEVER silently downgrade or promote to PRODUCTION)
os.environ["CASHFREE_ENV"] = "UNKNOWN_STAGE"
os.environ["CASHFREE_APP_ID"] = "100888999PRODKEY"
os.environ["CASHFREE_SECRET_KEY"] = "cfsk_ma_prod_synthetic_999"
cfg_invalid = get_cashfree_config(require_valid=False)
assert cfg_invalid["environment"] == "INVALID"
assert cfg_invalid["is_production"] is False
assert cfg_invalid["valid"] is False
os.environ.pop("CASHFREE_ENV", None)
os.environ.pop("CASHFREE_APP_ID", None)
os.environ.pop("CASHFREE_SECRET_KEY", None)

# CASHFREE_MODE=TEST normalizes cleanly to SANDBOX when credentials match
os.environ["CASHFREE_MODE"] = "TEST"
os.environ["CASHFREE_APP_ID"] = "TEST1234567890"
os.environ["CASHFREE_SECRET_KEY"] = "cfsk_ma_test_synthetic_999"
cfg_mode_alias = get_cashfree_config(require_valid=False)
assert cfg_mode_alias["environment"] == "SANDBOX"
assert cfg_mode_alias["is_production"] is False
assert cfg_mode_alias["base_url"] == "https://sandbox.cashfree.com/pg"
assert cfg_mode_alias["valid"] is True
os.environ.pop("CASHFREE_MODE", None)
os.environ.pop("CASHFREE_APP_ID", None)
os.environ.pop("CASHFREE_SECRET_KEY", None)

os.environ["CASHFREE_ENV"] = "PRODUCTION"
cfg_prod_missing = get_cashfree_config(require_valid=False)
assert cfg_prod_missing["environment"] == "PRODUCTION"
assert cfg_prod_missing["is_production"] is True
assert cfg_prod_missing["valid"] is False
try:
    get_cashfree_config(require_valid=True)
    raise AssertionError("Expected ValueError for missing Production credentials")
except ValueError:
    pass

# Production runtime without explicit CASHFREE_ENV defaults to PRODUCTION (missing creds -> invalid, NOT sandbox)
os.environ.pop("CASHFREE_ENV", None)
os.environ["ENVIRONMENT"] = "production"
cfg_prod_runtime = get_cashfree_config(require_valid=False)
assert cfg_prod_runtime["environment"] == "PRODUCTION"
assert cfg_prod_runtime["valid"] is False
os.environ.pop("ENVIRONMENT", None)

# 2. Verify mixed Production / Sandbox credentials are rejected loudly
os.environ["CASHFREE_ENV"] = "PRODUCTION"
os.environ["CASHFREE_APP_ID"] = "TEST1234567890"
os.environ["CASHFREE_SECRET_KEY"] = "cfsk_ma_prod_synthetic_999"
assert get_cashfree_config(require_valid=False)["valid"] is False

os.environ["CASHFREE_ENV"] = "SANDBOX"
os.environ["CASHFREE_APP_ID"] = "TEST1234567890"
os.environ["CASHFREE_SECRET_KEY"] = "cfsk_ma_prod_synthetic_999"
assert get_cashfree_config(require_valid=False)["valid"] is False

# Missing Sandbox credentials must also fail (no hardcoded TEST fallback)
os.environ["CASHFREE_ENV"] = "SANDBOX"
os.environ.pop("CASHFREE_APP_ID", None)
os.environ.pop("CASHFREE_SECRET_KEY", None)
assert get_cashfree_config(require_valid=False)["valid"] is False

# Seed synthetic DB users/profiles for end-to-end payment tests
db = SessionLocal()
try:
    def mk_user_and_token(uid, email, role, doctor_id=None, name="Test User"):
        u = User(
            id=uid,
            email=email,
            phone=f"+9199000{uuid.uuid4().hex[:5]}",
            password_hash=hash_password("SyntheticPass@2026"),
            role=role,
            full_name=name,
            is_active=True,
            is_verified=True,
            doctor_id=doctor_id,
        )
        db.add(u)
        tok = uuid.uuid4().hex + uuid.uuid4().hex
        db.add(UserSession(
            id=f"sess-{uuid.uuid4().hex[:8]}",
            user_id=uid,
            session_token=tok,
            role=role,
            is_revoked=False,
            expires_at=datetime.utcnow() + timedelta(days=2),
        ))
        return tok

    tok_admin = mk_user_and_token("usr-adm-p3", "admin.p3@healvia.test", "admin", name="Admin P3")
    tok_pat = mk_user_and_token("usr-pat-p3", "patient.p3@healvia.test", "patient", name="Patient P3")
    mk_user_and_token("usr-doc-p3", "doc.p3@healvia.test", "doctor", doctor_id="doc-p3-1", name="Dr Phase Three")

    db.add(PatientProfile(
        id="pat-p3-1",
        user_id="usr-pat-p3",
        full_name="Patient P3",
        email="patient.p3@healvia.test",
        phone="9876543210",
    ))
    target_date = (datetime.utcnow() + timedelta(days=2)).strftime("%Y-%m-%d")

    db.add(DoctorProfile(
        id="doc-p3-1",
        name="Dr Phase Three",
        title="Consultant Physician",
        specialty="General Medicine",
        specialty_slug="general-medicine",
        qualifications=["MBBS", "MD"],
        consultation_types=["online"],
        languages=["English"],
        expertise=["General Medicine"],
        registration_number="REG-PHASE3-1",
        consultation_fee=250.0,
        verified=True,
        clinic_name="Healvia Synthetic Clinic",
    ))
    db.flush()
    db.add(DoctorDateAvailability(
        id="dda-p3-1",
        doctor_id="doc-p3-1",
        availability_date=target_date,
        start_time="10:00",
        end_time="12:00",
        appointment_duration=30,
        buffer_duration=0,
        availability_status="available",
        consultation_modes=["online"],
    ))
    db.commit()
finally:
    db.close()

client = TestClient(app)
pat_headers = {"Authorization": f"Bearer {tok_pat}"}
admin_headers = {"Authorization": f"Bearer {tok_admin}"}

# 3. Attempting /create-order in PRODUCTION without credentials fails cleanly (400), never falls back to Sandbox
os.environ["CASHFREE_ENV"] = "PRODUCTION"
os.environ.pop("CASHFREE_APP_ID", None)
os.environ.pop("CASHFREE_SECRET_KEY", None)

mode_unconf = client.get("/api/v1/payments/mode")
assert mode_unconf.status_code == 200
assert mode_unconf.json()["configured"] is False
assert mode_unconf.json()["cashfree_env"] == "production"

bad_ord = client.post(
    "/api/v1/payments/create-order",
    headers=pat_headers,
    json={"service_type": "doctor_consultation", "doctor_id": "doc-p3-1"},
)
assert bad_ord.status_code == 400, bad_ord.text

# 4. Configure valid synthetic Cashfree PRODUCTION credentials + insecure HTTP URLs to verify HTTPS enforcement
PROD_SECRET = "cfsk_ma_prod_synthetic_secret_phase3_only"
PROD_APP_ID = "100888999PRODKEY"
os.environ["CASHFREE_ENV"] = "PRODUCTION"
os.environ["CASHFREE_APP_ID"] = PROD_APP_ID
os.environ["CASHFREE_SECRET_KEY"] = PROD_SECRET
os.environ["NEXT_PUBLIC_APP_URL"] = "http://localhost:3000"
os.environ["BACKEND_API_URL"] = "http://127.0.0.1:8000/api/v1"

assert get_cashfree_base_url() == "https://api.cashfree.com/pg"

mode_ok = client.get("/api/v1/payments/mode")
assert mode_ok.status_code == 200
assert mode_ok.json()["cashfree_env"] == "production"
assert mode_ok.json()["configured"] is True

# Diagnostics endpoint: reports safe flags, webhook status, and NEVER leaks raw secret
diag_res = client.get("/api/v1/payments/diagnostics", headers=admin_headers)
assert diag_res.status_code == 200, diag_res.text
diag = diag_res.json()
assert diag["cashfree_env"] == "PRODUCTION"
assert diag["cashfree_base_url"] == "https://api.cashfree.com/pg"
assert diag["app_id_configured"] is True
assert diag["app_id_type"] == "production"
assert diag["secret_key_configured"] is True
assert diag["secret_key_type"] == "production"
assert diag["webhook_configured"] is True
assert diag["webhook_url_https"] is True
assert diag["return_url_https"] is True
assert diag["config_valid"] is True
assert PROD_SECRET not in json.dumps(diag), "Raw secret leaked in diagnostics!"
assert "cfsk_ma_prod_" not in json.dumps(diag), "Secret prefix leaked in diagnostics!"

captured_requests = []

def mock_requests_post(url, headers=None, json=None, timeout=None):
    captured_requests.append({"url": url, "headers": headers, "json": json})
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {
        "cf_order_id": "cf_pg_order_prod_999",
        "order_id": json["order_id"],
        "order_status": "ACTIVE",
        "order_amount": json["order_amount"],
        "payment_session_id": "session_prod_test_abc123",
    }
    return resp

with patch("backend.app.services.payment_service.requests.post", side_effect=mock_requests_post):
    ord_res = client.post(
        "/api/v1/payments/create-order",
        headers=pat_headers,
        json={
            "service_type": "doctor_consultation",
            "doctor_id": "doc-p3-1",
            "metadata": {
                "booking_payload": {
                    "doctor_id": "doc-p3-1",
                    "date": target_date,
                    "time": "10:00 AM - 10:30 AM",
                    "start_time": "10:00",
                    "end_time": "10:30",
                    "type": "online",
                    "symptoms": "Phase 3 test",
                }
            },
        },
    )

assert ord_res.status_code == 200, ord_res.text
ord_data = ord_res.json()
assert ord_data["cashfree_environment"] == "production"
assert ord_data["payment_session_id"] == "session_prod_test_abc123"
assert ord_data["amount"] == 260.0  # 250 fee + 10 platform fee
assert PROD_SECRET not in json.dumps(ord_data)

assert len(captured_requests) == 1
req_call = captured_requests[0]
assert req_call["url"] == "https://api.cashfree.com/pg/orders"
assert req_call["headers"]["x-client-id"] == PROD_APP_ID
assert req_call["headers"]["x-client-secret"] == PROD_SECRET
assert req_call["json"]["order_amount"] == 260.0
assert req_call["json"]["order_meta"]["return_url"].startswith("https://")
assert req_call["json"]["order_meta"]["notify_url"].startswith("https://")

cf_order_id = ord_data["cf_order_id"]

# 5. Pending & Mismatched-Amount & Failed payments NEVER confirm an Appointment
def mock_get_pending(url, headers=None, timeout=None):
    assert url.startswith("https://api.cashfree.com/pg/orders/")
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {"order_id": cf_order_id, "order_status": "ACTIVE"}
    return resp

with patch("backend.app.services.payment_service.requests.get", side_effect=mock_get_pending):
    v_pending = client.post("/api/v1/payments/verify", headers=pat_headers, json={"cf_order_id": cf_order_id})
assert v_pending.status_code == 400

db = SessionLocal()
assert db.query(Appointment).count() == 0
db.close()

# Mismatched amount (11.0 instead of 260.0) must fail & NOT confirm appointment
def mock_get_mismatch(url, headers=None, timeout=None):
    resp = MagicMock()
    resp.status_code = 200
    if url.endswith("/payments"):
        resp.json.return_value = [{
            "cf_payment_id": "cf_pay_mismatch_1",
            "payment_status": "SUCCESS",
            "payment_amount": 11.0,
            "payment_currency": "INR",
            "payment_group": "upi",
        }]
    else:
        resp.json.return_value = {
            "order_id": cf_order_id,
            "order_status": "PAID",
            "order_amount": 11.0,
            "order_currency": "INR",
        }
    return resp

with patch("backend.app.services.payment_service.requests.get", side_effect=mock_get_mismatch):
    v_mis = client.post("/api/v1/payments/verify", headers=pat_headers, json={"cf_order_id": cf_order_id})
assert v_mis.status_code == 400

db = SessionLocal()
assert db.query(Appointment).count() == 0
db.close()

# 6. Verified PAID with exact amount (260.0) confirms Appointment cleanly + idempotent webhook test
def mock_get_paid_ok(url, headers=None, timeout=None):
    assert url.startswith("https://api.cashfree.com/pg/orders/")
    resp = MagicMock()
    resp.status_code = 200
    if url.endswith("/payments"):
        resp.json.return_value = [{
            "cf_payment_id": "cf_pay_prod_exact_260",
            "payment_status": "SUCCESS",
            "payment_amount": 260.0,
            "payment_currency": "INR",
            "payment_group": "upi",
            "bank_reference": "UTR202612010001",
        }]
    else:
        resp.json.return_value = {
            "order_id": cf_order_id,
            "order_status": "PAID",
            "order_amount": 260.0,
            "order_currency": "INR",
        }
    return resp

with patch("backend.app.services.payment_service.requests.get", side_effect=mock_get_paid_ok):
    v_ok = client.post("/api/v1/payments/verify", headers=pat_headers, json={"cf_order_id": cf_order_id})
assert v_ok.status_code == 200, v_ok.text
v_data = v_ok.json()
assert v_data["success"] is True
assert v_data["payment"]["payment_status"] == "SUCCESS"
assert float(v_data["payment"]["amount"]) == 260.0
assert v_data["appointment"] is not None
assert float(v_data["appointment"]["total_amount"]) == 260.0
assert v_data["appointment"]["cf_order_id"] == cf_order_id

# Webhook signature validation + idempotency
wh_body = json.dumps({
    "type": "PAYMENT_SUCCESS_WEBHOOK",
    "event_id": "evt_p3_unique_001",
    "data": {
        "order": {"order_id": cf_order_id, "order_amount": 260.0, "order_currency": "INR"},
        "payment": {
            "cf_payment_id": "cf_pay_prod_exact_260",
            "payment_amount": 260.0,
            "payment_currency": "INR",
            "payment_group": "upi",
            "bank_reference": "UTR202612010001",
        },
    },
}).encode("utf-8")
ts = "1733050000"

bad_wh = client.post(
    "/api/v1/payments/webhook",
    content=wh_body,
    headers={"x-webhook-timestamp": ts, "x-webhook-signature": "invalid_sig", "Content-Type": "application/json"},
)
assert bad_wh.status_code == 400

good_sig = base64.b64encode(
    hmac.new(PROD_SECRET.encode("utf-8"), ts.encode("utf-8") + wh_body, hashlib.sha256).digest()
).decode("utf-8")

wh1 = client.post(
    "/api/v1/payments/webhook",
    content=wh_body,
    headers={"x-webhook-timestamp": ts, "x-webhook-signature": good_sig, "Content-Type": "application/json"},
)
assert wh1.status_code == 200, wh1.text

wh2 = client.post(
    "/api/v1/payments/webhook",
    content=wh_body,
    headers={"x-webhook-timestamp": ts, "x-webhook-signature": good_sig, "Content-Type": "application/json"},
)
assert wh2.status_code == 200, wh2.text
assert wh2.json().get("duplicate") is True

db = SessionLocal()
assert db.query(Appointment).count() == 1
db.close()

# 7. Full Cashfree SANDBOX / TEST Mode Parity Flow (Dr. Sankeerthana Demo Rs 1 + Rs 10 = Rs 11)
SANDBOX_SECRET = "cfsk_ma_test_synthetic_secret_phase3_only"
SANDBOX_APP_ID = "TEST999888777PHASE3"
os.environ["CASHFREE_ENV"] = "TEST"
os.environ["CASHFREE_APP_ID"] = SANDBOX_APP_ID
os.environ["CASHFREE_SECRET_KEY"] = SANDBOX_SECRET
os.environ["NEXT_PUBLIC_APP_URL"] = "http://localhost:3000"
os.environ["BACKEND_API_URL"] = "http://127.0.0.1:8000/api/v1"

assert get_cashfree_base_url() == "https://sandbox.cashfree.com/pg"
sb_mode = client.get("/api/v1/payments/mode").json()
assert sb_mode["payment_mode"] == "cashfree"
assert sb_mode["cashfree_env"] == "sandbox"
assert sb_mode["configured"] is True

sb_diag = client.get("/api/v1/payments/diagnostics", headers=admin_headers).json()
assert sb_diag["cashfree_env"] == "SANDBOX"
assert sb_diag["cashfree_base_url"] == "https://sandbox.cashfree.com/pg"
assert sb_diag["app_id_type"] == "sandbox"
assert sb_diag["secret_key_type"] == "sandbox"
assert sb_diag["config_valid"] is True
assert SANDBOX_SECRET not in json.dumps(sb_diag)

# Seed or reuse Demo Doctor with Rs 1 fee and ensure availability + held slot for failure/drop release test
db = SessionLocal()
try:
    doc_demo = db.query(DoctorProfile).filter_by(id="doc-sankeerthana").first()
    if not doc_demo:
        doc_demo = DoctorProfile(
            id="doc-sankeerthana",
            name="Dr. Sankeerthana (Demo)",
            title="General Physician (Demo)",
            specialty="General Physician",
            specialty_slug="general-physician",
            qualifications=["MBBS"],
            consultation_types=["online"],
            languages=["English"],
            expertise=["General Consultation"],
            registration_number="REG-DEMO-P3",
            consultation_fee=1.0,
            verified=True,
            clinic_name="Healvia Demo Clinic",
        )
        db.add(doc_demo)
        db.flush()
    assert float(doc_demo.consultation_fee) == 1.0, f"Expected Demo Doctor fee Rs 1, got {doc_demo.consultation_fee}"

    doc_user = db.query(User).filter_by(doctor_id="doc-sankeerthana").first()
    if doc_user:
        tok_doc_demo = uuid.uuid4().hex + uuid.uuid4().hex
        db.add(UserSession(
            id=f"sess-{uuid.uuid4().hex[:8]}",
            user_id=doc_user.id,
            session_token=tok_doc_demo,
            role="doctor",
            is_revoked=False,
            expires_at=datetime.utcnow() + timedelta(days=2),
        ))
    else:
        tok_doc_demo = mk_user_and_token("usr-doc-demo-p3", "demo.doc.p3@healvia.test", "doctor", doctor_id="doc-sankeerthana", name="Dr. Sankeerthana (Demo)")

    if not db.query(DoctorDateAvailability).filter_by(doctor_id="doc-sankeerthana", availability_date=target_date).first():
        db.add(DoctorDateAvailability(
            id="dda-demo-p3-1",
            doctor_id="doc-sankeerthana",
            availability_date=target_date,
            start_time="10:00",
            end_time="12:00",
            appointment_duration=30,
            buffer_duration=0,
            availability_status="available",
            consultation_modes=["online"],
        ))
    db.commit()
finally:
    db.close()

doc_demo_headers = {"Authorization": f"Bearer {tok_doc_demo}"}

# Query real dynamic available slots for Demo Doctor and reserve the first slot with a real hold
avail_res = client.get(f"/api/v1/doctors/doc-sankeerthana/availability?date={target_date}&mode=online")
assert avail_res.status_code == 200, avail_res.text
avail_slots = avail_res.json().get("slots") or []
assert len(avail_slots) >= 2, f"Expected at least 2 available slots for Demo Doctor, got: {avail_res.json()}"
slot_fail = avail_slots[0]
slot_ok = avail_slots[1]

hold_res = client.post(
    "/api/v1/appointments/hold",
    headers=pat_headers,
    json={
        "doctor_id": "doc-sankeerthana",
        "date": target_date,
        "start_time": slot_fail["start_time"],
        "end_time": slot_fail["end_time"],
        "consultation_mode": "online",
    },
)
assert hold_res.status_code == 200, hold_res.text
hold_id_fail = hold_res.json()["hold_id"]

sb_requests = []
def mock_sandbox_post(url, headers=None, json=None, timeout=None):
    sb_requests.append({"url": url, "headers": headers, "json": json})
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {
        "cf_order_id": "cf_pg_sb_" + json["order_id"][-6:],
        "order_id": json["order_id"],
        "order_status": "ACTIVE",
        "order_amount": json["order_amount"],
        "payment_session_id": "session_sandbox_" + json["order_id"][-6:],
    }
    return resp

with patch("backend.app.services.payment_service.requests.post", side_effect=mock_sandbox_post):
    sb_fail_ord_res = client.post(
        "/api/v1/payments/create-order",
        headers=pat_headers,
        json={
            "service_type": "doctor_consultation",
            "doctor_id": "doc-sankeerthana",
            "amount": 9999.0,  # Ignored: backend must enforce Demo Doctor Rs 1 + platform fee Rs 10 = Rs 11
            "metadata": {
                "booking_payload": {
                    "doctor_id": "doc-sankeerthana",
                    "date": target_date,
                    "time": slot_fail.get("label") or f"{slot_fail['start_time']} - {slot_fail['end_time']}",
                    "start_time": slot_fail["start_time"],
                    "end_time": slot_fail["end_time"],
                    "type": "online",
                    "hold_id": hold_id_fail,
                    "symptoms": "Sandbox drop test",
                }
            },
        },
    )
    assert sb_fail_ord_res.status_code == 200, sb_fail_ord_res.text
    sb_fail_ord = sb_fail_ord_res.json()

    sb_ok_ord_res = client.post(
        "/api/v1/payments/create-order",
        headers=pat_headers,
        json={
            "service_type": "doctor_consultation",
            "doctor_id": "doc-sankeerthana",
            "metadata": {
                "booking_payload": {
                    "doctor_id": "doc-sankeerthana",
                    "date": target_date,
                    "time": slot_ok.get("label") or f"{slot_ok['start_time']} - {slot_ok['end_time']}",
                    "start_time": slot_ok["start_time"],
                    "end_time": slot_ok["end_time"],
                    "type": "online",
                    "symptoms": "Sandbox success verification",
                }
            },
        },
    )
    assert sb_ok_ord_res.status_code == 200, sb_ok_ord_res.text
    sb_ok_ord = sb_ok_ord_res.json()

assert len(sb_requests) == 2
assert sb_requests[0]["url"] == "https://sandbox.cashfree.com/pg/orders"
assert sb_requests[0]["headers"]["x-client-id"] == SANDBOX_APP_ID
assert sb_requests[0]["headers"]["x-client-secret"] == SANDBOX_SECRET
assert sb_fail_ord["cashfree_environment"] == "sandbox"
assert sb_fail_ord["amount"] == 11.0
assert sb_ok_ord["cashfree_environment"] == "sandbox"
assert sb_ok_ord["amount"] == 11.0

# Dropped/failed Sandbox webhook updates Payment=FAILED, releases slot hold, and creates zero phantom Appointments
drop_body = json.dumps({
    "type": "PAYMENT_USER_DROPPED_WEBHOOK",
    "event_id": "evt_sb_drop_1",
    "data": {
        "order": {"order_id": sb_fail_ord["cf_order_id"]},
        "payment": {"cf_payment_id": "cf_pay_sb_drop_1", "payment_message": "User cancelled UPI intent"},
    },
}).encode("utf-8")
drop_sig = base64.b64encode(
    hmac.new(SANDBOX_SECRET.encode("utf-8"), ts.encode("utf-8") + drop_body, hashlib.sha256).digest()
).decode("utf-8")
drop_res = client.post(
    "/api/v1/payments/webhook",
    content=drop_body,
    headers={"x-webhook-timestamp": ts, "x-webhook-signature": drop_sig, "Content-Type": "application/json"},
)
assert drop_res.status_code == 200, drop_res.text

db = SessionLocal()
try:
    failed_pay = db.query(Payment).filter_by(cf_order_id=sb_fail_ord["cf_order_id"]).first()
    assert failed_pay.payment_status == "FAILED"
    released_hold = db.query(AppointmentSlotHold).filter_by(id=hold_id_fail).first()
    assert released_hold.status == "released"
    assert db.query(Appointment).count() == 1  # Still only the earlier appointment
finally:
    db.close()

# Successful Sandbox verification confirms Demo Doctor Rs 1 + Rs 10 appointment across Patient & Doctor views
sb_cf_id = sb_ok_ord["cf_order_id"]
def mock_sb_paid_ok(url, headers=None, timeout=None):
    assert url.startswith("https://sandbox.cashfree.com/pg/orders/")
    resp = MagicMock()
    resp.status_code = 200
    if url.endswith("/payments"):
        resp.json.return_value = [{
            "cf_payment_id": "cf_pay_sb_exact_11",
            "payment_status": "SUCCESS",
            "payment_amount": 11.0,
            "payment_currency": "INR",
            "payment_group": "upi",
            "bank_reference": "UTR_SANDBOX_0011",
        }]
    else:
        resp.json.return_value = {
            "order_id": sb_cf_id,
            "order_status": "PAID",
            "order_amount": 11.0,
            "order_currency": "INR",
        }
    return resp

with patch("backend.app.services.payment_service.requests.get", side_effect=mock_sb_paid_ok):
    sb_v = client.post("/api/v1/payments/verify", headers=pat_headers, json={"cf_order_id": sb_cf_id})
assert sb_v.status_code == 200, sb_v.text
sb_v_data = sb_v.json()
assert sb_v_data["success"] is True
assert sb_v_data["payment"]["payment_status"] == "SUCCESS"
assert float(sb_v_data["payment"]["amount"]) == 11.0
assert sb_v_data["appointment"]["doctor_id"] == "doc-sankeerthana"
assert float(sb_v_data["appointment"]["consultation_amount"]) == 1.0
assert float(sb_v_data["appointment"]["platform_fee"]) == 10.0

doc_apts = client.get("/api/v1/doctors/doc-sankeerthana/appointments", headers=doc_demo_headers)
assert doc_apts.status_code == 200, doc_apts.text
doc_apt_list = doc_apts.json() if isinstance(doc_apts.json(), list) else doc_apts.json().get("appointments", [])
assert any(a.get("cf_order_id") == sb_cf_id and a.get("status") == "confirmed" for a in doc_apt_list)

pay_hist = client.get("/api/v1/payments/history", headers=pat_headers)
assert pay_hist.status_code == 200, pay_hist.text
assert any(
    h.get("cf_order_id") == sb_cf_id
    and h.get("payment_status") == "SUCCESS"
    and float(h.get("consultation_amount") or 0) == 1.0
    and float(h.get("platform_fee") or 0) == 10.0
    for h in pay_hist.json()
)

# Pending & Processed REFUND_STATUS_WEBHOOK lifecycle in Sandbox
ref_pending_body = json.dumps({
    "type": "REFUND_STATUS_WEBHOOK",
    "event_id": "evt_sb_ref_pend_1",
    "data": {
        "refund": {"order_id": sb_cf_id, "cf_refund_id": "cf_ref_sb_1", "refund_amount": 11.0, "refund_status": "PENDING"}
    },
}).encode("utf-8")
ref_pending_sig = base64.b64encode(
    hmac.new(SANDBOX_SECRET.encode("utf-8"), ts.encode("utf-8") + ref_pending_body, hashlib.sha256).digest()
).decode("utf-8")
rp_res = client.post(
    "/api/v1/payments/webhook",
    content=ref_pending_body,
    headers={"x-webhook-timestamp": ts, "x-webhook-signature": ref_pending_sig, "Content-Type": "application/json"},
)
assert rp_res.status_code == 200, rp_res.text

db = SessionLocal()
try:
    p_row = db.query(Payment).filter_by(cf_order_id=sb_cf_id).first()
    assert p_row.refund_status == "pending"
    assert p_row.payment_status == "SUCCESS"
finally:
    db.close()

ref_done_body = json.dumps({
    "type": "REFUND_STATUS_WEBHOOK",
    "event_id": "evt_sb_ref_ok_1",
    "data": {
        "refund": {"order_id": sb_cf_id, "cf_refund_id": "cf_ref_sb_1", "refund_amount": 11.0, "refund_status": "SUCCESS"}
    },
}).encode("utf-8")
ref_done_sig = base64.b64encode(
    hmac.new(SANDBOX_SECRET.encode("utf-8"), ts.encode("utf-8") + ref_done_body, hashlib.sha256).digest()
).decode("utf-8")
rd_res = client.post(
    "/api/v1/payments/webhook",
    content=ref_done_body,
    headers={"x-webhook-timestamp": ts, "x-webhook-signature": ref_done_sig, "Content-Type": "application/json"},
)
assert rd_res.status_code == 200, rd_res.text

db = SessionLocal()
try:
    p_row = db.query(Payment).filter_by(cf_order_id=sb_cf_id).first()
    assert p_row.refund_status == "processed"
    assert p_row.payment_status == "REFUNDED"
finally:
    db.close()

print("PHASE3_CASHFREE_VERIFICATION_PASSED")
'''

    res = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
    assert "PHASE3_CASHFREE_VERIFICATION_PASSED" in res.stdout
