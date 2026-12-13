"""
Phase 10 Verification: End-to-End Patient Medical Report Sharing With Booked Consultation Doctors.

Executes inside an isolated temporary SQLite DB and storage directory so the
real workspace SQLite database is never touched. Covers TEST 1 through TEST 10:
  - TEST 1: Multi-report sharing during Cashfree-verified booking confirmation + doctor view/download/AI summary + notifications
  - TEST 2: Strict cross-doctor isolation (HTTP 403)
  - TEST 3: Unshared reports & post-booking uploads remain hidden (non-auto-shared, HTTP 403)
  - TEST 4: Declining sharing during booking exposes 0 reports
  - TEST 5: Pending / failed payment / cancelled appointments block doctor access (HTTP 403)
  - TEST 6: Multiple appointments with different doctors strictly isolate shared reports per appointment
  - TEST 7: Revoking shared access immediately removes doctor access (HTTP 403) while keeping patient document intact
  - TEST 8: Full persistence across re-login / new session tokens
  - TEST 9: Anonymous 401, admin unrestricted-view block 403, path traversal block 403, access audit log
  - TEST 10: Existing extraction/analysis intact & doctor viewing does not auto-regenerate AI analysis
"""

import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_phase10_medical_report_sharing_e2e(tmp_path):
    db_file = tmp_path / "phase10_sharing.db"
    storage_dir = tmp_path / "storage"
    cred_dir = tmp_path / "doctor_credentials"
    storage_dir.mkdir(parents=True, exist_ok=True)
    cred_dir.mkdir(parents=True, exist_ok=True)

    env = os.environ.copy()
    env.update(
        {
            "DATABASE_URL": f"sqlite:///{db_file.as_posix()}",
            "STORAGE_DIR": str(storage_dir),
            "DOCTOR_CREDENTIALS_DIR": str(cred_dir),
            "ALLOW_NEW_PRODUCTION_DB": "true",
            "STRICT_DB_PERSISTENCE": "false",
            "PAYMENT_MODE": "cashfree",
            "CASHFREE_ENV": "sandbox",
            "CASHFREE_APP_ID": "TEST_CF_SANDBOX_APP_ID",
            "CASHFREE_SECRET_KEY": "cfsk_ma_test_synthetic_sandbox_key",
            "CASHFREE_CLIENT_ID": "TEST_CF_SANDBOX_APP_ID",
            "CASHFREE_CLIENT_SECRET": "cfsk_ma_test_synthetic_sandbox_key",
            "CASHFREE_WEBHOOK_SECRET": "test_cf_webhook_secret_2026",
            "AUTH_SECRET": "phase10-sharing-secret-key",
        }
    )

    script = r'''
import json
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.db.database import SessionLocal, Base, engine, ensure_schema_migrations
from backend.app.db.models import (
    Appointment,
    AppointmentDocumentShare,
    DocumentAccessLog,
    DocumentAnalysis,
    DoctorAvailability,
    DoctorDateAvailability,
    DoctorNotification,
    DoctorProfile,
    EmailNotificationLog,
    ExtractedMedicalData,
    LaboratoryResult,
    MedicalDocument,
    Order,
    PatientNotification,
    PatientProfile,
    Payment,
    User,
    UserSession,
)
from backend.app.services.auth_service import hash_password
from backend.app.services.storage import StorageService

Base.metadata.create_all(bind=engine)
ensure_schema_migrations(engine)

db = SessionLocal()
try:
    def create_user_session(uid, email, role, name, doctor_id=None):
        u = User(
            id=uid,
            email=email,
            phone=f"+9198{uuid.uuid4().hex[:8]}",
            password_hash=hash_password("SecurePass@2026"),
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
            expires_at=datetime.utcnow() + timedelta(days=3),
        ))
        return tok

    # Doctors: Dr. Ram & Dr. Sankeerthana (dedicated synthetic IDs to avoid seed collisions)
    db.add(DoctorProfile(
        id="doc-share-ram",
        name="Dr. Ram",
        title="MD, General Medicine",
        specialty="General Physician",
        specialty_slug="general-physician",
        qualifications=["MBBS", "MD"],
        consultation_types=["online", "in-person"],
        languages=["English", "Tamil"],
        expertise=["General Medicine"],
        registration_number="TNMC-RAM-101",
        consultation_fee=500.0,
        verified=True,
    ))
    db.add(DoctorProfile(
        id="doc-share-sank",
        name="Dr. Sankeerthana",
        title="MD, Internal Medicine",
        specialty="General Physician",
        specialty_slug="general-physician",
        qualifications=["MBBS", "MD"],
        consultation_types=["online", "in-person"],
        languages=["English", "Telugu"],
        expertise=["Internal Medicine"],
        registration_number="TNMC-SANK-202",
        consultation_fee=500.0,
        verified=True,
    ))
    db.flush()
    # Ensure open availability for future booking dates
    future_date_1 = (datetime.utcnow() + timedelta(days=5)).strftime("%Y-%m-%d")
    future_date_2 = (datetime.utcnow() + timedelta(days=6)).strftime("%Y-%m-%d")
    future_date_3 = (datetime.utcnow() + timedelta(days=7)).strftime("%Y-%m-%d")
    for doc_id in ("doc-share-ram", "doc-share-sank"):
        for d_idx in range(7):
            db.add(DoctorAvailability(
                doctor_id=doc_id,
                weekday=d_idx,
                start_time="08:00",
                end_time="20:00",
                consultation_duration=30,
                buffer_duration=0,
                is_active=True,
            ))
        for fd in (future_date_1, future_date_2, future_date_3):
            db.add(DoctorDateAvailability(
                doctor_id=doc_id,
                availability_date=fd,
                start_time="08:00",
                end_time="20:00",
                appointment_duration=30,
                buffer_duration=0,
                availability_status="available",
                consultation_modes=["online", "in-person"],
            ))

    tok_kate = create_user_session("usr-share-kate", "kate.graham@example.test", "patient", "Kate Graham")
    tok_ram = create_user_session("usr-share-ram", "dr.ram@example.test", "doctor", "Dr. Ram", doctor_id="doc-share-ram")
    tok_sank = create_user_session("usr-share-sank", "dr.sank@example.test", "doctor", "Dr. Sankeerthana", doctor_id="doc-share-sank")
    tok_admin = create_user_session("usr-share-admin", "admin.sec@example.test", "admin", "Platform Admin")

    db.add(PatientProfile(
        id="pat-share-kate",
        user_id="usr-share-kate",
        full_name="Kate Graham",
        email="kate.graham@example.test",
        phone="+919840100001",
    ))

    # Pre-seed 3 uploaded documents for Kate (CBC blood test with AI summary, MRI scan without AI summary, Prescription B)
    cbc_bytes = b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\n%CBC Hemoglobin 10.8 Low"
    mri_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
    rx_bytes = b"%PDF-1.4\n%Previous Prescription Amoxicillin 500mg"

    s_cbc = StorageService.save_uploaded_file(cbc_bytes, "kate_cbc_report.pdf", "pat-share-kate")
    s_mri = StorageService.save_uploaded_file(mri_bytes, "kate_mri_scan.png", "pat-share-kate")
    s_rx = StorageService.save_uploaded_file(rx_bytes, "kate_prev_rx.pdf", "pat-share-kate")

    doc_cbc_id = "doc-kate-cbc"
    doc_mri_id = "doc-kate-mri"
    doc_rx_id = "doc-kate-rx"

    db.add(MedicalDocument(
        id=doc_cbc_id, patient_id="pat-share-kate", title="CBC Blood Test Report",
        original_filename="kate_cbc_report.pdf", storage_path=s_cbc["stored_path"],
        file_size_bytes=s_cbc["file_size_bytes"], mime_type="application/pdf",
        file_hash=s_cbc["file_hash"], document_category="Blood test reports", status="completed",
    ))
    db.flush()
    db.add(LaboratoryResult(
        id="lab-cbc-1", document_id=doc_cbc_id, parameter_name="Hemoglobin",
        normalized_name="hemoglobin", result_value="10.8", numeric_value=10.8,
        unit="g/dL", reference_range="12.0 - 15.5", flag="low", page_number=1,
    ))
    db.add(DocumentAnalysis(
        id="ana-cbc-1", document_id=doc_cbc_id,
        simple_summary="Hemoglobin is mildly below reference range.",
        important_findings=["Hemoglobin 10.8 g/dL (LOW)"],
        parameter_explanations=[],
        medical_terminology=[],
        report_observations=[],
        what_patient_should_understand="Discuss mild anemia indicators with your physician.",
        questions_for_doctor=["Should iron indices be evaluated?"],
        suggested_next_steps=["Review dietary intake with physician"],
        disclaimer="Informational summary only.",
    ))

    db.add(MedicalDocument(
        id=doc_mri_id, patient_id="pat-share-kate", title="MRI Brain Scan Report",
        original_filename="kate_mri_scan.png", storage_path=s_mri["stored_path"],
        file_size_bytes=s_mri["file_size_bytes"], mime_type="image/png",
        file_hash=s_mri["file_hash"], document_category="Radiology / Imaging", status="uploaded",
    ))

    db.add(MedicalDocument(
        id=doc_rx_id, patient_id="pat-share-kate", title="Previous Neurology Prescription",
        original_filename="kate_prev_rx.pdf", storage_path=s_rx["stored_path"],
        file_size_bytes=s_rx["file_size_bytes"], mime_type="application/pdf",
        file_hash=s_rx["file_hash"], document_category="Prescriptions", status="completed",
    ))
    db.commit()
finally:
    db.close()

client = TestClient(app)
h_kate = {"Authorization": f"Bearer {tok_kate}"}
h_ram = {"Authorization": f"Bearer {tok_ram}"}
h_sank = {"Authorization": f"Bearer {tok_sank}"}
h_admin = {"Authorization": f"Bearer {tok_admin}"}

# Mock Cashfree API for deterministic order/verify flow
def fake_create_order(*, order_id, amount, currency="INR", customer_details=None, order_meta=None, order_note=None):
    return {"cf_order_id": order_id, "payment_session_id": f"sess_{order_id}", "order_status": "ACTIVE"}

def fake_get_order(cf_order_id):
    return {"cf_order_id": cf_order_id, "order_status": "PAID", "order_amount": 510.0, "order_currency": "INR"}

def fake_get_payments(cf_order_id):
    return [{"cf_payment_id": f"cf_pay_{cf_order_id[-8:]}", "payment_status": "SUCCESS", "payment_group": "upi"}]

# =============================================================================
# TEST 1: Upload & Share Multiple Reports During Confirmed Booking
# =============================================================================
with patch("backend.app.services.payment_service.create_cashfree_order_api", side_effect=fake_create_order), \
     patch("backend.app.services.payment_service.get_cashfree_order_api", side_effect=fake_get_order), \
     patch("backend.app.services.payment_service.get_cashfree_payments_api", side_effect=fake_get_payments):

    bp_1 = {
        "doctor_id": "doc-share-ram",
        "date": future_date_1,
        "time": "10:00 AM - 10:30 AM",
        "start_time": "10:00",
        "end_time": "10:30",
        "type": "online",
        "patient_id": "pat-share-kate",
        "symptoms": "Persistent fatigue and headaches",
        "shared_document_ids": [doc_cbc_id, doc_mri_id],
        "share_consent_given": True,
        "share_consent_text": "By sharing these selected medical reports, you authorize the doctor associated with this appointment to view them for your consultation.",
        "share_notes": "Latest blood work and brain MRI",
    }
    r_ord = client.post("/api/v1/payments/create-order", json={
        "service_type": "doctor_consultation",
        "doctor_id": "doc-share-ram",
        "amount": 500.0,
        "metadata": {"booking_payload": bp_1},
    }, headers=h_kate)
    assert r_ord.status_code == 200, r_ord.text
    ord_data = r_ord.json()

    # Before payment verification completes, neither Dr. Ram nor Dr. Sankeerthana can access anything
    assert client.get(f"/api/v1/medical-documents/{doc_cbc_id}", headers=h_ram).status_code == 403

    r_ver = client.post("/api/v1/payments/verify", json={
        "order_id": ord_data["order_id"],
        "cf_order_id": ord_data["cf_order_id"],
        "booking_payload": bp_1,
    }, headers=h_kate)
    assert r_ver.status_code == 200, r_ver.text
    ver_data = r_ver.json()
    assert ver_data["success"] is True
    apt1_id = ver_data["appointment"]["id"]
    assert ver_data["appointment"]["shared_documents_count"] == 2

# Dr. Ram sees BOTH shared reports in Appointment 1, with AI summary on CBC and NO auto-generated AI on MRI
r_ram_list = client.get(f"/api/v1/appointments/{apt1_id}/shared-documents", headers=h_ram)
assert r_ram_list.status_code == 200, r_ram_list.text
ram_docs = r_ram_list.json()["shared_documents"]
assert len(ram_docs) == 2
by_id = {d["document_id"]: d for d in ram_docs}
assert by_id[doc_cbc_id]["has_analysis"] is True
assert "Hemoglobin" in by_id[doc_cbc_id]["ai_analysis_summary"]["simple_summary"]
assert len(by_id[doc_cbc_id]["extracted_information"]["abnormal_results"]) == 1
assert by_id[doc_mri_id]["has_analysis"] is False
assert by_id[doc_mri_id]["ai_analysis_summary"] is None
assert by_id[doc_cbc_id]["patient_description"] == "Latest blood work and brain MRI"

# Original files stream & download securely without file duplication
r_stream = client.get(f"/api/v1/appointments/{apt1_id}/shared-documents/{doc_cbc_id}/file?inline=true", headers=h_ram)
assert r_stream.status_code == 200
assert b"CBC Hemoglobin 10.8" in r_stream.content

# Opening doctor view MUST NOT have generated a DocumentAnalysis row for MRI
db = SessionLocal()
try:
    assert db.query(DocumentAnalysis).filter_by(document_id=doc_mri_id).first() is None
    doc_notifs = db.query(DoctorNotification).filter(
        DoctorNotification.doctor_id == "doc-share-ram",
        DoctorNotification.title == "Patient Medical Reports Shared",
    ).all()
    assert len(doc_notifs) == 1
    assert "2 report(s)" in doc_notifs[0].message
finally:
    db.close()

# =============================================================================
# TEST 2 & TEST 6: Cross-Doctor Access Control & Appointment-Specific Scoping
# =============================================================================
with patch("backend.app.services.payment_service.create_cashfree_order_api", side_effect=fake_create_order), \
     patch("backend.app.services.payment_service.get_cashfree_order_api", side_effect=fake_get_order), \
     patch("backend.app.services.payment_service.get_cashfree_payments_api", side_effect=fake_get_payments):

    bp_2 = {
        "doctor_id": "doc-share-sank",
        "date": future_date_1,
        "time": "11:00 AM - 11:30 AM",
        "start_time": "11:00",
        "end_time": "11:30",
        "type": "online",
        "patient_id": "pat-share-kate",
        "symptoms": "Follow-up headache review",
        "shared_document_ids": [doc_rx_id],
        "share_consent_given": True,
    }
    o2 = client.post("/api/v1/payments/create-order", json={
        "service_type": "doctor_consultation", "doctor_id": "doc-share-sank", "amount": 500.0,
        "metadata": {"booking_payload": bp_2},
    }, headers=h_kate).json()
    v2 = client.post("/api/v1/payments/verify", json={
        "order_id": o2["order_id"], "cf_order_id": o2["cf_order_id"], "booking_payload": bp_2,
    }, headers=h_kate).json()
    apt2_id = v2["appointment"]["id"]

# Cross-doctor denial
assert client.get(f"/api/v1/appointments/{apt1_id}/shared-documents", headers=h_sank).status_code == 403
assert client.get(f"/api/v1/appointments/{apt1_id}/shared-documents/{doc_cbc_id}/file", headers=h_sank).status_code == 403
assert client.get(f"/api/v1/medical-documents/{doc_cbc_id}", headers=h_sank).status_code == 403
assert client.get(f"/api/v1/medical-documents/{doc_mri_id}/download", headers=h_sank).status_code == 403

# Scoped per doctor appointment: Dr. Ram sees CBC+MRI ONLY; Dr. Sankeerthana sees RX ONLY
assert client.get(f"/api/v1/medical-documents/{doc_rx_id}", headers=h_ram).status_code == 403
sank_list = client.get(f"/api/v1/appointments/{apt2_id}/shared-documents", headers=h_sank).json()["shared_documents"]
assert [d["document_id"] for d in sank_list] == [doc_rx_id]

# =============================================================================
# TEST 3: New Upload After Booking Must NOT Be Auto-Shared
# =============================================================================
r_up = client.post(
    "/api/v1/medical-documents/upload",
    files={"files": ("new_unshared_lipid.pdf", b"%PDF-1.4\n%Total Cholesterol 240", "application/pdf")},
    data={"patient_id": "pat-share-kate", "category": "Blood test reports"},
    headers=h_kate,
)
assert r_up.status_code == 200, r_up.text
doc_new_id = r_up.json()[0]["id"]
assert len(client.get(f"/api/v1/appointments/{apt1_id}/shared-documents", headers=h_ram).json()["shared_documents"]) == 2
assert client.get(f"/api/v1/medical-documents/{doc_new_id}", headers=h_ram).status_code == 403
assert client.get(f"/api/v1/medical-documents/{doc_new_id}", headers=h_sank).status_code == 403

# =============================================================================
# TEST 4: Patient Declines Sharing
# =============================================================================
with patch("backend.app.services.payment_service.create_cashfree_order_api", side_effect=fake_create_order), \
     patch("backend.app.services.payment_service.get_cashfree_order_api", side_effect=fake_get_order), \
     patch("backend.app.services.payment_service.get_cashfree_payments_api", side_effect=fake_get_payments):
    bp_decline = {
        "doctor_id": "doc-share-ram",
        "date": future_date_2,
        "time": "02:00 PM - 02:30 PM",
        "start_time": "14:00",
        "end_time": "14:30",
        "type": "online",
        "patient_id": "pat-share-kate",
        "symptoms": "General checkup",
    }
    o3 = client.post("/api/v1/payments/create-order", json={
        "service_type": "doctor_consultation", "doctor_id": "doc-share-ram", "amount": 500.0,
        "metadata": {"booking_payload": bp_decline},
    }, headers=h_kate).json()
    v3 = client.post("/api/v1/payments/verify", json={
        "order_id": o3["order_id"], "cf_order_id": o3["cf_order_id"], "booking_payload": bp_decline,
    }, headers=h_kate).json()
    apt3_id = v3["appointment"]["id"]

assert v3["appointment"]["shared_documents_count"] == 0
r_decline_list = client.get(f"/api/v1/appointments/{apt3_id}/shared-documents", headers=h_ram)
assert r_decline_list.status_code == 200
assert r_decline_list.json()["shared_documents"] == []
# Even within apt3_id, doc_cbc_id belongs only to apt1_id -> requesting with appointment_id=apt3_id returns 403
assert client.get(f"/api/v1/appointments/{apt3_id}/shared-documents/{doc_cbc_id}/file", headers=h_ram).status_code == 403

# =============================================================================
# TEST 5: Pending / Failed Payment / Cancelled Appointment Block Access
# =============================================================================
db = SessionLocal()
try:
    apt_pending = Appointment(
        id="apt-pending-fail",
        appointment_reference="APT-PEND-1",
        doctor_id="doc-share-ram", doctor_name="Dr. Ram", doctor_specialty="General Physician",
        patient_id="pat-share-kate", patient_name="Kate Graham", patient_email="kate.graham@example.test",
        date=future_date_3, time="04:00 PM - 04:30 PM", start_time="16:00", end_time="16:30",
        type="online", status="pending", payment_status="FAILED",
    )
    db.add(apt_pending)
    db.add(AppointmentDocumentShare(
        id="share-pend-1", appointment_id="apt-pending-fail", document_id=doc_new_id,
        patient_id="pat-share-kate", doctor_id="doc-share-ram", status="pending_confirmation",
        consent_given=True, consent_text="Consent",
    ))
    db.commit()
finally:
    db.close()

assert client.get("/api/v1/appointments/apt-pending-fail/shared-documents", headers=h_ram).status_code == 403
assert client.get(f"/api/v1/appointments/apt-pending-fail/shared-documents/{doc_new_id}/file", headers=h_ram).status_code == 403

# Also test cancelling a confirmed shared appointment (apt2_id -> Dr. Sankeerthana loses access)
r_cancel = client.post(f"/api/v1/appointments/{apt2_id}/cancel", json={"reason": "Rescheduling consultation"}, headers=h_kate)
assert r_cancel.status_code == 200, r_cancel.text
assert client.get(f"/api/v1/appointments/{apt2_id}/shared-documents", headers=h_sank).status_code == 403
assert client.get(f"/api/v1/appointments/{apt2_id}/shared-documents/{doc_rx_id}/file", headers=h_sank).status_code == 403
assert client.get(f"/api/v1/medical-documents/{doc_rx_id}", headers=h_sank).status_code == 403

# =============================================================================
# TEST 7: Revoke Shared Access Preserves Patient Document But Blocks Doctor
# =============================================================================
r_rev = client.delete(f"/api/v1/appointments/{apt1_id}/shared-documents/{doc_cbc_id}", headers=h_kate)
assert r_rev.status_code == 200, r_rev.text
assert r_rev.json()["status"] == "revoked"

# Dr. Ram immediately loses access to revoked doc_cbc_id (403), while still seeing non-revoked doc_mri_id
assert client.get(f"/api/v1/appointments/{apt1_id}/shared-documents/{doc_cbc_id}/file", headers=h_ram).status_code == 403
assert client.get(f"/api/v1/medical-documents/{doc_cbc_id}", headers=h_ram).status_code == 403
rem = client.get(f"/api/v1/appointments/{apt1_id}/shared-documents", headers=h_ram).json()["shared_documents"]
assert [d["document_id"] for d in rem] == [doc_mri_id]

# Patient's own document is preserved cleanly
assert client.get(f"/api/v1/medical-documents/{doc_cbc_id}", headers=h_kate).status_code == 200
assert client.get(f"/api/v1/medical-documents/{doc_cbc_id}/download", headers=h_kate).status_code == 200

# Patient sees active + revoked in her own appointment view and can re-share a revoked/additional report
kate_shares = client.get(f"/api/v1/appointments/{apt1_id}/shared-documents", headers=h_kate).json()["shared_documents"]
statuses = {s["document_id"]: s["share_status"] for s in kate_shares}
assert statuses[doc_cbc_id] == "revoked"
assert statuses[doc_mri_id] == "active"

# Patient shares additional doc_new_id explicitly -> Dr. Ram now sees doc_mri_id + doc_new_id
r_add = client.post(
    f"/api/v1/appointments/{apt1_id}/shared-documents",
    json={"document_ids": [doc_new_id], "consent_given": True, "notes": "Adding lipid panel"},
    headers=h_kate,
)
assert r_add.status_code == 200, r_add.text
ram_after_add = [d["document_id"] for d in client.get(f"/api/v1/appointments/{apt1_id}/shared-documents", headers=h_ram).json()["shared_documents"]]
assert set(ram_after_add) == {doc_mri_id, doc_new_id}

# =============================================================================
# TEST 8: Persistence Across New Auth Sessions (Logout / Re-login)
# =============================================================================
db = SessionLocal()
try:
    new_tok_kate = uuid.uuid4().hex + uuid.uuid4().hex
    new_tok_ram = uuid.uuid4().hex + uuid.uuid4().hex
    db.add(UserSession(id="sess-relog-k", user_id="usr-share-kate", session_token=new_tok_kate, role="patient", is_revoked=False, expires_at=datetime.utcnow() + timedelta(days=1)))
    db.add(UserSession(id="sess-relog-r", user_id="usr-share-ram", session_token=new_tok_ram, role="doctor", is_revoked=False, expires_at=datetime.utcnow() + timedelta(days=1)))
    db.commit()
finally:
    db.close()

re_ram = [d["document_id"] for d in client.get(f"/api/v1/appointments/{apt1_id}/shared-documents", headers={"Authorization": f"Bearer {new_tok_ram}"}).json()["shared_documents"]]
assert set(re_ram) == {doc_mri_id, doc_new_id}
re_kate = client.get(f"/api/v1/appointments/{apt1_id}/shared-documents", headers={"Authorization": f"Bearer {new_tok_kate}"}).json()["shared_documents"]
assert len(re_kate) == 3

# =============================================================================
# TEST 9: Anonymous 401, Admin Unrestricted-Access Block 403, Path Traversal 403
# =============================================================================
assert client.get(f"/api/v1/appointments/{apt1_id}/shared-documents").status_code == 401
assert client.get(f"/api/v1/appointments/{apt1_id}/shared-documents/{doc_mri_id}/file").status_code == 401
assert client.get(f"/api/v1/appointments/{apt1_id}/shared-documents", headers=h_admin).status_code == 403
assert client.get(f"/api/v1/appointments/{apt1_id}/shared-documents/{doc_mri_id}/file", headers=h_admin).status_code == 403
assert client.get(f"/api/v1/medical-documents/{doc_mri_id}", headers=h_admin).status_code == 403

# Path traversal attempt in DB path must be blocked with 403
db = SessionLocal()
try:
    trav_doc = db.query(MedicalDocument).filter_by(id=doc_new_id).first()
    orig_path = trav_doc.storage_path
    trav_doc.storage_path = str(Path(orig_path).parent.parent.parent / "secret.txt")
    db.commit()
finally:
    db.close()

assert client.get(f"/api/v1/appointments/{apt1_id}/shared-documents/{doc_new_id}/file", headers=h_ram).status_code == 403

db = SessionLocal()
try:
    trav_doc = db.query(MedicalDocument).filter_by(id=doc_new_id).first()
    trav_doc.storage_path = orig_path
    logs = db.query(DocumentAccessLog).filter(DocumentAccessLog.appointment_id == apt1_id).all()
    assert len(logs) >= 4
finally:
    db.close()

# Ensure doctor calling /analysis directly when analysis absent returns 404 without creating analysis
assert client.get(f"/api/v1/medical-documents/{doc_mri_id}/analysis?appointment_id={apt1_id}", headers=h_ram).status_code == 404

print("ALL_PHASE10_SHARING_TESTS_PASSED")
'''
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert proc.returncode == 0, f"STDERR:\n{proc.stderr}\nSTDOUT:\n{proc.stdout}"
    assert "ALL_PHASE10_SHARING_TESTS_PASSED" in proc.stdout
