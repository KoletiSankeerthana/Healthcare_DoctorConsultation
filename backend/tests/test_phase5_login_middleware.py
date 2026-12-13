"""
Phase 5 Login Cold-Start Errors, Role Switching & Edge Middleware Verification Suite.
Spins up compiled `next start` (`VERCEL=1`) + local `uvicorn` backend against an isolated
temporary SQLite database with synthetic test accounts only.
"""

import http.cookiejar
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def test_phase5_login_coldstart_and_middleware(tmp_path: Path):
    db_path = tmp_path / "phase5_auth_mw.db"
    storage_dir = tmp_path / "storage" / "documents"
    creds_dir = tmp_path / "storage" / "doctor_credentials"
    storage_dir.mkdir(parents=True)
    creds_dir.mkdir(parents=True)

    shared_secret = "phase5-shared-auth-secret-0123456789abcdef"

    env = os.environ.copy()
    for k in ("RENDER", "RENDER_SERVICE_ID", "ENVIRONMENT", "VERCEL", "VERCEL_ENV", "DATABASE_URL"):
        env.pop(k, None)
    env["SQLITE_DB_PATH"] = str(db_path)
    env["STORAGE_DIR"] = str(storage_dir)
    env["DOCTOR_CREDENTIALS_DIR"] = str(creds_dir)
    env["STRICT_DB_PERSISTENCE"] = "true"
    env["ALLOW_NEW_PRODUCTION_DB"] = "true"
    env["PAYMENT_MODE"] = "mock"
    env["SECRET_KEY"] = shared_secret

    seed_code = """
from backend.app.main import app
from backend.app.db.database import SessionLocal
from backend.app.db.models import User, PatientProfile, DoctorProfile
from backend.app.services.auth_service import hash_password

db = SessionLocal()
db.add(DoctorProfile(
    id="doc-p5-1", name="Dr Phase Five", title="Senior Physician", specialty="General Medicine",
    specialty_slug="general-medicine", qualifications=["MBBS", "MD"], consultation_types=["online"],
    languages=["English"], expertise=["General Medicine"], registration_number="REG-P5-1",
    consultation_fee=350.0, verified=True, clinic_city="Chennai"
))
db.flush()
db.add(User(
    id="usr-p5-pat", email="pat.p5@healvia.test", phone="+919900055001",
    password_hash=hash_password("PatPass@2026"), role="patient", full_name="Pat Phase Five",
    is_active=True, is_verified=True
))
db.add(PatientProfile(id="pat-p5-1", user_id="usr-p5-pat", full_name="Pat Phase Five", email="pat.p5@healvia.test"))
db.add(User(
    id="usr-p5-doc", email="doc.p5@healvia.test", phone="+919900055002",
    password_hash=hash_password("DocPass@2026"), role="doctor", full_name="Dr Phase Five",
    is_active=True, is_verified=True, doctor_id="doc-p5-1"
))
db.add(User(
    id="usr-p5-adm", email="adm.p5@healvia.test", phone="+919900055003",
    password_hash=hash_password("AdmPass@2026"), role="admin", full_name="Admin Phase Five",
    is_active=True, is_verified=True
))
db.commit()
print("SEEDED_P5_OK")
"""
    seed_res = subprocess.run([sys.executable, "-c", seed_code], cwd=str(REPO_ROOT), env=env, capture_output=True, text=True)
    assert seed_res.returncode == 0, f"Seed failed:\nSTDOUT:{seed_res.stdout}\nSTDERR:{seed_res.stderr}"

    uv_env = env.copy()
    nx_env = env.copy()
    nx_env["BACKEND_API_URL"] = "http://127.0.0.1:18082/api/v1"
    nx_env["PORT"] = "13083"
    nx_env["VERCEL"] = "1"
    nx_env["VERCEL_ENV"] = "production"
    nx_env["SECRET_KEY"] = shared_secret

    uv = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "backend.app.main:app", "--host", "127.0.0.1", "--port", "18082"],
        cwd=str(REPO_ROOT),
        env=uv_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    nx = subprocess.Popen(
        ["npx.cmd" if os.name == "nt" else "npx", "next", "start", "-p", "13083"],
        cwd=str(REPO_ROOT),
        env=nx_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )

    try:
        ready = False
        for _ in range(45):
            try:
                urllib.request.urlopen("http://127.0.0.1:18082/health", timeout=2)
                urllib.request.urlopen("http://127.0.0.1:13083/api/payments/mode", timeout=2)
                ready = True
                break
            except Exception:
                time.sleep(0.5)
        assert ready, "Servers failed to start cleanly"

        cj = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(cj),
            _NoRedirectHandler(),
        )

        def req(path, method="GET", body=None, extra_headers=None):
            hdrs = dict(extra_headers or {})
            data = None
            if body is not None:
                hdrs["Content-Type"] = "application/json"
                data = json.dumps(body).encode("utf-8")
            r = urllib.request.Request(f"http://127.0.0.1:13083{path}", data=data, headers=hdrs, method=method)
            try:
                with opener.open(r, timeout=15) as resp:
                    return resp.status, dict(resp.headers), resp.read().decode("utf-8")
            except urllib.error.HTTPError as he:
                return he.code, dict(he.headers), he.read().decode("utf-8")

        # 1. Forged bare cookies (no valid HMAC & invalid session) MUST be rejected by middleware
        st_forged, _, _ = req(
            "/doctor/dashboard",
            extra_headers={"Cookie": "mediverse_session=forged_token_123; mediverse_role=doctor"},
        )
        assert st_forged in (302, 307, 308), f"Forged cookies bypassed middleware: {st_forged}"

        st_forged_adm, _, _ = req(
            "/admin/dashboard",
            extra_headers={"Cookie": "mediverse_session=forged_token_123; mediverse_role=admin"},
        )
        assert st_forged_adm in (302, 307, 308), f"Forged admin cookies bypassed middleware: {st_forged_adm}"

        # 2. Public doctor profile is accessible even unauthenticated
        st_pub_doc, _, _ = req("/doctor/doc-p5-1")
        assert st_pub_doc == 200, f"Public doctor profile blocked for guest: {st_pub_doc}"

        # 3. Invalid password returns 401 with distinct password error
        st_bad, _, raw_bad = req("/api/auth/login", "POST", {
            "identifier": "pat.p5@healvia.test",
            "password": "WrongPassword999",
            "expected_role": "patient",
        })
        assert st_bad == 401 and "incorrect password" in raw_bad.lower(), (st_bad, raw_bad)

        # 4. Valid Patient Login -> /api/auth/me -> Doctor Profile allowed -> Doctor Dashboard blocked
        st_pat, _, raw_pat = req("/api/auth/login", "POST", {
            "identifier": "pat.p5@healvia.test",
            "password": "PatPass@2026",
            "expected_role": "patient",
        })
        assert st_pat == 200 and json.loads(raw_pat).get("success") is True, (st_pat, raw_pat)

        st_me1, _, raw_me1 = req("/api/auth/me")
        assert st_me1 == 200 and json.loads(raw_me1)["user"]["role"] == "patient"

        st_pat_doc_prof, _, _ = req("/doctor/doc-p5-1")
        assert st_pat_doc_prof == 200, f"Patient blocked from viewing public doctor profile: {st_pat_doc_prof}"

        st_pat_doc_ws, hdr_ws, _ = req("/doctor/dashboard")
        assert st_pat_doc_ws in (302, 307, 308) and "/patient/dashboard" in (hdr_ws.get("Location") or hdr_ws.get("location") or ""), (st_pat_doc_ws, hdr_ws)

        st_pat_dash, _, _ = req("/patient/dashboard")
        assert st_pat_dash == 200

        # 5. Patient Logout -> Valid Doctor Login -> Doctor Dashboard allowed
        st_lo1, _, _ = req("/api/auth/logout", "POST")
        assert st_lo1 == 200
        assert req("/api/auth/me")[0] == 401

        st_doc, _, raw_doc = req("/api/auth/login", "POST", {
            "identifier": "doc.p5@healvia.test",
            "password": "DocPass@2026",
            "expected_role": "doctor",
        })
        assert st_doc == 200 and json.loads(raw_doc)["user"]["doctor_id"] == "doc-p5-1", (st_doc, raw_doc)
        assert req("/api/auth/me")[0] == 200
        assert req("/doctor/dashboard")[0] == 200
        st_doc_pat_ws, hdr_dp, _ = req("/patient/dashboard")
        assert st_doc_pat_ws in (302, 307, 308) and "/doctor/dashboard" in (hdr_dp.get("Location") or hdr_dp.get("location") or "")

        # 6. Doctor Logout -> Valid Admin Login -> Admin Dashboard allowed
        st_lo2, _, _ = req("/api/auth/logout", "POST")
        assert st_lo2 == 200
        assert req("/api/auth/me")[0] == 401

        st_adm, _, raw_adm = req("/api/auth/login", "POST", {
            "identifier": "adm.p5@healvia.test",
            "password": "AdmPass@2026",
            "expected_role": "admin",
        })
        assert st_adm == 200 and json.loads(raw_adm)["user"]["role"] == "admin", (st_adm, raw_adm)
        assert req("/api/auth/me")[0] == 200
        assert req("/admin/dashboard")[0] == 200

        # 7. Backend unavailable -> Login returns 503 (NEVER 401 / NEVER "wrong password")
        uv.terminate()
        uv.wait(timeout=5)

        st_down, _, raw_down = req("/api/auth/login", "POST", {
            "identifier": "pat.p5@healvia.test",
            "password": "PatPass@2026",
            "expected_role": "patient",
        })
        assert st_down == 503, f"Expected 503 when backend unavailable, got {st_down}: {raw_down}"
        assert "password" not in raw_down.lower() and "credentials" not in raw_down.lower(), raw_down

    finally:
        for p in (uv, nx):
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(timeout=5)
                except Exception:
                    p.kill()
