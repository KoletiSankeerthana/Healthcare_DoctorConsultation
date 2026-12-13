"""
Phase 1 Persistence, Startup Validation, Storage Path, and WAL Concurrency Tests.
All write tests run strictly in isolated temporary directories via fresh subprocesses
so existing production/local databases are never modified or polluted.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[2]


def _run_backend_subprocess(code: str, env_overrides: dict) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env.pop("RENDER", None)
    env.pop("RENDER_SERVICE_ID", None)
    env.pop("ENVIRONMENT", None)
    env.pop("SQLITE_DB_PATH", None)
    env.pop("DATABASE_URL", None)
    env.pop("STORAGE_DIR", None)
    env.pop("DOCTOR_CREDENTIALS_DIR", None)
    env.pop("ALLOW_NEW_PRODUCTION_DB", None)
    env.pop("STRICT_DB_PERSISTENCE", None)
    env.update(env_overrides)
    return subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=45,
    )


def test_refuses_silent_creation_of_missing_production_database(tmp_path: Path):
    missing_db = tmp_path / "expected_prod.db"
    storage_dir = tmp_path / "storage" / "documents"
    storage_dir.mkdir(parents=True)

    probe_code = """
import json
from fastapi.testclient import TestClient
from backend.app.main import app, _DB_INIT_BLOCKED, STARTUP_PERSISTENCE_REPORT

client = TestClient(app)
res = client.get('/health')
api_res = client.get('/api/v1/doctors')
print(json.dumps({
    'blocked': _DB_INIT_BLOCKED,
    'health_status': res.status_code,
    'health_body': res.json(),
    'api_status': api_res.status_code,
    'report_checks': STARTUP_PERSISTENCE_REPORT['checks'],
}))
"""
    proc = _run_backend_subprocess(
        probe_code,
        {
            "STRICT_DB_PERSISTENCE": "true",
            "SQLITE_DB_PATH": str(missing_db),
            "STORAGE_DIR": str(storage_dir),
        },
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout.strip().splitlines()[-1])

    assert payload["blocked"] is True
    assert payload["health_status"] == 503
    assert payload["health_body"]["database"] == "blocked_missing_or_ephemeral_db"
    assert payload["report_checks"]["database_file_present"] is False
    assert payload["api_status"] == 503
    # Must NOT have silently created an empty DB file on disk
    assert not missing_db.exists()


def test_detects_ephemeral_render_filesystem_and_blocks_boot(tmp_path: Path):
    ephemeral_db = tmp_path / "ephemeral.db"
    storage_dir = tmp_path / "storage" / "documents"
    storage_dir.mkdir(parents=True)

    probe_code = """
import json
from fastapi.testclient import TestClient
from backend.app.main import app, _DB_INIT_BLOCKED, STARTUP_PERSISTENCE_REPORT

client = TestClient(app)
res = client.get('/health')
print(json.dumps({
    'blocked': _DB_INIT_BLOCKED,
    'health_status': res.status_code,
    'health_body': res.json(),
    'report': STARTUP_PERSISTENCE_REPORT,
}))
"""
    proc = _run_backend_subprocess(
        probe_code,
        {
            "RENDER": "1",
            "SQLITE_DB_PATH": str(ephemeral_db),
            "STORAGE_DIR": str(storage_dir),
        },
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout.strip().splitlines()[-1])

    assert payload["blocked"] is True
    assert payload["health_status"] == 503
    assert payload["health_body"]["persistence"]["is_ephemeral_render"] is True
    assert payload["health_body"]["persistence"]["storage_persistent"] is False
    assert payload["report"]["checks"]["not_temporary_render_fs"] is False
    assert not ephemeral_db.exists()


def test_configurable_path_wal_concurrency_and_persistence_across_restart(tmp_path: Path):
    db_path = tmp_path / "var_data_sim" / "healthcare_records.db"
    db_path.parent.mkdir(parents=True)
    storage_dir = tmp_path / "var_data_sim" / "storage" / "documents"
    storage_dir.mkdir(parents=True)

    # Boot 1: Authorized initialization creates WAL DB, writes a test record + uploaded files
    boot1_code = """
import json
from fastapi.testclient import TestClient
from sqlalchemy import text
from backend.app.main import app
from backend.app.db.database import SessionLocal, engine
from backend.app.db.models import PatientProfile, MedicalDocument
from backend.app.services.storage import StorageService
from backend.app.api.v1 import doctor_verification
from backend.app.config import settings

with engine.connect() as conn:
    jmode = conn.execute(text('PRAGMA journal_mode')).fetchone()[0]
    btimeout = conn.execute(text('PRAGMA busy_timeout')).fetchone()[0]

# Save a test medical document via StorageService and record it in SQLite
stored = StorageService.save_uploaded_file(
    file_bytes=b'%PDF-1.4\\n%Test-Persistence-Payload',
    original_filename='phase1_check.pdf',
    patient_id='pat-phase1-test',
)
cred_file = settings.DOCTOR_CREDENTIALS_DIR / 'app-test-1' / 'license.pdf'
cred_file.parent.mkdir(parents=True, exist_ok=True)
cred_file.write_bytes(b'%PDF-1.4\\n%Doctor-License-Payload')

db = SessionLocal()
try:
    doc = MedicalDocument(
        id='doc-phase1-restart-1',
        patient_id='pat-phase1-test',
        title='Phase1 Persistence Check',
        original_filename='phase1_check.pdf',
        storage_path=stored['stored_path'],
        file_size_bytes=stored['file_size_bytes'],
        mime_type=stored['mime_type'],
        file_hash=stored['file_hash'],
        document_category='Blood test reports',
        status='completed',
    )
    db.add(doc)
    db.commit()
finally:
    db.close()

