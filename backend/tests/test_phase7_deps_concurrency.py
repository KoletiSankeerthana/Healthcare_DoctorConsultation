"""
Phase 7 Verification Suite:
1. Frontend dependency versions & lockfile safety (Next.js 14.2.35, cross-spawn >=7.1.0, unused zod/Server Actions).
2. Backend dependency declarations (opencv-python-headless, google-generativeai, pydicom, pytesseract, openpyxl, httpx) & Python 3.12 imports.
3. SQLite concurrency pragmas, storage-guarded WAL, busy_timeout/timeout alignment, lock error retry, and concurrent appointment + payment writes.
"""

import json
import os
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[2]


def test_phase7_frontend_and_backend_dependency_declarations():
    pkg = json.loads((REPO_ROOT / "package.json").read_text(encoding="utf-8"))
    assert pkg["dependencies"]["next"] == "14.2.35"
    assert pkg["devDependencies"]["eslint-config-next"] == "14.2.35"

    lock = json.loads((REPO_ROOT / "package-lock.json").read_text(encoding="utf-8"))
    pkgs = lock.get("packages", {})
    assert pkgs["node_modules/next"]["version"] == "14.2.35"
    assert pkgs["node_modules/eslint-config-next"]["version"] == "14.2.35"

    cross_spawn_ver = pkgs.get("node_modules/cross-spawn", {}).get("version", "")
    assert tuple(int(x) for x in cross_spawn_ver.split(".")) >= (7, 1, 0), f"cross-spawn vulnerable: {cross_spawn_ver}"

    # Verify unused risky surface areas in src/
    src_root = REPO_ROOT / "src"
    for p in list(src_root.rglob("*.ts")) + list(src_root.rglob("*.tsx")):
        txt = p.read_text(encoding="utf-8", errors="ignore")
        assert not re.search(r"""from\s+['"]zod['"]""", txt), f"Unexpected zod import in {p}"
        assert '"use server"' not in txt and "'use server'" not in txt, f"Unexpected Server Action in {p}"

    # Verify both backend/requirements.txt and root requirements.txt
    for req_rel in ("backend/requirements.txt", "requirements.txt"):
        req_text = (REPO_ROOT / req_rel).read_text(encoding="utf-8")
        assert "opencv-python-headless>=" in req_text
        assert not re.search(r"(?m)^opencv-python>=", req_text)
        for required_dep in ("google-generativeai>=", "pydicom>=", "pytesseract>=", "openpyxl>=", "httpx>="):
            assert required_dep in req_text, f"{required_dep} missing in {req_rel}"


def test_phase7_backend_imports_and_startup(tmp_path: Path):
    db_path = tmp_path / "phase7_imports.db"
    env = os.environ.copy()
    for k in ("RENDER", "RENDER_SERVICE_ID", "ENVIRONMENT", "DATABASE_URL"):
        env.pop(k, None)
    env["SQLITE_DB_PATH"] = str(db_path)
    env["STRICT_DB_PERSISTENCE"] = "true"
    env["ALLOW_NEW_PRODUCTION_DB"] = "true"
    env["SECRET_KEY"] = "test-phase7-secret-key-0123456789abcdef"

    script = r'''
import importlib
for mod in (
    "fastapi", "uvicorn", "pydantic", "pydantic_settings", "sqlalchemy",
    "multipart", "dotenv", "requests", "pytest", "watchfiles", "bcrypt",
    "fitz", "PIL", "pandas", "openpyxl", "docx", "numpy", "cv2",
    "google.generativeai", "pydicom", "pytesseract", "httpx", "backend.app.main",
):
    importlib.import_module(mod)
print("PHASE7_IMPORTS_OK")
'''
    res = subprocess.run([sys.executable, "-c", script], cwd=str(REPO_ROOT), env=env, capture_output=True, text=True)
    assert res.returncode == 0, f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
    assert "PHASE7_IMPORTS_OK" in res.stdout


