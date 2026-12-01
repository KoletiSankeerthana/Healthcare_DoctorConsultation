import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.app.main import app  # noqa: E402
from backend.app.db.database import SessionLocal, Base, engine, ensure_schema_migrations  # noqa: E402
from backend.app.db.models import (  # noqa: E402
    Appointment,
    AppointmentSlotHold,
    DoctorDateAvailability,
    DoctorLeave,
    DoctorNotification,
    DoctorScheduleOverride,
    EmailNotificationLog,
    Order,
    PatientNotification,
    Payment,
    UserSession,
)
from backend.app.services.auth_service import seed_default_accounts  # noqa: E402
from backend.app.services.seed_chennai_doctors import seed_chennai_doctors  # noqa: E402

client = TestClient(app)


def _cleanup(order_ids=(), cf_order_ids=(), apt_ids=(), avail_ids=(), leave_ids=(), block_ids=()):
    db = SessionLocal()
    try:
        for coid in cf_order_ids:
            pays = db.query(Payment).filter(Payment.cf_order_id == coid).all()
            for p in pays:
                db.query(EmailNotificationLog).filter(
                    (EmailNotificationLog.idempotency_key.like(f"%{p.id}%"))
                    | (EmailNotificationLog.appointment_id == p.booking_id)
                ).delete(synchronize_session=False)
                if p.booking_id:
                    db.query(Appointment).filter(Appointment.id == p.booking_id).delete()
            db.query(Payment).filter(Payment.cf_order_id == coid).delete()
            db.query(Order).filter(Order.cf_order_id == coid).delete()
        for oid in order_ids:
            db.query(Payment).filter(Payment.order_id == oid).delete()
            db.query(Order).filter(Order.id == oid).delete()
        for aid in apt_ids:
            db.query(EmailNotificationLog).filter(EmailNotificationLog.appointment_id == aid).delete()
            db.query(Appointment).filter(Appointment.id == aid).delete()
        for av_id in avail_ids:
            db.query(DoctorDateAvailability).filter(DoctorDateAvailability.id == av_id).delete()
        for lv_id in leave_ids:
            db.query(DoctorLeave).filter(DoctorLeave.id == lv_id).delete()
        for blk_id in block_ids:
            db.query(DoctorScheduleOverride).filter(DoctorScheduleOverride.id == blk_id).delete()
        db.commit()
    finally:
        db.close()


def _login(identifier: str, password: str, expected_role: str) -> dict:
    res = client.post(
        "/api/v1/auth/login",
        json={"identifier": identifier, "password": password, "expected_role": expected_role},
    )
    assert res.status_code == 200, res.text
    return res.json()


