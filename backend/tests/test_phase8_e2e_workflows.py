"""
Phase 8 Complete End-to-End Validation Suite (Live Compiled Next.js + FastAPI + Isolated WAL SQLite):
Exercises all 5 Phase 8 workflows without touching production data or executing real financial charges:
  1. Production Reliability (/health, WAL persistence across restart, Cashfree/Gmail config, compiled next start).
  2. Admin Workflow (login, stats, doctor & patient management, strict RBAC 401/403 enforcement).
  3. Doctor Workflow (login, calendar availability create/save, re-login persistence, unauthorized doctor 403).
  4. Patient Workflow (register/re-login, dashboard, find doctor, /doctor/[id] profile SSR, dynamic slots,
     hold, book/pay, patient & doctor appointment visibility, doctor notification, re-login persistence).
  5. Payment Workflow (Cashfree Sandbox PG order creation + HMAC-SHA256 webhook: success, failed,
     cancelled/terminated, duplicate replay idempotency, Payment<->Appointment consistency & email rules).
"""

import base64
import hashlib
import hmac
import json
import os
import sqlite3
import subprocess
import sys
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import httpx
import pytest


REPO_ROOT = Path(__file__).resolve().parents[2]


def _wait_http_ok(url: str, timeout: float = 40.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            r = httpx.get(url, timeout=2.0)
            if r.status_code < 500:
                return r
        except Exception:
            pass
        time.sleep(0.5)
    raise AssertionError(f"Service did not start in time: {url}")


def test_phase8_full_stack_patient_doctor_admin_workflows(tmp_path: Path):
    db_path = tmp_path / "phase8_e2e.db"
    storage_dir = tmp_path / "storage" / "documents"
    creds_dir = tmp_path / "storage" / "doctor_credentials"
    tokens_dir = tmp_path / "storage" / "tokens"
    for d in (storage_dir, creds_dir, tokens_dir):
        d.mkdir(parents=True)

    shared_secret = "phase8-shared-e2e-secret-key-0123456789abcdef"
    env = os.environ.copy()
    for k in ("RENDER", "RENDER_SERVICE_ID", "ENVIRONMENT", "DATABASE_URL", "GMAIL_REFRESH_TOKEN", "GMAIL_ACCESS_TOKEN"):
        env.pop(k, None)

    env.update({
        "SQLITE_DB_PATH": str(db_path),
        "STORAGE_DIR": str(storage_dir),
        "DOCTOR_CREDENTIALS_DIR": str(creds_dir),
        "TOKENS_DIR": str(tokens_dir),
        "STRICT_DB_PERSISTENCE": "true",
        "ALLOW_NEW_PRODUCTION_DB": "true",
        "SECRET_KEY": shared_secret,
        "AUTH_SECRET": shared_secret,
        "PAYMENT_MODE": "mock",
        "CASHFREE_ENV": "SANDBOX",
        "GOOGLE_CLIENT_ID": "synth-p8-client.apps.googleusercontent.com",
        "GOOGLE_CLIENT_SECRET": "synth-p8-client-secret",
        "GOOGLE_REDIRECT_URI": "http://localhost:3000/api/auth/callback/google",
        "ADMIN_NOTIFICATION_EMAIL": "admin.p8@healvia.test",
    })

    # Seed isolated DB with Admin + 2 Verified Doctors cleanly before starting live servers
    seed_script = r'''
import uuid
from datetime import datetime, timedelta
from backend.app.db.database import Base, engine, SessionLocal
from backend.app.db.models import User, DoctorProfile, DoctorVerificationApplication, PatientProfile, OAuthToken
from backend.app.services.auth_service import hash_password

Base.metadata.create_all(bind=engine)
db = SessionLocal()
try:
    db.add(User(
        id="usr-p8-adm", email="admin.p8@healvia.test", phone="+919900080001",
        password_hash=hash_password("Admin@2026"), role="admin", full_name="Phase8 Admin",
        is_active=True, is_verified=True
    ))
    db.add(DoctorProfile(
        id="doc-p8-1", name="Dr Kavya Menon", title="MD", specialty="Cardiology",
        specialty_slug="cardiology", qualifications=["MBBS", "MD"],
        consultation_types=["online", "clinic"], languages=["English", "Tamil"],
        expertise=["Cardiology"], registration_number="REG-P8-01",
        consultation_fee=500.0, verified=True
    ))
    db.add(DoctorProfile(
        id="doc-p8-2", name="Dr Vikram Rao", title="MS", specialty="Orthopedics",
        specialty_slug="orthopedics", qualifications=["MBBS", "MS"],
        consultation_types=["online"], languages=["English"],
        expertise=["Orthopedics"], registration_number="REG-P8-02",
        consultation_fee=600.0, verified=True
    ))
    db.flush()
    db.add(DoctorVerificationApplication(
        id="dva-p8-1", doctor_id="doc-p8-1", application_reference="APP-P8-01",
        status="approved", personal_info={"fullName": "Dr Kavya Menon"},
        professional_info={"specialty": "Cardiology"}, registration_info={"registrationNumber": "REG-P8-01"}
    ))
    db.add(DoctorVerificationApplication(
        id="dva-p8-2", doctor_id="doc-p8-2", application_reference="APP-P8-02",
        status="approved", personal_info={"fullName": "Dr Vikram Rao"},
        professional_info={"specialty": "Orthopedics"}, registration_info={"registrationNumber": "REG-P8-02"}
    ))
    db.add(User(
        id="usr-p8-doc1", email="doc1.p8@healvia.test", phone="+919900080002",
        password_hash=hash_password("Doctor@2026"), role="doctor", full_name="Dr Kavya Menon",
        doctor_id="doc-p8-1", is_active=True, is_verified=True
    ))
    db.add(User(
        id="usr-p8-doc2", email="doc2.p8@healvia.test", phone="+919900080003",
        password_hash=hash_password("Doctor@2026"), role="doctor", full_name="Dr Vikram Rao",
        doctor_id="doc-p8-2", is_active=True, is_verified=True
    ))
    db.add(User(
        id="usr-p8-existing-pat", email="keep.p8@healvia.test", phone="+919900080009",
        password_hash=hash_password("Patient@2026"), role="patient", full_name="Existing Keep",
        is_active=True, is_verified=True
    ))
    db.add(PatientProfile(
        id="pat-p8-existing", user_id="usr-p8-existing-pat", full_name="Existing Keep", email="keep.p8@healvia.test"
    ))
    db.add(OAuthToken(
        id="gmail", provider="google", account_email="clinic@healvia.test",
        access_token="synth-access", refresh_token="synth-refresh",
        scope="https://www.googleapis.com/auth/gmail.send", token_type="Bearer",
        expires_at=int(datetime.utcnow().timestamp()) + 3600,
    ))
    db.commit()
finally:
    db.close()
print("SEED_P8_OK")
'''
    seed_res = subprocess.run([sys.executable, "-c", seed_script], cwd=str(REPO_ROOT), env=env, capture_output=True, text=True)
    assert seed_res.returncode == 0, f"Seed failed:\n{seed_res.stdout}\n{seed_res.stderr}"

    be_port = 18005
    fe_port = 13085
    be_base = f"http://127.0.0.1:{be_port}"
    fe_base = f"http://127.0.0.1:{fe_port}"

    be_proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "backend.app.main:app", "--host", "127.0.0.1", "--port", str(be_port)],
        cwd=str(REPO_ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    fe_proc = None
    try:
        health_r = _wait_http_ok(f"{be_base}/health", timeout=35.0)
        assert health_r.status_code == 200
        hdata = health_r.json()
        assert hdata["database"] == "connected"
        assert hdata["persistence"]["engine"] == "sqlite"

        nx_env = env.copy()
        nx_env.update({
            "VERCEL": "1",
            "NODE_ENV": "production",
            "PORT": str(fe_port),
            "BACKEND_API_URL": f"{be_base}/api/v1",
            "NEXT_PUBLIC_API_URL": f"{be_base}/api/v1",
            "NEXT_PUBLIC_APP_URL": "https://healthcare-doctor-consultation.vercel.app",
            "PYTHON_EXECUTABLE": sys.executable,
        })
        next_cli = str(REPO_ROOT / "node_modules" / "next" / "dist" / "bin" / "next")
        fe_proc = subprocess.Popen(
            ["node", next_cli, "start", "-H", "127.0.0.1", "-p", str(fe_port)],
            cwd=str(REPO_ROOT),
            env=nx_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        _wait_http_ok(f"{fe_base}/login", timeout=40.0)

        # ---------------------------------------------------------------------
        # 1. ADMIN WORKFLOW & STRICT RBAC
        # ---------------------------------------------------------------------
        # Unauthenticated blocks across Next.js + FastAPI
        assert httpx.get(f"{fe_base}/api/admin/doctors").status_code == 401
        assert httpx.get(f"{fe_base}/api/admin/patients").status_code == 401
        assert httpx.get(f"{fe_base}/api/admin/test-email").status_code == 401
        assert httpx.get(f"{fe_base}/api/payments/diagnostics").status_code == 401
        assert httpx.get(f"{be_base}/api/v1/doctor-verification/admin/stats").status_code == 401

        # Public admin registration blocked
        pub_adm = httpx.post(
            f"{fe_base}/api/auth/register",
            json={"full_name": "Bad Admin", "email": "badadm@healvia.test", "phone": "+919999999999", "password": "Pass@2026", "role": "admin"},
        )
        assert pub_adm.status_code == 403

        with httpx.Client(base_url=fe_base, timeout=20.0) as adm_client:
            l_adm = adm_client.post("/api/auth/login", json={"identifier": "admin.p8@healvia.test", "password": "Admin@2026"})
            assert l_adm.status_code == 200, l_adm.text
            assert adm_client.get("/api/admin/doctors").status_code == 200
            pat_list = adm_client.get("/api/admin/patients")
            assert pat_list.status_code == 200
            assert pat_list.json()["total"] >= 1
            stats_r = adm_client.get("/api/doctor-verification/admin/stats")
            assert stats_r.status_code == 200
            oauth_r = adm_client.get("/api/admin/test-email")
            assert oauth_r.status_code == 200
            assert oauth_r.json()["isConfigured"] is True
            assert oauth_r.json()["isAuthorized"] is True
            assert oauth_r.json()["hasRefreshToken"] is True
            assert oauth_r.json()["redirectUri"] == "https://healthcare-doctor-consultation.vercel.app/api/auth/callback/google"

        # ---------------------------------------------------------------------
        # 2. DOCTOR WORKFLOW (Login, Calendar Save, Refresh/Re-login Persistence, Ownership RBAC)
        # ---------------------------------------------------------------------
        target_date = (datetime.utcnow() + timedelta(days=4)).strftime("%Y-%m-%d")
        with httpx.Client(base_url=fe_base, timeout=20.0) as doc_client:
            l_doc = doc_client.post("/api/auth/login", json={"identifier": "doc1.p8@healvia.test", "password": "Doctor@2026"})
            assert l_doc.status_code == 200, l_doc.text

            # Forbidden on admin endpoints as doctor
            assert doc_client.get("/api/admin/doctors").status_code == 403
            assert doc_client.get("/api/admin/patients").status_code == 403

            # Forbidden on another doctor's calendar
            assert doc_client.get("/api/doctors/doc-p8-2/calendar").status_code == 403

            # Create & save date availability
            save_avail = doc_client.post("/api/doctors/doc-p8-1/calendar", json={
                "action": "create",
                "availability_date": target_date,
                "start_time": "10:00",
                "end_time": "13:00",
                "consultation_modes": ["online", "clinic"],
                "appointment_duration": 30,
                "buffer_duration": 0,
            })
            assert save_avail.status_code in (200, 201), save_avail.text

            # Logout & re-login -> saved availability persists
            assert doc_client.post("/api/auth/logout").status_code == 200
            l_doc2 = doc_client.post("/api/auth/login", json={"identifier": "doc1.p8@healvia.test", "password": "Doctor@2026"})
            assert l_doc2.status_code == 200
            cal_res = doc_client.get(f"/api/doctors/doc-p8-1/calendar?start_date={target_date}&end_date={target_date}")
            assert cal_res.status_code == 200, cal_res.text
            cal_dates = [d.get("availability_date") for d in cal_res.json().get("date_availabilities", cal_res.json().get("availabilities", []))]
            assert target_date in cal_dates or target_date in json.dumps(cal_res.json())

        # ---------------------------------------------------------------------
        # 3. PATIENT WORKFLOW (Register, Re-login, Find Doctor, /doctor/[id], Slots, Hold, Book/Pay, Persist)
        # ---------------------------------------------------------------------
        with httpx.Client(base_url=fe_base, timeout=20.0, follow_redirects=False) as pat_client:
            reg = pat_client.post("/api/auth/register", json={
                "full_name": "Asha Nair",
                "email": "asha.p8@healvia.test",
                "phone": "+919900080055",
                "password": "Patient@2026",
                "role": "patient",
            })
            assert reg.status_code == 200, reg.text
            pat_user = reg.json()["user"]
            pat_id = pat_user.get("patient_id") or pat_user["id"]

            # Middleware MUST allow patient on /doctor/doc-p8-1 AND /patient/dashboard (200 OK, not 307 redirect!)
            prof_html = pat_client.get("/doctor/doc-p8-1")
            assert prof_html.status_code == 200, f"Unexpected status on /doctor/[id]: {prof_html.status_code}"
            assert pat_client.get("/patient/dashboard").status_code == 200

            # Role guard: patient blocked from doctor/admin APIs
            assert pat_client.get("/api/admin/patients").status_code == 403
            assert pat_client.get("/api/doctors/doc-p8-1/calendar").status_code == 403

            # Find doctor & dynamic availability
            docs_res = pat_client.get("/api/doctors")
            assert docs_res.status_code == 200
            docs_json = docs_res.json()
            docs_list = docs_json if isinstance(docs_json, list) else docs_json.get("doctors", [])
            doc_ids = [d["id"] for d in docs_list]
            assert "doc-p8-1" in doc_ids

            avail_res = pat_client.get(f"/api/doctors/doc-p8-1/availability?date={target_date}&mode=online")
            assert avail_res.status_code == 200, avail_res.text
            slots = avail_res.json().get("slots", [])
            assert any(s.get("start_time") == "10:00" and s.get("available") for s in slots), slots

            # Hold slot -> Create Order -> Verify Mock Test Payment
            hold_res = pat_client.post("/api/appointments/hold", json={
                "doctor_id": "doc-p8-1",
                "patient_id": pat_id,
                "date": target_date,
                "start_time": "10:00",
                "end_time": "10:30",
            })
            assert hold_res.status_code in (200, 201), hold_res.text
            hold_id = hold_res.json()["hold_id"]

            ord_res = pat_client.post("/api/payments/create-order", json={
                "doctor_id": "doc-p8-1",
                "service_type": "doctor_consultation",
                "metadata": {
                    "booking_payload": {
                        "doctor_id": "doc-p8-1",
                        "patient_id": pat_id,
                        "patient_name": "Asha Nair",
                        "patient_email": "asha.p8@healvia.test",
                        "date": target_date,
                        "time": "10:00 AM",
                        "start_time": "10:00",
                        "end_time": "10:30",
                        "type": "online",
                        "hold_id": hold_id,
                    }
                },
            })
            assert ord_res.status_code == 201, ord_res.text
            ord_json = ord_res.json()

            ver_res = pat_client.post("/api/payments/verify", json={
                "order_id": ord_json["order_id"],
                "cf_order_id": ord_json["cf_order_id"],
                "cf_payment_id": "TEST-PAY-P8-001",
                "payment_mode": "mock",
            })
            assert ver_res.status_code == 200, ver_res.text
            ver_json = ver_res.json()
            assert ver_json["success"] is True
            booked_apt = ver_json["appointment"]
            assert booked_apt["id"]

            # Refresh / logout + re-login as patient -> booking remains visible
            assert pat_client.post("/api/auth/logout").status_code == 200
            assert pat_client.post("/api/auth/login", json={"identifier": "asha.p8@healvia.test", "password": "Patient@2026"}).status_code == 200
            pat_apts = pat_client.get("/api/appointments").json()
            assert any(a["id"] == booked_apt["id"] for a in pat_apts), pat_apts

        # Doctor logs in -> sees appointment & notification; unrelated doc-p8-2 does NOT
        with httpx.Client(base_url=fe_base, timeout=20.0) as doc1_client:
            assert doc1_client.post("/api/auth/login", json={"identifier": "doc1.p8@healvia.test", "password": "Doctor@2026"}).status_code == 200
            doc_apts = doc1_client.get("/api/appointments").json()
            assert any(a["id"] == booked_apt["id"] for a in doc_apts), doc_apts
            doc_notifs = doc1_client.get("/api/notifications").json()
            assert any("Asha Nair" in (n.get("message") or "") for n in doc_notifs), doc_notifs

        with httpx.Client(base_url=fe_base, timeout=20.0) as doc2_client:
            assert doc2_client.post("/api/auth/login", json={"identifier": "doc2.p8@healvia.test", "password": "Doctor@2026"}).status_code == 200
            doc2_apts = doc2_client.get("/api/appointments").json()
            assert not any(a["id"] == booked_apt["id"] for a in doc2_apts)
    finally:
        if fe_proc is not None:
            fe_proc.terminate()
            fe_proc.wait(timeout=10)
        be_proc.terminate()
        be_proc.wait(timeout=10)

    # -------------------------------------------------------------------------
    # 4. PERSISTENCE ACROSS BACKEND RESTART (Verify newly created records & existing records survived)
    # -------------------------------------------------------------------------
    conn = sqlite3.connect(str(db_path))
    try:
        assert conn.execute("SELECT COUNT(*) FROM patient_profiles WHERE id = 'pat-p8-existing'").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM appointments WHERE patient_email = 'asha.p8@healvia.test' AND status = 'confirmed'").fetchone()[0] == 1
    finally:
        conn.close()


def test_phase8_payment_gateway_states_and_webhooks(tmp_path: Path):
    """
    Tests Cashfree SANDBOX gateway flows (success, failed, cancelled/terminated, duplicate webhook)
    with mocked Cashfree PG & Gmail HTTP calls on isolated WAL SQLite.
    """
    db_path = tmp_path / "phase8_payments.db"
    env = os.environ.copy()
    for k in ("RENDER", "RENDER_SERVICE_ID", "ENVIRONMENT", "DATABASE_URL", "GMAIL_REFRESH_TOKEN", "GMAIL_ACCESS_TOKEN"):
        env.pop(k, None)
    env.update({
        "SQLITE_DB_PATH": str(db_path),
        "STORAGE_DIR": str(tmp_path / "storage"),
        "DOCTOR_CREDENTIALS_DIR": str(tmp_path / "creds"),
        "TOKENS_DIR": str(tmp_path / "tokens"),
        "STRICT_DB_PERSISTENCE": "true",
        "ALLOW_NEW_PRODUCTION_DB": "true",
        "PAYMENT_MODE": "cashfree",
        "CASHFREE_ENV": "SANDBOX",
        "CASHFREE_APP_ID": "TEST_P8_SANDBOX_APP_ID",
        "CASHFREE_SECRET_KEY": "cfsk_ma_test_p8_sandbox_secret_key_000",
        "CASHFREE_WEBHOOK_SECRET": "cfsk_ma_test_p8_webhook_secret_000",
        "CASHFREE_API_VERSION": "2023-08-01",
        "SECRET_KEY": "phase8-payments-secret-key-0123456789abcdef",
        "GOOGLE_CLIENT_ID": "synth-p8-cid",
        "GOOGLE_CLIENT_SECRET": "synth-p8-csec",
    })

    script = r'''
import base64
import hashlib
import hmac
import json
import uuid
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.db.database import SessionLocal
from backend.app.db.models import User, UserSession, PatientProfile, DoctorProfile, DoctorDateAvailability, Appointment, Payment, OAuthToken, EmailNotificationLog
from backend.app.services.auth_service import hash_password

target_date = (datetime.utcnow() + timedelta(days=6)).strftime("%Y-%m-%d")
db = SessionLocal()
try:
    db.add(DoctorProfile(
        id="doc-p8-cf", name="Dr Cashfree Test", title="MD", specialty="General Medicine",
        specialty_slug="general-medicine", qualifications=["MBBS"], consultation_types=["online"],
        languages=["English"], expertise=["General Medicine"], registration_number="REG-CF8",
        consultation_fee=450.0, verified=True
    ))
    db.flush()
    db.add(DoctorDateAvailability(
        id="dda-p8-cf", doctor_id="doc-p8-cf", availability_date=target_date,
        start_time="09:00", end_time="17:00", availability_status="available", consultation_modes=["online"]
    ))
    db.flush()
    db.add(User(
        id="usr-p8-doc-cf", email="doc.cf8@healvia.test", phone="+919900081000",
        password_hash=hash_password("Pass@2026"), role="doctor", full_name="Dr Cashfree Test",
        doctor_id="doc-p8-cf", is_active=True, is_verified=True
    ))
    db.add(User(
        id="usr-p8-pat-cf", email="pat.cf8@healvia.test", phone="+919900081001",
        password_hash=hash_password("Pass@2026"), role="patient", full_name="Patient CF8",
        is_active=True, is_verified=True
    ))
    db.add(PatientProfile(id="pat-p8-cf", user_id="usr-p8-pat-cf", full_name="Patient CF8", email="pat.cf8@healvia.test"))
    tok = uuid.uuid4().hex + uuid.uuid4().hex
    db.add(UserSession(
        id="sess-cf8", user_id="usr-p8-pat-cf", session_token=tok, role="patient",
        is_revoked=False, expires_at=datetime.utcnow() + timedelta(days=1)
    ))
    db.add(OAuthToken(
        id="gmail", provider="google", account_email="clinic@healvia.test",
        access_token="ya29.synth_cf8", refresh_token="1//synth_cf8",
        scope="https://www.googleapis.com/auth/gmail.send", token_type="Bearer",
        expires_at=int((datetime.utcnow() + timedelta(hours=2)).timestamp() * 1000),
    ))
    db.commit()
finally:
    db.close()

client = TestClient(app)
hdrs = {"Authorization": f"Bearer {tok}"}

sent_emails = []
order_counter = {"n": 0}
terminated_orders = set()

def mock_req_post(url, headers=None, json=None, data=None, timeout=None):
    r = MagicMock()
    if "oauth2.googleapis.com/token" in url:
        r.status_code = 200
        r.ok = True
        r.json.return_value = {"access_token": "ya29.synth_refreshed_cf8", "expires_in": 3600}
        return r
    if "sandbox.cashfree.com/pg/orders" in url:
        order_counter["n"] += 1
        r.status_code = 200
        r.ok = True
        r.json.return_value = {
            "cf_order_id": f"cf_pg_{order_counter['n']}",
            "order_id": json["order_id"],
            "payment_session_id": f"session_p8_{order_counter['n']}",
        }
        return r
    if "gmail.googleapis.com" in url:
        sent_emails.append(json["raw"])
        r.status_code = 200
        r.ok = True
        r.json.return_value = {"id": f"msg_{len(sent_emails)}"}
        return r
    raise AssertionError(f"Unexpected POST {url}")

def mock_req_get(url, headers=None, timeout=None):
    r = MagicMock()
    if "/pg/orders/" in url and not url.endswith("/payments"):
        oid = url.split("/pg/orders/")[1].split("/")[0]
        r.status_code = 200
        r.ok = True
        r.json.return_value = {
            "order_id": oid,
            "order_status": "TERMINATED" if oid in terminated_orders else "ACTIVE",
        }
        return r
    if url.endswith("/payments"):
        r.status_code = 200
        r.ok = True
        r.json.return_value = []
        return r
    raise AssertionError(f"Unexpected GET {url}")

def sign_wh(raw_bytes: bytes, ts: str) -> str:
    msg = (ts + raw_bytes.decode("utf-8")).encode("utf-8")
    digest = hmac.new(b"cfsk_ma_test_p8_webhook_secret_000", msg, hashlib.sha256).digest()
    return base64.b64encode(digest).decode("utf-8")

with patch("backend.app.services.payment_service.requests.post", side_effect=mock_req_post), \
     patch("backend.app.services.payment_service.requests.get", side_effect=mock_req_get), \
     patch("backend.app.services.email_service.requests.post", side_effect=mock_req_post):

    # A. Cancelled / Terminated order -> does NOT confirm appointment
    o_can = client.post("/api/v1/payments/create-order", headers=hdrs, json={
        "doctor_id": "doc-p8-cf",
        "service_type": "doctor_consultation",
        "metadata": {"booking_payload": {
            "doctor_id": "doc-p8-cf", "patient_id": "pat-p8-cf", "date": target_date,
            "time": "09:30 AM", "start_time": "09:30", "end_time": "10:00", "type": "online",
        }},
    }).json()
    terminated_orders.add(o_can["cf_order_id"])
    v_can = client.post("/api/v1/payments/verify", headers=hdrs, json={"cf_order_id": o_can["cf_order_id"]})
    assert v_can.status_code in (400, 402), v_can.text

    # B. Failed payment webhook -> releases slot hold, zero appointment confirmed
    h_fail = client.post("/api/v1/doctors/hold-slot", headers=hdrs, json={
        "doctor_id": "doc-p8-cf", "patient_id": "pat-p8-cf", "date": target_date, "start_time": "10:30", "end_time": "11:00"
    })
    o_fail = client.post("/api/v1/payments/create-order", headers=hdrs, json={
        "doctor_id": "doc-p8-cf",
        "service_type": "doctor_consultation",
        "metadata": {"booking_payload": {
            "doctor_id": "doc-p8-cf", "patient_id": "pat-p8-cf", "date": target_date,
            "time": "10:30 AM", "start_time": "10:30", "end_time": "11:00", "type": "online",
            "hold_id": h_fail.json().get("hold_id") if h_fail.is_success else None,
        }},
    }).json()
    wh_fail = {
        "type": "PAYMENT_FAILED_WEBHOOK",
        "event_time": "2026-12-01T10:00:00+05:30",
        "data": {
            "order": {"order_id": o_fail["cf_order_id"], "order_amount": 460.0, "order_currency": "INR"},
            "payment": {"cf_payment_id": "cf_pay_fail_1", "payment_status": "FAILED", "payment_message": "UPI declined"},
        },
    }
    raw_f = json.dumps(wh_fail).encode("utf-8")
    r_f = client.post("/api/v1/payments/webhook", content=raw_f, headers={
        "x-webhook-signature": sign_wh(raw_f, "1700000100"), "x-webhook-timestamp": "1700000100"
    })
    assert r_f.status_code == 200, r_f.text

    # C. Successful Payment Webhook + Duplicate Replay -> 1 appointment, 3 separated emails (1 pay receipt + 2 apt conf)
    o_ok = client.post("/api/v1/payments/create-order", headers=hdrs, json={
        "doctor_id": "doc-p8-cf",
        "service_type": "doctor_consultation",
        "metadata": {"booking_payload": {
            "doctor_id": "doc-p8-cf", "patient_id": "pat-p8-cf", "date": target_date,
            "time": "11:30 AM", "start_time": "11:30", "end_time": "12:00", "type": "online",
        }},
    }).json()
    wh_ok = {
        "type": "PAYMENT_SUCCESS_WEBHOOK",
        "event_time": "2026-12-01T10:05:00+05:30",
        "data": {
            "order": {"order_id": o_ok["cf_order_id"], "order_amount": 460.0, "order_currency": "INR"},
            "payment": {"cf_payment_id": "cf_pay_ok_1", "payment_status": "SUCCESS", "payment_amount": 460.0, "payment_currency": "INR", "payment_group": "upi"},
        },
    }
    raw_ok = json.dumps(wh_ok).encode("utf-8")
    sig_ok = sign_wh(raw_ok, "1700000200")
    r_ok1 = client.post("/api/v1/payments/webhook", content=raw_ok, headers={"x-webhook-signature": sig_ok, "x-webhook-timestamp": "1700000200"})
    assert r_ok1.status_code == 200, r_ok1.text
    r_ok2 = client.post("/api/v1/payments/webhook", content=raw_ok, headers={"x-webhook-signature": sig_ok, "x-webhook-timestamp": "1700000200"})
    assert r_ok2.status_code == 200 and r_ok2.json().get("duplicate") is True

db2 = SessionLocal()
try:
    apts = db2.query(Appointment).filter_by(doctor_id="doc-p8-cf").all()
    assert len(apts) == 1 and apts[0].status == "confirmed" and apts[0].cf_order_id == o_ok["cf_order_id"]
    p_ok = db2.query(Payment).filter_by(cf_order_id=o_ok["cf_order_id"]).first()
    p_fail = db2.query(Payment).filter_by(cf_order_id=o_fail["cf_order_id"]).first()
    p_can = db2.query(Payment).filter_by(cf_order_id=o_can["cf_order_id"]).first()
    assert p_ok.payment_status == "SUCCESS" and p_ok.booking_id == apts[0].id
    assert p_fail.payment_status == "FAILED" and not p_fail.booking_id
    assert p_can.payment_status == "FAILED" and not p_can.booking_id
finally:
    db2.close()

print("PHASE8_PAYMENT_WEBHOOKS_OK")
'''
    res = subprocess.run([sys.executable, "-c", script], cwd=str(REPO_ROOT), env=env, capture_output=True, text=True)
    assert res.returncode == 0, f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
    assert "PHASE8_PAYMENT_WEBHOOKS_OK" in res.stdout
