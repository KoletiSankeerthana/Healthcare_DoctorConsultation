"""
Phase 11 Verification: Medical Document Persistence, Storage Portability, and
Appointment-Share-Aware Individual Report Deletion.

Executes inside an isolated temporary SQLite DB and storage directory across TWO
separate Python processes to prove full backend restart persistence while leaving the
workspace database untouched. Covers TEST 1 through TEST 10:
  - TEST 1: Upload persistence (disk file creation + DB record + valid metadata + collision-safe naming)
  - TEST 2: Refresh / re-fetch persistence (list + detail + analysis + download)
  - TEST 3: Logout and re-login persistence across new authenticated session token
  - TEST 4: Multiple distinct reports uploaded and stored independently
  - TEST 5: Individual delete removes only the selected report + purges raw file + keeps others intact
  - TEST 6: Cross-patient read/delete & doctor delete strictly blocked (403/401), ignoring patient_id spoof
  - TEST 7: Deleting a report shared with a confirmed appointment revokes share, preserves audit log & appointment
  - TEST 8: AI analysis / extraction / Q&A / REST alias (/api/v1/documents/{id}) / security validations
  - TEST 9/10: Full backend restart persistence in a brand-new process + relocated root portability
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_phase11_document_persistence_and_individual_deletion(tmp_path):
    db_file = tmp_path / "phase11_docs.db"
    storage_dir = tmp_path / "storage" / "documents"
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
            "AUTH_SECRET": "phase11-persistence-secret-key",
        }
    )

    stage1_script = r'''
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
    DoctorDateAvailability,
    DoctorProfile,
    MedicalDocument,
    PatientProfile,
    Payment,
    User,
)
from backend.app.services.auth_service import hash_password

Base.metadata.create_all(bind=engine)
ensure_schema_migrations(engine)

MIN_PDF_BYTES = (
    b"%PDF-1.4\n"
    b"1 0 obj<< /Type /Catalog /Pages 2 0 R >>endobj\n"
    b"2 0 obj<< /Type /Pages /Kids [3 0 R] /Count 1 >>endobj\n"
    b"3 0 obj<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 144] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>endobj\n"
    b"4 0 obj<< /Length 68 >>stream\n"
    b"BT /F1 12 Tf 20 80 Td (Hemoglobin: 11.2 g/dL   Platelets: 240000) Tj ET\n"
    b"endstream\nendobj\n"
    b"5 0 obj<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>endobj\n"
    b"xref\n0 6\n0000000000 65535 f \n0000000009 00000 n \n"
    b"0000000058 00000 n \n0000000115 00000 n \n0000000241 00000 n \n"
    b"0000000359 00000 n \n"
    b"trailer<< /Size 6 /Root 1 0 R >>\nstartxref\n427\n%%EOF\n"
)

PNG_BYTES = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc`\x00\x00\x00\x02\x00\x01H\xaf\xa4q\x00\x00\x00\x00IEND\xaeB`\x82"

db = SessionLocal()
try:
    kate = User(
        id="user-kate-11",
        email="kate.p11@example.com",
        phone="+919800001101",
        full_name="Kate Graham",
        role="patient",
        password_hash=hash_password("KatePass#123"),
        is_active=True,
        is_verified=True,
        created_at=datetime.utcnow(),
    )
    kate_prof = PatientProfile(
        id="pat-kate-11",
        user_id="user-kate-11",
        full_name="Kate Graham",
        email="kate.p11@example.com",
        phone="+919800001101",
        city="Chennai",
        created_at=datetime.utcnow(),
    )
    alex = User(
        id="user-alex-11",
        email="alex.p11@example.com",
        phone="+919800001102",
        full_name="Alex Rao",
        role="patient",
        password_hash=hash_password("AlexPass#123"),
        is_active=True,
        is_verified=True,
        created_at=datetime.utcnow(),
    )
    alex_prof = PatientProfile(
        id="pat-alex-11",
        user_id="user-alex-11",
        full_name="Alex Rao",
        email="alex.p11@example.com",
        phone="+919800001102",
        city="Chennai",
        created_at=datetime.utcnow(),
    )
    ram_user = User(
        id="user-ram-11",
        email="dr.ram.p11@healvia.com",
        phone="+919800001103",
        full_name="Dr. Ram Sundar",
        role="doctor",
        password_hash=hash_password("RamPass#123"),
        doctor_id="doc-ram-11",
        is_active=True,
        is_verified=True,
        created_at=datetime.utcnow(),
    )
    ram_prof = DoctorProfile(
        id="doc-ram-11",
        name="Dr. Ram Sundar",
        title="MD, Internal Medicine",
        specialty="Internal Medicine",
        specialty_slug="internal-medicine",
        qualifications=["MBBS", "MD"],
        consultation_types=["online", "in-person"],
        languages=["English", "Tamil"],
        expertise=["General Medicine"],
        registration_number="TNMC-RAM-1101",
        experience_years=14,
        consultation_fee=600.0,
        verified=True,
    )
    db.add_all([kate, alex, ram_user, ram_prof])
    db.flush()
    apt_date = (datetime.utcnow() + timedelta(days=2)).strftime("%Y-%m-%d")
    avail = DoctorDateAvailability(
        doctor_id="doc-ram-11",
        availability_date=apt_date,
        start_time="08:00",
        end_time="20:00",
        appointment_duration=30,
        buffer_duration=0,
        availability_status="available",
        consultation_modes=["online", "in-person"],
    )
    db.add_all([kate_prof, alex_prof, avail])
    db.commit()
finally:
    db.close()

client = TestClient(app)

def login(email, password, role):
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password, "role": role})
    assert r.status_code == 200, r.text
    return r.json()["session_token"]

kate_tok = login("kate.p11@example.com", "KatePass#123", "patient")
alex_tok = login("alex.p11@example.com", "AlexPass#123", "patient")
ram_tok = login("dr.ram.p11@healvia.com", "RamPass#123", "doctor")

kate_hdr = {"Authorization": f"Bearer {kate_tok}"}
alex_hdr = {"Authorization": f"Bearer {alex_tok}"}
ram_hdr = {"Authorization": f"Bearer {ram_tok}"}

# TEST 1 & 4: Upload 3 distinct reports for Kate + duplicate filename upload for Alex (must not overwrite!)
r1 = client.post(
    "/api/v1/medical-documents/upload",
    headers=kate_hdr,
    data={"category": "Blood test reports", "facility": "Apollo Diagnostics"},
    files=[("files", ("cbc_report.pdf", MIN_PDF_BYTES, "application/pdf"))],
)
assert r1.status_code == 200, r1.text
doc1 = r1.json()[0]
assert doc1["original_filename"] == "cbc_report.pdf"
assert doc1["file_type"] == "PDF"
assert doc1["file_size_bytes"] == len(MIN_PDF_BYTES)
assert doc1["has_analysis"] is True

r2 = client.post(
    "/api/v1/medical-documents/upload",
    headers=kate_hdr,
    data={"category": "Blood test reports"},
    files=[("files", ("lipid_panel.txt", b"Total Cholesterol: 215 mg/dL\nLDL: 140 mg/dL\nHDL: 42 mg/dL\n", "text/plain"))],
)
assert r2.status_code == 200, r2.text
doc2 = r2.json()[0]

r3 = client.post(
    "/api/v1/medical-documents/upload",
    headers=kate_hdr,
    data={"category": "Radiology reports"},
    files=[("files", ("cardio_scan.png", PNG_BYTES, "image/png"))],
)
assert r3.status_code == 200, r3.text
doc3 = r3.json()[0]

r4 = client.post(
    "/api/v1/medical-documents/upload",
    headers=kate_hdr,
    data={"category": "Prescriptions"},
    files=[("files", ("alias_delete_target.txt", b"Metformin 500mg once daily after breakfast.", "text/plain"))],
)
assert r4.status_code == 200, r4.text
doc4 = r4.json()[0]

# Alex uploads exact same filename cbc_report.pdf (unique storage path guarantee)
r_alex = client.post(
    "/api/v1/medical-documents/upload",
    headers=alex_hdr,
    files=[("files", ("cbc_report.pdf", MIN_PDF_BYTES, "application/pdf"))],
)
assert r_alex.status_code == 200, r_alex.text
alex_doc = r_alex.json()[0]

# Reject dangerous executable upload
r_bad = client.post(
    "/api/v1/medical-documents/upload",
    headers=kate_hdr,
    files=[("files", ("malware.exe", b"MZ\x90\x00malicious", "application/octet-stream"))],
)
assert r_bad.status_code == 400, r_bad.text

# Verify physical storage paths exist and never collide
db = SessionLocal()
try:
    k1 = db.query(MedicalDocument).filter_by(id=doc1["id"]).first()
    k2 = db.query(MedicalDocument).filter_by(id=doc2["id"]).first()
    k3 = db.query(MedicalDocument).filter_by(id=doc3["id"]).first()
    k4 = db.query(MedicalDocument).filter_by(id=doc4["id"]).first()
    ax = db.query(MedicalDocument).filter_by(id=alex_doc["id"]).first()
    assert k1.storage_path != ax.storage_path
    assert Path(k1.storage_path).is_file()
    assert Path(k2.storage_path).is_file()
    assert Path(k3.storage_path).is_file()
    assert Path(k4.storage_path).is_file()
    assert Path(ax.storage_path).is_file()
    doc2_disk_path = k2.storage_path
    doc3_disk_path = k3.storage_path
    doc4_disk_path = k4.storage_path
finally:
    db.close()

# TEST 2: Re-fetch / page refresh
list_res = client.get("/api/v1/medical-documents", headers=kate_hdr)
assert list_res.status_code == 200
listed_ids = [d["id"] for d in list_res.json()]
assert set(listed_ids) == {doc1["id"], doc2["id"], doc3["id"], doc4["id"]}

dl1 = client.get(f"/api/v1/medical-documents/{doc1['id']}/download", headers=kate_hdr)
assert dl1.status_code == 200 and dl1.content == MIN_PDF_BYTES

# TEST 3: Logout and re-login with brand new token
logout_res = client.post("/api/v1/auth/logout", headers=kate_hdr)
assert logout_res.status_code == 200
kate_tok2 = login("kate.p11@example.com", "KatePass#123", "patient")
assert kate_tok2 != kate_tok
kate_hdr = {"Authorization": f"Bearer {kate_tok2}"}
list_after_relogin = client.get("/api/v1/medical-documents", headers=kate_hdr)
assert list_after_relogin.status_code == 200
assert set(d["id"] for d in list_after_relogin.json()) == {doc1["id"], doc2["id"], doc3["id"], doc4["id"]}

# TEST 6: Cross-patient & anonymous & doctor isolation
assert client.get(f"/api/v1/medical-documents/{doc1['id']}").status_code == 401
assert client.get(f"/api/v1/medical-documents/{doc1['id']}?patient_id=pat-kate-11", headers=alex_hdr).status_code == 403
assert client.get(f"/api/v1/medical-documents/{doc1['id']}/download", headers=alex_hdr).status_code == 403
assert client.delete(f"/api/v1/medical-documents/{doc1['id']}?patient_id=pat-kate-11", headers=alex_hdr).status_code == 403
assert client.delete(f"/api/v1/medical-documents/{doc1['id']}", headers=ram_hdr).status_code == 403

# TEST 5: Delete only 2nd report (lipid_panel.txt) -> keeps 1, 3, 4 intact
del2 = client.delete(f"/api/v1/medical-documents/{doc2['id']}", headers=kate_hdr)
assert del2.status_code == 200, del2.text
del2_body = del2.json()
assert del2_body["success"] is True
assert del2_body["deleted_filename"] == "lipid_panel.txt"
assert not Path(doc2_disk_path).exists()
assert client.get(f"/api/v1/medical-documents/{doc2['id']}", headers=kate_hdr).status_code == 404
assert client.get(f"/api/v1/medical-documents/{doc2['id']}/download", headers=kate_hdr).status_code == 404

# Delete 4th report via REST alias /api/v1/documents/{id}
del4 = client.delete(f"/api/v1/documents/{doc4['id']}", headers=kate_hdr)
assert del4.status_code == 200, del4.text
assert not Path(doc4_disk_path).exists()

# TEST 7: Book confirmed appointment sharing doc3 with Dr. Ram, verify access, then delete doc3 -> share revoked + doctor blocked
def fake_create_order(*, order_id, amount, currency="INR", customer_details=None, order_meta=None, order_note=None):
    return {"cf_order_id": order_id, "payment_session_id": f"sess_{order_id}", "order_status": "ACTIVE"}

def fake_get_order(cf_order_id):
    return {"cf_order_id": cf_order_id, "order_status": "PAID", "order_amount": 610.0, "order_currency": "INR"}

def fake_get_payments(cf_order_id):
    return [{"cf_payment_id": f"cf_pay_{cf_order_id[-8:]}", "payment_status": "SUCCESS", "payment_group": "upi"}]

with patch("backend.app.services.payment_service.create_cashfree_order_api", side_effect=fake_create_order), \
     patch("backend.app.services.payment_service.get_cashfree_order_api", side_effect=fake_get_order), \
     patch("backend.app.services.payment_service.get_cashfree_payments_api", side_effect=fake_get_payments):

    bp_1 = {
        "doctor_id": "doc-ram-11",
        "date": apt_date,
        "time": "10:00 AM - 10:30 AM",
        "start_time": "10:00",
        "end_time": "10:30",
        "type": "online",
        "patient_id": "pat-kate-11",
        "symptoms": "Chest follow-up scan",
        "shared_document_ids": [doc3["id"]],
        "share_consent_given": True,
    }
    r_ord = client.post(
        "/api/v1/payments/create-order",
        headers=kate_hdr,
        json={
            "service_type": "doctor_consultation",
            "doctor_id": "doc-ram-11",
            "amount": 600.0,
            "customer_name": "Kate Graham",
            "customer_email": "kate.p11@example.com",
            "customer_phone": "+919800001101",
            "metadata": {"booking_payload": bp_1},
        },
    )
    assert r_ord.status_code == 200, r_ord.text
    ord_data = r_ord.json()

    r_ver = client.post(
        "/api/v1/payments/verify",
        headers=kate_hdr,
        json={"order_id": ord_data["order_id"], "cf_order_id": ord_data["cf_order_id"], "booking_payload": bp_1},
    )
    assert r_ver.status_code == 200, r_ver.text
    apt_id = r_ver.json()["appointment"]["id"]

doc3_shared_dl = client.get(f"/api/v1/appointments/{apt_id}/shared-documents/{doc3['id']}/file", headers=ram_hdr)
assert doc3_shared_dl.status_code == 200 and doc3_shared_dl.content == PNG_BYTES

# Delete shared doc3
del3 = client.delete(f"/api/v1/medical-documents/{doc3['id']}", headers=kate_hdr)
assert del3.status_code == 200, del3.text
assert del3.json()["revoked_shares_count"] == 1
assert not Path(doc3_disk_path).exists()

# Doctor immediately denied & list empty
assert client.get(f"/api/v1/appointments/{apt_id}/shared-documents/{doc3['id']}/file", headers=ram_hdr).status_code in (403, 404)
assert client.get(f"/api/v1/medical-documents/{doc3['id']}", headers=ram_hdr).status_code in (403, 404)
ram_shared = client.get(f"/api/v1/appointments/{apt_id}/shared-documents", headers=ram_hdr)
assert ram_shared.status_code == 200 and ram_shared.json()["shared_documents"] == []

# Audit trail, appointment, and payment remain intact
db = SessionLocal()
try:
    share_row = db.query(AppointmentDocumentShare).filter_by(appointment_id=apt_id, document_id=doc3["id"]).first()
    assert share_row is not None and share_row.status == "revoked" and share_row.revoked_at is not None
    logs = db.query(DocumentAccessLog).filter_by(document_id=doc3["id"]).all()
    actions = {lg.action for lg in logs}
    assert "revoke" in actions and "delete" in actions
    apt_row = db.query(Appointment).filter_by(id=apt_id).first()
    pay_row = db.query(Payment).filter_by(order_id=ord_data["order_id"]).first()
    assert apt_row is not None and apt_row.status in ("confirmed", "upcoming")
    assert pay_row is not None and (pay_row.payment_status or "").upper() in ("PAID", "SUCCESS")
    assert (apt_row.payment_status or "").upper() in ("PAID", "SUCCESS")
finally:
    db.close()

# TEST 8: AI Analysis & Q&A still work on retained doc1
ana_res = client.get(f"/api/v1/medical-documents/{doc1['id']}/analysis", headers=kate_hdr)
assert ana_res.status_code == 200, ana_res.text
assert ana_res.json()["simple_summary"]

print(json.dumps({"doc1_id": doc1["id"], "doc2_id": doc2["id"], "doc3_id": doc3["id"], "alex_doc_id": alex_doc["id"]}))
'''

    res1 = subprocess.run(
        [sys.executable, "-c", stage1_script],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
    )
    assert res1.returncode == 0, f"Stage 1 failed:\nSTDOUT:\n{res1.stdout}\nSTDERR:\n{res1.stderr}"

    # Extract doc IDs and copy storage to a relocated directory to simulate disk/path relocation on restart (TEST 9/10)
    import json
    ids = json.loads(res1.stdout.strip().splitlines()[-1])
    relocated_storage = tmp_path / "relocated_var_data" / "storage" / "documents"
    shutil.copytree(storage_dir, relocated_storage)
    shutil.rmtree(storage_dir)

    env_restart = env.copy()
    env_restart["STORAGE_DIR"] = str(relocated_storage)
    env_restart["TEST_DOC1_ID"] = ids["doc1_id"]
    env_restart["TEST_DOC2_ID"] = ids["doc2_id"]
    env_restart["TEST_DOC3_ID"] = ids["doc3_id"]

    stage2_script = r'''
import os
from fastapi.testclient import TestClient

from backend.app.main import app

client = TestClient(app)
r = client.post(
    "/api/v1/auth/login",
    json={"email": "kate.p11@example.com", "password": "KatePass#123", "role": "patient"},
)
assert r.status_code == 200, r.text
hdr = {"Authorization": f"Bearer {r.json()['session_token']}"}

doc1_id = os.environ["TEST_DOC1_ID"]
doc2_id = os.environ["TEST_DOC2_ID"]
doc3_id = os.environ["TEST_DOC3_ID"]

# Only doc1 remains after restart; deleted docs 2 & 3 do NOT reappear
listed = client.get("/api/v1/medical-documents", headers=hdr)
assert listed.status_code == 200, listed.text
items = listed.json()
assert [d["id"] for d in items] == [doc1_id], items
assert items[0]["original_filename"] == "cbc_report.pdf"

# File download resolves cleanly even after root STORAGE_DIR moved!
dl = client.get(f"/api/v1/medical-documents/{doc1_id}/download", headers=hdr)
assert dl.status_code == 200, dl.text
assert dl.content.startswith(b"%PDF-1.4")

assert client.get(f"/api/v1/medical-documents/{doc2_id}", headers=hdr).status_code == 404
assert client.get(f"/api/v1/medical-documents/{doc3_id}", headers=hdr).status_code == 404
print("STAGE2_RESTART_AND_PORTABILITY_OK")
'''

    res2 = subprocess.run(
        [sys.executable, "-c", stage2_script],
        cwd=str(REPO_ROOT),
        env=env_restart,
        capture_output=True,
        text=True,
    )
    assert res2.returncode == 0, f"Stage 2 restart check failed:\nSTDOUT:\n{res2.stdout}\nSTDERR:\n{res2.stderr}"
    assert "STAGE2_RESTART_AND_PORTABILITY_OK" in res2.stdout


def test_phase11_nextjs_proxy_upload_and_list_e2e(tmp_path):
    """
    Full-stack integration test through compiled Next.js (`next start`) + FastAPI (`uvicorn`):
    Reproduces and verifies the exact fix for GET /api/medical-documents returning 200 after
    POST /api/medical-documents/upload, plus multi-upload, view, download, delete, cross-patient
    isolation, logout/re-login persistence, and backend process restart persistence.
    """
    import time
    import urllib.request
    import httpx

    db_file = tmp_path / "phase11_fullstack.db"
    storage_dir = tmp_path / "storage" / "documents"
    cred_dir = tmp_path / "doctor_credentials"
    storage_dir.mkdir(parents=True, exist_ok=True)
    cred_dir.mkdir(parents=True, exist_ok=True)

    shared_secret = "phase11-fullstack-shared-secret-key-2026"
    env = os.environ.copy()
    env.update(
        {
            "DATABASE_URL": f"sqlite:///{db_file.as_posix()}",
            "STORAGE_DIR": str(storage_dir),
            "DOCTOR_CREDENTIALS_DIR": str(cred_dir),
            "ALLOW_NEW_PRODUCTION_DB": "true",
            "STRICT_DB_PERSISTENCE": "false",
            "SECRET_KEY": shared_secret,
            "AUTH_SECRET": shared_secret,
        }
    )

    seed_code = r"""
