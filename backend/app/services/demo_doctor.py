"""
Single Source of Truth for Healvia Designated Demo Doctor Rules.

Retains existing account `doc-sankeerthana` ("Dr. Sankeerthana (Demo)") with an
authoritative ₹1 consultation fee across discovery, profile, booking,
checkout, confirmation, appointments, and receipts.
"""

from datetime import datetime, timedelta, timezone
from typing import Any, Optional

DEMO_DOCTOR_ID = "doc-sankeerthana"
DEMO_DOCTOR_NAME = "Dr. Sankeerthana (Demo)"
DEMO_DOCTOR_LABEL = "Demo Doctor"
DEMO_CONSULTATION_FEE = 1.0


def is_demo_doctor(doc_or_id: Any) -> bool:
    """Returns True iff the doctor object or identifier is the designated demo doctor."""
    if doc_or_id is None:
        return False
    if isinstance(doc_or_id, str):
        return doc_or_id.strip().lower() == DEMO_DOCTOR_ID
    doc_id = (getattr(doc_or_id, "id", None) or "").strip().lower()
    return doc_id == DEMO_DOCTOR_ID


def get_authoritative_doctor_name(doc: Any) -> str:
    """Returns canonical display name ('Dr. Sankeerthana (Demo)' for demo doctor)."""
    if is_demo_doctor(doc):
        return DEMO_DOCTOR_NAME
    return (getattr(doc, "name", None) or "").strip() or "Consulting Physician"


def get_authoritative_consultation_fee(doc: Any, default_fee: float = 800.0) -> float:
    """Returns server-authoritative consultation fee (strictly ₹1.0 for demo doctor)."""
    if is_demo_doctor(doc):
        return DEMO_CONSULTATION_FEE
    raw_fee = getattr(doc, "consultation_fee", None)
    if raw_fee is not None:
        try:
            return float(raw_fee)
        except (TypeError, ValueError):
            pass
    return float(default_fee)


def ensure_demo_doctor_presentation_availability(
    db: Any,
    doctor_id: str = DEMO_DOCTOR_ID,
    days_ahead: int = 14,
) -> int:
    """
    Ensures the designated demo doctor has bookable date-specific sessions for
    today and upcoming days so demo appointment booking works cleanly without
    overwriting any custom dates, leaves, or overrides Dr. Sankeerthana configured.
    Returns count of newly added DoctorDateAvailability rows.
    """
    try:
        from backend.app.db.models import (
            DoctorDateAvailability,
            DoctorLeave,
            DoctorProfile,
            DoctorScheduleOverride,
            DoctorScheduleSettings,
        )
    except ImportError:
        from app.db.models import (
            DoctorDateAvailability,
            DoctorLeave,
            DoctorProfile,
            DoctorScheduleOverride,
            DoctorScheduleSettings,
        )

    doc = db.query(DoctorProfile).filter_by(id=doctor_id).first()
    if not doc:
        return 0

    now_utc = datetime.utcnow()
    ist_today = (datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)).date()

    settings_row = db.query(DoctorScheduleSettings).filter_by(doctor_id=doctor_id).first()
    if not settings_row:
        settings_row = DoctorScheduleSettings(
            doctor_id=doctor_id,
            timezone="Asia/Kolkata",
            default_duration_minutes=30,
            buffer_minutes=0,
            minimum_notice_minutes=0,
            maximum_advance_days=365,
            maximum_appointments_per_day=30,
            same_day_booking_enabled=True,
            created_at=now_utc,
            updated_at=now_utc,
        )
        db.add(settings_row)
    else:
        settings_row.same_day_booking_enabled = True
        settings_row.minimum_notice_minutes = 0
        settings_row.maximum_advance_days = max(int(settings_row.maximum_advance_days or 30), 365)
        settings_row.maximum_appointments_per_day = max(int(settings_row.maximum_appointments_per_day or 20), 30)
        settings_row.updated_at = now_utc

    added_count = 0
    for offset in range(max(1, int(days_ahead))):
        target_str = (ist_today + timedelta(days=offset)).strftime("%Y-%m-%d")

        # Never overwrite dates where Dr. Sankeerthana already configured availability, leave, or override
        existing_date = (
            db.query(DoctorDateAvailability)
            .filter(
                DoctorDateAvailability.doctor_id == doctor_id,
                DoctorDateAvailability.availability_date == target_str,
            )
            .first()
        )
        if existing_date:
            continue

        leave_exists = (
            db.query(DoctorLeave)
            .filter(
                DoctorLeave.doctor_id == doctor_id,
                DoctorLeave.status == "active",
                DoctorLeave.start_date <= target_str,
                DoctorLeave.end_date >= target_str,
            )
            .first()
        )
        if leave_exists:
            continue

        override_exists = (
            db.query(DoctorScheduleOverride)
            .filter_by(doctor_id=doctor_id, date=target_str)
            .first()
        )
        if override_exists:
            continue

        db.add(
            DoctorDateAvailability(
                doctor_id=doctor_id,
                availability_date=target_str,
                start_time="09:00",
                end_time="13:00",
                appointment_duration=30,
                buffer_duration=0,
                availability_status="available",
                consultation_modes=["online", "in-person"],
                notes="Morning Demo Consultation Session",
                created_at=now_utc,
                updated_at=now_utc,
            )
        )
        db.add(
            DoctorDateAvailability(
                doctor_id=doctor_id,
                availability_date=target_str,
                start_time="14:00",
                end_time="21:00",
                appointment_duration=30,
                buffer_duration=0,
                availability_status="available",
                consultation_modes=["online", "in-person"],
                notes="Afternoon & Evening Demo Consultation Session",
                created_at=now_utc,
                updated_at=now_utc,
            )
        )
        added_count += 2

    db.flush()
    return added_count
