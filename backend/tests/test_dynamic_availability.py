"""
Comprehensive Test Suite for Dynamic Date-Specific Doctor Availability & Calendar
Covers all 10 scenarios:
1. Doctor adds availability for one date
2. Doctor adds different hours for another date (and multiple ranges on same date)
3. Doctor leaves a date without availability
4. Patient sees only configured dates
5. Patient books an available slot
6. Another patient cannot book that same slot (double booking prevention)
7. Doctor edits availability
8. Doctor blocks a date / time range
9. Cancelled appointments free the slot and appear on calendar
10. Existing confirmed appointments remain protected on edit/delete/block
"""

import uuid
from datetime import date, timedelta
import pytest

from backend.app.db.database import SessionLocal, Base, engine, ensure_schema_migrations
from backend.app.db.models import DoctorProfile, DoctorDateAvailability, DoctorScheduleOverride, Appointment, PatientNotification
from backend.app.services.scheduling_service import (
    create_date_availability,
    update_date_availability,
    delete_date_availability,
    block_date_or_range,
    unblock_date_or_range,
    get_doctor_calendar_data,
    get_doctor_available_dates,
    get_available_slots,
    hold_appointment_slot,
    book_appointment_atomic,
    cancel_appointment,
)


TEST_DOC_ID = f"doc-dyn-{uuid.uuid4().hex[:8]}"


@pytest.fixture(scope="module", autouse=True)
def setup_dynamic_test_doctor():
    Base.metadata.create_all(bind=engine)
    ensure_schema_migrations(engine)
    db = SessionLocal()
    doc = DoctorProfile(
        id=TEST_DOC_ID,
        name="Dr. Dynamic Calendar",
        title="Consultant Physician",
        specialty="General Medicine",
        specialty_slug="general-medicine",
        qualifications=["MBBS", "MD"],
        consultation_types=["online", "in-person"],
        languages=["English"],
        consultation_fee=500.0,
        verified=True,
        clinic_name="Healvia Dynamic Clinic"
    )
    db.add(doc)
    db.commit()
    db.close()
    yield
    # Cleanup test doctor records
    db = SessionLocal()
    db.query(Appointment).filter_by(doctor_id=TEST_DOC_ID).delete()
    db.query(DoctorScheduleOverride).filter_by(doctor_id=TEST_DOC_ID).delete()
    db.query(DoctorDateAvailability).filter_by(doctor_id=TEST_DOC_ID).delete()
    db.query(DoctorProfile).filter_by(id=TEST_DOC_ID).delete()
    db.commit()
    db.close()


def _future_iso(days_ahead: int) -> str:
    return (date.today() + timedelta(days=days_ahead)).strftime("%Y-%m-%d")


def test_1_and_2_and_3_and_4_doctor_configures_specific_dates_no_weekly_defaults():
    d1 = _future_iso(10)
    d2 = _future_iso(11)
    d3_unconfigured = _future_iso(12)
    d4_multi = _future_iso(13)

    # Before configuring anything, unconfigured date has NO slots (no fixed Mon-Sun defaults!)
    empty_res = get_available_slots(TEST_DOC_ID, d3_unconfigured, "online")
    assert empty_res["available"] is False
    assert empty_res["slots"] == []

    # Scenario 1: Doctor adds availability for d1: 09:00-12:00 (30m -> 6 slots)
    r1 = create_date_availability(TEST_DOC_ID, {
        "availability_date": d1,
        "start_time": "09:00",
        "end_time": "12:00",
        "appointment_duration": 30,
        "consultation_modes": ["online", "in-person"],
        "notes": "Morning OPD"
    })
    assert r1["success"] is True
    assert r1["availability"]["appointment_duration"] == 30

    slots_d1 = get_available_slots(TEST_DOC_ID, d1, "online")
    assert slots_d1["available"] is True
    assert len(slots_d1["slots"]) == 6
    assert slots_d1["slots"][0]["start_time"] == "09:00"
    assert slots_d1["slots"][-1]["start_time"] == "11:30"

    # Scenario 2: Doctor adds different hours for d2: 14:00-18:00 (60m -> 4 slots)
    r2 = create_date_availability(TEST_DOC_ID, {
        "availability_date": d2,
        "start_time": "14:00",
        "end_time": "18:00",
        "appointment_duration": 60,
        "consultation_modes": ["online"]
    })
    assert r2["success"] is True
    slots_d2 = get_available_slots(TEST_DOC_ID, d2, "online")
    assert len(slots_d2["slots"]) == 4
    assert slots_d2["slots"][0]["duration_minutes"] == 60

    # Multiple ranges on d4: 10:00-12:00 (30m -> 4 slots) and 17:00-19:00 (45m -> 2 slots)
    r4a = create_date_availability(TEST_DOC_ID, {
        "availability_date": d4_multi,
        "start_time": "10:00",
        "end_time": "12:00",
        "appointment_duration": 30
    })
    r4b = create_date_availability(TEST_DOC_ID, {
        "availability_date": d4_multi,
        "start_time": "17:00",
        "end_time": "19:00",
        "appointment_duration": 45
    })
    assert r4a["success"] is True and r4b["success"] is True
    slots_d4 = get_available_slots(TEST_DOC_ID, d4_multi, "online")
    assert len(slots_d4["slots"]) == 6

    # Scenario 3: d3_unconfigured still has 0 slots
    slots_d3 = get_available_slots(TEST_DOC_ID, d3_unconfigured, "online")
    assert slots_d3["available"] is False
    assert slots_d3["slots"] == []

    # Scenario 4: Patient sees ONLY configured dates
    avail_dates = get_doctor_available_dates(TEST_DOC_ID, mode="online")
    assert d1 in avail_dates["dates"]
    assert d2 in avail_dates["dates"]
    assert d4_multi in avail_dates["dates"]
    assert d3_unconfigured not in avail_dates["dates"]


