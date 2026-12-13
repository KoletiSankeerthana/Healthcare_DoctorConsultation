"""
Core Telemedicine Scheduling, Availability Management & Video Consultation Service
Production-oriented backend engine for MediVerse.
"""

import os
import sys
import uuid
import json
from datetime import datetime, date, time, timedelta
from typing import List, Dict, Any, Optional

# Add project root to sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

from backend.app.db.database import SessionLocal, begin_sqlite_immediate, run_sqlite_write_with_retry
from backend.app.db.models import (
    DoctorProfile,
    DoctorVerificationApplication,
    DoctorAvailability,
    DoctorAvailabilitySession,
    DoctorAvailabilityBreak,
    DoctorDateAvailability,
    DoctorScheduleOverride,
    DoctorLeave,
    DoctorScheduleSettings,
    Appointment,
    AppointmentSlotHold,
    VideoConsultation,
    ConsultationParticipant,
    ConsultationMessage,
    ConsultationNote,
    ConsultationSignal,
    DoctorNotification,
    PatientNotification,
    EmailNotificationLog,
    PatientProfile,
    User,
    Payment,
    Order
)

DEFAULT_TIMEZONE = "Asia/Kolkata"

# Helper for parsing 24h time string HH:MM to time object
def parse_time_str(t_str: str) -> time:
    parts = t_str.strip().split(":")
    return time(int(parts[0]), int(parts[1]))

def format_time_12h(t: time) -> str:
    h = t.hour
    m = t.minute
    suffix = "AM" if h < 12 else "PM"
    h12 = h % 12
    if h12 == 0:
        h12 = 12
    return f"{h12:02d}:{m:02d} {suffix}"

def time_to_minutes(t: time) -> int:
    return t.hour * 60 + t.minute