res = TestClient(app).get('/health')
print(json.dumps({
    'health_status': res.status_code,
    'journal_mode': jmode,
    'busy_timeout': btimeout,
    'stored_path': stored['stored_path'],
    'cred_path': str(cred_file),
    'doctor_cred_base': doctor_verification.STORAGE_BASE,
}))
"""
    p1 = _run_backend_subprocess(
        boot1_code,
        {
            "STRICT_DB_PERSISTENCE": "true",
            "ALLOW_NEW_PRODUCTION_DB": "true",
            "SQLITE_DB_PATH": str(db_path),
            "STORAGE_DIR": str(storage_dir),
        },
    )
    assert p1.returncode == 0, p1.stderr
    b1 = json.loads(p1.stdout.strip().splitlines()[-1])
    assert b1["health_status"] == 200
    assert b1["journal_mode"].lower() == "wal"
    assert b1["busy_timeout"] >= 15000
    assert Path(b1["stored_path"]).parent.parent == storage_dir.resolve()
    assert Path(b1["doctor_cred_base"]).resolve() == (storage_dir.parent / "doctor_credentials").resolve()

    # Boot 2 (Restart WITHOUT ALLOW_NEW_PRODUCTION_DB): verifies record & uploaded files survive restart
    boot2_code = """
import json
from pathlib import Path
from fastapi.testclient import TestClient
from backend.app.main import app
from backend.app.db.database import SessionLocal
from backend.app.db.models import MedicalDocument
from backend.app.services.storage import StorageService
from backend.app.config import settings

res = TestClient(app).get('/health')
db = SessionLocal()
try:
    doc = db.query(MedicalDocument).filter_by(id='doc-phase1-restart-1').first()
    doc_bytes = StorageService.read_document_bytes(doc.storage_path, 'pat-phase1-test') if doc else b''
    cred_exists = (settings.DOCTOR_CREDENTIALS_DIR / 'app-test-1' / 'license.pdf').exists()
finally:
    db.close()

print(json.dumps({
    'health_status': res.status_code,
    'health_body': res.json(),
    'record_found': doc is not None,
    'doc_bytes_len': len(doc_bytes),
    'cred_exists': cred_exists,
}))
"""
    p2 = _run_backend_subprocess(
        boot2_code,
        {
            "STRICT_DB_PERSISTENCE": "true",
            "SQLITE_DB_PATH": str(db_path),
            "STORAGE_DIR": str(storage_dir),
        },
    )
    assert p2.returncode == 0, p2.stderr
    b2 = json.loads(p2.stdout.strip().splitlines()[-1])
    assert b2["health_status"] == 200
    assert b2["health_body"]["status"] == "healthy"
    assert b2["health_body"]["storage_persistent"] is True
    assert b2["health_body"]["sqlite_journal_mode"].lower() == "wal"
    assert b2["record_found"] is True
    assert b2["doc_bytes_len"] > 0
    assert b2["cred_exists"] is True


def test_local_default_health_and_existing_records_preserved():
    probe_code = """
import json
from fastapi.testclient import TestClient
from backend.app.main import app
from backend.app.db.database import SessionLocal
from backend.app.db.models import User, DoctorProfile, Appointment, MedicalDocument

res = TestClient(app).get('/health')
db = SessionLocal()
try:
    counts = {
        'users': db.query(User).count(),
        'doctors': db.query(DoctorProfile).count(),
        'appointments': db.query(Appointment).count(),
        'documents': db.query(MedicalDocument).count(),
    }
finally:
    db.close()

print(json.dumps({
    'status': res.status_code,
    'health': res.json(),
    'counts': counts,
}))
"""
    proc = _run_backend_subprocess(probe_code, {})
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout.strip().splitlines()[-1])
    assert data["status"] == 200
    assert data["health"]["status"] == "healthy"
    assert data["health"]["database"] == "connected"
    assert data["health"]["sqlite_journal_mode"].lower() == "wal"
    assert data["health"]["storage_persistent"] is True
    assert data["health"]["persistence"]["sqlite_path"].endswith("backend/healthcare_records.db")
    assert data["counts"]["users"] > 0
    assert data["counts"]["doctors"] > 0


def test_render_without_persistent_disk_boots_cleanly_in_ephemeral_mode(tmp_path: Path):
    """
    Simulates Render Free Tier without /var/data mounted and without SQLITE_DB_PATH/STRICT_DB_PERSISTENCE:
    app must boot cleanly (no 503 persistence brick), seed default accounts, and allow login.
    """
    ephemeral_db = tmp_path / "render_free_tier.db"
    storage_dir = tmp_path / "storage" / "documents"
    storage_dir.mkdir(parents=True)

    probe_code = """
import json
from fastapi.testclient import TestClient
from backend.app.main import app, _DB_INIT_BLOCKED

client = TestClient(app)
health = client.get('/health')
login = client.post('/api/v1/auth/login', json={
    'identifier': 'saipavankumar915@gmail.com',
    'email': 'saipavankumar915@gmail.com',
    'password': 'PatientPassword@123',
    'expected_role': 'patient',
})
print(json.dumps({
    'blocked': _DB_INIT_BLOCKED,
    'health_status': health.status_code,
    'health_body': health.json(),
    'login_status': login.status_code,
    'login_success': login.json().get('success'),
}))
"""
    proc = _run_backend_subprocess(
        probe_code,
        {
            "RENDER": "1",
            "DATABASE_URL": f"sqlite:///{ephemeral_db.as_posix()}",
            "STORAGE_DIR": str(storage_dir),
        },
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout.strip().splitlines()[-1])
    assert payload["blocked"] is False
    assert payload["health_status"] == 200
    assert payload["health_body"]["status"] == "degraded_ephemeral"
    assert payload["login_status"] == 200
    assert payload["login_success"] is True
