import base64
import hashlib
import hmac
import json
import sys
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.app.main import app  # noqa: E402
from backend.app.db.database import SessionLocal  # noqa: E402
from backend.app.db.models import (  # noqa: E402
    DoctorAvailability,
    DoctorDateAvailability,
    Appointment,
)
from backend.app.services.auth_service import seed_default_accounts  # noqa: E402
from backend.app.api.v1.payments import _resolve_authenticated_user  # noqa: E402


client = TestClient(app)


def _make_signed_cookie_token(user_dict: dict, session_token: str = "stale-or-missing-session", exp_offset: int = 3600) -> str:
    payload = {
        "u": user_dict,
        "st": session_token,
        "iat": int(time.time()),
        "exp": int(time.time()) + exp_offset,
    }
    data = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8")).decode("ascii").rstrip("=")
    secret = b"mediverse-secure-auth-secret-key-2026-healvia"
    sig = base64.urlsafe_b64encode(hmac.new(secret, data.encode("utf-8"), hashlib.sha256).digest()).decode("ascii").rstrip("=")
    return f"{data}.{sig}"


def test_seed_default_accounts_preserves_doctor_configured_availability():
    seed_default_accounts()
    db = SessionLocal()
    orig_vals = {}
    try:
        dav = db.query(DoctorAvailability).filter_by(id="dav-sankeerthana-1").first()
        assert dav is not None
        orig_vals = {
            "start_time": dav.start_time,
            "end_time": dav.end_time,
            "is_active": dav.is_active,
        }
        dav.start_time = "11:30"
        dav.end_time = "15:30"
        dav.is_active = False
        db.commit()
    finally:
        db.close()

    try:
        # Simulate backend restart seeding
        seed_default_accounts()

        db2 = SessionLocal()
        try:
            dav_after = db2.query(DoctorAvailability).filter_by(id="dav-sankeerthana-1").first()
            assert dav_after is not None
            assert dav_after.start_time == "11:30"
            assert dav_after.end_time == "15:30"
            assert dav_after.is_active is False
        finally:
            db2.close()
    finally:
        db3 = SessionLocal()
        try:
            dav_restore = db3.query(DoctorAvailability).filter_by(id="dav-sankeerthana-1").first()
            if dav_restore and orig_vals:
                dav_restore.start_time = orig_vals["start_time"]
                dav_restore.end_time = orig_vals["end_time"]
                dav_restore.is_active = orig_vals["is_active"]
                db3.commit()
        finally:
            db3.close()


def test_signed_token_hmac_verification_and_tamper_rejection():
    user_claim = {
        "id": "usr-doc-sankeerthana",
        "email": "sankeerthana2905@gmail.com",
        "full_name": "Dr. Sankeerthana (Demo)",
        "role": "doctor",
        "doctor_id": "doc-sankeerthana",
    }
    valid_token = _make_signed_cookie_token(user_claim)
    resolved = _resolve_authenticated_user(f"Bearer {valid_token}")
    assert resolved is not None
    assert resolved["doctor_id"] == "doc-sankeerthana"

    # Tamper payload portion while keeping original signature
    parts = valid_token.split(".")
    tampered_data = base64.urlsafe_b64encode(
        json.dumps({"u": {**user_claim, "role": "admin"}}).encode("utf-8")
    ).decode("ascii").rstrip("=")
    assert _resolve_authenticated_user(f"Bearer {tampered_data}.{parts[1]}") is None

    # Expired token must fail verification
    expired_token = _make_signed_cookie_token(user_claim, exp_offset=-60)
    assert _resolve_authenticated_user(f"Bearer {expired_token}") is None