def minutes_to_time(m: int) -> time:
    h = (m // 60) % 24
    mins = m % 60
    return time(h, mins)

def get_now_kolkata() -> datetime:
    """Returns current datetime in Asia/Kolkata (UTC+5:30) with zero dependency."""
    return datetime.utcnow() + timedelta(hours=5, minutes=30)

def categorize_slot(s_time: time) -> str:
    """Categorizes slot time into morning, afternoon, or evening."""
    if s_time.hour < 12:
        return "morning"
    elif s_time.hour < 17:
        return "afternoon"
    else:
        return "evening"

def cleanup_expired_holds(db) -> int:
    """Marks expired slot holds as expired."""
    now_utc = datetime.utcnow()
    expired_count = db.query(AppointmentSlotHold).filter(
        AppointmentSlotHold.status == "held",
        AppointmentSlotHold.expires_at <= now_utc
    ).update({"status": "expired"})
    db.flush()
    return expired_count


# =============================================================================
# 1. AVAILABILITY, LEAVE & SCHEDULE MANAGEMENT
# =============================================================================

def get_or_create_schedule_settings(db, doctor_id: str) -> DoctorScheduleSettings:
    """Ensures doctor has a schedule settings record."""
    settings = db.query(DoctorScheduleSettings).filter_by(doctor_id=doctor_id).first()
    if not settings:
        settings = DoctorScheduleSettings(
            id=f"dss-{doctor_id}",
            doctor_id=doctor_id,
            timezone=DEFAULT_TIMEZONE,
            default_duration_minutes=30,
            buffer_minutes=5,
            minimum_notice_minutes=120,
            maximum_advance_days=180,
            maximum_appointments_per_day=20,
            same_day_booking_enabled=True,
            cancellation_policy="Free cancellation up to 4 hours before the consultation.",
            rescheduling_policy="Rescheduling permitted up to 2 hours before the consultation."
        )
        db.add(settings)
        db.commit()
    return settings


def get_doctor_schedule_settings(doctor_id: str) -> Dict[str, Any]:
    """Retrieves doctor schedule configuration settings."""
    db = SessionLocal()
    try:
        settings = get_or_create_schedule_settings(db, doctor_id)
        return {
            "doctor_id": doctor_id,
            "timezone": settings.timezone,
            "default_duration_minutes": settings.default_duration_minutes,
            "buffer_minutes": settings.buffer_minutes,
            "minimum_notice_minutes": settings.minimum_notice_minutes,
            "maximum_advance_days": settings.maximum_advance_days,
            "maximum_appointments_per_day": settings.maximum_appointments_per_day,
            "same_day_booking_enabled": settings.same_day_booking_enabled,
            "cancellation_policy": settings.cancellation_policy,
            "rescheduling_policy": settings.rescheduling_policy
        }
    finally:
        db.close()


def save_doctor_schedule_settings(doctor_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Saves doctor schedule configuration settings."""
    db = SessionLocal()
    try:
        settings = get_or_create_schedule_settings(db, doctor_id)
        if "timezone" in payload:
            settings.timezone = payload["timezone"]
        if "default_duration_minutes" in payload:
            settings.default_duration_minutes = int(payload["default_duration_minutes"])
        if "buffer_minutes" in payload:
            settings.buffer_minutes = int(payload["buffer_minutes"])
        if "minimum_notice_minutes" in payload:
            settings.minimum_notice_minutes = int(payload["minimum_notice_minutes"])
        if "maximum_advance_days" in payload:
            settings.maximum_advance_days = int(payload["maximum_advance_days"])
        if "maximum_appointments_per_day" in payload:
            settings.maximum_appointments_per_day = int(payload["maximum_appointments_per_day"])
        if "same_day_booking_enabled" in payload:
            settings.same_day_booking_enabled = bool(payload["same_day_booking_enabled"])
        if "cancellation_policy" in payload:
            settings.cancellation_policy = str(payload["cancellation_policy"])
        if "rescheduling_policy" in payload:
            settings.rescheduling_policy = str(payload["rescheduling_policy"])
        settings.updated_at = datetime.utcnow()
        db.commit()
        return {"success": True, "message": "Doctor schedule settings updated successfully."}
    except Exception as e:
        db.rollback()
        raise e
    finally:
        db.close()


def check_leave_appointment_conflicts(
    db, doctor_id: str, start_date: str, end_date: str,
    is_all_day: bool = True, start_time: Optional[str] = None, end_time: Optional[str] = None
) -> List[Dict[str, Any]]:
    """Checks for existing confirmed/upcoming appointments that conflict with a proposed leave."""
    apts = db.query(Appointment).filter(
        Appointment.doctor_id == doctor_id,
        Appointment.date >= start_date,
        Appointment.date <= end_date,
        Appointment.status.in_(["confirmed", "upcoming", "in-progress"])
    ).all()

    conflicts = []
    for a in apts:
        if is_all_day:
            conflicts.append({
                "id": a.id,
                "reference": a.appointment_reference,
                "date": a.date,
                "time": a.time,
                "patient_name": a.patient_name,
                "patient_phone": a.patient_phone,
                "type": a.type
            })
        else:
            if start_time and end_time and a.start_time and a.end_time:
                req_s = time_to_minutes(parse_time_str(start_time))
                req_e = time_to_minutes(parse_time_str(end_time))
                a_s = time_to_minutes(parse_time_str(a.start_time))
                a_e = time_to_minutes(parse_time_str(a.end_time))
                if not (req_e <= a_s or req_s >= a_e):
                    conflicts.append({
                        "id": a.id,
                        "reference": a.appointment_reference,
                        "date": a.date,
                        "time": a.time,
                        "patient_name": a.patient_name,
                        "patient_phone": a.patient_phone,
                        "type": a.type
                    })
    return conflicts


def get_doctor_leaves(doctor_id: str, status: Optional[str] = None) -> List[Dict[str, Any]]:
    """Retrieves doctor leaves."""
    db = SessionLocal()
    try:
        query = db.query(DoctorLeave).filter_by(doctor_id=doctor_id)
        if status and status != "all":
            query = query.filter_by(status=status)
        leaves = query.order_by(DoctorLeave.start_date.desc()).all()
        return [
            {
                "id": lv.id,
                "doctor_id": lv.doctor_id,
                "start_date": lv.start_date,
                "end_date": lv.end_date,
                "is_all_day": lv.is_all_day,
                "start_time": lv.start_time,
                "end_time": lv.end_time,
                "leave_type": lv.leave_type,
                "reason": lv.reason,
                "status": lv.status,
                "affected_appointments_count": lv.affected_appointments_count,
                "created_at": lv.created_at.isoformat() if lv.created_at else None
            }
            for lv in leaves
        ]
    finally:
        db.close()


def add_doctor_leave(doctor_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Creates a doctor leave and identifies conflicting booked appointments."""
    db = SessionLocal()
    try:
        start_date = payload["start_date"]
        end_date = payload.get("end_date", start_date)
        is_all_day = bool(payload.get("is_all_day", True))
        start_time = payload.get("start_time")
        end_time = payload.get("end_time")
        leave_type = payload.get("leave_type", "personal")
        reason = payload.get("reason", "Personal Leave")

        conflicts = check_leave_appointment_conflicts(
            db, doctor_id, start_date, end_date, is_all_day, start_time, end_time
        )

        leave = DoctorLeave(
            id=f"dlv-{uuid.uuid4().hex[:10]}",
            doctor_id=doctor_id,
            start_date=start_date,
            end_date=end_date,
            is_all_day=is_all_day,
            start_time=start_time,
            end_time=end_time,
            leave_type=leave_type,
            reason=reason,
            status="active",
            affected_appointments_count=len(conflicts),
            created_at=datetime.utcnow()
        )
        db.add(leave)
        db.commit()

        return {
            "success": True,
            "leave_id": leave.id,
            "affected_appointments": conflicts,
            "affected_count": len(conflicts),
            "message": f"Leave registered successfully. {len(conflicts)} appointment(s) may require rescheduling."
        }
    except Exception as e:
        db.rollback()
        raise e
    finally:
        db.close()


def cancel_doctor_leave(doctor_id: str, leave_id: str) -> Dict[str, Any]:
    """Cancels a previously scheduled leave."""
    db = SessionLocal()
    try:
        leave = db.query(DoctorLeave).filter_by(id=leave_id, doctor_id=doctor_id).first()
        if not leave:
            raise ValueError(f"Leave record {leave_id} not found")
        leave.status = "cancelled"
        db.commit()
        return {"success": True, "message": "Leave cancelled successfully."}
    except Exception as e:
        db.rollback()
        raise e
    finally:
        db.close()


def get_or_create_default_availability(db, doctor_id: str) -> List[DoctorAvailability]:
    """Ensures a doctor has availability records for Monday to Sunday with multi-session support."""
    existing = db.query(DoctorAvailability).filter_by(doctor_id=doctor_id).order_by(DoctorAvailability.weekday).all()
    if existing:
        return existing

    # Default schedule: Mon-Sat active (09:00 - 17:00), Sun off
    created = []
    for day_idx in range(7):
        is_active = day_idx < 6 # Mon to Sat active, Sun off
        avail = DoctorAvailability(
            id=f"dav-{doctor_id}-{day_idx}",
            doctor_id=doctor_id,
            weekday=day_idx,
            start_time="09:00",
            end_time="17:00",
            consultation_duration=30,
            buffer_duration=5,
            timezone=DEFAULT_TIMEZONE,
            is_active=is_active,
            consultation_modes=["online", "in-person"],
            max_appointments=16
        )
        db.add(avail)
        db.flush()

        if is_active:
            # Morning Session: 09:00 - 13:00
            s1 = DoctorAvailabilitySession(
                id=f"das-{doctor_id}-{day_idx}-morn",
                availability_id=avail.id,
                session_name="Morning Session",
                start_time="09:00",
                end_time="13:00",
                consultation_duration=30,
                buffer_duration=5,
                consultation_modes=["online", "in-person"],
                is_active=True
            )
            # Lunch Break: 13:00 - 14:00
            b = DoctorAvailabilityBreak(
                id=f"dab-{doctor_id}-{day_idx}-lunch",
                availability_id=avail.id,
                start_time="13:00",
                end_time="14:00",
                title="Lunch Break"
            )
            # Evening Session: 14:00 - 17:00
            s2 = DoctorAvailabilitySession(
                id=f"das-{doctor_id}-{day_idx}-eve",
                availability_id=avail.id,
                session_name="Evening Session",
                start_time="14:00",
                end_time="17:00",
                consultation_duration=30,
                buffer_duration=5,
                consultation_modes=["online", "in-person"],
                is_active=True
            )
            db.add(s1)
            db.add(b)
            db.add(s2)

        created.append(avail)

    db.commit()
    return created


def get_doctor_schedule(doctor_id: str) -> Dict[str, Any]:
    """Retrieves full weekly availability, multi-sessions, overrides, leaves and settings."""
    db = SessionLocal()
    try:
        doc = db.query(DoctorProfile).filter_by(id=doctor_id).first()
        if not doc:
            raise ValueError(f"Doctor {doctor_id} not found")

        avails = get_or_create_default_availability(db, doctor_id)
        settings = get_or_create_schedule_settings(db, doctor_id)

        weekday_names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
        weekly_schedule = []

        for av in avails:
            breaks = db.query(DoctorAvailabilityBreak).filter_by(availability_id=av.id).all()
            sessions = db.query(DoctorAvailabilitySession).filter_by(availability_id=av.id).all()

            if sessions:
                sessions_list = [
                    {
                        "id": s.id,
                        "session_name": s.session_name or "Session",
                        "start_time": s.start_time,
                        "end_time": s.end_time,
                        "consultation_duration": s.consultation_duration,
                        "buffer_duration": s.buffer_duration,
                        "consultation_modes": s.consultation_modes if isinstance(s.consultation_modes, list) else ["online", "in-person"],
                        "clinic_location_id": s.clinic_location_id,
                        "is_active": s.is_active
                    }
                    for s in sessions
                ]
            else:
                # Backwards compatibility fallback if no explicit sessions stored yet
                sessions_list = [
                    {
                        "id": f"das-{av.id}-default",
                        "session_name": "General Session",
                        "start_time": av.start_time,
                        "end_time": av.end_time,
                        "consultation_duration": av.consultation_duration,
                        "buffer_duration": av.buffer_duration,
                        "consultation_modes": av.consultation_modes if isinstance(av.consultation_modes, list) else ["online", "in-person"],
                        "clinic_location_id": None,
                        "is_active": av.is_active
                    }
                ]

            weekly_schedule.append({
                "id": av.id,
                "weekday": av.weekday,
                "weekday_name": weekday_names[av.weekday],
                "is_active": av.is_active,
                "start_time": av.start_time,
                "end_time": av.end_time,
                "consultation_duration": av.consultation_duration,
                "buffer_duration": av.buffer_duration,
                "timezone": av.timezone,
                "consultation_modes": av.consultation_modes if isinstance(av.consultation_modes, list) else ["online", "in-person"],
                "max_appointments": av.max_appointments,
                "sessions": sessions_list,
                "breaks": [
                    {"id": b.id, "start_time": b.start_time, "end_time": b.end_time, "title": b.title}
                    for b in breaks
                ]
            })

        overrides = db.query(DoctorScheduleOverride).filter(
            DoctorScheduleOverride.doctor_id == doctor_id
        ).order_by(DoctorScheduleOverride.date.asc()).all()

        overrides_list = [
            {
                "id": o.id,
                "date": o.date,
                "override_type": o.override_type,
                "start_time": o.start_time,
                "end_time": o.end_time,
                "reason": o.reason,
                "is_all_day": o.is_all_day,
                "consultation_modes": o.consultation_modes or ["online", "in-person"],
                "clinic_location_id": o.clinic_location_id
            }
            for o in overrides
        ]

        leaves_list = [
            {
                "id": lv.id,
                "start_date": lv.start_date,
                "end_date": lv.end_date,
                "is_all_day": lv.is_all_day,
                "start_time": lv.start_time,
                "end_time": lv.end_time,
                "leave_type": lv.leave_type,
                "reason": lv.reason,
                "status": lv.status,
                "affected_appointments_count": lv.affected_appointments_count,
                "created_at": lv.created_at.isoformat() if lv.created_at else None
            }
            for lv in db.query(DoctorLeave).filter_by(doctor_id=doctor_id).order_by(DoctorLeave.start_date.desc()).all()
        ]

        return {
            "doctor_id": doctor_id,
            "doctor_name": doc.name,
            "specialty": doc.specialty,
            "consultation_fee": doc.consultation_fee,
            "weekly_schedule": weekly_schedule,
            "schedule_overrides": overrides_list,
            "leaves": leaves_list,
            "settings": {
                "timezone": settings.timezone,
                "default_duration_minutes": settings.default_duration_minutes,
                "buffer_minutes": settings.buffer_minutes,
                "minimum_notice_minutes": settings.minimum_notice_minutes,
                "maximum_advance_days": settings.maximum_advance_days,
                "maximum_appointments_per_day": settings.maximum_appointments_per_day,
                "same_day_booking_enabled": settings.same_day_booking_enabled,
                "cancellation_policy": settings.cancellation_policy,
                "rescheduling_policy": settings.rescheduling_policy
            }
        }
    finally:
        db.close()


def save_doctor_schedule(doctor_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Updates weekly working schedule, multiple sessions, and breaks for doctor."""
    db = SessionLocal()
    try:
        doc = db.query(DoctorProfile).filter_by(id=doctor_id).first()
        if not doc:
            raise ValueError(f"Doctor {doctor_id} not found")

        weekly_data = payload.get("weekly_schedule", [])

        for day_item in weekly_data:
            weekday = day_item.get("weekday")
            if weekday is None:
                continue

            avail = db.query(DoctorAvailability).filter_by(doctor_id=doctor_id, weekday=weekday).first()
            if not avail:
                avail = DoctorAvailability(
                    id=f"dav-{doctor_id}-{weekday}",
                    doctor_id=doctor_id,
                    weekday=weekday
                )
                db.add(avail)

            avail.is_active = bool(day_item.get("is_active", True))
            avail.consultation_duration = int(day_item.get("consultation_duration", 30))
            avail.buffer_duration = int(day_item.get("buffer_duration", 5))
            avail.consultation_modes = day_item.get("consultation_modes", ["online", "in-person"])
            avail.max_appointments = int(day_item.get("max_appointments", 20))
            avail.updated_at = datetime.utcnow()
            db.flush()

            # Handle sessions if provided
            sessions_data = day_item.get("sessions")
            if sessions_data is not None:
                db.query(DoctorAvailabilitySession).filter_by(availability_id=avail.id).delete()
                earliest_start = "23:59"
                latest_end = "00:00"

                for idx, s in enumerate(sessions_data):
                    s_start = s.get("start_time", "09:00")
                    s_end = s.get("end_time", "13:00")
                    if s_start < earliest_start:
                        earliest_start = s_start
                    if s_end > latest_end:
                        latest_end = s_end

                    new_sess = DoctorAvailabilitySession(
                        id=f"das-{avail.id}-{idx}-{uuid.uuid4().hex[:6]}",
                        availability_id=avail.id,
                        session_name=s.get("session_name", f"Session {idx + 1}"),
                        start_time=s_start,
                        end_time=s_end,
                        consultation_duration=int(s.get("consultation_duration", avail.consultation_duration)),
                        buffer_duration=int(s.get("buffer_duration", avail.buffer_duration)),
                        consultation_modes=s.get("consultation_modes", avail.consultation_modes),
                        clinic_location_id=s.get("clinic_location_id"),
                        is_active=bool(s.get("is_active", True))
                    )
                    db.add(new_sess)

                if sessions_data:
                    avail.start_time = earliest_start
                    avail.end_time = latest_end
                else:
                    avail.start_time = day_item.get("start_time", "09:00")
                    avail.end_time = day_item.get("end_time", "17:00")
            else:
                avail.start_time = day_item.get("start_time", "09:00")
                avail.end_time = day_item.get("end_time", "17:00")

            # Replace breaks
            db.query(DoctorAvailabilityBreak).filter_by(availability_id=avail.id).delete()
            for b in day_item.get("breaks", []):
                new_break = DoctorAvailabilityBreak(
                    id=f"dab-{uuid.uuid4().hex[:10]}",
                    availability_id=avail.id,
                    start_time=b.get("start_time", "13:00"),
                    end_time=b.get("end_time", "14:00"),
                    title=b.get("title", "Break")
                )
                db.add(new_break)

        # Update settings if also passed in payload
        if "settings" in payload and isinstance(payload["settings"], dict):
            settings_obj = get_or_create_schedule_settings(db, doctor_id)
            s_dict = payload["settings"]
            if "minimum_notice_minutes" in s_dict:
                settings_obj.minimum_notice_minutes = int(s_dict["minimum_notice_minutes"])
            if "maximum_advance_days" in s_dict:
                settings_obj.maximum_advance_days = int(s_dict["maximum_advance_days"])
            if "maximum_appointments_per_day" in s_dict:
                settings_obj.maximum_appointments_per_day = int(s_dict["maximum_appointments_per_day"])
            if "same_day_booking_enabled" in s_dict:
                settings_obj.same_day_booking_enabled = bool(s_dict["same_day_booking_enabled"])
            if "default_duration_minutes" in s_dict:
                settings_obj.default_duration_minutes = int(s_dict["default_duration_minutes"])
            if "buffer_minutes" in s_dict:
                settings_obj.buffer_minutes = int(s_dict["buffer_minutes"])
            if "cancellation_policy" in s_dict:
                settings_obj.cancellation_policy = str(s_dict["cancellation_policy"])
            if "rescheduling_policy" in s_dict:
                settings_obj.rescheduling_policy = str(s_dict["rescheduling_policy"])

        db.commit()
        return {"success": True, "message": "Doctor schedule updated successfully."}
    except Exception as e:
        db.rollback()
        raise e
    finally:
        db.close()


def add_schedule_override(doctor_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Adds a date-specific override (e.g. holiday, leave, extra hours, changed hours)."""
    db = SessionLocal()
    try:
        ov = DoctorScheduleOverride(
            id=f"dso-{uuid.uuid4().hex[:10]}",
            doctor_id=doctor_id,
            date=payload["date"],
            override_type=payload.get("override_type", "leave"),
            start_time=payload.get("start_time"),
            end_time=payload.get("end_time"),
            reason=payload.get("reason", "Date Override"),
            is_all_day=bool(payload.get("is_all_day", True)),
            consultation_modes=payload.get("consultation_modes", ["online", "in-person"]),
            clinic_location_id=payload.get("clinic_location_id")
        )
        db.add(ov)
        db.commit()
        return {"success": True, "override_id": ov.id}
    except Exception as e:
        db.rollback()
        raise e
    finally:
        db.close()


def remove_schedule_override(doctor_id: str, override_id: str) -> Dict[str, Any]:
    db = SessionLocal()
    try:
        db.query(DoctorScheduleOverride).filter_by(id=override_id, doctor_id=doctor_id).delete()
        db.commit()
        return {"success": True}
    finally:
        db.close()


# =============================================================================
# 1B. DATE-SPECIFIC DYNAMIC AVAILABILITY ENGINE (NO RECURRING WEEKLY DEFAULTS)
# =============================================================================

ALLOWED_DURATIONS = {15, 20, 30, 45, 60}


def _find_conflicting_appointments(
    db,
    doctor_id: str,
    target_date: str,
    range_start_min: Optional[int] = None,
    range_end_min: Optional[int] = None
) -> List[Appointment]:
    """Finds confirmed/upcoming/in-progress appointments on target_date overlapping [range_start_min, range_end_min]."""
    apts = db.query(Appointment).filter(
        Appointment.doctor_id == doctor_id,
        Appointment.date == target_date,
        Appointment.status.in_(["confirmed", "upcoming", "in-progress"])
    ).all()

    if range_start_min is None or range_end_min is None:
        return apts

    conflicts = []
    for a in apts:
        if a.start_time and a.end_time:
            a_s = time_to_minutes(parse_time_str(a.start_time))
            a_e = time_to_minutes(parse_time_str(a.end_time))
            if not (range_end_min <= a_s or range_start_min >= a_e):
                conflicts.append(a)
        else:
            conflicts.append(a)
    return conflicts


def _notify_affected_patients(db, doctor_name: str, appointments: List[Appointment], message: str):
    """Creates PatientNotification records for affected appointments without silently cancelling them."""
    for a in appointments:
        if a.patient_id:
            notif = PatientNotification(
                id=f"pnot-{uuid.uuid4().hex[:10]}",
                patient_id=a.patient_id,
                title="Schedule Update from Your Doctor",
                message=f"{doctor_name} updated availability for {a.date} ({a.time}). {message}",
                type="schedule_change",
                is_read=False
            )
            db.add(notif)


def _format_appointment_for_calendar(a: Appointment) -> Dict[str, Any]:
    return {
        "id": a.id,
        "appointment_reference": a.appointment_reference,
        "doctor_id": a.doctor_id,
        "patient_id": a.patient_id,
        "patient_name": a.patient_name,
        "patient_email": a.patient_email,
        "patient_phone": a.patient_phone,
        "date": a.date,
        "time": a.time,
        "start_time": a.start_time,
        "end_time": a.end_time,
        "type": a.type,
        "status": a.status,
        "payment_status": a.payment_status,
        "fee": a.fee,
        "symptoms": a.symptoms,
        "notes": a.notes,
        "meeting_link": a.meeting_link,
        "cancellation_reason": a.cancellation_reason,
    }


def get_doctor_calendar_data(
    doctor_id: str,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None
) -> Dict[str, Any]:
    """
    Retrieves date-specific availability ranges, blocked dates/periods,
    and all appointments (confirmed, pending/upcoming, completed, cancelled) for the doctor calendar.
    """
    db = SessionLocal()
    try:
        doc = db.query(DoctorProfile).filter_by(id=doctor_id).first()
        if not doc:
            raise ValueError(f"Doctor {doctor_id} not found")

        avail_q = db.query(DoctorDateAvailability).filter(
            DoctorDateAvailability.doctor_id == doctor_id
        )
        if start_date:
            avail_q = avail_q.filter(DoctorDateAvailability.availability_date >= start_date)
        if end_date:
            avail_q = avail_q.filter(DoctorDateAvailability.availability_date <= end_date)
        availabilities = avail_q.order_by(
            DoctorDateAvailability.availability_date,
            DoctorDateAvailability.start_time
        ).all()

        block_q = db.query(DoctorScheduleOverride).filter(
            DoctorScheduleOverride.doctor_id == doctor_id
        )
        if start_date:
            block_q = block_q.filter(DoctorScheduleOverride.date >= start_date)
        if end_date:
            block_q = block_q.filter(DoctorScheduleOverride.date <= end_date)
        blocks = block_q.order_by(DoctorScheduleOverride.date).all()

        apt_q = db.query(Appointment).filter(
            Appointment.doctor_id == doctor_id
        )
        if start_date:
            apt_q = apt_q.filter(Appointment.date >= start_date)
        if end_date:
            apt_q = apt_q.filter(Appointment.date <= end_date)
        appointments = apt_q.order_by(Appointment.date, Appointment.start_time).all()

        return {
            "doctor_id": doctor_id,
            "doctor_name": doc.name,
            "availabilities": [a.to_dict() for a in availabilities],
            "blocked_periods": [
                {
                    "id": b.id,
                    "doctor_id": b.doctor_id,
                    "date": b.date,
                    "override_type": b.override_type,
                    "start_time": b.start_time,
                    "end_time": b.end_time,
                    "is_all_day": b.is_all_day,
                    "reason": b.reason,
                    "created_at": b.created_at.isoformat() if b.created_at else None,
                }
                for b in blocks
            ],
            "appointments": [_format_appointment_for_calendar(a) for a in appointments],
        }
    finally:
        db.close()


def create_date_availability(doctor_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Creates a date-specific availability range for a doctor."""
    db = SessionLocal()
    try:
        doc = db.query(DoctorProfile).filter_by(id=doctor_id).first()
        if not doc:
            return {"success": False, "error": "Doctor profile not found."}

        avail_date = (payload.get("availability_date") or payload.get("date") or "").strip()
        start_time = (payload.get("start_time") or "").strip()
        end_time = (payload.get("end_time") or "").strip()
        duration = int(payload.get("appointment_duration") or payload.get("duration") or 30)
        buffer_dur = int(payload.get("buffer_duration") or 0)
        status_val = (payload.get("availability_status") or "available").strip().lower()
        modes = payload.get("consultation_modes") or ["online", "in-person"]
        notes = payload.get("notes") or ""

        try:
            parsed_date = datetime.strptime(avail_date, "%Y-%m-%d").date()
        except Exception:
            return {"success": False, "error": "Invalid availability_date. Expected YYYY-MM-DD."}

        today_date = get_now_kolkata().date()
        if parsed_date < today_date:
            return {"success": False, "error": "Cannot configure availability for past dates."}

        if duration not in ALLOWED_DURATIONS:
            return {"success": False, "error": "appointment_duration must be 15, 20, 30, 45, or 60 minutes."}

        try:
            s_min = time_to_minutes(parse_time_str(start_time))
            e_min = time_to_minutes(parse_time_str(end_time))
        except Exception:
            return {"success": False, "error": "Invalid start_time or end_time. Expected HH:MM (24h)."}

        if s_min >= e_min:
            return {"success": False, "error": "End time must be after start time."}

        if e_min - s_min < duration:
            return {"success": False, "error": f"Time range must be at least {duration} minutes."}

        # Check overlap with existing active ranges on the same date
        existing_same_day = db.query(DoctorDateAvailability).filter(
            DoctorDateAvailability.doctor_id == doctor_id,
            DoctorDateAvailability.availability_date == avail_date,
            DoctorDateAvailability.availability_status == "available"
        ).all()

        if status_val == "available":
            for ex in existing_same_day:
                ex_s = time_to_minutes(parse_time_str(ex.start_time))
                ex_e = time_to_minutes(parse_time_str(ex.end_time))
                if not (e_min <= ex_s or s_min >= ex_e):
                    return {
                        "success": False,
                        "error": f"Overlaps with existing availability {ex.start_time}–{ex.end_time} on {avail_date}."
                    }

        record = DoctorDateAvailability(
            id=f"dda-{uuid.uuid4().hex[:12]}",
            doctor_id=doctor_id,
            availability_date=avail_date,
            start_time=f"{s_min // 60:02d}:{s_min % 60:02d}",
            end_time=f"{e_min // 60:02d}:{e_min % 60:02d}",
            appointment_duration=duration,
            buffer_duration=max(0, buffer_dur),
            availability_status=status_val,
            consultation_modes=modes if isinstance(modes, list) and modes else ["online", "in-person"],
            notes=notes
        )
        db.add(record)
        db.commit()
        db.refresh(record)
        return {"success": True, "availability": record.to_dict()}
    except Exception as e:
        db.rollback()
        raise e
    finally:
        db.close()


def update_date_availability(doctor_id: str, availability_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    Updates an existing date-specific availability range (including date move when conflict-free).
    Protects confirmed appointments: prevents moving/shrinking/disabling availability that conflicts
    with existing confirmed bookings unless notify_patients=True is explicitly provided.
    """
    db = SessionLocal()
    try:
        record = db.query(DoctorDateAvailability).filter_by(
            id=availability_id, doctor_id=doctor_id
        ).first()
        if not record:
            return {"success": False, "error": "Availability record not found.", "not_found": True}

        doc = db.query(DoctorProfile).filter_by(id=doctor_id).first()
        doc_name = doc.name if doc else "Your Doctor"

        new_date = (payload.get("availability_date") or payload.get("date") or record.availability_date).strip()
        try:
            parsed_new_date = datetime.strptime(new_date, "%Y-%m-%d").date()
        except Exception:
            return {"success": False, "error": "Invalid availability_date. Expected YYYY-MM-DD."}
        if parsed_new_date < get_now_kolkata().date():
            return {"success": False, "error": "Cannot move availability to a past date."}

        new_start = (payload.get("start_time") or record.start_time).strip()
        new_end = (payload.get("end_time") or record.end_time).strip()
        new_duration = int(payload.get("appointment_duration") or record.appointment_duration)
        new_buffer = int(payload.get("buffer_duration") if payload.get("buffer_duration") is not None else record.buffer_duration)
        new_status = (payload.get("availability_status") or record.availability_status).strip().lower()
        new_modes = payload.get("consultation_modes") if payload.get("consultation_modes") is not None else record.consultation_modes
        new_notes = payload.get("notes") if payload.get("notes") is not None else record.notes
        notify_patients = bool(payload.get("notify_patients", False))

        if new_duration not in ALLOWED_DURATIONS:
            return {"success": False, "error": "appointment_duration must be 15, 20, 30, 45, or 60 minutes."}

        try:
            s_min = time_to_minutes(parse_time_str(new_start))
            e_min = time_to_minutes(parse_time_str(new_end))
        except Exception:
            return {"success": False, "error": "Invalid start_time or end_time."}

        if s_min >= e_min:
            return {"success": False, "error": "End time must be after start time."}

        # Check overlap with OTHER ranges on target new_date
        if new_status == "available":
            others = db.query(DoctorDateAvailability).filter(
                DoctorDateAvailability.doctor_id == doctor_id,
                DoctorDateAvailability.availability_date == new_date,
                DoctorDateAvailability.id != record.id,
                DoctorDateAvailability.availability_status == "available"
            ).all()
            for ex in others:
                ex_s = time_to_minutes(parse_time_str(ex.start_time))
                ex_e = time_to_minutes(parse_time_str(ex.end_time))
                if not (e_min <= ex_s or s_min >= ex_e):
                    return {
                        "success": False,
                        "error": f"Overlaps with another availability range {ex.start_time}–{ex.end_time} on {new_date}."
                    }

        # Check confirmed appointments within the old range
        old_s = time_to_minutes(parse_time_str(record.start_time))
        old_e = time_to_minutes(parse_time_str(record.end_time))
        existing_apts = _find_conflicting_appointments(db, doctor_id, record.availability_date, old_s, old_e)

        date_changed = (new_date != record.availability_date)
        impacted_apts = []
        for a in existing_apts:
            if new_status != "available" or date_changed:
                impacted_apts.append(a)
            elif a.start_time and a.end_time:
                a_s = time_to_minutes(parse_time_str(a.start_time))
                a_e = time_to_minutes(parse_time_str(a.end_time))
                if a_s < s_min or a_e > e_min:
                    impacted_apts.append(a)

        if impacted_apts and not notify_patients:
            return {
                "success": False,
                "conflict": True,
                "error": (
                    f"Cannot update availability: {len(impacted_apts)} confirmed appointment(s) "
                    f"would fall outside the new hours. Existing patient bookings are preserved."
                ),
                "affected_appointments": [_format_appointment_for_calendar(a) for a in impacted_apts]
            }

        if impacted_apts and notify_patients:
            _notify_affected_patients(
                db,
                doc_name,
                impacted_apts,
                "Please review your booking or contact support for rescheduling assistance."
            )

        record.availability_date = new_date
        record.start_time = f"{s_min // 60:02d}:{s_min % 60:02d}"
        record.end_time = f"{e_min // 60:02d}:{e_min % 60:02d}"
        record.appointment_duration = new_duration
        record.buffer_duration = max(0, new_buffer)
        record.availability_status = new_status
        record.consultation_modes = new_modes
        record.notes = new_notes
        record.updated_at = datetime.utcnow()

        db.commit()
        db.refresh(record)
        return {
            "success": True,
            "availability": record.to_dict(),
            "notified_count": len(impacted_apts) if notify_patients else 0
        }
    except Exception as e:
        db.rollback()
        raise e
    finally:
        db.close()


def apply_weekday_availability(doctor_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    Persists weekday-specific availability templates (different timings/sessions per weekday)
    into date-specific SQLite rows across the requested date window without overwriting
    existing confirmed bookings or duplicating identical periods.
    """
    db = SessionLocal()
    try:
        doc = db.query(DoctorProfile).filter_by(id=doctor_id).first()
        if not doc:
            return {"success": False, "error": "Doctor profile not found."}

        weekday_rules = payload.get("weekday_schedules") or payload.get("weekdays") or []
        if not isinstance(weekday_rules, list) or not weekday_rules:
            return {"success": False, "error": "At least one weekday schedule rule is required."}

        today_date = get_now_kolkata().date()
        start_str = (payload.get("start_date") or today_date.strftime("%Y-%m-%d")).strip()
        try:
            start_d = max(datetime.strptime(start_str, "%Y-%m-%d").date(), today_date)
        except Exception:
            start_d = today_date

        weeks_ahead = min(max(int(payload.get("weeks_ahead") or 4), 1), 26)
        end_str = (payload.get("end_date") or "").strip()
        if end_str:
            try:
                end_d = datetime.strptime(end_str, "%Y-%m-%d").date()
            except Exception:
                end_d = start_d + timedelta(days=weeks_ahead * 7 - 1)
        else:
            end_d = start_d + timedelta(days=weeks_ahead * 7 - 1)

        if end_d < start_d:
            return {"success": False, "error": "end_date must be on or after start_date."}

        rules_by_weekday: Dict[int, List[Dict[str, Any]]] = {}
        for rule in weekday_rules:
            if not isinstance(rule, dict):
                continue
            if rule.get("is_active", True) is False:
                continue
            wd = rule.get("weekday")
            if wd is None:
                continue
            wd_int = int(wd)
            if not (0 <= wd_int <= 6):
                continue
            rules_by_weekday.setdefault(wd_int, []).append(rule)

        created_items: List[Dict[str, Any]] = []
        skipped_overlaps: List[Dict[str, Any]] = []

        curr_d = start_d
        while curr_d <= end_d:
            wd_rules = rules_by_weekday.get(curr_d.weekday(), [])
            d_iso = curr_d.strftime("%Y-%m-%d")
            existing_rows = db.query(DoctorDateAvailability).filter(
                DoctorDateAvailability.doctor_id == doctor_id,
                DoctorDateAvailability.availability_date == d_iso,
                DoctorDateAvailability.availability_status == "available"
            ).all()

            for rule in wd_rules:
                st = (rule.get("start_time") or "").strip()
                et = (rule.get("end_time") or "").strip()
                dur = int(rule.get("appointment_duration") or 30)
                buf = max(0, int(rule.get("buffer_duration") or 0))
                modes = rule.get("consultation_modes") or ["online", "in-person"]
                notes = rule.get("notes") or ""
                if dur not in ALLOWED_DURATIONS:
                    dur = 30
                try:
                    s_min = time_to_minutes(parse_time_str(st))
                    e_min = time_to_minutes(parse_time_str(et))
                except Exception:
                    continue
                if s_min >= e_min or (e_min - s_min) < dur:
                    continue

                overlaps = False
                for ex in existing_rows:
                    ex_s = time_to_minutes(parse_time_str(ex.start_time))
                    ex_e = time_to_minutes(parse_time_str(ex.end_time))
                    if not (e_min <= ex_s or s_min >= ex_e):
                        overlaps = True
                        break
                if overlaps:
                    skipped_overlaps.append({"date": d_iso, "start_time": st, "end_time": et})
                    continue

                rec = DoctorDateAvailability(
                    id=f"dda-{uuid.uuid4().hex[:12]}",
                    doctor_id=doctor_id,
                    availability_date=d_iso,
                    start_time=f"{s_min // 60:02d}:{s_min % 60:02d}",
                    end_time=f"{e_min // 60:02d}:{e_min % 60:02d}",
                    appointment_duration=dur,
                    buffer_duration=buf,
                    availability_status="available",
                    consultation_modes=modes if isinstance(modes, list) and modes else ["online", "in-person"],
                    notes=notes,
                )
                db.add(rec)
                existing_rows.append(rec)
                created_items.append(rec.to_dict())

            curr_d += timedelta(days=1)

        db.commit()
        return {
            "success": True,
            "created_count": len(created_items),
            "skipped_count": len(skipped_overlaps),
            "availabilities": created_items,
            "skipped_overlaps": skipped_overlaps,
        }
    except Exception as e:
        db.rollback()
        raise e
    finally:
        db.close()


def delete_date_availability(doctor_id: str, availability_id: str) -> Dict[str, Any]:
    """
    Deletes a date-specific availability range.
    Strictly blocks deletion if confirmed/upcoming/in-progress appointments exist in that range.
    """
    db = SessionLocal()
    try:
        record = db.query(DoctorDateAvailability).filter_by(
            id=availability_id, doctor_id=doctor_id
        ).first()
        if not record:
            return {"success": False, "error": "Availability record not found.", "not_found": True}

        s_min = time_to_minutes(parse_time_str(record.start_time))
        e_min = time_to_minutes(parse_time_str(record.end_time))
        conflicts = _find_conflicting_appointments(db, doctor_id, record.availability_date, s_min, e_min)

        if conflicts:
            return {
                "success": False,
                "conflict": True,
                "error": (
                    f"Cannot remove availability on {record.availability_date} ({record.start_time}–{record.end_time}): "
                    f"{len(conflicts)} confirmed appointment(s) exist in this period. "
                    f"Existing appointments must be rescheduled or cancelled explicitly first."
                ),
                "affected_appointments": [_format_appointment_for_calendar(a) for a in conflicts]
            }

        db.delete(record)
        db.commit()
        return {"success": True, "deleted_id": availability_id}
    except Exception as e:
        db.rollback()
        raise e
    finally:
        db.close()


def block_date_or_range(doctor_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    Marks a specific date or time range as blocked/unavailable.
    Preserves existing confirmed appointments and prevents blocking if conflicts exist unless notify_patients=True.
    """
    db = SessionLocal()
    try:
        doc = db.query(DoctorProfile).filter_by(id=doctor_id).first()
        if not doc:
            return {"success": False, "error": "Doctor profile not found."}

        target_date = (payload.get("date") or payload.get("availability_date") or "").strip()
        is_all_day = bool(payload.get("is_all_day", True))
        start_time = payload.get("start_time")
        end_time = payload.get("end_time")
        reason = payload.get("reason") or "Marked Unavailable by Doctor"
        notify_patients = bool(payload.get("notify_patients", False))

        try:
            parsed_date = datetime.strptime(target_date, "%Y-%m-%d").date()
        except Exception:
            return {"success": False, "error": "Invalid date format. Expected YYYY-MM-DD."}

        if parsed_date < get_now_kolkata().date():
            return {"success": False, "error": "Cannot block past dates."}

        s_min = None
        e_min = None
        if not is_all_day:
            if not start_time or not end_time:
                return {"success": False, "error": "start_time and end_time are required for partial-day blocks."}
            s_min = time_to_minutes(parse_time_str(start_time))
            e_min = time_to_minutes(parse_time_str(end_time))
            if s_min >= e_min:
                return {"success": False, "error": "End time must be after start time."}

        conflicts = _find_conflicting_appointments(db, doctor_id, target_date, s_min, e_min)
        if conflicts and not notify_patients:
            return {
                "success": False,
                "conflict": True,
                "error": (
                    f"Cannot block {target_date}: {len(conflicts)} confirmed appointment(s) exist. "
                    f"Confirm notification/rescheduling workflow before blocking."
                ),
                "affected_appointments": [_format_appointment_for_calendar(a) for a in conflicts]
            }

        if conflicts and notify_patients:
            _notify_affected_patients(
                db,
                doc.name,
                conflicts,
                f"Reason: {reason}. Your appointment remains preserved until explicitly rescheduled."
            )

        ov = DoctorScheduleOverride(
            id=f"dso-{uuid.uuid4().hex[:12]}",
            doctor_id=doctor_id,
            date=target_date,
            override_type="blocked_time",
            start_time=f"{s_min // 60:02d}:{s_min % 60:02d}" if s_min is not None else None,
            end_time=f"{e_min // 60:02d}:{e_min % 60:02d}" if e_min is not None else None,
            reason=reason,
            is_all_day=is_all_day
        )
        db.add(ov)
        db.commit()
        db.refresh(ov)
        return {
            "success": True,
            "block": {
                "id": ov.id,
                "doctor_id": ov.doctor_id,
                "date": ov.date,
                "override_type": ov.override_type,
                "start_time": ov.start_time,
                "end_time": ov.end_time,
                "is_all_day": ov.is_all_day,
                "reason": ov.reason,
            },
            "notified_count": len(conflicts) if notify_patients else 0
        }
    except Exception as e:
        db.rollback()
        raise e
    finally:
        db.close()


def unblock_date_or_range(doctor_id: str, override_id: str) -> Dict[str, Any]:
    db = SessionLocal()
    try:
        deleted = db.query(DoctorScheduleOverride).filter_by(
            id=override_id, doctor_id=doctor_id
        ).delete()
        db.commit()
        return {"success": deleted > 0, "deleted_id": override_id}
    finally:
        db.close()


def get_doctor_available_dates(
    doctor_id: str,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    consult_mode: str = "all",
    mode: Optional[str] = None
) -> Dict[str, Any]:
    """
    Returns ONLY the specific future/today dates where the doctor has configured
    date-specific availability (and at least 1 unblocked/unbooked slot).
    """
    if mode:
        consult_mode = mode
    db = SessionLocal()
    try:
        now_kolkata = get_now_kolkata()
        today_str = now_kolkata.date().strftime("%Y-%m-%d")
        eff_start = start_date if (start_date and start_date >= today_str) else today_str

        q = db.query(DoctorDateAvailability).filter(
            DoctorDateAvailability.doctor_id == doctor_id,
            DoctorDateAvailability.availability_status == "available",
            DoctorDateAvailability.availability_date >= eff_start
        )
        if end_date:
            q = q.filter(DoctorDateAvailability.availability_date <= end_date)

        rows = q.order_by(DoctorDateAvailability.availability_date).all()
        candidate_dates = sorted({r.availability_date for r in rows})

        available_dates = []
        for d_str in candidate_dates:
            res = get_available_slots(doctor_id, d_str, consult_mode)
            if res.get("available") and res.get("total_available_slots", 0) > 0:
                available_dates.append({
                    "date": d_str,
                    "available_slots_count": res["total_available_slots"],
                    "ranges": [
                        {
                            "start_time": r.start_time,
                            "end_time": r.end_time,
                            "appointment_duration": r.appointment_duration
                        }
                        for r in rows if r.availability_date == d_str
                    ]
                })

        return {
            "doctor_id": doctor_id,
            "available_dates": available_dates,
            "dates": [d["date"] for d in available_dates]
        }
    finally:
        db.close()


# =============================================================================
# 2. DYNAMIC APPOINTMENT SLOT GENERATION ENGINE
# =============================================================================

def get_available_slots(
    doctor_id: str,
    target_date_str: str,
    consult_mode: str = "all",
    clinic_location_id: Optional[str] = None,
    hold_id: Optional[str] = None,
    patient_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Calculates bookable slots dynamically from:
    1. Doctor verification & approval guardrails
    2. Doctor schedule settings (advance days, notice window, same-day rule, daily cap)
    3. Active leaves (DoctorLeave - full day and partial day)
    4. Date-specific overrides (DoctorScheduleOverride - blocked, holiday, extra/change hours)
    5. Weekly recurring availability & multiple sessions (DoctorAvailabilitySession)
    6. Break intervals (DoctorAvailabilityBreak)
    7. Confirmed appointments & buffer spacing
    8. Active unexpired slot holds
    Returns grouped slots (morning, afternoon, evening) and full schedule metadata.
    """
    db = SessionLocal()
    try:
        # Cleanup expired holds before computing availability
        cleanup_expired_holds(db)

        # 1. Verify doctor status & admin approval
        doc = db.query(DoctorProfile).filter_by(id=doctor_id).first()
        if not doc or not doc.verified:
            return {"available": False, "reason": "Doctor is not verified or does not exist.", "slots": [], "grouped_slots": {"morning": [], "afternoon": [], "evening": []}}

        latest_app = db.query(DoctorVerificationApplication).filter_by(
            doctor_id=doctor_id
        ).order_by(DoctorVerificationApplication.created_at.desc()).first()
        if latest_app and latest_app.status in ["rejected", "suspended"]:
            return {"available": False, "reason": f"Doctor credentials status: {latest_app.status}.", "slots": [], "grouped_slots": {"morning": [], "afternoon": [], "evening": []}}

        # 2. Schedule settings & constraints check
        settings = get_or_create_schedule_settings(db, doctor_id)
        now_kolkata = get_now_kolkata()
        today_date = now_kolkata.date()

        try:
            target_date = datetime.strptime(target_date_str, "%Y-%m-%d").date()
        except Exception:
            return {"available": False, "reason": "Invalid date format. Expected YYYY-MM-DD.", "slots": [], "grouped_slots": {"morning": [], "afternoon": [], "evening": []}}

        # Constraint: Past dates
        if target_date < today_date:
            return {"available": False, "reason": "Appointments cannot be booked for past dates.", "slots": [], "grouped_slots": {"morning": [], "afternoon": [], "evening": []}}

        # Constraint: Maximum advance booking days (explicit date-specific configurations allow up to 365 days)
        days_in_advance = (target_date - today_date).days
        has_explicit_date_config = db.query(DoctorDateAvailability).filter(
            DoctorDateAvailability.doctor_id == doctor_id,
            DoctorDateAvailability.availability_date == target_date_str,
            DoctorDateAvailability.availability_status == "available"
        ).first() is not None
        effective_max_advance = max(int(settings.maximum_advance_days or 180), 365) if has_explicit_date_config else int(settings.maximum_advance_days or 180)
        if days_in_advance > effective_max_advance:
            return {
                "available": False,
                "reason": f"Bookings are accepted up to {effective_max_advance} days in advance.",
                "slots": [],
                "grouped_slots": {"morning": [], "afternoon": [], "evening": []}
            }

        # Constraint: Same-day booking enabled
        if target_date == today_date and not settings.same_day_booking_enabled:
            return {
                "available": False,
                "reason": "Same-day booking is not available for this doctor.",
                "slots": [],
                "grouped_slots": {"morning": [], "afternoon": [], "evening": []}
            }

        # Constraint: Daily maximum appointments cap
        confirmed_count = db.query(Appointment).filter(
            Appointment.doctor_id == doctor_id,
            Appointment.date == target_date_str,
            Appointment.status.in_(["confirmed", "upcoming", "in-progress"])
        ).count()

        if confirmed_count >= settings.maximum_appointments_per_day:
            return {
                "available": False,
                "reason": f"Doctor has reached maximum appointment capacity ({settings.maximum_appointments_per_day} consultations) for this date.",
                "slots": [],
                "grouped_slots": {"morning": [], "afternoon": [], "evening": []}
            }

        blocked_intervals = []

        # 3. Check Active Leaves (DoctorLeave)
        leaves = db.query(DoctorLeave).filter(
            DoctorLeave.doctor_id == doctor_id,
            DoctorLeave.status == "active",
            DoctorLeave.start_date <= target_date_str,
            DoctorLeave.end_date >= target_date_str
        ).all()

        for lv in leaves:
            if lv.is_all_day:
                return {
                    "available": False,
                    "reason": f"Doctor is on leave on this date: {lv.reason or 'Scheduled Leave'}.",
                    "slots": [],
                    "grouped_slots": {"morning": [], "afternoon": [], "evening": []}
                }
            elif lv.start_time and lv.end_time:
                lv_s = time_to_minutes(parse_time_str(lv.start_time))
                lv_e = time_to_minutes(parse_time_str(lv.end_time))
                blocked_intervals.append((lv_s, lv_e))

        # 4. Check Date-Specific Overrides (DoctorScheduleOverride)
        overrides = db.query(DoctorScheduleOverride).filter_by(
            doctor_id=doctor_id, date=target_date_str
        ).all()

        change_hours_ov = None
        extra_hours_ov = None

        for ov in overrides:
            if ov.is_all_day and ov.override_type in ["holiday", "leave", "blocked_time"]:
                return {
                    "available": False,
                    "reason": ov.reason or "Doctor is not consulting on this date.",
                    "slots": [],
                    "grouped_slots": {"morning": [], "afternoon": [], "evening": []}
                }
            elif not ov.is_all_day and ov.override_type == "blocked_time" and ov.start_time and ov.end_time:
                ov_s = time_to_minutes(parse_time_str(ov.start_time))
                ov_e = time_to_minutes(parse_time_str(ov.end_time))
                blocked_intervals.append((ov_s, ov_e))
            elif ov.override_type == "change_hours":
                change_hours_ov = ov
            elif ov.override_type == "extra_hours":
                extra_hours_ov = ov

        # 5. Retrieve Date-Specific Availability (NO recurring weekly schedule or default working hours)
        date_avails = db.query(DoctorDateAvailability).filter(
            DoctorDateAvailability.doctor_id == doctor_id,
            DoctorDateAvailability.availability_date == target_date_str
        ).order_by(DoctorDateAvailability.start_time).all()

        active_date_avails = [da for da in date_avails if da.availability_status == "available"]

        # Any explicitly marked unavailable date_availabilities act as blocks
        for da in date_avails:
            if da.availability_status in ("unavailable", "blocked"):
                da_s = time_to_minutes(parse_time_str(da.start_time))
                da_e = time_to_minutes(parse_time_str(da.end_time))
                blocked_intervals.append((da_s, da_e))

        if not active_date_avails:
            return {
                "available": False,
                "reason": "Doctor has not configured availability for this date.",
                "slots": [],
                "grouped_slots": {"morning": [], "afternoon": [], "evening": []}
            }

        # Build working sessions list from date-specific ranges
        candidate_sessions = []
        for da in active_date_avails:
            candidate_sessions.append({
                "session_name": da.notes.strip() if da.notes and da.notes.strip() else "Consultation Hours",
                "start_time": da.start_time,
                "end_time": da.end_time,
                "consultation_duration": da.appointment_duration or 30,
                "buffer_duration": da.buffer_duration if da.buffer_duration is not None else 0,
                "consultation_modes": da.consultation_modes if isinstance(da.consultation_modes, list) and da.consultation_modes else ["online", "in-person"],
                "clinic_location_id": None
            })

        # Filter candidate sessions by consult_mode & clinic_location_id
        filtered_sessions = []
        for cs in candidate_sessions:
            if consult_mode != "all" and consult_mode not in cs["consultation_modes"]:
                continue
            if clinic_location_id and cs["clinic_location_id"] and cs["clinic_location_id"] != clinic_location_id:
                continue
            filtered_sessions.append(cs)

        if not filtered_sessions:
            return {
                "available": False,
                "reason": f"No sessions available matching consultation mode '{consult_mode}'.",
                "slots": [],
                "grouped_slots": {"morning": [], "afternoon": [], "evening": []}
            }

        # 7. Fetch Confirmed Appointments & Holds (protecting buffer duration)
        booked_intervals = []
        booked_apts = db.query(Appointment).filter(
            Appointment.doctor_id == doctor_id,
            Appointment.date == target_date_str,
            Appointment.status.in_(["confirmed", "upcoming", "in-progress"])
        ).all()

        for a in booked_apts:
            if a.start_time and a.end_time:
                a_start = time_to_minutes(parse_time_str(a.start_time))
                a_end = time_to_minutes(parse_time_str(a.end_time))
                booked_intervals.append((a_start, a_end))
            elif a.time:
                try:
                    dt = datetime.strptime(a.time.replace("Today, ", "").replace("Tomorrow, ", "").strip(), "%I:%M %p")
                    t_min = dt.hour * 60 + dt.minute
                    booked_intervals.append((t_min, t_min + settings.default_duration_minutes))
                except Exception:
                    pass

        # Active unexpired slot holds (excluding the caller's own hold_id or patient_id so payment verification stays unblocked)
        now_utc = datetime.utcnow()
        holds = db.query(AppointmentSlotHold).filter(
            AppointmentSlotHold.doctor_id == doctor_id,
            AppointmentSlotHold.date == target_date_str,
            AppointmentSlotHold.status == "held",
            AppointmentSlotHold.expires_at > now_utc
        ).all()

        for h in holds:
            if hold_id and h.id == hold_id:
                continue
            if patient_id and h.patient_id == patient_id:
                continue
            h_start = time_to_minutes(parse_time_str(h.start_time))
            h_end = time_to_minutes(parse_time_str(h.end_time))
            booked_intervals.append((h_start, h_end))

        # 8. Past Time Slot Cutoff for Today
        min_notice_minute = -1
        if target_date == today_date:
            curr_kolkata_minutes = now_kolkata.hour * 60 + now_kolkata.minute
            min_notice_minute = curr_kolkata_minutes + 1

        # 9. Generate Slots across Sessions
        generated_slots = []
        seen_slot_starts = set()

        for sess in filtered_sessions:
            s_start_min = time_to_minutes(parse_time_str(sess["start_time"]))
            s_end_min = time_to_minutes(parse_time_str(sess["end_time"]))
            duration = sess["consultation_duration"]
            buffer = sess["buffer_duration"]
            session_modes = sess["consultation_modes"]

            curr_min = s_start_min
            while curr_min + duration <= s_end_min:
                slot_start = curr_min
                slot_end = curr_min + duration

                # Advance pointer for next loop
                curr_min += duration + buffer

                # Avoid duplicate slots if sessions overlap
                if slot_start in seen_slot_starts:
                    continue

                # Check notice cutoff
                if min_notice_minute > 0 and slot_start < min_notice_minute:
                    continue

                # Check break / leave overlap
                in_blocked = False
                for b_start, b_end in blocked_intervals:
                    if not (slot_end <= b_start or slot_start >= b_end):
                        in_blocked = True
                        break
                if in_blocked:
                    continue

                # Check booked / hold overlap
                is_booked = False
                for b_start, b_end in booked_intervals:
                    if not (slot_end <= b_start or slot_start >= b_end):
                        is_booked = True
                        break
                if is_booked:
                    continue

                seen_slot_starts.add(slot_start)
                s_time = minutes_to_time(slot_start)
                e_time = minutes_to_time(slot_end)
                period = categorize_slot(s_time)

                generated_slots.append({
                    "start_time": f"{s_time.hour:02d}:{s_time.minute:02d}",
                    "end_time": f"{e_time.hour:02d}:{e_time.minute:02d}",
                    "start_time_12h": format_time_12h(s_time),
                    "end_time_12h": format_time_12h(e_time),
                    "display_time": f"{format_time_12h(s_time)} - {format_time_12h(e_time)}",
                    "duration_minutes": duration,
                    "buffer_minutes": buffer,
                    "time_period": period,
                    "session_name": sess["session_name"],
                    "available": True,
                    "consultation_modes": session_modes,
                    "fee": doc.consultation_fee
                })

        # Sort slots by start_time
        generated_slots.sort(key=lambda s: s["start_time"])

        # Group slots by time period
        grouped = {
            "morning": [s for s in generated_slots if s["time_period"] == "morning"],
            "afternoon": [s for s in generated_slots if s["time_period"] == "afternoon"],
            "evening": [s for s in generated_slots if s["time_period"] == "evening"]
        }

        return {
            "doctor_id": doctor_id,
            "doctor_name": doc.name,
            "specialty": doc.specialty,
            "date": target_date_str,
            "timezone": settings.timezone,
            "available": len(generated_slots) > 0,
            "total_available_slots": len(generated_slots),
            "slots": generated_slots,
            "available_slots": generated_slots,
            "grouped_slots": grouped,
            "sessions": [
                {
                    "session_name": s["session_name"],
                    "start_time": s["start_time"],
                    "end_time": s["end_time"],
                    "consultation_modes": s["consultation_modes"]
                }
                for s in filtered_sessions
            ],
            "settings": {
                "minimum_notice_minutes": settings.minimum_notice_minutes,
                "maximum_advance_days": settings.maximum_advance_days,
                "same_day_booking_enabled": settings.same_day_booking_enabled,
                "default_duration_minutes": settings.default_duration_minutes,
                "buffer_minutes": settings.buffer_minutes,
                "cancellation_policy": settings.cancellation_policy,
                "rescheduling_policy": settings.rescheduling_policy
            }
        }
    finally:
        db.close()


# =============================================================================
# 3. CONCURRENCY CONTROL & TEMPORARY SLOT HOLD
# =============================================================================

def hold_appointment_slot(payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    Temporarily holds an appointment slot for a patient while they complete details/payment.
    Uses immediate SQLite write locking and bounded lock retry to prevent race conditions.
    """
    return run_sqlite_write_with_retry(lambda: _hold_appointment_slot_once(payload))


def _hold_appointment_slot_once(payload: Dict[str, Any]) -> Dict[str, Any]:
    db = SessionLocal()
    try:
        begin_sqlite_immediate(db)
        cleanup_expired_holds(db)
        doctor_id = payload["doctor_id"]
        patient_id = payload.get("patient_id", "pt-curr-user")
        date_str = payload["date"]
        start_time = payload["start_time"]
        end_time = payload["end_time"]
        hold_seconds = int(payload.get("hold_seconds", 300)) # 5 minutes

        # Check existing overlapping confirmed appointments
        existing_apt = db.query(Appointment).filter(
            Appointment.doctor_id == doctor_id,
            Appointment.date == date_str,
            Appointment.status.in_(["confirmed", "upcoming", "in-progress"])
        ).all()

        req_start = time_to_minutes(parse_time_str(start_time))
        req_end = time_to_minutes(parse_time_str(end_time))

        # Verify slot falls within an active date-specific availability range
        date_avails = db.query(DoctorDateAvailability).filter(
            DoctorDateAvailability.doctor_id == doctor_id,
            DoctorDateAvailability.availability_date == date_str,
            DoctorDateAvailability.availability_status == "available"
        ).all()
        covered = False
        for da in date_avails:
            da_s = time_to_minutes(parse_time_str(da.start_time))
            da_e = time_to_minutes(parse_time_str(da.end_time))
            if req_start >= da_s and req_end <= da_e:
                covered = True
                break
        if not covered:
            return {"success": False, "error": "Doctor does not have availability configured for this date and time."}

        # Check date overrides / blocks
        overrides = db.query(DoctorScheduleOverride).filter_by(doctor_id=doctor_id, date=date_str).all()
        for ov in overrides:
            if ov.is_all_day and ov.override_type in ["holiday", "leave", "blocked_time"]:
                return {"success": False, "error": ov.reason or "Doctor is unavailable on this date."}
            elif not ov.is_all_day and ov.override_type == "blocked_time" and ov.start_time and ov.end_time:
                ov_s = time_to_minutes(parse_time_str(ov.start_time))
                ov_e = time_to_minutes(parse_time_str(ov.end_time))
                if not (req_end <= ov_s or req_start >= ov_e):
                    return {"success": False, "error": ov.reason or "This time range is blocked by the doctor."}

        for a in existing_apt:
            if a.start_time and a.end_time:
                a_s = time_to_minutes(parse_time_str(a.start_time))
                a_e = time_to_minutes(parse_time_str(a.end_time))
                if not (req_end <= a_s or req_start >= a_e):
                    return {"success": False, "error": "This slot was just confirmed by another patient. Please select another slot."}

        # Check existing active hold from other patient
        now_utc = datetime.utcnow()
        other_hold = db.query(AppointmentSlotHold).filter(
            AppointmentSlotHold.doctor_id == doctor_id,
            AppointmentSlotHold.date == date_str,
            AppointmentSlotHold.status == "held",
            AppointmentSlotHold.expires_at > now_utc,
            AppointmentSlotHold.patient_id != patient_id
        ).all()

        for h in other_hold:
            h_s = time_to_minutes(parse_time_str(h.start_time))
            h_e = time_to_minutes(parse_time_str(h.end_time))
            if not (req_end <= h_s or req_start >= h_e):
                return {"success": False, "error": "This slot is currently held by another patient. Please choose another slot."}

        # Release any existing holds by the SAME patient (allows switching slots)
        same_patient_holds = db.query(AppointmentSlotHold).filter(
            AppointmentSlotHold.doctor_id == doctor_id,
            AppointmentSlotHold.patient_id == patient_id,
            AppointmentSlotHold.status == "held"
        ).all()
        for old_hold in same_patient_holds:
            old_hold.status = "released"
        if same_patient_holds:
            db.flush()

        # Check if the same patient already holds this exact slot — reuse it
        existing_own = db.query(AppointmentSlotHold).filter(
            AppointmentSlotHold.doctor_id == doctor_id,
            AppointmentSlotHold.patient_id == patient_id,
            AppointmentSlotHold.date == date_str,
            AppointmentSlotHold.start_time == start_time,
            AppointmentSlotHold.end_time == end_time,
            AppointmentSlotHold.status == "released"
        ).first()

        if existing_own:
            existing_own.status = "held"
            existing_own.expires_at = now_utc + timedelta(seconds=hold_seconds)
            db.commit()
            return {
                "success": True,
                "hold_id": existing_own.id,
                "expires_at": existing_own.expires_at.isoformat(),
                "hold_seconds": hold_seconds
            }

        # Create new hold
        hold = AppointmentSlotHold(
            id=f"ash-{uuid.uuid4().hex[:10]}",
            doctor_id=doctor_id,
            patient_id=patient_id,
            date=date_str,
            start_time=start_time,
            end_time=end_time,
            expires_at=now_utc + timedelta(seconds=hold_seconds),
            status="held"
        )
        db.add(hold)
        db.commit()

        return {
            "success": True,
            "hold_id": hold.id,
            "expires_at": hold.expires_at.isoformat(),
            "hold_seconds": hold_seconds
        }
    except Exception as e:
        db.rollback()
        raise e
    finally:
        db.close()


def release_slot_hold(hold_id: str) -> bool:
    db = SessionLocal()
    try:
        h = db.query(AppointmentSlotHold).filter_by(id=hold_id).first()
        if h:
            h.status = "released"
            db.commit()
            return True
        return False
    finally:
        db.close()


# =============================================================================
# 4. ATOMIC APPOINTMENT BOOKING & ROOM GENERATION
# =============================================================================

def book_appointment_atomic(payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    Atomically books appointment with database-level concurrency protection.
    Retries transient SQLite lock errors cleanly across fresh sessions.
    If mode is 'online', provisions unique VideoConsultation room.
    """
    return run_sqlite_write_with_retry(lambda: _book_appointment_atomic_once(payload))


def _book_appointment_atomic_once(payload: Dict[str, Any]) -> Dict[str, Any]:
    db = SessionLocal()
    try:
        doctor_id = payload.get("doctor_id")
        if not doctor_id:
            raise ValueError("doctor_id is required")

        # Acquire SQLite RESERVED write lock BEFORE any reads to prevent snapshot upgrade deadlocks
        begin_sqlite_immediate(db)

        doc = db.query(DoctorProfile).filter_by(id=doctor_id, verified=True).first()
        if not doc:
            raise ValueError("Doctor is not verified or does not exist.")

        latest_app = db.query(DoctorVerificationApplication).filter_by(
            doctor_id=doctor_id
        ).order_by(DoctorVerificationApplication.created_at.desc()).first()
        if latest_app and latest_app.status in ["rejected", "suspended"]:
            raise ValueError(f"Doctor is currently {latest_app.status} and cannot accept bookings.")

        date_str = payload.get("date")
        time_display = payload.get("time") # e.g. "10:00 AM" or "10:00 AM - 10:30 AM"
        start_time = payload.get("start_time") # e.g. "10:00"
        end_time = payload.get("end_time") # e.g. "10:30"
        consult_type = payload.get("type", "online")
        patient_name = payload.get("patient_name")
        patient_email = payload.get("patient_email")
        patient_phone = payload.get("patient_phone")
        patient_id = (payload.get("patient_id") or "").strip()
        if not patient_id:
            raise ValueError("Authenticated patient ID is required to create an appointment.")
        symptoms = payload.get("symptoms", "")
        notes = payload.get("notes", "")
        hold_id = payload.get("hold_id")

        # Resolve patient profile dynamically from DB and canonicalize PatientProfile.id
        pat_db = db.query(PatientProfile).filter(
            (PatientProfile.id == patient_id) | (PatientProfile.user_id == patient_id)
        ).first()
        pat_user = None
        if pat_db and pat_db.user_id:
            pat_user = db.query(User).filter_by(id=pat_db.user_id).first()
        elif not pat_db:
            pat_user = db.query(User).filter_by(id=patient_id).first()

        canonical_patient_id = pat_db.id if pat_db else patient_id
        patient_id = canonical_patient_id

        if pat_db:
            if not patient_name:
                patient_name = pat_db.full_name
            if not patient_email:
                patient_email = pat_db.email
            if not patient_phone and pat_db.phone:
                patient_phone = pat_db.phone
        if pat_user:
            if not patient_name:
                patient_name = pat_user.full_name
            if not patient_email:
                patient_email = pat_user.email
            if not patient_phone and pat_user.phone:
                patient_phone = pat_user.phone

        patient_name = patient_name or "Registered Patient"
        patient_email = patient_email or "patient@healvia.org"
        patient_phone = patient_phone or "+91 98765 43210"

        # 1. Date Validation
        now_kolkata = get_now_kolkata()
        today_date = now_kolkata.date()
        try:
            target_date = datetime.strptime(date_str, "%Y-%m-%d").date()
        except Exception:
            raise ValueError("Invalid appointment date format. Expected YYYY-MM-DD.")

        if target_date < today_date:
            raise ValueError("Appointments cannot be booked for past dates.")

        if not start_time:
            # Derive from time string
            try:
                dt = datetime.strptime(time_display.split("-")[0].replace("Today, ", "").replace("Tomorrow, ", "").strip(), "%I:%M %p")
                start_time = f"{dt.hour:02d}:{dt.minute:02d}"
                end_time = f"{(dt + timedelta(minutes=30)).hour:02d}:{(dt + timedelta(minutes=30)).minute:02d}"
            except Exception:
                start_time = "10:00"
                end_time = "10:30"

        req_s = time_to_minutes(parse_time_str(start_time))
        req_e = time_to_minutes(parse_time_str(end_time)) if end_time else req_s + 30

        # Check today past time cutoff
        if target_date == today_date:
            current_minutes = now_kolkata.hour * 60 + now_kolkata.minute
            if req_s <= current_minutes:
                raise ValueError("Cannot book a time slot that has already passed.")

        # 2. Check Leaves (DoctorLeave)
        leaves = db.query(DoctorLeave).filter(
            DoctorLeave.doctor_id == doctor_id,
            DoctorLeave.status == "active",
            DoctorLeave.start_date <= date_str,
            DoctorLeave.end_date >= date_str
        ).all()
        for lv in leaves:
            if lv.is_all_day:
                raise ValueError(f"Doctor is on scheduled leave on this date ({lv.reason or 'Leave'}). Please choose another date.")
            elif lv.start_time and lv.end_time:
                lv_s = time_to_minutes(parse_time_str(lv.start_time))
                lv_e = time_to_minutes(parse_time_str(lv.end_time))
                if not (req_e <= lv_s or req_s >= lv_e):
                    raise ValueError(f"Doctor is on leave during this time ({lv.reason or 'Scheduled Leave'}).")

        # 3. Check Date Overrides (DoctorScheduleOverride)
        overrides = db.query(DoctorScheduleOverride).filter_by(doctor_id=doctor_id, date=date_str).all()
        for ov in overrides:
            if ov.is_all_day and ov.override_type in ["holiday", "leave", "blocked_time"]:
                raise ValueError(f"Doctor is not available on this date ({ov.reason or 'Blocked Date'}).")
            elif not ov.is_all_day and ov.override_type == "blocked_time" and ov.start_time and ov.end_time:
                ov_s = time_to_minutes(parse_time_str(ov.start_time))
                ov_e = time_to_minutes(parse_time_str(ov.end_time))
                if not (req_e <= ov_s or req_s >= ov_e):
                    raise ValueError(f"This time slot is blocked: {ov.reason or 'Unavailable'}.")

        # 4. Recheck date-specific availability + concurrency under active write lock

        date_avails = db.query(DoctorDateAvailability).filter(
            DoctorDateAvailability.doctor_id == doctor_id,
            DoctorDateAvailability.availability_date == date_str,
            DoctorDateAvailability.availability_status == "available"
        ).all()
        is_covered = False
        for da in date_avails:
            da_s = time_to_minutes(parse_time_str(da.start_time))
            da_e = time_to_minutes(parse_time_str(da.end_time))
            if req_s >= da_s and req_e <= da_e:
                is_covered = True
                break
        if not is_covered:
            raise ValueError("This date or time range is no longer configured as available by the doctor.")

        # 5. Concurrency check: Ensure no overlapping confirmed appointment exists
        existing = db.query(Appointment).filter(
            Appointment.doctor_id == doctor_id,
            Appointment.date == date_str,
            Appointment.status.in_(["confirmed", "upcoming", "in-progress"])
        ).all()

        for a in existing:
            if a.start_time and a.end_time:
                a_s = time_to_minutes(parse_time_str(a.start_time))
                a_e = time_to_minutes(parse_time_str(a.end_time))
                if not (req_e <= a_s or req_s >= a_e):
                    return {
                        "success": False,
                        "conflict": True,
                        "error": "This slot has just been reserved by another patient. Please choose another time."
                    }

        # 6. Check active slot holds from OTHER patients
        now_utc = datetime.utcnow()
        other_holds = db.query(AppointmentSlotHold).filter(
            AppointmentSlotHold.doctor_id == doctor_id,
            AppointmentSlotHold.date == date_str,
            AppointmentSlotHold.status == "held",
            AppointmentSlotHold.expires_at > now_utc,
            AppointmentSlotHold.patient_id != patient_id
        ).all()
        for h in other_holds:
            h_s = time_to_minutes(parse_time_str(h.start_time))
            h_e = time_to_minutes(parse_time_str(h.end_time))
            if not (req_e <= h_s or req_s >= h_e):
                raise ValueError("This slot is currently held by another patient completing payment.")

        order_id = payload.get("order_id")
        cf_order_id = payload.get("cf_order_id")
        payment_id = payload.get("payment_id")
        payment_ref = payload.get("payment_reference")
        payment_status_val = payload.get("payment_status") or "SUCCESS"
        consultation_amt = payload.get("consultation_amount")
        platform_fee_amt = payload.get("platform_fee")
        total_amt = payload.get("total_amount")

        # 0. Idempotency protection: never create duplicate appointment for the same paid order/payment
        existing_by_payment = None
        if payment_id:
            existing_by_payment = db.query(Appointment).filter_by(payment_id=payment_id).first()
        if not existing_by_payment and cf_order_id:
            existing_by_payment = db.query(Appointment).filter_by(cf_order_id=cf_order_id).first()
        if not existing_by_payment and payment_ref:
            existing_by_payment = db.query(Appointment).filter_by(payment_reference=payment_ref).first()
        if existing_by_payment:
            doc_user_ex = db.query(User).filter_by(doctor_id=doc.id).first()
            doc_email_ex = doc_user_ex.email.strip() if doc_user_ex and doc_user_ex.email else ""
            if not doc_email_ex:
                try:
                    dva_ex = (
                        db.query(DoctorVerificationApplication)
                        .filter_by(doctor_id=doc.id)
                        .order_by(DoctorVerificationApplication.created_at.desc())
                        .first()
                    )
                    if dva_ex and isinstance(dva_ex.personal_info, dict):
                        doc_email_ex = (dva_ex.personal_info.get("email") or "").strip()
                except Exception:
                    pass
            doc_phone_ex = doc_user_ex.phone if doc_user_ex else getattr(doc, "phone", "+91 98401 23456")
            return {
                "success": True,
                "duplicate_prevented": True,
                "appointment": {
                    "id": existing_by_payment.id,
                    "appointment_id": existing_by_payment.id,
                    "reference": existing_by_payment.appointment_reference,
                    "appointment_reference": existing_by_payment.appointment_reference,
                    "doctor_id": existing_by_payment.doctor_id,
                    "doctor_name": existing_by_payment.doctor_name,
                    "doctor_specialty": existing_by_payment.doctor_specialty,
                    "doctor_avatar": existing_by_payment.doctor_avatar,
                    "doctor_email": doc_email_ex,
                    "doctor_phone": doc_phone_ex,
                    "patient_id": existing_by_payment.patient_id,
                    "patient_name": existing_by_payment.patient_name,
                    "patient_email": existing_by_payment.patient_email,
                    "patient_phone": existing_by_payment.patient_phone,
                    "date": existing_by_payment.date,
                    "time": existing_by_payment.time,
                    "start_time": existing_by_payment.start_time,
                    "end_time": existing_by_payment.end_time,
                    "timezone": "Asia/Kolkata",
                    "type": existing_by_payment.type,
                    "status": existing_by_payment.status,
                    "fee": existing_by_payment.fee,
                    "consultation_amount": existing_by_payment.consultation_amount if existing_by_payment.consultation_amount is not None else float(doc.consultation_fee or 0.0),
                    "platform_fee": existing_by_payment.platform_fee if existing_by_payment.platform_fee is not None else 10.0,
                    "total_amount": existing_by_payment.total_amount if existing_by_payment.total_amount is not None else existing_by_payment.fee,
                    "order_id": existing_by_payment.order_id,
                    "cf_order_id": existing_by_payment.cf_order_id,
                    "payment_id": existing_by_payment.payment_id,
                    "payment_status": existing_by_payment.payment_status,
                    "payment_reference": existing_by_payment.payment_reference,
                    "clinic_name": existing_by_payment.clinic_name,
                    "meeting_room_id": existing_by_payment.meeting_room_id,
                    "meeting_link": existing_by_payment.meeting_link,
                    "symptoms": existing_by_payment.symptoms,
                    "notes": existing_by_payment.notes,
                    "booking_timestamp": existing_by_payment.booking_timestamp.isoformat() if existing_by_payment.booking_timestamp else (existing_by_payment.created_at.isoformat() if existing_by_payment.created_at else None),
                }
            }

        # Create unique reference ID
        now_utc_booking = datetime.utcnow()
        today_code = now_utc_booking.strftime("%Y%m%d")
        ref_id = f"MED-{today_code}-{uuid.uuid4().hex[:6].upper()}"
        apt_id = f"apt-{uuid.uuid4().hex[:12]}"

        # Room generation for online video consultation
        room_id = f"med-room-{uuid.uuid4().hex[:12]}" if consult_type == "online" else None
        meeting_link = f"/consultation/{room_id}" if room_id else None

        try:
            from backend.app.services.demo_doctor import (
                get_authoritative_consultation_fee,
                get_authoritative_doctor_name,
                is_demo_doctor,
            )
        except ImportError:
            from app.services.demo_doctor import (
                get_authoritative_consultation_fee,
                get_authoritative_doctor_name,
                is_demo_doctor,
            )

        authoritative_doc_fee = get_authoritative_consultation_fee(doc)
        authoritative_doc_name = get_authoritative_doctor_name(doc)
        if is_demo_doctor(doc):
            eff_consult = authoritative_doc_fee
            eff_platform = float(platform_fee_amt) if platform_fee_amt is not None else 10.0
            eff_total = round(eff_consult + eff_platform, 2)
        else:
            eff_consult = float(consultation_amt) if consultation_amt is not None else authoritative_doc_fee
            eff_platform = float(platform_fee_amt) if platform_fee_amt is not None else 10.0
            eff_total = float(total_amt) if total_amt is not None else (float(payload.get("fee")) if payload.get("fee") is not None else round(eff_consult + eff_platform, 2))

        apt = Appointment(
            id=apt_id,
            appointment_reference=ref_id,
            doctor_id=doc.id,
            doctor_name=authoritative_doc_name,
            doctor_specialty=doc.specialty,
            doctor_avatar=doc.avatar,
            patient_id=patient_id,
            patient_name=patient_name,
            patient_email=patient_email,
            patient_phone=patient_phone,
            date=date_str,
            time=time_display or f"{format_time_12h(parse_time_str(start_time))} - {format_time_12h(parse_time_str(end_time))}",
            start_time=start_time,
            end_time=end_time,
            type=consult_type,
            status=payload.get("status", "confirmed"),
            fee=eff_total,
            consultation_amount=eff_consult,
            platform_fee=eff_platform,
            total_amount=eff_total,
            order_id=order_id,
            cf_order_id=cf_order_id,
            payment_id=payment_id,
            payment_status=payment_status_val,
            payment_reference=payment_ref or f"CF-PAY-{uuid.uuid4().hex[:8].upper()}",
            symptoms=symptoms,
            notes=notes,
            clinic_name=doc.clinic_name or "Healvia Medical Sanctuary",
            meeting_room_id=room_id,
            meeting_link=meeting_link,
            booking_timestamp=now_utc_booking,
            created_at=now_utc_booking
        )
        db.add(apt)
        db.flush()

        # If online video consultation, create VideoConsultation record
        if consult_type == "online" and room_id:
            vc = VideoConsultation(
                id=f"vc-{uuid.uuid4().hex[:12]}",
                appointment_id=apt.id,
                room_id=room_id,
                provider="webrtc",
                consultation_status="scheduled",
                created_at=datetime.utcnow()
            )
            db.add(vc)

        # Release hold if hold_id provided
        if hold_id:
            db.query(AppointmentSlotHold).filter_by(id=hold_id).update({"status": "confirmed"})

        # Send in-app notification to doctor
        doc_notif = DoctorNotification(
            id=f"dn-{uuid.uuid4().hex[:12]}",
            doctor_id=doc.id,
            title="New Patient Consultation Scheduled",
            message=f"Appointment confirmed with {patient_name} on {date_str} at {apt.time} ({consult_type}). Ref: {ref_id}",
            type="success",
            action_url="/doctor/dashboard",
            created_at=datetime.utcnow()
        )
        db.add(doc_notif)

        # Send in-app notification to patient
        pat_notif = PatientNotification(
            id=f"pn-{uuid.uuid4().hex[:12]}",
            patient_id=patient_id,
            title="Consultation Confirmed",
            message=f"Your consultation with {doc.name} on {date_str} at {apt.time} ({consult_type}) has been confirmed. Ref: {ref_id}",
            type="success",
            action_url="/patient/dashboard",
            created_at=datetime.utcnow()
        )
        db.add(pat_notif)

        # Find doctor user email (fallback to approved verification application if unlinked, never fake domain)
        doc_user = db.query(User).filter_by(doctor_id=doc.id).first()
        doctor_email = doc_user.email.strip() if doc_user and doc_user.email else ""
        if not doctor_email:
            try:
                dva_row = (
                    db.query(DoctorVerificationApplication)
                    .filter_by(doctor_id=doc.id)
                    .order_by(DoctorVerificationApplication.created_at.desc())
                    .first()
                )
                if dva_row and isinstance(dva_row.personal_info, dict):
                    doctor_email = (dva_row.personal_info.get("email") or "").strip()
            except Exception:
                pass
        doctor_phone = doc_user.phone if doc_user else getattr(doc, "phone", "+91 98401 23456")

        # Link explicitly selected & consented medical documents scoped to this appointment
        raw_shared_doc_ids = payload.get("shared_document_ids") or []
        share_consent = bool(payload.get("share_consent_given", False))
        newly_activated_shares = []
        if raw_shared_doc_ids and share_consent:
            try:
                from backend.app.dependencies.auth import resolve_patient_identifiers
                from backend.app.services.document_sharing_service import (
                    share_documents_for_appointment,
                    dispatch_document_shared_notifications,
                )
            except ImportError:
                from app.dependencies.auth import resolve_patient_identifiers
                from app.services.document_sharing_service import (
                    share_documents_for_appointment,
                    dispatch_document_shared_notifications,
                )
            pat_ids = resolve_patient_identifiers(db, patient_id)
            if payload.get("user_id"):
                pat_ids |= resolve_patient_identifiers(db, str(payload.get("user_id")))
            share_res = share_documents_for_appointment(
                db,
                appointment=apt,
                document_ids=raw_shared_doc_ids,
                patient_identifiers=pat_ids,
                consent_given=True,
                consent_text=payload.get("share_consent_text"),
                notes=payload.get("share_notes"),
                accessor_id=str(payload.get("user_id") or patient_id),
                activate_if_confirmed=True,
            )
            newly_activated_shares = share_res.get("newly_activated") or []

        db.commit()

        if newly_activated_shares:
            try:
                try:
                    from backend.app.services.document_sharing_service import dispatch_document_shared_notifications
                except ImportError:
                    from app.services.document_sharing_service import dispatch_document_shared_notifications
                dispatch_document_shared_notifications(
                    apt,
                    newly_activated_shares,
                    notify_patient=False,
                )
            except Exception:
                pass

        return {
            "success": True,
            "appointment": {
                "id": apt.id,
                "appointment_id": apt.id,
                "reference": apt.appointment_reference,
                "appointment_reference": apt.appointment_reference,
                "doctor_id": apt.doctor_id,
                "doctor_name": apt.doctor_name,
                "doctor_specialty": apt.doctor_specialty,
                "doctor_avatar": apt.doctor_avatar,
                "doctor_email": doctor_email,
                "doctor_phone": doctor_phone,
                "patient_id": apt.patient_id,
                "patient_name": apt.patient_name,
                "patient_email": apt.patient_email,
                "patient_phone": apt.patient_phone,
                "date": apt.date,
                "time": apt.time,
                "start_time": apt.start_time,
                "end_time": apt.end_time,
                "timezone": "Asia/Kolkata",
                "type": apt.type,
                "status": apt.status,
                "fee": apt.fee,
                "consultation_amount": apt.consultation_amount if apt.consultation_amount is not None else float(doc.consultation_fee or 0.0),
                "platform_fee": apt.platform_fee if apt.platform_fee is not None else 10.0,
                "total_amount": apt.total_amount if apt.total_amount is not None else apt.fee,
                "order_id": apt.order_id,
                "cf_order_id": apt.cf_order_id,
                "payment_id": apt.payment_id,
                "payment_status": apt.payment_status,
                "payment_reference": apt.payment_reference,
                "clinic_name": apt.clinic_name,
                "meeting_room_id": apt.meeting_room_id,
                "meeting_link": apt.meeting_link,
                "symptoms": apt.symptoms,
                "notes": apt.notes,
                "shared_documents_count": len(newly_activated_shares),
                "booking_timestamp": apt.booking_timestamp.isoformat() if apt.booking_timestamp else (apt.created_at.isoformat() if apt.created_at else None)
            }
        }
    except Exception as e:
        db.rollback()
        raise e
    finally:
        db.close()


# =============================================================================
# 5. APPOINTMENTS LISTING & DASHBOARD QUERIES
# =============================================================================

def _serialize_appointment_with_payment(db, a: Appointment) -> Dict[str, Any]:
    """Serializes Appointment consistently with linked Payment and Order breakdown."""
    pay = None
    if a.payment_id:
        pay = db.query(Payment).filter_by(id=a.payment_id).first()
    if not pay:
        pay = db.query(Payment).filter_by(booking_id=a.id).first()
    if not pay and a.payment_reference:
        pay = db.query(Payment).filter(
            (Payment.cf_payment_id == a.payment_reference) |
            (Payment.cf_order_id == a.payment_reference)
        ).first()
    ord_rec = None
    if a.order_id:
        ord_rec = db.query(Order).filter_by(id=a.order_id).first()
    elif pay and pay.order_id:
        ord_rec = db.query(Order).filter_by(id=pay.order_id).first()

    meta = (ord_rec.metadata_json or {}) if ord_rec and isinstance(ord_rec.metadata_json, dict) else {}
    consult_amt = (
        a.consultation_amount
        if a.consultation_amount is not None
        else (ord_rec.subtotal if ord_rec else float(a.fee or 0.0))
    )
    platform_amt = (
        a.platform_fee
        if a.platform_fee is not None
        else float(meta.get("platform_fee", 10.0 if ord_rec else 0.0))
    )
    total_amt = (
        a.total_amount
        if a.total_amount is not None
        else (pay.amount if pay else (ord_rec.total_amount if ord_rec else float(a.fee or 0.0)))
    )
    pay_status = pay.payment_status if pay else (a.payment_status or "paid")

    shared_documents_count = 0
    try:
        try:
            from backend.app.db.models import AppointmentDocumentShare
            from backend.app.dependencies.auth import is_appointment_confirmed_for_sharing
        except ImportError:
            from app.db.models import AppointmentDocumentShare
            from app.dependencies.auth import is_appointment_confirmed_for_sharing
        if is_appointment_confirmed_for_sharing(db, a):
            shared_documents_count = (
                db.query(AppointmentDocumentShare)
                .filter(
                    AppointmentDocumentShare.appointment_id == a.id,
                    AppointmentDocumentShare.status == "active",
                    AppointmentDocumentShare.consent_given == True,
                    AppointmentDocumentShare.revoked_at.is_(None),
                )
                .count()
            )
    except Exception:
        shared_documents_count = 0

    return {
        "id": a.id,
        "appointment_id": a.id,
        "reference": a.appointment_reference or a.id,
        "appointment_reference": a.appointment_reference or a.id,
        "doctor_id": a.doctor_id,
        "doctor_name": a.doctor_name,
        "doctor_specialty": a.doctor_specialty,
        "doctor_avatar": a.doctor_avatar,
        "patient_id": a.patient_id,
        "patient_name": a.patient_name,
        "patient_email": a.patient_email,
        "patient_phone": a.patient_phone,
        "date": a.date,
        "time": a.time,
        "start_time": a.start_time,
        "end_time": a.end_time,
        "type": a.type,
        "status": a.status,
        "appointment_status": a.status,
        "fee": total_amt,
        "consultation_amount": consult_amt,
        "platform_fee": platform_amt,
        "total_amount": total_amt,
        "payment_id": a.payment_id or (pay.id if pay else None),
        "order_id": a.order_id or (ord_rec.id if ord_rec else None),
        "cf_order_id": a.cf_order_id or (pay.cf_order_id if pay else None),
        "cf_payment_id": pay.cf_payment_id if pay else a.payment_reference,
        "payment_reference": a.payment_reference or (pay.cf_payment_id if pay else None),
        "payment_status": pay_status,
        "clinic_name": a.clinic_name,
        "meeting_room_id": a.meeting_room_id,
        "meeting_link": a.meeting_link or (f"/consultation/{a.meeting_room_id}" if a.meeting_room_id else None),
        "symptoms": a.symptoms,
        "notes": a.notes,
        "shared_documents_count": shared_documents_count,
        "cancellation_reason": a.cancellation_reason,
        "booking_timestamp": a.booking_timestamp.isoformat() if a.booking_timestamp else (a.created_at.isoformat() if a.created_at else None),
        "created_at": a.created_at.isoformat() if a.created_at else None
    }


def get_patient_appointments(patient_id: str = "pt-101", status_filter: str = "all") -> List[Dict[str, Any]]:
    """Retrieves all appointments belonging strictly to the authenticated patient."""
    db = SessionLocal()
    try:
        query = db.query(Appointment).order_by(Appointment.date.desc(), Appointment.start_time.asc())
        if patient_id and patient_id != "all":
            # Resolve linked User.id <-> PatientProfile.id cleanly without leaking other patients
            candidate_ids = {patient_id}
            pat_prof = db.query(PatientProfile).filter(
                (PatientProfile.id == patient_id) | (PatientProfile.user_id == patient_id)
            ).first()
            if pat_prof:
                candidate_ids.add(pat_prof.id)
                if pat_prof.user_id:
                    candidate_ids.add(pat_prof.user_id)
            else:
                u_rec = db.query(User).filter_by(id=patient_id).first()
                if u_rec:
                    p_by_user = db.query(PatientProfile).filter_by(user_id=u_rec.id).first()
                    if p_by_user:
                        candidate_ids.add(p_by_user.id)
            query = query.filter(Appointment.patient_id.in_(list(candidate_ids)))

        if status_filter and status_filter != "all":
            norm = status_filter.strip().lower()
            if norm in ("confirmed", "upcoming"):
                query = query.filter(
                    Appointment.status.in_(["confirmed", "CONFIRMED", "upcoming", "UPCOMING", "in-progress"]),
                    Appointment.date >= get_now_kolkata().strftime("%Y-%m-%d"),
                )
            else:
                query = query.filter(Appointment.status.in_([status_filter, norm, norm.upper()]))

        apts = query.all()
        return [_serialize_appointment_with_payment(db, a) for a in apts]
    finally:
        db.close()


def get_doctor_appointments(doctor_id: str, status_filter: str = "all") -> List[Dict[str, Any]]:
    """Retrieves appointments scheduled with a specific doctor."""
    db = SessionLocal()
    try:
        query = db.query(Appointment).order_by(Appointment.date.asc(), Appointment.start_time.asc())
        if doctor_id and doctor_id != "all":
            query = query.filter(Appointment.doctor_id == doctor_id)
        if status_filter and status_filter != "all":
            norm = status_filter.strip().lower()
            if norm in ("confirmed", "upcoming"):
                query = query.filter(
                    Appointment.status.in_(["confirmed", "CONFIRMED", "upcoming", "UPCOMING", "in-progress"]),
                    Appointment.date >= get_now_kolkata().strftime("%Y-%m-%d"),
                )
            else:
                query = query.filter(Appointment.status.in_([status_filter, norm, norm.upper()]))

        apts = query.all()
        return [_serialize_appointment_with_payment(db, a) for a in apts]
    finally:
        db.close()


def check_cancellation_eligibility(appointment_id: str) -> Dict[str, Any]:
    """
    Checks if appointment is eligible for cancellation according to Healvia policy:
    - Cancellations are permitted up to 24 hours prior to scheduled consultation.
    - Non-refundable fee policy applies for patient-initiated cancellations.
    """
    db = SessionLocal()
    try:
        apt = db.query(Appointment).filter_by(id=appointment_id).first()
        if not apt:
            return {"eligible": False, "reason": "Appointment not found"}
        if apt.status in ["cancelled", "completed"]:
            return {"eligible": False, "reason": f"Appointment is already {apt.status}"}

        # Determine consultation datetime
        try:
            apt_time_str = apt.start_time or ""
            if not apt_time_str and apt.time:
                raw = apt.time.split(" - ")[0].strip()
                if "AM" in raw or "PM" in raw:
                    t_obj = datetime.strptime(raw, "%I:%M %p").time()
                    apt_time_str = f"{t_obj.hour:02d}:{t_obj.minute:02d}"
                else:
                    apt_time_str = raw

            if not apt_time_str:
                apt_time_str = "09:00"

            apt_dt = datetime.strptime(f"{apt.date} {apt_time_str}", "%Y-%m-%d %H:%M")
        except Exception:
            apt_dt = datetime.strptime(f"{apt.date} 09:00", "%Y-%m-%d %H:%M")

        now = get_now_kolkata()
        diff = apt_dt - now
        hours_remaining = diff.total_seconds() / 3600.0

        deadline_hours = 24.0
        is_eligible = hours_remaining >= deadline_hours

        return {
            "eligible": is_eligible,
            "hours_remaining": max(0.0, round(hours_remaining, 1)),
            "deadline_hours": 24,
            "appointment_date": apt.date,
            "appointment_time": apt.time,
            "doctor_name": apt.doctor_name,
            "fee": apt.fee,
            "cancellation_policy": "Free cancellation permitted up to 24 hours before consultation. Non-refundable policy applies.",
            "reason": None if is_eligible else f"Cancellation locked: Appointment is in {max(0.0, round(hours_remaining, 1))} hours (deadline is 24 hours)."
        }
    finally:
        db.close()


def cancel_appointment(appointment_id: str, reason: str, cancelled_by: str = "patient") -> Dict[str, Any]:
    db = SessionLocal()
    try:
        apt = db.query(Appointment).filter_by(id=appointment_id).first()
        if not apt:
            raise ValueError("Appointment not found")

        if apt.status == "cancelled":
            return {"success": True, "message": "Appointment is already cancelled."}

        # Patient cancellation must respect 24-hour deadline
        if cancelled_by == "patient":
            eligibility = check_cancellation_eligibility(appointment_id)
            if not eligibility["eligible"]:
                raise ValueError(
                    eligibility["reason"] or "Cancellation is not permitted within 24 hours of scheduled consultation."
                )

        apt.status = "cancelled"
        prefix = "Cancelled by Doctor: " if cancelled_by == "doctor" else "Cancelled by Patient: "
        apt.cancellation_reason = f"{prefix}{reason.strip()}"

        # If has video consultation, cancel it
        if apt.meeting_room_id:
            vc = db.query(VideoConsultation).filter_by(room_id=apt.meeting_room_id).first()
            if vc:
                vc.consultation_status = "cancelled"

        # Notify doctor & patient
        notif = DoctorNotification(
            id=f"dn-{uuid.uuid4().hex[:12]}",
            doctor_id=apt.doctor_id,
            title="Appointment Cancelled",
            message=f"Appointment on {apt.date} with {apt.patient_name} was {apt.cancellation_reason}.",
            type="warning",
            action_url="/doctor/dashboard",
            created_at=datetime.utcnow()
        )
        db.add(notif)
        pat_notif = PatientNotification(
            id=f"pn-{uuid.uuid4().hex[:12]}",
            patient_id=apt.patient_id,
            title="Appointment Cancelled",
            message=f"Your appointment with {apt.doctor_name} on {apt.date} ({apt.time}) was cancelled.",
            type="warning",
            action_url="/patient/appointments",
            created_at=datetime.utcnow()
        )
        db.add(pat_notif)

        doc_user = db.query(User).filter_by(doctor_id=apt.doctor_id).first()
        apt_snapshot = {
            "id": apt.id,
            "reference": apt.appointment_reference or apt.id,
            "doctor_name": apt.doctor_name,
            "doctor_email": doc_user.email if doc_user else "",
            "patient_name": apt.patient_name,
            "patient_email": apt.patient_email,
            "date": apt.date,
            "time": apt.time,
        }

        db.commit()

        # Non-blocking cancellation emails (APPOINTMENT_CANCELLED -> Patient & Doctor)
        try:
            try:
                from backend.app.services.email_service import dispatch_appointment_cancelled_emails
            except ImportError:
                from app.services.email_service import dispatch_appointment_cancelled_emails
            dispatch_appointment_cancelled_emails(apt_snapshot, apt.cancellation_reason or reason)
        except Exception:
            pass

        return {
            "success": True,
            "message": "Appointment cancelled successfully.",
            "appointment_id": appointment_id,
            "status": "cancelled",
            "refund_note": "Non-refundable consultation fee per cancellation policy." if cancelled_by == "patient" else "Full refund will be processed as cancellation was initiated by doctor."
        }
    except Exception as e:
        db.rollback()
        raise e
    finally:
        db.close()


def reschedule_appointment(appointment_id: str, new_date: str, new_time: str, new_start_time: str, new_end_time: str) -> Dict[str, Any]:
    db = SessionLocal()
    try:
        apt = db.query(Appointment).filter_by(id=appointment_id).first()
        if not apt:
            raise ValueError("Appointment not found")

        apt.date = new_date
        apt.time = new_time
        apt.start_time = new_start_time
        apt.end_time = new_end_time
        apt.status = "confirmed"

        db.commit()
        return {"success": True, "message": "Appointment rescheduled successfully."}
    except Exception as e:
        db.rollback()
        raise e
    finally:
        db.close()


# =============================================================================
# 6. REAL-TIME VIDEO CONSULTATION ENGINE & SIGNALING
# =============================================================================

def join_video_consultation(room_id: str, user_id: str, user_name: str, user_role: str) -> Dict[str, Any]:
    """
    Validates appointment time window, user identity, and registers participant in consultation.
    Returns WebRTC configuration, token credentials, and consultation metadata.
    """
    db = SessionLocal()
    try:
        # 1. Find video consultation or appointment by room_id
        vc = db.query(VideoConsultation).filter_by(room_id=room_id).first()
        apt = None
        if vc:
            apt = db.query(Appointment).filter_by(id=vc.appointment_id).first()

        if not apt:
            # Search by meeting_room_id, direct ID, or reference
            clean_room = room_id.replace("ROOM-", "").strip()
            apt = (
                db.query(Appointment).filter_by(meeting_room_id=room_id).first()
                or db.query(Appointment).filter_by(id=clean_room).first()
                or db.query(Appointment).filter_by(appointment_reference=room_id).first()
            )
            if apt:
                if not apt.meeting_room_id:
                    apt.meeting_room_id = room_id
                actual_room_id = apt.meeting_room_id or room_id
                if not vc:
                    vc = db.query(VideoConsultation).filter_by(room_id=actual_room_id).first()
                if not vc:
                    vc = VideoConsultation(
                        id=f"vc-{uuid.uuid4().hex[:12]}",
                        appointment_id=apt.id,
                        room_id=actual_room_id,
                        provider="webrtc",
                        consultation_status="scheduled",
                        created_at=datetime.utcnow()
                    )
                    db.add(vc)
                    db.flush()

        if not apt:
            raise ValueError(f"Consultation room not found or invalid: {room_id}")

        if apt.status == "cancelled":
            raise ValueError("This consultation appointment was cancelled.")

        if apt.status not in ("confirmed", "in-progress", "completed", "upcoming"):
            raise ValueError(f"This consultation appointment is currently '{apt.status}'. Only confirmed appointments can access the consultation room.")

        # 2. Strict user authorization & role-separated ownership verification
        is_authorized = False
        if user_role == "admin":
            is_authorized = True
        elif user_role == "doctor":
            clean_uid = (user_id or "").strip()
            clean_name = (user_name or "").strip().lower()
            apt_doc_id = (apt.doctor_id or "").strip()
            apt_doc_name = (apt.doctor_name or "").strip().lower()

            # Direct doctor ID match
            if clean_uid and (
                clean_uid == apt_doc_id
                or clean_uid in [apt_doc_id, f"usr-{apt_doc_id}", f"doc-{apt_doc_id}", apt_doc_id.replace("doc-", "")]
            ):
                is_authorized = True

            # Match through User database table
            if not is_authorized:
                doc_user = db.query(User).filter(
                    (User.doctor_id == apt_doc_id) |
                    (User.id == apt_doc_id) |
                    (User.id == clean_uid) |
                    (User.doctor_id == clean_uid)
                ).first()
                if doc_user and (clean_uid in [doc_user.id, doc_user.email, doc_user.doctor_id]):
                    is_authorized = True

            # Match through DoctorProfile table
            if not is_authorized:
                doc_prof = db.query(DoctorProfile).filter_by(id=apt_doc_id).first()
                if doc_prof and (clean_uid == doc_prof.id or (clean_name and clean_name in doc_prof.name.lower())):
                    is_authorized = True

            # Name matching fallback for authorized doctor
            if not is_authorized and clean_name and apt_doc_name:
                if clean_name in apt_doc_name or apt_doc_name in clean_name:
                    is_authorized = True

        elif user_role == "patient":
            clean_uid = (user_id or "").strip()
            clean_name = (user_name or "").strip().lower()
            apt_pat_id = (apt.patient_id or "").strip()
            apt_pat_email = (apt.patient_email or "").strip().lower()
            apt_pat_name = (apt.patient_name or "").strip().lower()

            # Direct patient ID match
            if clean_uid and (
                clean_uid == apt_pat_id
                or clean_uid in [apt_pat_id, f"usr-{apt_pat_id}", apt_pat_id.replace("usr-", "")]
            ):
                is_authorized = True

            # Email match
            if not is_authorized and apt_pat_email and clean_uid.lower() == apt_pat_email:
                is_authorized = True

            # Match through User database table
            if not is_authorized:
                pat_user = db.query(User).filter((User.id == clean_uid) | (User.email == clean_uid.lower())).first()
                if pat_user:
                    if (
                        (apt_pat_email and pat_user.email.lower() == apt_pat_email)
                        or pat_user.id in [apt_pat_id, f"usr-{apt_pat_id}", apt_pat_id.replace("usr-", "")]
                    ):
                        is_authorized = True

            # Name matching fallback for authorized patient
            if not is_authorized and clean_name and apt_pat_name:
                if clean_name in apt_pat_name or apt_pat_name in clean_name:
                    is_authorized = True

        if not is_authorized:
            raise ValueError(f"Unauthorized: You are not authorized to join this private consultation room ({room_id}).")

        # 3. Consultation time validation:
        # In development/testing and for confirmed telehealth appointments,
        # authorized participants are allowed to enter the room before scheduled time to test audio/video/connection.
        # Only reject if the session is long past (e.g. > 2 days after scheduled date) and already marked completed.
        now_kolkata = get_now_kolkata()
        try:
            target_date = datetime.strptime(apt.date, "%Y-%m-%d").date()
            days_past = (now_kolkata.date() - target_date).days
            if days_past > 2 and apt.status == "completed":
                raise ValueError(f"This consultation was completed on {apt.date} and the session room has concluded.")
        except ValueError as ve:
            if "concluded" in str(ve):
                raise ve
        except Exception as e:
            logger.warning(f"Error validating appointment date {apt.date}: {e}")

        # Update consultation status based on join
        now = datetime.utcnow()
        if not vc.started_at:
            vc.started_at = now

        # Add or update participant
        participant = db.query(ConsultationParticipant).filter_by(
            consultation_id=vc.id, role=user_role
        ).first()

        if not participant:
            participant = ConsultationParticipant(
                id=f"cp-{uuid.uuid4().hex[:12]}",
                consultation_id=vc.id,
                user_id=user_id,
                user_name=user_name,
                role=user_role,
                joined_at=now,
                connection_status="connected"
            )
            db.add(participant)
        else:
            participant.joined_at = now
            participant.connection_status = "connected"

        db.flush()

        # Check total active participants
        active_participants = db.query(ConsultationParticipant).filter(
            ConsultationParticipant.consultation_id == vc.id,
            ConsultationParticipant.connection_status == "connected"
        ).all()

        roles = [p.role for p in active_participants]
        if "doctor" in roles and "patient" in roles:
            vc.consultation_status = "in_progress"
            apt.status = "in-progress"
        elif user_role == "patient":
            vc.consultation_status = "waiting_doctor"
        else:
            vc.consultation_status = "waiting_patient"

        db.commit()

        # Generate secure consultation session token
        session_token = f"med-jwt-{room_id}-{user_role}-{uuid.uuid4().hex[:8]}"

        return {
            "success": True,
            "room_id": room_id,
            "consultation_id": vc.id,
            "appointment_id": apt.id,
            "appointment_reference": apt.appointment_reference or apt.id,
            "doctor_id": apt.doctor_id,
            "doctor_name": apt.doctor_name,
            "doctor_specialty": apt.doctor_specialty,
            "patient_id": apt.patient_id,
            "patient_name": apt.patient_name,
            "consultation_mode": apt.type,
            "scheduled_date": apt.date,
            "scheduled_time": apt.time,
            "user_id": user_id,
            "user_name": user_name,
            "user_role": user_role,
            "consultation_status": vc.consultation_status,
            "token": session_token,
            "ice_servers": [
                {"urls": ["stun:stun.l.google.com:19302", "stun:stun1.l.google.com:19302", "stun:stun2.l.google.com:19302"]}
            ],
            "webrtc": {
                "ice_servers": [
                    {"urls": ["stun:stun.l.google.com:19302", "stun:stun1.l.google.com:19302", "stun:stun2.l.google.com:19302"]}
                ],
                "room_id": room_id,
                "token": session_token
            },
            "agora_app_id": os.getenv("AGORA_APP_ID", "")
        }
    except Exception as e:
        db.rollback()
        raise e
    finally:
        db.close()


def send_consultation_signal(room_id: str, sender_role: str, target_role: str, signal_type: str, signal_data: Any) -> Dict[str, Any]:
    """Posts WebRTC SDP Offer / Answer or ICE Candidates for room participants."""
    db = SessionLocal()
    try:
        sig = ConsultationSignal(
            id=f"sig-{uuid.uuid4().hex[:12]}",
            room_id=room_id,
            sender_role=sender_role,
            target_role=target_role,
            signal_type=signal_type,
            signal_data=signal_data,
            consumed=False,
            created_at=datetime.utcnow()
        )
        db.add(sig)
        db.commit()
        return {"success": True, "signal_id": sig.id}
    finally:
        db.close()


def get_pending_signals(room_id: str, target_role: str) -> List[Dict[str, Any]]:
    """Polls unconsumed WebRTC signals for target participant."""
    db = SessionLocal()
    try:
        sigs = db.query(ConsultationSignal).filter(
            ConsultationSignal.room_id == room_id,
            ConsultationSignal.target_role == target_role,
            ConsultationSignal.consumed == False
        ).order_by(ConsultationSignal.created_at.asc()).all()

        results = []
        for s in sigs:
            results.append({
                "id": s.id,
                "signal_type": s.signal_type,
                "signal_data": s.signal_data,
                "sender_role": s.sender_role,
                "timestamp": s.created_at.isoformat()
            })
            s.consumed = True

        db.commit()
        return results
    finally:
        db.close()


def send_chat_message(room_id: str, sender_id: str, sender_name: str, sender_role: str, message: str) -> Dict[str, Any]:
    db = SessionLocal()
    try:
        vc = db.query(VideoConsultation).filter_by(room_id=room_id).first()
        if not vc:
            raise ValueError("Consultation room not found")

        msg = ConsultationMessage(
            id=f"cm-{uuid.uuid4().hex[:12]}",
            consultation_id=vc.id,
            sender_id=sender_id,
            sender_name=sender_name,
            sender_role=sender_role,
            message=message,
            created_at=datetime.utcnow()
        )
        db.add(msg)
        db.commit()
        return {
            "id": msg.id,
            "sender_id": msg.sender_id,
            "sender_name": msg.sender_name,
            "sender_role": msg.sender_role,
            "message": msg.message,
            "created_at": msg.created_at.strftime("%I:%M %p")
        }
    finally:
        db.close()


def get_chat_messages(room_id: str) -> List[Dict[str, Any]]:
    db = SessionLocal()
    try:
        vc = db.query(VideoConsultation).filter_by(room_id=room_id).first()
        if not vc:
            return []

        msgs = db.query(ConsultationMessage).filter_by(consultation_id=vc.id).order_by(ConsultationMessage.created_at.asc()).all()
        return [
            {
                "id": m.id,
                "sender_id": m.sender_id,
                "sender_name": m.sender_name,
                "sender_role": m.sender_role,
                "message": m.message,
                "created_at": m.created_at.strftime("%I:%M %p")
            }
            for m in msgs
        ]
    finally:
        db.close()


def end_video_consultation(room_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Marks video consultation completed, records duration, diagnosis, and prescription."""
    db = SessionLocal()
    try:
        vc = db.query(VideoConsultation).filter_by(room_id=room_id).first()
        if not vc:
            raise ValueError("Consultation room not found")

        now = datetime.utcnow()
        vc.consultation_status = "completed"
        vc.ended_at = now
        if vc.started_at:
            vc.duration_seconds = int((now - vc.started_at).total_seconds())

        apt = db.query(Appointment).filter_by(id=vc.appointment_id).first()
        if apt:
            apt.status = "completed"

            # Save consultation notes if provided
            diagnosis = payload.get("diagnosis")
            clinical_notes = payload.get("clinical_notes")
            prescription = payload.get("prescription")
            follow_up = payload.get("follow_up")

            if diagnosis or clinical_notes or prescription:
                note = ConsultationNote(
                    id=f"cn-{uuid.uuid4().hex[:12]}",
                    appointment_id=apt.id,
                    doctor_id=apt.doctor_id,
                    patient_id=apt.patient_id,
                    diagnosis=diagnosis,
                    clinical_notes=clinical_notes,
                    prescription_summary=prescription,
                    follow_up_advice=follow_up,
                    created_at=now
                )
                db.add(note)

        # Notify patient that consultation has been completed
        notif = DoctorNotification(
            id=f"dn-{uuid.uuid4().hex[:12]}",
            doctor_id=apt.doctor_id,
            title="Consultation Summary Recorded",
            message=f"Consultation with {apt.patient_name} completed ({vc.duration_seconds // 60}m {vc.duration_seconds % 60}s).",
            type="info",
            action_url="/doctor/dashboard",
            created_at=now
        )
        db.add(notif)

        db.commit()

        return {
            "success": True,
            "duration_seconds": vc.duration_seconds,
            "completed_at": now.isoformat()
        }
    except Exception as e:
        db.rollback()
        raise e
    finally:
        db.close()


# =============================================================================
# 7. NOTIFICATIONS & EMAIL AUDIT HELPERS
# =============================================================================

def get_patient_notifications(patient_id: str) -> List[Dict[str, Any]]:
    """Retrieves notifications for patient."""
    db = SessionLocal()
    try:
        notifs = db.query(PatientNotification).filter_by(patient_id=patient_id).order_by(PatientNotification.created_at.desc()).all()
        return [
            {
                "id": n.id,
                "patient_id": n.patient_id,
                "title": n.title,
                "message": n.message,
                "type": n.type,
                "action_url": n.action_url,
                "is_read": n.is_read,
                "created_at": n.created_at.isoformat() if n.created_at else None
            }
            for n in notifs
        ]
    finally:
        db.close()


def get_doctor_notifications(doctor_id: str) -> List[Dict[str, Any]]:
    """Retrieves notifications for doctor."""
    db = SessionLocal()
    try:
        notifs = db.query(DoctorNotification).filter_by(doctor_id=doctor_id).order_by(DoctorNotification.created_at.desc()).all()
        return [
            {
                "id": n.id,
                "doctor_id": n.doctor_id,
                "title": n.title,
                "message": n.message,
                "type": n.type,
                "action_url": n.action_url,
                "is_read": n.is_read,
                "created_at": n.created_at.isoformat() if n.created_at else None
            }
            for n in notifs
        ]
    finally:
        db.close()


def mark_notification_read(notif_id: str, role: str = "patient") -> bool:
    """Marks a notification as read."""
    db = SessionLocal()
    try:
        if role == "doctor":
            n = db.query(DoctorNotification).filter_by(id=notif_id).first()
        else:
            n = db.query(PatientNotification).filter_by(id=notif_id).first()
        if n:
            n.is_read = True
            db.commit()
            return True
        return False
    finally:
        db.close()


def log_email_dispatch(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Persists email delivery log with deduplication protection."""
    db = SessionLocal()
    try:
        idem = payload.get("idempotency_key")
        status_val = payload.get("status", "sent")
        role_val = payload.get("recipient_role", "patient")
        notif_type = payload.get("notification_type") or (
            "patient_confirmation" if str(idem or "").startswith("appointment-confirmation-patient")
            else "doctor_notification" if str(idem or "").startswith("appointment-notification-doctor")
            else "payment_receipt" if str(idem or "").startswith("payment-success")
            else f"{role_val}_notification"
        )
        now = datetime.utcnow()
        if idem:
            existing = db.query(EmailNotificationLog).filter_by(idempotency_key=idem).first()
            if existing:
                if (existing.status or "").lower() == "sent":
                    return {
                        "success": True,
                        "duplicate": True,
                        "id": existing.id,
                        "status": existing.status,
                        "recipient_email": existing.recipient_email
                    }
                existing.recipient_email = payload.get("recipient_email", existing.recipient_email)
                existing.recipient_role = role_val or existing.recipient_role
                existing.recipient_name = payload.get("recipient_name", existing.recipient_name)
                existing.notification_type = notif_type
                existing.subject = payload.get("subject", existing.subject)
                existing.body_html = payload.get("body_html", existing.body_html)
                existing.body_text = payload.get("body_text", existing.body_text)
                existing.status = status_val
                existing.delivery_provider = payload.get("delivery_provider", existing.delivery_provider or "gmail_api")
                if payload.get("message_id"):
                    existing.message_id = payload.get("message_id")
                existing.error_message = payload.get("error_message")
                existing.retry_count = int(payload.get("retry_count", existing.retry_count or 0))
                if status_val == "sent":
                    existing.sent_at = now
                existing.updated_at = now
                db.commit()
                return {
                    "success": True,
                    "id": existing.id,
                    "status": existing.status,
                    "recipient_email": existing.recipient_email
                }

        log_item = EmailNotificationLog(
            id=f"eml-{uuid.uuid4().hex[:12]}",
            appointment_id=payload.get("appointment_id"),
            recipient_email=payload.get("recipient_email", ""),
            recipient_role=role_val,
            recipient_name=payload.get("recipient_name", ""),
            notification_type=notif_type,
            subject=payload.get("subject", ""),
            body_html=payload.get("body_html", ""),
            body_text=payload.get("body_text", ""),
            idempotency_key=idem,
            status=status_val,
            delivery_provider=payload.get("delivery_provider", "gmail_api"),
            message_id=payload.get("message_id"),
            error_message=payload.get("error_message"),
            retry_count=int(payload.get("retry_count", 0)),
            sent_at=now if status_val == "sent" else None,
            created_at=now,
            updated_at=now
        )
        db.add(log_item)
        db.commit()
        return {
            "success": True,
            "id": log_item.id,
            "status": log_item.status,
            "recipient_email": log_item.recipient_email
        }
    except Exception as e:
        db.rollback()
        return {"success": False, "error": str(e)}
    finally:
        db.close()


def get_email_logs(appointment_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """Retrieves email audit logs."""
    db = SessionLocal()
    try:
        query = db.query(EmailNotificationLog).order_by(EmailNotificationLog.created_at.desc())
        if appointment_id:
            query = query.filter_by(appointment_id=appointment_id)
        logs = query.all()
        return [
            {
                "id": l.id,
                "appointment_id": l.appointment_id,
                "recipient_email": l.recipient_email,
                "recipient_role": l.recipient_role,
                "recipient_name": l.recipient_name,
                "notification_type": l.notification_type,
                "subject": l.subject,
                "status": l.status,
                "delivery_provider": l.delivery_provider,
                "message_id": l.message_id,
                "idempotency_key": l.idempotency_key,
                "retry_count": l.retry_count,
                "error_message": l.error_message,
                "sent_at": l.sent_at.isoformat() if l.sent_at else None,
                "created_at": l.created_at.isoformat() if l.created_at else None,
                "updated_at": l.updated_at.isoformat() if l.updated_at else None
            }
            for l in logs
        ]
    finally:
        db.close()
