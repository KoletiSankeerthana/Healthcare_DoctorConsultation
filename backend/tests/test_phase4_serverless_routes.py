"""
Phase 4 Vercel Serverless Route Parity & FastAPI Contract Test Suite.
Verifies:
1. Every Next.js API route referencing callDbBridge/fs has HTTP backend forwarding and
   a serverless/remote guard so Vercel never relies on local Python subprocesses.
2. Newly added / repaired FastAPI endpoints:
   - GET & POST /api/v1/doctors/nearby
   - Full symptom-assessments lifecycle (create w/ frontend shape, answers, complete, doctors, messages)
   - PATCH /api/v1/appointments/{id} with ownership verification
   - Admin patient status toggle path (/api/v1/patient/admin/patient/{id}/status)
"""

import os
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_every_nextjs_bridge_route_has_http_and_serverless_guard():
    api_dir = REPO_ROOT / "src" / "app" / "api"
    for route_file in sorted(api_dir.rglob("route.ts")):
        text = route_file.read_text(encoding="utf-8", errors="ignore")
        has_bridge = "callDbBridge" in text
        has_fs = bool(re.search(r"\bfs\.", text))
        if has_bridge or has_fs:
            has_http = (
                "fetchBackendWithRetry" in text
                or "getBackendApiUrl" in text
                or "fetch(" in text
            )
            has_guard = (
                "isLocalPythonBridgeAllowed" in text
                or "isRemoteBackendUrl" in text
                or "ALLOW_LOCAL_BRIDGE" in text
            )
            assert has_http, f"Route {route_file} uses local bridge/fs without FastAPI HTTP call"
            assert has_guard, f"Route {route_file} lacks remote/Vercel guard before local bridge/fs"