def test_phase10_a_b_c_d_e_full_lifecycle_persistence_and_isolation():
    seed_default_accounts()
    target_date = (datetime.utcnow() + timedelta(days=45)).strftime("%Y-%m-%d")
    second_date = (datetime.utcnow() + timedelta(days=46)).strftime("%Y-%m-%d")

    created_avails = []
    created_blocks = []
    created_leaves = []
    created_orders = []
    created_cf_orders = []
    created_apts = []

    try:
        # Clean pre-existing test date rows safely
        db_pre = SessionLocal()
        try:
            db_pre.query(Appointment).filter(
                Appointment.doctor_id == "doc-sankeerthana",
                Appointment.date.in_([target_date, second_date]),
            ).delete(synchronize_session=False)
            db_pre.query(DoctorDateAvailability).filter(
                DoctorDateAvailability.doctor_id == "doc-sankeerthana",
                DoctorDateAvailability.availability_date.in_([target_date, second_date]),
            ).delete(synchronize_session=False)
            db_pre.query(DoctorScheduleOverride).filter(
                DoctorScheduleOverride.doctor_id == "doc-sankeerthana",
                DoctorScheduleOverride.date.in_([target_date, second_date]),
            ).delete(synchronize_session=False)
            db_pre.commit()
        finally:
            db_pre.close()

        # --- TEST A: Doctor logs in, saves availability, logs out, logs back in ---
        doc_login_1 = _login("koletisankeerthana@gmail.com", "DoctorPassword@123", "doctor")
        assert doc_login_1["user"]["doctor_id"] == "doc-sankeerthana"
        doc_hdrs_1 = {"Authorization": f"Bearer {doc_login_1['session_token']}"}

        # Multiple periods on target_date + different timing on second_date
        r1 = client.post(
            "/api/v1/doctors/doc-sankeerthana/date-availability",
            headers=doc_hdrs_1,
            json={
                "availability_date": target_date,
                "start_time": "09:00",
                "end_time": "11:00",
                "appointment_duration": 30,
                "buffer_duration": 0,
                "consultation_modes": ["online", "in-person"],
                "notes": "Morning Session",
            },
        )
        assert r1.status_code in (200, 201), r1.text
        av1 = r1.json()["availability"]
        created_avails.append(av1["id"])
        assert av1["doctor_id"] == "doc-sankeerthana"
        assert av1["availability_date"] == target_date
        assert av1["availability_status"] == "available"
        assert av1["created_at"]

        r2 = client.post(
            "/api/v1/doctors/doc-sankeerthana/date-availability",
            headers=doc_hdrs_1,
            json={
                "availability_date": target_date,
                "start_time": "17:00",
                "end_time": "18:00",
                "appointment_duration": 30,
                "consultation_modes": ["online"],
                "notes": "Evening Session",
            },
        )
        assert r2.status_code in (200, 201), r2.text
        created_avails.append(r2.json()["availability"]["id"])

        # Add weekday recurring schedule via FastAPI endpoint
        target_wd = datetime.strptime(second_date, "%Y-%m-%d").weekday()
        r_wd = client.post(
            "/api/v1/doctors/doc-sankeerthana/weekday-schedule",
            headers=doc_hdrs_1,
            json={
                "start_date": second_date,
                "end_date": second_date,
                "weekday_schedules": [
                    {
                        "weekday": target_wd,
                        "is_active": True,
                        "start_time": "14:00",
                        "end_time": "16:00",
                        "appointment_duration": 30,
                        "consultation_modes": ["online"],
                    }
                ],
            },
        )
        assert r_wd.status_code == 200, r_wd.text
        for item in r_wd.json().get("availabilities", []):
            created_avails.append(item["id"])

        # Logout old doctor session -> old token rejected
        lo = client.post("/api/v1/auth/logout", headers=doc_hdrs_1)
        assert lo.status_code == 200
        cal_after_logout = client.get("/api/v1/doctors/doc-sankeerthana/calendar", headers=doc_hdrs_1)
        assert cal_after_logout.status_code == 401

        # Re-login as Dr. Sankeerthana -> verify exact saved availability still visible
        doc_login_2 = _login("koletisankeerthana@gmail.com", "DoctorPassword@123", "doctor")
        doc_hdrs_2 = {"Authorization": f"Bearer {doc_login_2['session_token']}"}
        cal_relogin = client.get("/api/v1/doctors/doc-sankeerthana/calendar", headers=doc_hdrs_2)
        assert cal_relogin.status_code == 200, cal_relogin.text
        returned_ids = {a["id"] for a in cal_relogin.json()["availabilities"]}
        for aid in created_avails:
            assert aid in returned_ids

        # --- TEST B: Patient views availability, blocked period excluded ---
        pat_a_login = _login("sankeerthana2905@gmail.com", "PatientPassword@123", "patient")
        pat_a_hdrs = {"Authorization": f"Bearer {pat_a_login['session_token']}"}
        assert pat_a_login["user"]["patient_id"] == "pat-101"

        # Block 10:00-10:30 on target_date
        blk_res = client.post(
            "/api/v1/doctors/doc-sankeerthana/block-date",
            headers=doc_hdrs_2,
            json={"date": target_date, "is_all_day": False, "start_time": "10:00", "end_time": "10:30", "reason": "Ward Round"},
        )
        assert blk_res.status_code == 200, blk_res.text
        created_blocks.append(blk_res.json()["block"]["id"])

        # Add leave on second_date via FastAPI /leaves endpoint -> second_date excluded for patient
        lv_res = client.post(
            "/api/v1/doctors/doc-sankeerthana/leaves",
            headers=doc_hdrs_2,
            json={"start_date": second_date, "end_date": second_date, "is_all_day": True, "reason": "CME Leave"},
        )
        assert lv_res.status_code == 200, lv_res.text
        created_leaves.append(lv_res.json()["leave_id"])

        dates_res = client.get("/api/v1/doctors/doc-sankeerthana/available-dates?mode=online")
        assert dates_res.status_code == 200
        assert target_date in dates_res.json()["dates"]
        assert second_date not in dates_res.json()["dates"]

        slots_res = client.get(f"/api/v1/doctors/doc-sankeerthana/availability?date={target_date}&mode=online")
        assert slots_res.status_code == 200
        slot_starts = [s["start_time"] for s in slots_res.json()["slots"]]
        assert "09:00" in slot_starts
        assert "10:00" not in slot_starts  # blocked period excluded!

        # --- TEST C: Patient books 09:00-09:30 via Cashfree verify & confirms in BOTH dashboards ---
        fake_cf_order = f"cf_ord_{uuid.uuid4().hex[:16]}"
        fake_cf_pay = f"cf_pay_{uuid.uuid4().hex[:10]}"
        created_cf_orders.append(fake_cf_order)

        with patch(
            "backend.app.services.payment_service.create_cashfree_order_api",
            return_value={"order_id": fake_cf_order, "cf_order_id": "998877", "order_amount": 11.0, "order_currency": "INR", "payment_session_id": f"sess_{uuid.uuid4().hex[:12]}", "order_status": "ACTIVE"},
        ), patch(
            "backend.app.services.payment_service.get_cashfree_order_api",
            return_value={"order_id": fake_cf_order, "order_amount": 11.0, "order_currency": "INR", "order_status": "PAID"},
        ), patch(
            "backend.app.services.payment_service.get_cashfree_payments_api",
            return_value=[{"cf_payment_id": fake_cf_pay, "payment_status": "SUCCESS", "payment_amount": 11.0, "payment_currency": "INR", "payment_group": "upi", "bank_reference": "UTR998877"}],
        ):
            ord_res = client.post(
                "/api/v1/payments/create-order",
                headers=pat_a_hdrs,
                json={
                    "service_type": "doctor_consultation",
                    "doctor_id": "doc-sankeerthana",
                    "patient_name": "Keerthana",
                    "patient_email": "sankeerthana2905@gmail.com",
                    "metadata": {
                        "doctor_name": "Dr. Sankeerthana",
                        "booking_payload": {
                            "doctor_id": "doc-sankeerthana",
                            "date": target_date,
                            "time": "09:00 AM - 09:30 AM",
                            "start_time": "09:00",
                            "end_time": "09:30",
                            "type": "online",
                            "patient_id": "pat-101",
                            "symptoms": "Routine consultation",
                        },
                    },
                },
            )
            assert ord_res.status_code in (200, 201), ord_res.text
            order_id = ord_res.json()["order_id"]
            actual_cf_order = ord_res.json()["cf_order_id"]
            created_orders.append(order_id)
            created_cf_orders.append(actual_cf_order)

            ver_res = client.post(
                "/api/v1/payments/verify",
                headers=pat_a_hdrs,
                json={"order_id": order_id, "cf_order_id": actual_cf_order, "payment_method": "upi"},
            )
            assert ver_res.status_code == 200, ver_res.text
            ver_body = ver_res.json()
            assert ver_body["success"] is True
            apt_id = ver_body["appointment"]["id"]
            created_apts.append(apt_id)
            assert ver_body["appointment"]["patient_id"] == "pat-101"
            assert ver_body["appointment"]["doctor_id"] == "doc-sankeerthana"
            assert ver_body["appointment"]["payment_id"]
            assert ver_body["appointment"]["cf_order_id"] == actual_cf_order

        # Booked 09:00 slot is now excluded from available slots
        slots_after_book = client.get(f"/api/v1/doctors/doc-sankeerthana/availability?date={target_date}&mode=online")
        assert "09:00" not in [s["start_time"] for s in slots_after_book.json()["slots"]]

        # --- TEST D: Safe simulated backend startup & re-login persistence ---
        ensure_schema_migrations(engine)
        seed_chennai_doctors()
        seed_default_accounts()
        engine.dispose()

        pat_a_relogin = _login("sankeerthana2905@gmail.com", "PatientPassword@123", "patient")
        pat_a_hdrs_2 = {"Authorization": f"Bearer {pat_a_relogin['session_token']}"}
        doc_relogin = _login("koletisankeerthana@gmail.com", "DoctorPassword@123", "doctor")
        doc_hdrs_3 = {"Authorization": f"Bearer {doc_relogin['session_token']}"}

        # Availability persists across restart & relogin
        cal_restart = client.get("/api/v1/doctors/doc-sankeerthana/calendar", headers=doc_hdrs_3)
        assert cal_restart.status_code == 200
        assert any(a["id"] == av1["id"] for a in cal_restart.json()["availabilities"])

        # Appointment persists in BOTH patient & doctor dashboards after restart
        pat_apts = client.get("/api/v1/appointments?role=patient&status=all", headers=pat_a_hdrs_2)
        assert pat_apts.status_code == 200
        assert any(a["id"] == apt_id for a in pat_apts.json())

        doc_apts = client.get("/api/v1/appointments?role=doctor&status=all", headers=doc_hdrs_3)
        assert doc_apts.status_code == 200
        assert any(a["id"] == apt_id for a in doc_apts.json())

        # --- TEST E: Strict Patient B and Doctor B Isolation ---
        pat_b_login = _login("saipavankumar915@gmail.com", "PatientPassword@123", "patient")
        pat_b_hdrs = {"Authorization": f"Bearer {pat_b_login['session_token']}"}
        pat_b_apts = client.get("/api/v1/appointments?role=patient&status=all", headers=pat_b_hdrs)
        assert pat_b_apts.status_code == 200
        assert all(a["id"] != apt_id for a in pat_b_apts.json())

        doc_b_login = _login("sankeerthanakoleti@gmail.com", "DoctorPassword@123", "doctor")
        assert doc_b_login["user"]["doctor_id"] == "doc-ram"
        doc_b_hdrs = {"Authorization": f"Bearer {doc_b_login['session_token']}"}
        doc_b_apts = client.get("/api/v1/appointments?role=doctor&status=all", headers=doc_b_hdrs)
        assert doc_b_apts.status_code == 200
        assert all(a["id"] != apt_id for a in doc_b_apts.json())

        # Doctor B forbidden from reading/editing Doctor A's calendar or appointments
        forbid_cal = client.get("/api/v1/doctors/doc-sankeerthana/calendar", headers=doc_b_hdrs)
        assert forbid_cal.status_code == 403
        forbid_apts = client.get("/api/v1/doctors/doc-sankeerthana/appointments", headers=doc_b_hdrs)
        assert forbid_apts.status_code == 403

        # --- TEST F (Slot Conflict Protection) ---
        conflict_ord = client.post(
            "/api/v1/payments/create-order",
            headers=pat_b_hdrs,
            json={
                "service_type": "doctor_consultation",
                "doctor_id": "doc-sankeerthana",
                "metadata": {
                    "booking_payload": {
                        "doctor_id": "doc-sankeerthana",
                        "date": target_date,
                        "time": "09:00 AM - 09:30 AM",
                        "start_time": "09:00",
                        "end_time": "09:30",
                        "type": "online",
                        "patient_id": "pat-kumar-915",
                    }
                },
            },
        )
        assert conflict_ord.status_code == 400
    finally:
        _cleanup(
            order_ids=created_orders,
            cf_order_ids=created_cf_orders,
            apt_ids=created_apts,
            avail_ids=created_avails,
            leave_ids=created_leaves,
            block_ids=created_blocks,
        )