def test_configured_availability_persists_across_update_relogin_and_only_booked_slot_leaves():
    seed_default_accounts()
    target_date = (datetime.utcnow() + timedelta(days=25)).strftime("%Y-%m-%d")
    created_avail_id = None
    booked_apt_id = None

    doctor_token = _make_signed_cookie_token({
        "id": "usr-doc-sankeerthana",
        "email": "sankeerthana2905@gmail.com",
        "full_name": "Dr. Sankeerthana (Demo)",
        "role": "doctor",
        "doctor_id": "doc-sankeerthana",
    })
    doc_headers = {"Authorization": f"Bearer {doctor_token}"}

    try:
        # Clean up any leftover test blocks on target_date first
        db_pre = SessionLocal()
        try:
            db_pre.query(DoctorDateAvailability).filter_by(
                doctor_id="doc-sankeerthana", availability_date=target_date
            ).delete()
            db_pre.commit()
        finally:
            db_pre.close()

        # 1. Doctor creates 10:00 - 11:30 (three 30-min slots: 10:00-10:30, 10:30-11:00, 11:00-11:30)
        res_create = client.post(
            "/api/v1/doctors/doc-sankeerthana/date-availability",
            headers=doc_headers,
            json={
                "date": target_date,
                "start_time": "10:00",
                "end_time": "11:30",
                "appointment_duration": 30,
                "buffer_duration": 0,
                "consultation_modes": ["online", "in-person"],
                "notes": f"test-persist-{uuid.uuid4().hex[:6]}",
            },
        )
        assert res_create.status_code in (200, 201), res_create.text
        created_avail_id = res_create.json()["availability"]["id"]

        # 2. Doctor updates availability end time to 12:00 (now 4 slots total)
        res_update = client.put(
            f"/api/v1/doctors/doc-sankeerthana/date-availability/{created_avail_id}",
            headers=doc_headers,
            json={
                "availability_id": created_avail_id,
                "date": target_date,
                "start_time": "10:00",
                "end_time": "12:00",
                "appointment_duration": 30,
                "buffer_duration": 0,
                "consultation_modes": ["online", "in-person"],
            },
        )
        assert res_update.status_code == 200, res_update.text
        assert res_update.json()["availability"]["end_time"] == "12:00"

        # 3. Simulate fresh doctor re-login (new signed cookie / fresh session) & verify availability persists
        relogin_token = _make_signed_cookie_token({
            "id": "usr-doc-sankeerthana",
            "email": "sankeerthana2905@gmail.com",
            "full_name": "Dr. Sankeerthana (Demo)",
            "role": "doctor",
            "doctor_id": "doc-sankeerthana",
        }, session_token=f"relogin-{uuid.uuid4().hex[:8]}")

        res_cal_after_relogin = client.get(
            f"/api/v1/doctors/doc-sankeerthana/calendar?start_date={target_date}&end_date={target_date}",
            headers={"Authorization": f"Bearer {relogin_token}"},
        )
        assert res_cal_after_relogin.status_code == 200, res_cal_after_relogin.text
        avail_ids = [a["id"] for a in res_cal_after_relogin.json().get("availabilities", [])]
        assert created_avail_id in avail_ids

        # 4. Verify 4 unbooked slots exist before booking
        res_slots_before = client.get(
            f"/api/v1/doctors/doc-sankeerthana/availability?date={target_date}&mode=online"
        )
        assert res_slots_before.status_code == 200
        slots_before = [s["start_time"] for s in res_slots_before.json().get("slots", [])]
        assert slots_before == ["10:00", "10:30", "11:00", "11:30"]

        # 5. Patient books ONLY 10:30-11:00
        res_book = client.post(
            "/api/v1/doctors/doc-sankeerthana/book",
            json={
                "doctor_id": "doc-sankeerthana",
                "patient_id": "pat-101",
                "date": target_date,
                "start_time": "10:30",
                "end_time": "11:00",
                "time": "10:30 AM - 11:00 AM",
                "type": "online",
            },
        )
        assert res_book.status_code in (200, 201), res_book.text
        booked_apt_id = res_book.json()["appointment"]["id"]

        # 6. Only 10:30 disappears; 10:00, 11:00, 11:30 remain available, and calendar block stays intact!
        res_slots_after = client.get(
            f"/api/v1/doctors/doc-sankeerthana/availability?date={target_date}&mode=online"
        )
        assert res_slots_after.status_code == 200
        slots_after = [s["start_time"] for s in res_slots_after.json().get("slots", [])]
        assert slots_after == ["10:00", "11:00", "11:30"]

        res_cal_after_book = client.get(
            f"/api/v1/doctors/doc-sankeerthana/calendar?start_date={target_date}&end_date={target_date}",
            headers={"Authorization": f"Bearer {relogin_token}"},
        )
        assert res_cal_after_book.status_code == 200
        cal_json = res_cal_after_book.json()
        assert created_avail_id in [a["id"] for a in cal_json.get("availabilities", [])]
        assert booked_apt_id in [a["id"] for a in cal_json.get("appointments", [])]
    finally:
        db_clean = SessionLocal()
        try:
            if booked_apt_id:
                db_clean.query(Appointment).filter_by(id=booked_apt_id).delete()
            if created_avail_id:
                db_clean.query(DoctorDateAvailability).filter_by(id=created_avail_id).delete()
            db_clean.commit()
        finally:
            db_clean.close()