def test_phase4_fastapi_routes_and_contracts(tmp_path: Path):
    db_path = tmp_path / "phase4_routes_test.db"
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
    env["SECRET_KEY"] = "test-phase4-secret-key-0123456789abcdef"

    script = r'''
import uuid
from datetime import datetime, timedelta
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.db.database import SessionLocal
from backend.app.db.models import User, UserSession, PatientProfile, DoctorProfile, Appointment
from backend.app.services.auth_service import hash_password

db = SessionLocal()
try:
    def mk_user_and_token(uid, email, role, doctor_id=None, name="Test User"):
        db.add(User(
            id=uid,
            email=email,
            phone=f"+9199000{uuid.uuid4().hex[:5]}",
            password_hash=hash_password("SyntheticPass@2026"),
            role=role,
            full_name=name,
            is_active=True,
            is_verified=True,
            doctor_id=doctor_id,
        ))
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

    db.add(DoctorProfile(
        id="doc-p4-1",
        name="Dr Phase Four",
        title="Consultant Cardiologist",
        specialty="Cardiology",
        specialty_slug="cardiology",
        qualifications=["MBBS", "MD"],
        consultation_types=["online", "in-person"],
        languages=["English"],
        expertise=["Cardiology"],
        registration_number="REG-P4-1",
        consultation_fee=500.0,
        verified=True,
        clinic_name="Chennai Heart Clinic",
        clinic_city="Chennai",
        clinic_locality="Velachery",
        latitude=12.9815,
        longitude=80.2180,
    ))
    db.flush()

    tok_pat_a = mk_user_and_token("usr-p4-pat-a", "pata.p4@healvia.test", "patient", name="Pat A")
    tok_pat_b = mk_user_and_token("usr-p4-pat-b", "patb.p4@healvia.test", "patient", name="Pat B")
    tok_admin = mk_user_and_token("usr-p4-admin", "adm.p4@healvia.test", "admin", name="Adm P4")

    db.add(PatientProfile(id="pat-p4-a", user_id="usr-p4-pat-a", full_name="Pat A", email="pata.p4@healvia.test"))
    db.add(PatientProfile(id="pat-p4-b", user_id="usr-p4-pat-b", full_name="Pat B", email="patb.p4@healvia.test"))

    db.add(Appointment(
        id="apt-p4-1",
        appointment_reference="APT-P4-001",
        patient_id="pat-p4-a",
        patient_name="Pat A",
        patient_email="pata.p4@healvia.test",
        doctor_id="doc-p4-1",
        doctor_name="Dr Phase Four",
        doctor_specialty="Cardiology",
        date="2026-12-20",
        time="10:00 AM",
        start_time="10:00",
        end_time="10:30",
        type="online",
        status="confirmed",
    ))
    db.commit()
finally:
    db.close()

client = TestClient(app)
pat_a_hdrs = {"Authorization": f"Bearer {tok_pat_a}"}
pat_b_hdrs = {"Authorization": f"Bearer {tok_pat_b}"}
adm_hdrs = {"Authorization": f"Bearer {tok_admin}"}

# 1. GET & POST /api/v1/doctors/nearby must NOT collide with /doctors/{doctor_id}
nb_get = client.get("/api/v1/doctors/nearby?latitude=12.9815&longitude=80.2180&city=Chennai&radius_km=10")
assert nb_get.status_code == 200, nb_get.text
assert isinstance(nb_get.json().get("doctors"), list)

nb_post = client.post("/api/v1/doctors/nearby", json={
    "latitude": 12.9815,
    "longitude": 80.2180,
    "specialties": ["Cardiology"],
    "radius_km": 10.0,
    "city": "Chennai",
})
assert nb_post.status_code == 200, nb_post.text
assert len(nb_post.json().get("doctors", [])) >= 1

# 2. Symptom assessment lifecycle matching exact Next.js frontend payloads (no primary_concern)
assert client.post("/api/v1/symptom-assessments", json={"description": "chest discomfort"}).status_code == 401

create_res = client.post(
    "/api/v1/symptom-assessments",
    headers=pat_a_hdrs,
    json={
        "description": "Mild persistent cough and low grade fever since two days",
        "selected_symptoms": ["Cough", "Low grade fever"],
        "duration": "2-3 days",
        "severity": "Moderate",
        "progression": "unchanged",
        "started_at": "Gradual onset",
        "include_medical_documents": False,
        "patient_context": {"city": "Chennai", "locality": "Velachery", "latitude": 12.9815, "longitude": 80.2180},
    },
)
assert create_res.status_code == 200, create_res.text
asm_data = create_res.json()
asm_id = asm_data["id"]

# Cross-patient isolation on symptom assessment
assert client.get(f"/api/v1/symptom-assessments/{asm_id}", headers=pat_b_hdrs).status_code in (403, 404)

# Answers endpoint (must accept submit_follow_up_answer non-boolean success dict)
first_q = (asm_data.get("follow_up_questions") or ["How high is your temperature?"])[0]
ans_res = client.post(
    f"/api/v1/symptom-assessments/{asm_id}/answers",
    headers=pat_a_hdrs,
    json={"question": first_q, "answer": "Around 100 F especially in evening"},
)
assert ans_res.status_code == 200, ans_res.text

# Complete endpoint
comp_res = client.post(f"/api/v1/symptom-assessments/{asm_id}/complete", headers=pat_a_hdrs)
assert comp_res.status_code == 200, comp_res.text

# Assessment doctors endpoint
docs_res = client.get(f"/api/v1/symptom-assessments/{asm_id}/doctors?city=Chennai", headers=pat_a_hdrs)
assert docs_res.status_code == 200, docs_res.text
assert isinstance(docs_res.json(), list)

# Interactive follow-up message endpoint
msg_res = client.post(
    f"/api/v1/symptom-assessments/{asm_id}/messages",
    headers=pat_a_hdrs,
    json={"message": "Should I drink warm fluids?"},
)
assert msg_res.status_code == 200, msg_res.text
assert msg_res.json().get("message")

# 3. PATCH /api/v1/appointments/{id} ownership + validation + reschedule
assert client.patch("/api/v1/appointments/apt-p4-1", json={"date": "2026-12-22", "time": "11:00 AM"}).status_code == 401
assert client.patch("/api/v1/appointments/apt-p4-1", headers=pat_b_hdrs, json={"date": "2026-12-22", "time": "11:00 AM"}).status_code == 403
assert client.patch("/api/v1/appointments/apt-p4-1", headers=pat_a_hdrs, json={"date": "", "time": ""}).status_code == 400

patch_ok = client.patch(
    "/api/v1/appointments/APT-P4-001",
    headers=pat_a_hdrs,
    json={"date": "2026-12-22", "time": "11:00 AM - 11:30 AM", "start_time": "11:00", "end_time": "11:30"},
)
assert patch_ok.status_code == 200, patch_ok.text
assert patch_ok.json().get("success") is True

# 4. Admin patient status toggle contract (/patient/admin/patient/{id}/status)
toggle_res = client.patch(
    "/api/v1/patient/admin/patient/pat-p4-b/status",
    headers=adm_hdrs,
    json={"is_active": False},
)
assert toggle_res.status_code == 200, toggle_res.text

print("PHASE4_SERVERLESS_CONTRACTS_PASSED")
'''

    res = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
    assert "PHASE4_SERVERLESS_CONTRACTS_PASSED" in res.stdout