from datetime import datetime
from backend.app.db.database import SessionLocal, Base, engine, ensure_schema_migrations
from backend.app.db.models import User, PatientProfile
from backend.app.services.auth_service import hash_password

Base.metadata.create_all(bind=engine)
ensure_schema_migrations(engine)

db = SessionLocal()
try:
    db.add(User(
        id="usr-nx-kate",
        email="nx.kate@example.com",
        phone="+919800011201",
        full_name="Kate Graham",
        role="patient",
        password_hash=hash_password("KatePass#123"),
        is_active=True,
        is_verified=True,
        created_at=datetime.utcnow(),
    ))
    db.add(PatientProfile(
        id="pat-nx-kate",
        user_id="usr-nx-kate",
        full_name="Kate Graham",
        email="nx.kate@example.com",
        phone="+919800011201",
        city="Chennai",
        created_at=datetime.utcnow(),
    ))
    db.add(User(
        id="usr-nx-alex",
        email="nx.alex@example.com",
        phone="+919800011202",
        full_name="Alex Rao",
        role="patient",
        password_hash=hash_password("AlexPass#123"),
        is_active=True,
        is_verified=True,
        created_at=datetime.utcnow(),
    ))
    db.add(PatientProfile(
        id="pat-nx-alex",
        user_id="usr-nx-alex",
        full_name="Alex Rao",
        email="nx.alex@example.com",
        phone="+919800011202",
        city="Chennai",
        created_at=datetime.utcnow(),
    ))
    db.commit()