def test_phase7_sqlite_wal_guards_retry_and_concurrent_writes(tmp_path: Path):
    db_path = tmp_path / "phase7_concurrency.db"
    storage_dir = tmp_path / "storage" / "documents"
    creds_dir = tmp_path / "storage" / "doctor_credentials"
    tokens_dir = tmp_path / "storage" / "tokens"
    for d in (storage_dir, creds_dir, tokens_dir):
        d.mkdir(parents=True)

    env = os.environ.copy()
    for k in ("RENDER", "RENDER_SERVICE_ID", "ENVIRONMENT", "DATABASE_URL", "SQLITE_DISABLE_WAL", "SQLITE_SHARED_NETWORK_FS", "SQLITE_JOURNAL_MODE"):
        env.pop(k, None)
    env["SQLITE_DB_PATH"] = str(db_path)
    env["STORAGE_DIR"] = str(storage_dir)
    env["DOCTOR_CREDENTIALS_DIR"] = str(creds_dir)
    env["TOKENS_DIR"] = str(tokens_dir)
    env["STRICT_DB_PERSISTENCE"] = "true"
    env["ALLOW_NEW_PRODUCTION_DB"] = "true"
    env["PAYMENT_MODE"] = "mock"
    env["SECRET_KEY"] = "test-phase7-concurrency-secret-0123456789"

    script = r'''
import os
import sqlite3
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from backend.app.db.database import (
    engine,
    SessionLocal,
    resolve_sqlite_journal_mode,
    is_sqlite_locked_error,
    run_sqlite_write_with_retry,
    SQLITE_CONNECT_TIMEOUT,
    SQLITE_BUSY_TIMEOUT_MS,
)
from backend.app.db.models import User, PatientProfile, DoctorProfile, DoctorDateAvailability, Appointment, Order, Payment
from backend.app.services.auth_service import hash_password
from backend.app.services.scheduling_service import book_appointment_atomic
from backend.app.services.payment_service import create_payment_order, verify_and_confirm_payment
from backend.app.db.database import Base

Base.metadata.create_all(bind=engine)

# 1. Verify WAL guard rules & timeout alignment
assert resolve_sqlite_journal_mode("sqlite:///:memory:") is None
assert resolve_sqlite_journal_mode("sqlite:///test.db") == "WAL"
os.environ["SQLITE_DISABLE_WAL"] = "true"
assert resolve_sqlite_journal_mode("sqlite:///test.db") == "DELETE"
os.environ.pop("SQLITE_DISABLE_WAL", None)
os.environ["SQLITE_SHARED_NETWORK_FS"] = "true"
assert resolve_sqlite_journal_mode("sqlite:///test.db") == "DELETE"
os.environ.pop("SQLITE_SHARED_NETWORK_FS", None)

assert int(SQLITE_CONNECT_TIMEOUT * 1000) == SQLITE_BUSY_TIMEOUT_MS == 30000

with engine.connect() as conn:
    jmode = conn.execute(text("PRAGMA journal_mode;")).scalar()
    btimeout = conn.execute(text("PRAGMA busy_timeout;")).scalar()
    fkeys = conn.execute(text("PRAGMA foreign_keys;")).scalar()
    assert str(jmode).lower() == "wal", jmode
    assert int(btimeout) == 30000, btimeout
    assert int(fkeys) == 1, fkeys

# 2. Verify transient SQLite lock error detection & retry helper
attempts = {"count": 0}
def flaky_write():
    attempts["count"] += 1
    if attempts["count"] < 3:
        raise OperationalError("INSERT INTO t", {}, sqlite3.OperationalError("database is locked"))
    return "committed"

assert run_sqlite_write_with_retry(flaky_write, max_attempts=4, base_delay=0.01) == "committed"
assert attempts["count"] == 3
assert is_sqlite_locked_error(OperationalError("stmt", {}, sqlite3.OperationalError("database is locked"))) is True
assert is_sqlite_locked_error(ValueError("validation error")) is False

# 3. Seed isolated patients, doctor, and future date availability + existing baseline record
target_date = (datetime.utcnow() + timedelta(days=5)).strftime("%Y-%m-%d")
db = SessionLocal()
try:
    db.add(DoctorProfile(
        id="doc-p7-1", name="Dr Phase Seven", title="MD", specialty="General Medicine",
        specialty_slug="general-medicine", qualifications=["MBBS"], consultation_types=["online"],
        languages=["English"], expertise=["General Medicine"], registration_number="REG-P7",
        consultation_fee=400.0, verified=True
    ))
    db.flush()
    db.add(DoctorDateAvailability(
        id="dda-p7-1", doctor_id="doc-p7-1", availability_date=target_date,
        start_time="09:00", end_time="17:00", availability_status="available", consultation_modes=["online"]
    ))
    for i in range(6):
        uid = f"usr-p7-{i}"
        pid = f"pat-p7-{i}"
        db.add(User(
            id=uid, email=f"p7_{i}@healvia.test", phone=f"+919900010{i:02d}",
            password_hash=hash_password("Pass@2026"), role="patient", full_name=f"Patient P7-{i}",
            is_active=True, is_verified=True
        ))
        db.add(PatientProfile(id=pid, user_id=uid, full_name=f"Patient P7-{i}", email=f"p7_{i}@healvia.test"))
    db.flush()
    # Pre-existing appointment that must stay untouched
    db.add(Appointment(
        id="apt-p7-existing", appointment_reference="APT-P7-KEEP", patient_id="pat-p7-0",
        patient_name="Patient P7-0", patient_email="p7_0@healvia.test",
        doctor_id="doc-p7-1", doctor_name="Dr Phase Seven", doctor_specialty="General Medicine",
        date=target_date, time="09:00 AM", start_time="09:00", end_time="09:30", type="online",
        status="confirmed", payment_status="SUCCESS"
    ))
    db.commit()
finally:
    db.close()

# 4. Concurrent booking contention on the SAME slot (10:00-10:30): only 1 may succeed, zero lock crashes
def try_book(idx: int):
    return book_appointment_atomic({
        "doctor_id": "doc-p7-1",
        "patient_id": f"pat-p7-{idx}",
        "date": target_date,
        "time": "10:00 AM",
        "start_time": "10:00",
        "end_time": "10:30",
        "type": "online",
    })

with ThreadPoolExecutor(max_workers=6) as pool:
    book_results = list(pool.map(try_book, range(6)))

successes = [r for r in book_results if r.get("success")]
conflicts = [r for r in book_results if r.get("conflict")]
assert len(successes) == 1, f"Expected exactly 1 winning booking, got {book_results}"
assert len(conflicts) == 5, f"Expected 5 clean slot conflicts, got {book_results}"

# 5. Concurrent payment orders + completions on distinct slots (11:00..16:00): all must succeed without lock failures
slot_hours = ["11:00", "12:00", "13:00", "14:00", "15:00"]
def pay_and_book(idx: int):
    sh = slot_hours[idx]
    eh = f"{int(sh[:2]):02d}:30"
    ord_res = create_payment_order(f"usr-p7-{idx}", {
        "doctor_id": "doc-p7-1",
        "service_type": "doctor_consultation",
        "metadata": {
            "booking_payload": {
                "doctor_id": "doc-p7-1",
                "patient_id": f"pat-p7-{idx}",
                "date": target_date,
                "time": sh,
                "start_time": sh,
                "end_time": eh,
                "type": "online",
            },
        },
    })
    assert ord_res.get("success") is True, ord_res
    ver_res = verify_and_confirm_payment(f"usr-p7-{idx}", {
        "order_id": ord_res["order_id"],
        "cf_order_id": ord_res["cf_order_id"],
        "cf_payment_id": f"TEST-PAY-P7-{idx}",
    })
    return ver_res

with ThreadPoolExecutor(max_workers=5) as pool:
    pay_results = list(pool.map(pay_and_book, range(5)))

assert all(r.get("success") and r.get("appointment") for r in pay_results), pay_results

# 6. Verify existing records intact and exact expected counts persisted
db_check = SessionLocal()
try:
    assert db_check.query(Appointment).filter_by(id="apt-p7-existing").first() is not None
    assert db_check.query(Appointment).filter_by(doctor_id="doc-p7-1").count() == 7  # 1 existing + 1 contention + 5 payments
    assert db_check.query(Payment).filter_by(payment_status="test_success").count() == 5
    assert db_check.query(Order).filter_by(order_status="confirmed").count() == 5
finally:
    db_check.close()

print("PHASE7_CONCURRENCY_OK")
'''
    res = subprocess.run([sys.executable, "-c", script], cwd=str(REPO_ROOT), env=env, capture_output=True, text=True)
    assert res.returncode == 0, f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
    assert "PHASE7_CONCURRENCY_OK" in res.stdout
