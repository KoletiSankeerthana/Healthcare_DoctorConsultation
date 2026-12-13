"""
Phase 2 Authentication, RBAC, Ownership & Webhook Security Test Suite.
Runs cleanly in an isolated temporary SQLite database with synthetic test fixtures only
(zero real patient records used or touched).
"""

import base64
import hashlib
import hmac
import json
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_phase2_rbac_ownership_and_webhook_security(tmp_path: Path):
    db_path = tmp_path / "phase2_security_test.db"
    storage_dir = tmp_path / "storage" / "documents"
    creds_dir = tmp_path / "storage" / "doctor_credentials"
    storage_dir.mkdir(parents=True)
    creds_dir.mkdir(parents=True)

    env = os.environ.copy()
    for k in ("RENDER", "RENDER_SERVICE_ID", "ENVIRONMENT", "DATABASE_URL"):
        env.pop(k, None)
    env["SQLITE_DB_PATH"] = str(db_path)
    env["STORAGE_DIR"] = str(storage_dir)
    env["DOCTOR_CREDENTIALS_DIR"] = str(creds_dir)
    env["STRICT_DB_PERSISTENCE"] = "true"
    env["ALLOW_NEW_PRODUCTION_DB"] = "true"
    env["PAYMENT_MODE"] = "mock"
    env["CASHFREE_SECRET_KEY"] = "test_cf_webhook_secret_key_2026"
    env["SECRET_KEY"] = "test-phase2-secret-key-0123456789abcdef"

    script = r'''
import base64
import hashlib
import hmac
import json
import os
import uuid
from datetime import datetime, timedelta
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.db.database import SessionLocal
from backend.app.db.models import (
    User,
    UserSession,
    PatientProfile,
    DoctorProfile,
    Appointment,
    AppointmentDocumentShare,
    MedicalDocument,
    ExtractedMedicalData,
    Order,
    Payment,
    VideoConsultation,
)
from backend.app.services.auth_service import hash_password
from backend.app.services.storage import StorageService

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
        sess = UserSession(
            id=f"sess-{uuid.uuid4().hex[:8]}",
            user_id=uid,
            session_token=tok,
            role=role,
            is_revoked=False,
            expires_at=datetime.utcnow() + timedelta(days=2),
        )
        db.add(sess)
        return tok

    db.add(DoctorProfile(
        id="doc-sec-1", name="Synthetic Doctor One", title="MD", specialty="General Medicine",
        specialty_slug="general-medicine", qualifications=["MBBS", "MD"], consultation_types=["online"],
        languages=["English"], expertise=["General Medicine"], registration_number="REG-SEC-1",
        consultation_fee=500.0, verified=True,
    ))
    db.add(DoctorProfile(
        id="doc-sec-2", name="Synthetic Doctor Two", title="MD", specialty="Dermatology",
        specialty_slug="dermatology", qualifications=["MBBS", "MD"], consultation_types=["online"],
        languages=["English"], expertise=["Dermatology"], registration_number="REG-SEC-2",
        consultation_fee=600.0, verified=True,
    ))
    db.flush()

    tok_pat_a = mk_user_and_token("usr-sec-pat-a", "pata_sec@example.test", "patient", name="Synthetic Patient A")
    tok_pat_b = mk_user_and_token("usr-sec-pat-b", "patb_sec@example.test", "patient", name="Synthetic Patient B")
    tok_doc_1 = mk_user_and_token("usr-sec-doc-1", "doc1_sec@example.test", "doctor", doctor_id="doc-sec-1", name="Synthetic Doctor One")
    tok_doc_2 = mk_user_and_token("usr-sec-doc-2", "doc2_sec@example.test", "doctor", doctor_id="doc-sec-2", name="Synthetic Doctor Two")
    tok_admin = mk_user_and_token("usr-sec-admin", "admin_sec@example.test", "admin", name="Synthetic Admin")
    db.flush()

    db.add(PatientProfile(id="pat-sec-a", user_id="usr-sec-pat-a", full_name="Synthetic Patient A", email="pata_sec@example.test", phone="+919900000001"))
    db.add(PatientProfile(id="pat-sec-b", user_id="usr-sec-pat-b", full_name="Synthetic Patient B", email="patb_sec@example.test", phone="+919900000002"))

    # Active appointment strictly between Patient A and Doctor One (NOT Patient B, NOT Doctor Two)
    apt_a = Appointment(
        id="apt-sec-a",
        appointment_reference="APT-SEC-001",
        patient_id="pat-sec-a",
        patient_name="Synthetic Patient A",
        patient_email="pata_sec@example.test",
        doctor_id="doc-sec-1",
        doctor_name="Synthetic Doctor One",
        doctor_specialty="General Medicine",
        date="2026-12-15",
        time="10:00 AM",
        start_time="10:00",
        end_time="10:30",
        type="online",
        status="confirmed",
        meeting_room_id="ROOM-SEC-A1",
    )
    db.add(apt_a)
    db.add(VideoConsultation(
        id="vc-sec-a",
        appointment_id="apt-sec-a",
        room_id="ROOM-SEC-A1",
        provider="webrtc",
        consultation_status="scheduled",
    ))

    stored_a = StorageService.save_uploaded_file(b"%PDF-1.4\n%PatientA", "pat_a_report.pdf", "pat-sec-a")
    stored_b = StorageService.save_uploaded_file(b"%PDF-1.4\n%PatientB", "pat_b_report.pdf", "pat-sec-b")
    db.add(MedicalDocument(
        id="doc-rec-pat-a", patient_id="pat-sec-a", title="Pat A Lab",
        original_filename="pat_a_report.pdf", storage_path=stored_a["stored_path"],
        file_size_bytes=stored_a["file_size_bytes"], mime_type="application/pdf",
        file_hash=stored_a["file_hash"], document_category="Blood test reports", status="completed",
    ))
    db.add(ExtractedMedicalData(document_id="doc-rec-pat-a", raw_text="Patient A Hemoglobin 13.5", extraction_method="text"))
    db.add(MedicalDocument(
        id="doc-rec-pat-b", patient_id="pat-sec-b", title="Pat B Lab",
        original_filename="pat_b_report.pdf", storage_path=stored_b["stored_path"],
        file_size_bytes=stored_b["file_size_bytes"], mime_type="application/pdf",
        file_hash=stored_b["file_hash"], document_category="Blood test reports", status="completed",
    ))

    ord_a = Order(
        id="ord-sec-a", order_reference="ORD-SEC-A", user_id="usr-sec-pat-a",
        service_type="doctor_consultation", subtotal=500.0, total_amount=510.0,
        currency="INR", payment_status="PENDING", order_status="created", cf_order_id="cf_ord_sec_a",
    )
    pay_a = Payment(
        id="pay-sec-a", order_id="ord-sec-a", user_id="usr-sec-pat-a",
        amount=510.0, amount_paise=51000, currency="INR", payment_mode="cashfree", payment_status="PENDING",
        cf_order_id="cf_ord_sec_a", booking_id="apt-sec-a",
    )
    db.add(ord_a)
    db.add(pay_a)

    # Separate paid & confirmed appointment where Patient A explicitly shares doc-rec-pat-a with Doctor One
    apt_a_shared = Appointment(
        id="apt-sec-a-shared",
        appointment_reference="APT-SEC-002",
        patient_id="pat-sec-a",
        patient_name="Synthetic Patient A",
        patient_email="pata_sec@example.test",
        doctor_id="doc-sec-1",
        doctor_name="Synthetic Doctor One",
        doctor_specialty="General Medicine",
        date="2026-12-16",
        time="11:00 AM",
        start_time="11:00",
        end_time="11:30",
        type="online",
        status="confirmed",
        payment_status="SUCCESS",
        meeting_room_id="ROOM-SEC-A2",
    )
    db.add(apt_a_shared)
    db.add(AppointmentDocumentShare(
        id="share-sec-a1",
        appointment_id="apt-sec-a-shared",
        document_id="doc-rec-pat-a",
        patient_id="pat-sec-a",
        doctor_id="doc-sec-1",
        status="active",
        consent_given=True,
        consent_text="Authorized for consultation.",
        consent_at=datetime.utcnow(),
        shared_at=datetime.utcnow(),
        activated_at=datetime.utcnow(),
    ))
    db.commit()
finally:
    db.close()

client = TestClient(app)
h_pat_a = {"Authorization": f"Bearer {tok_pat_a}"}
h_pat_b = {"Authorization": f"Bearer {tok_pat_b}"}
h_doc_1 = {"Authorization": f"Bearer {tok_doc_1}"}
h_doc_2 = {"Authorization": f"Bearer {tok_doc_2}"}
h_admin = {"Authorization": f"Bearer {tok_admin}"}

# 1. Anonymous user -> 401 on all protected APIs
anon_401_paths = [
    ("GET", "/api/v1/patient/profile"),
    ("GET", "/api/v1/patient/admin/all-patients"),
    ("GET", "/api/v1/doctors/admin/all-doctors"),
    ("GET", "/api/v1/doctor-verification/admin/stats"),
    ("GET", "/api/v1/doctor-verification/admin/applications"),
    ("GET", "/api/v1/medical-documents"),
    ("GET", "/api/v1/medical-documents/doc-rec-pat-a"),
    ("GET", "/api/v1/appointments"),
    ("GET", "/api/v1/appointments/apt-sec-a/cancellation-policy"),
    ("GET", "/api/v1/consultations/ROOM-SEC-A1/messages"),
    ("GET", "/api/v1/notifications"),
    ("GET", "/api/v1/payments/history"),
    ("GET", "/api/v1/payments/pay-sec-a/status"),
    ("GET", "/api/v1/payments/diagnostics"),
    ("GET", "/api/v1/symptom-assessments"),
]
for method, path in anon_401_paths:
    r = client.request(method, path)
    assert r.status_code == 401, f"Expected 401 for anonymous {method} {path}, got {r.status_code}: {r.text}"

# 2 & 3. Patient and Doctor accessing Admin APIs -> 403
admin_paths = [
    ("GET", "/api/v1/patient/admin/all-patients"),
    ("GET", "/api/v1/doctors/admin/all-doctors"),
    ("GET", "/api/v1/doctor-verification/admin/stats"),
    ("GET", "/api/v1/doctor-verification/admin/applications"),
    ("GET", "/api/v1/payments/diagnostics"),
]
for hdr, label in [(h_pat_a, "patient"), (h_doc_1, "doctor")]:
    for method, path in admin_paths:
        r = client.request(method, path, headers=hdr)
        assert r.status_code == 403, f"Expected 403 for {label} on {path}, got {r.status_code}"

# 4. Patient B accessing Patient A records -> 403 (or 404 where scoped by owner)
assert client.get("/api/v1/medical-documents/doc-rec-pat-a", headers=h_pat_b).status_code in (403, 404)
assert client.get("/api/v1/medical-documents/doc-rec-pat-a/download", headers=h_pat_b).status_code in (403, 404)
assert client.delete("/api/v1/medical-documents/doc-rec-pat-a", headers=h_pat_b).status_code in (403, 404)
assert client.get("/api/v1/patient/profile?patient_id=pat-sec-a", headers=h_pat_b).status_code in (403, 404)
assert client.get("/api/v1/appointments/apt-sec-a/cancellation-policy", headers=h_pat_b).status_code in (403, 404)
assert client.post("/api/v1/appointments/apt-sec-a/cancel", json={"reason": "spoof"}, headers=h_pat_b).status_code in (403, 404)
assert client.post("/api/v1/consultations/ROOM-SEC-A1/join", json={}, headers=h_pat_b).status_code in (403, 404)
assert client.get("/api/v1/consultations/ROOM-SEC-A1/messages", headers=h_pat_b).status_code in (403, 404)
assert client.get("/api/v1/payments/pay-sec-a/status", headers=h_pat_b).status_code in (403, 404)
assert client.post("/api/v1/payments/pay-sec-a/refund", json={"reason": "spoof"}, headers=h_pat_b).status_code in (403, 404)
assert client.post("/api/v1/payments/reconcile", json={"payment_or_order_id": "pay-sec-a"}, headers=h_pat_b).status_code in (403, 404)

# 5. Doctor ownership / patient relationship checks
assert client.get("/api/v1/medical-documents/doc-rec-pat-b", headers=h_doc_1).status_code == 403
assert client.get("/api/v1/medical-documents/doc-rec-pat-a", headers=h_doc_2).status_code == 403
assert client.get("/api/v1/patient/profile?patient_id=pat-sec-b", headers=h_doc_1).status_code == 403
assert client.get("/api/v1/payments/pay-sec-a/status", headers=h_doc_2).status_code == 403
assert client.get("/api/v1/doctors/doc-sec-2/appointments", headers=h_doc_1).status_code == 403
assert client.get("/api/v1/doctors/doc-sec-2?workspace=true", headers=h_doc_1).status_code == 403
# Doctor One has confirmed & paid appointment apt-sec-a-shared with explicit consent -> read allowed, delete denied
assert client.get("/api/v1/medical-documents/doc-rec-pat-a?appointment_id=apt-sec-a-shared", headers=h_doc_1).status_code == 200
assert client.get("/api/v1/medical-documents/doc-rec-pat-a?appointment_id=apt-sec-a", headers=h_doc_1).status_code == 403
assert client.delete("/api/v1/medical-documents/doc-rec-pat-a", headers=h_doc_1).status_code == 403
# Admin cannot arbitrarily read/download private patient medical documents
assert client.get("/api/v1/medical-documents/doc-rec-pat-a", headers=h_admin).status_code == 403

# 6 & 7. Authorized Admin & Patient accessing own resources -> 200
for method, path in admin_paths:
    r = client.request(method, path, headers=h_admin)
    assert r.status_code == 200, f"Expected 200 for admin {path}, got {r.status_code}"

assert client.get("/api/v1/patient/profile", headers=h_pat_a).status_code == 200
assert client.get("/api/v1/appointments", headers=h_pat_a).status_code == 200
assert len(client.get("/api/v1/medical-documents", headers=h_pat_a).json()) == 1
assert client.get("/api/v1/medical-documents/doc-rec-pat-a", headers=h_pat_a).status_code == 200
assert client.get("/api/v1/payments/pay-sec-a/status", headers=h_pat_a).status_code == 200
assert client.get("/api/v1/payments/history", headers=h_pat_a).status_code == 200
assert client.get("/api/v1/consultations/ROOM-SEC-A1/messages", headers=h_pat_a).status_code == 200
assert client.get("/api/v1/notifications", headers=h_pat_a).status_code == 200

# 8. Cashfree Webhook signature validation (NO JWT required; signature enforces trust)
wh_payload = json.dumps({
    "type": "PAYMENT_USER_DROPPED_WEBHOOK",
    "event_id": "evt_sec_test_1",
    "data": {"order": {"order_id": "cf_ord_unknown_sec"}, "payment": {"cf_payment_id": "99999"}},
}).encode("utf-8")
ts = "1733000000"
sig_valid = base64.b64encode(
    hmac.new(b"test_cf_webhook_secret_key_2026", ts.encode("utf-8") + wh_payload, hashlib.sha256).digest()
).decode("utf-8")

# Valid signature without JWT -> accepted (200)
r_wh_ok = client.post(
    "/api/v1/payments/webhook",
    content=wh_payload,
    headers={"x-webhook-signature": sig_valid, "x-webhook-timestamp": ts, "Content-Type": "application/json"},
)
assert r_wh_ok.status_code == 200, f"Valid webhook rejected: {r_wh_ok.status_code} {r_wh_ok.text}"

# Invalid / missing signature -> rejected (400)
r_wh_bad = client.post(
    "/api/v1/payments/webhook",
    content=wh_payload,
    headers={"x-webhook-signature": "forged-sig", "x-webhook-timestamp": ts, "Content-Type": "application/json"},
)
assert r_wh_bad.status_code == 400
r_wh_missing = client.post("/api/v1/payments/webhook", content=wh_payload, headers={"Content-Type": "application/json"})
assert r_wh_missing.status_code == 400

# 9. Legitimate public endpoints still work unauthenticated
assert client.get("/api/v1/doctors").status_code == 200
assert client.get("/api/v1/doctors/doc-sec-1").status_code == 200
assert client.get("/api/v1/doctors/doc-sec-1/availability?date=2026-12-20").status_code == 200
assert client.get("/api/v1/doctors/doc-sec-1/available-dates").status_code == 200

# Public doctor registration issues scoped upload_token; arbitrary upload without token fails 401
assert client.post("/api/v1/doctor-verification/dva-nonexistent/submit").status_code in (401, 404)

print("ALL_PHASE2_SECURITY_ASSERTIONS_PASSED")
'''
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, f"STDERR:\n{proc.stderr}\nSTDOUT:\n{proc.stdout}"
    assert "ALL_PHASE2_SECURITY_ASSERTIONS_PASSED" in proc.stdout