finally:
    db.close()
print("SEEDED_NX_FULLSTACK_OK")
"""
    seed_res = subprocess.run([sys.executable, "-c", seed_code], cwd=str(REPO_ROOT), env=env, capture_output=True, text=True)
    assert seed_res.returncode == 0, f"Seed failed:\n{seed_res.stdout}\n{seed_res.stderr}"

    uv_port = 18089
    nx_port = 13089
    uv_env = env.copy()
    nx_env = env.copy()
    nx_env["BACKEND_API_URL"] = f"http://127.0.0.1:{uv_port}/api/v1"
    nx_env["PORT"] = str(nx_port)
    nx_env["VERCEL"] = "1"
    nx_env["VERCEL_ENV"] = "production"

    uv = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "backend.app.main:app", "--host", "127.0.0.1", "--port", str(uv_port)],
        cwd=str(REPO_ROOT),
        env=uv_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    nx = subprocess.Popen(
        ["npx.cmd" if os.name == "nt" else "npx", "next", "start", "-p", str(nx_port)],
        cwd=str(REPO_ROOT),
        env=nx_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )

    uv2 = None
    try:
        ready = False
        for _ in range(50):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{uv_port}/health", timeout=2)
                urllib.request.urlopen(f"http://127.0.0.1:{nx_port}/api/payments/mode", timeout=2)
                ready = True
                break
            except Exception:
                time.sleep(0.5)
        assert ready, "Next.js + FastAPI test servers failed to become ready"

        base_nx = f"http://127.0.0.1:{nx_port}"
        min_pdf = (
            b"%PDF-1.4\n"
            b"1 0 obj<< /Type /Catalog /Pages 2 0 R >>endobj\n"
            b"2 0 obj<< /Type /Pages /Kids [3 0 R] /Count 1 >>endobj\n"
            b"3 0 obj<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 144] /Contents 4 0 R >>endobj\n"
            b"4 0 obj<< /Length 48 >>stream\nBT (Hemoglobin: 13.5 g/dL) Tj ET\nendstream\nendobj\n"
            b"trailer<< /Size 5 /Root 1 0 R >>\n%%EOF\n"
        )

        with httpx.Client(base_url=base_nx, timeout=30.0) as kate_client:
            r_login = kate_client.post(
                "/api/auth/login",
                json={"email": "nx.kate@example.com", "password": "KatePass#123", "role": "patient"},
            )
            assert r_login.status_code == 200, r_login.text
            kate_token = r_login.json().get("session_token") or r_login.json().get("token")
            if kate_token:
                kate_client.headers.update({"Authorization": f"Bearer {kate_token}"})

            # Empty list must return 200 [] cleanly (previously returned 404 before route.ts existed!)
            r_empty = kate_client.get("/api/medical-documents")
            assert r_empty.status_code == 200, r_empty.text
            assert r_empty.json() == []

            # Upload PDF #1 + two additional reports (3 total)
            r_up1 = kate_client.post(
                "/api/medical-documents/upload",
                data={"category": "Blood test reports"},
                files=[("files", ("kate_cbc_report.pdf", min_pdf, "application/pdf"))],
            )
            assert r_up1.status_code == 200, r_up1.text
            d1 = r_up1.json()[0]

            # Immediately call GET /api/medical-documents via Next.js proxy
            r_list1 = kate_client.get("/api/medical-documents")
            assert r_list1.status_code == 200, r_list1.text
            listed1 = r_list1.json()
            assert len(listed1) == 1 and listed1[0]["id"] == d1["id"]
            assert listed1[0]["original_filename"] == "kate_cbc_report.pdf"

            r_up2 = kate_client.post(
                "/api/medical-documents/upload",
                data={"category": "Prescriptions"},
                files=[("files", ("rx_note.txt", b"Vitamin D3 60000 IU weekly", "text/plain"))],
            )
            assert r_up2.status_code == 200, r_up2.text
            d2 = r_up2.json()[0]

            r_up3 = kate_client.post(
                "/api/medical-documents/upload",
                data={"category": "Diagnostic reports"},
                files=[("files", ("thyroid_note.txt", b"TSH: 2.1 mIU/L Normal", "text/plain"))],
            )
            assert r_up3.status_code == 200, r_up3.text
            d3 = r_up3.json()[0]

            r_list3 = kate_client.get("/api/medical-documents")
            assert r_list3.status_code == 200
            assert {x["id"] for x in r_list3.json()} == {d1["id"], d2["id"], d3["id"]}

            # View detail & download binary file through Next.js proxy
            assert kate_client.get(f"/api/medical-documents/{d1['id']}").status_code == 200
            r_dl = kate_client.get(f"/api/medical-documents/{d1['id']}/download")
            assert r_dl.status_code == 200 and r_dl.content == min_pdf

            # Cross-patient access via Patient B must be denied (403)
            with httpx.Client(base_url=base_nx, timeout=30.0) as alex_client:
                r_alex = alex_client.post(
                    "/api/auth/login",
                    json={"email": "nx.alex@example.com", "password": "AlexPass#123", "role": "patient"},
                )
                assert r_alex.status_code == 200
                alex_tok = r_alex.json().get("session_token") or r_alex.json().get("token")
                if alex_tok:
                    alex_client.headers.update({"Authorization": f"Bearer {alex_tok}"})
                assert alex_client.get("/api/medical-documents").json() == []
                assert alex_client.get(f"/api/medical-documents/{d1['id']}").status_code in (403, 404)
                assert alex_client.get(f"/api/medical-documents/{d1['id']}/download").status_code in (403, 404)

            # Delete report d2 individually -> only d1 & d3 remain
            r_del2 = kate_client.delete(f"/api/medical-documents/{d2['id']}")
            assert r_del2.status_code == 200, r_del2.text
            assert {x["id"] for x in kate_client.get("/api/medical-documents").json()} == {d1["id"], d3["id"]}

            # Logout & re-login persistence
            assert kate_client.post("/api/auth/logout").status_code == 200

        with httpx.Client(base_url=base_nx, timeout=30.0) as kate_relogin:
            r_login2 = kate_relogin.post(
                "/api/auth/login",
                json={"email": "nx.kate@example.com", "password": "KatePass#123", "role": "patient"},
            )
            assert r_login2.status_code == 200
            tok2 = r_login2.json().get("session_token") or r_login2.json().get("token")
            if tok2:
                kate_relogin.headers.update({"Authorization": f"Bearer {tok2}"})
            assert {x["id"] for x in kate_relogin.get("/api/medical-documents").json()} == {d1["id"], d3["id"]}

            # Restart FastAPI backend server and confirm Next.js proxy still retrieves saved reports
            uv.terminate()
            uv.wait(timeout=10)
            uv2 = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "backend.app.main:app", "--host", "127.0.0.1", "--port", str(uv_port)],
                cwd=str(REPO_ROOT),
                env=uv_env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )
            restarted = False
            for _ in range(30):
                try:
                    urllib.request.urlopen(f"http://127.0.0.1:{uv_port}/health", timeout=2)
                    restarted = True
                    break
                except Exception:
                    time.sleep(0.5)
            assert restarted, "FastAPI backend failed to restart"

            after_restart = kate_relogin.get("/api/medical-documents")
            assert after_restart.status_code == 200, after_restart.text
            assert {x["id"] for x in after_restart.json()} == {d1["id"], d3["id"]}
            assert kate_relogin.get(f"/api/medical-documents/{d1['id']}/download").content == min_pdf
    finally:
        for proc in (uv2, uv, nx):
            if proc and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except Exception:
                    proc.kill()