def test_5_and_6_booking_and_prevent_double_booking():
    d1 = _future_iso(10)

    # Hold and book 09:00-09:30 by Patient A
    hold_res = hold_appointment_slot({
        "doctor_id": TEST_DOC_ID,
        "date": d1,
        "start_time": "09:00",
        "end_time": "09:30",
        "patient_id": "pat-A"
    })
    assert hold_res["success"] is True

    # Scenario 5: Patient A books 09:00-09:30
    book_a = book_appointment_atomic({
        "doctor_id": TEST_DOC_ID,
        "date": d1,
        "time": "09:00 AM - 09:30 AM",
        "start_time": "09:00",
        "end_time": "09:30",
        "type": "online",
        "patient_id": "pat-A",
        "patient_name": "Patient Alpha",
        "patient_email": "alpha@healvia.org",
        "hold_id": hold_res["hold_id"]
    })
    assert book_a["success"] is True

    # Slot 09:00 is no longer in available slots
    slots_after = get_available_slots(TEST_DOC_ID, d1, "online")
    assert all(s["start_time"] != "09:00" for s in slots_after["slots"])

    # Scenario 6: Patient B cannot book 09:00-09:30
    book_b = book_appointment_atomic({
        "doctor_id": TEST_DOC_ID,
        "date": d1,
        "time": "09:00 AM - 09:30 AM",
        "start_time": "09:00",
        "end_time": "09:30",
        "type": "online",
        "patient_id": "pat-B",
        "patient_name": "Patient Beta",
        "patient_email": "beta@healvia.org"
    })
    assert book_b["success"] is False
    assert book_b.get("conflict") is True


def test_7_and_10_edit_delete_availability_protects_confirmed_appointments():
    d1 = _future_iso(10)
    cal = get_doctor_calendar_data(TEST_DOC_ID, d1, d1)
    avail_id = cal["availabilities"][0]["id"]

    # Scenario 10a: Deleting availability with confirmed 09:00 appointment is BLOCKED
    del_res = delete_date_availability(TEST_DOC_ID, avail_id)
    assert del_res["success"] is False
    assert del_res.get("conflict") is True
    assert len(del_res["affected_appointments"]) == 1

    # Scenario 7a: Shrinking availability to 10:00-12:00 (excluding 09:00 booking) without notify is BLOCKED
    upd_conflict = update_date_availability(TEST_DOC_ID, avail_id, {
        "start_time": "10:00",
        "end_time": "12:00",
        "appointment_duration": 30
    })
    assert upd_conflict["success"] is False
    assert upd_conflict.get("conflict") is True

    # Scenario 7b: Expanding availability to 09:00-13:00 (preserving 09:00 booking) SUCCEEDS
    upd_ok = update_date_availability(TEST_DOC_ID, avail_id, {
        "start_time": "09:00",
        "end_time": "13:00",
        "appointment_duration": 30
    })
    assert upd_ok["success"] is True
    assert upd_ok["availability"]["end_time"] == "13:00"


def test_8_and_9_block_date_and_cancelled_appointment():
    d2 = _future_iso(11)
    d1 = _future_iso(10)

    # Scenario 8: Doctor blocks d2 (no confirmed appointments on d2)
    blk = block_date_or_range(TEST_DOC_ID, {
        "date": d2,
        "is_all_day": True,
        "reason": "Conference"
    })
    assert blk["success"] is True

    slots_d2 = get_available_slots(TEST_DOC_ID, d2, "online")
    assert slots_d2["available"] is False
    assert slots_d2["slots"] == []

    avail_dates = get_doctor_available_dates(TEST_DOC_ID, mode="online")
    assert d2 not in avail_dates["dates"]

    # Unblocking restores slots
    unblk = unblock_date_or_range(TEST_DOC_ID, blk["block"]["id"])
    assert unblk["success"] is True
    assert len(get_available_slots(TEST_DOC_ID, d2, "online")["slots"]) == 4

    # Scenario 9: Cancel Patient Alpha's 09:00 appointment on d1 -> frees 09:00 slot
    cal = get_doctor_calendar_data(TEST_DOC_ID, d1, d1)
    apt_id = cal["appointments"][0]["id"]
    cancel_res = cancel_appointment(apt_id, "Patient rescheduled", cancelled_by="patient")
    assert cancel_res["success"] is True

    slots_after_cancel = get_available_slots(TEST_DOC_ID, d1, "online")
    assert any(s["start_time"] == "09:00" for s in slots_after_cancel["slots"])
