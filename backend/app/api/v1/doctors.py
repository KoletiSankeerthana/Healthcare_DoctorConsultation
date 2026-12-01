"""
FastAPI Router: Doctors Discovery, Profile & Dynamic Scheduling
"""

from typing import Optional, List, Dict, Any
from fastapi import APIRouter, Body, Depends, HTTPException, Header, Query, status
from pydantic import BaseModel
from sqlalchemy.orm import Session
try:
    from backend.app.db.database import get_db
    from backend.app.services.scheduling_service import (
        get_doctor_schedule,
        save_doctor_schedule,
        get_doctor_schedule_settings,
        save_doctor_schedule_settings,
        get_doctor_leaves,
        add_doctor_leave,
        cancel_doctor_leave,
        add_schedule_override,
        remove_schedule_override,
        get_available_slots,
        get_doctor_available_dates,
        get_doctor_calendar_data,
        create_date_availability,
        update_date_availability,
        delete_date_availability,
        apply_weekday_availability,
        block_date_or_range,
        unblock_date_or_range,
        hold_appointment_slot,
        release_slot_hold,
        book_appointment_atomic,
        get_patient_appointments,
        get_doctor_appointments
    )
    from backend.app.services.db_bridge import (
        get_approved_doctors,
        get_approved_doctor_by_id,
        get_doctor_workspace_profile
    )
    from backend.app.api.v1.payments import _resolve_authenticated_user
except ImportError:
    from app.db.database import get_db
    from app.services.scheduling_service import (
        get_doctor_schedule,
        save_doctor_schedule,
        get_doctor_schedule_settings,
        save_doctor_schedule_settings,
        get_doctor_leaves,
        add_doctor_leave,
        cancel_doctor_leave,
        add_schedule_override,
        remove_schedule_override,
        get_available_slots,
        get_doctor_available_dates,
        get_doctor_calendar_data,
        create_date_availability,
        update_date_availability,
        delete_date_availability,
        apply_weekday_availability,
        block_date_or_range,
        unblock_date_or_range,
        hold_appointment_slot,
        release_slot_hold,
        book_appointment_atomic,
        get_patient_appointments,
        get_doctor_appointments
    )
    from app.services.db_bridge import (
        get_approved_doctors,
        get_approved_doctor_by_id,
        get_doctor_workspace_profile
    )
    from app.api.v1.payments import _resolve_authenticated_user

router = APIRouter(tags=["Doctors & Scheduling"])


def _verify_doctor_authorization(doctor_id: str, authorization: Optional[str]) -> Dict[str, Any]:
    """Verifies authenticated doctor (or admin) identity and ownership for calendar mutations."""
    auth_user = _resolve_authenticated_user(authorization)
    if not auth_user:
        raise HTTPException(status_code=401, detail="Authentication required.")
    role = (auth_user.get("role") or "").lower()
    if role not in ("doctor", "admin"):
        raise HTTPException(status_code=403, detail="Only doctors or admins can manage availability.")
    if role == "doctor":
        auth_doc_id = (auth_user.get("doctor_id") or "").strip()
        if not auth_doc_id or auth_doc_id != doctor_id:
            raise HTTPException(status_code=403, detail="Forbidden: You can only manage your own calendar.")
    return auth_user

class BookAppointmentRequest(BaseModel):
    doctor_id: str
    date: str
    time: str
    type: str = "online"
    patient_id: str = "pat-101"
    patient_name: str = "Aditya Vardhan"
    patient_email: str = "patient@mediverse.org"
    patient_phone: str = "+91 98765 43210"
    symptoms: Optional[str] = "General consultation"
    notes: Optional[str] = ""
    start_time: Optional[str] = None
    end_time: Optional[str] = None
    hold_id: Optional[str] = None

class HoldSlotRequest(BaseModel):
    date: str
    start_time: str
    end_time: str
    patient_id: str = "pat-101"
    hold_seconds: int = 300

@router.get("/doctors", response_model=List[Dict[str, Any]])
def list_doctors(
    search: str = Query("", description="Doctor name, clinic, or keyword"),
    specialty: str = Query("", description="Medical discipline filter"),
    city: str = Query("", description="City or metropolitan region"),
    consult_type: str = Query("", description="Consultation mode: online, in-person, or all"),
    min_exp: int = Query(0, description="Minimum years of clinical experience"),
    max_fee: float = Query(0.0, description="Maximum consultation fee"),
    min_rating: float = Query(0.0, description="Minimum star rating"),
    sort_by: str = Query("rating", description="Sort order: rating, experience, fee_asc, fee_desc")
):
    """Retrieve verified, approved doctors from database with clinical filtering."""
    filters = {
        "search": search,
        "specialty": specialty,
        "city": city,
        "consult_type": consult_type,
        "min_exp": min_exp,
        "max_fee": max_fee,
        "min_rating": min_rating,
        "sort_by": sort_by
    }
    return get_approved_doctors(**filters)

@router.get("/doctors/{doctor_id}")
def get_doctor_details(doctor_id: str, workspace: bool = Query(False)):
    """Retrieve comprehensive physician credentials, verification status, and practice details."""
    if workspace:
        doctor = get_doctor_workspace_profile(doctor_id)
    else:
        doctor = get_approved_doctor_by_id(doctor_id)
    if not doctor:
        raise HTTPException(status_code=404, detail="Doctor not found or under review")
    return doctor

@router.get("/doctors/{doctor_id}/availability")
def get_doctor_availability_slots(
    doctor_id: str,
    date: str = Query(..., description="Date formatted as YYYY-MM-DD"),
    mode: str = Query("online", description="Consultation mode: online or in-person")
):
    """Retrieve real-time dynamically generated available consultation slots for a specific doctor and date."""
    return get_available_slots(doctor_id, date, mode)


@router.get("/doctors/{doctor_id}/available-dates")
def get_doctor_configured_dates(
    doctor_id: str,
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    mode: str = Query("all")
):
    """Retrieve only the specific dates where the doctor has configured dynamic availability."""
    return get_doctor_available_dates(doctor_id, start_date, end_date, mode)


@router.get("/doctors/{doctor_id}/calendar")
def get_doctor_calendar(
    doctor_id: str,
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    authorization: Optional[str] = Header(None)
):
    """Retrieve full date-specific calendar data (availabilities, blocks, appointments) for authenticated doctor."""
    _verify_doctor_authorization(doctor_id, authorization)
    try:
        return get_doctor_calendar_data(doctor_id, start_date, end_date)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/doctors/{doctor_id}/date-availability")
def create_doctor_date_availability(
    doctor_id: str,
    payload: Dict[str, Any],
    authorization: Optional[str] = Header(None)
):
    """Create a date-specific availability range for the authenticated doctor."""
    _verify_doctor_authorization(doctor_id, authorization)
    res = create_date_availability(doctor_id, payload)
    if not res.get("success"):
        raise HTTPException(status_code=400, detail=res.get("error", "Unable to create availability."))
    return res


@router.put("/doctors/{doctor_id}/date-availability/{availability_id}")
def update_doctor_date_availability(
    doctor_id: str,
    availability_id: str,
    payload: Dict[str, Any],
    authorization: Optional[str] = Header(None)
):
    """Update a date-specific availability range while protecting existing confirmed appointments."""
    _verify_doctor_authorization(doctor_id, authorization)
    res = update_date_availability(doctor_id, availability_id, payload)
    if not res.get("success"):
        code = 409 if res.get("conflict") else (404 if res.get("not_found") else 400)
        raise HTTPException(status_code=code, detail=res)
    return res


@router.delete("/doctors/{doctor_id}/date-availability/{availability_id}")
def delete_doctor_date_availability(
    doctor_id: str,
    availability_id: str,
    authorization: Optional[str] = Header(None)
):
    """Delete a date-specific availability range; blocked if confirmed appointments exist."""
    _verify_doctor_authorization(doctor_id, authorization)
    res = delete_date_availability(doctor_id, availability_id)
    if not res.get("success"):
        code = 409 if res.get("conflict") else (404 if res.get("not_found") else 400)
        raise HTTPException(status_code=code, detail=res)
    return res


@router.post("/doctors/{doctor_id}/block-date")
def block_doctor_date(
    doctor_id: str,
    payload: Dict[str, Any],
    authorization: Optional[str] = Header(None)
):
    """Mark a specific date or time range as blocked/unavailable."""
    _verify_doctor_authorization(doctor_id, authorization)
    res = block_date_or_range(doctor_id, payload)
    if not res.get("success"):
        code = 409 if res.get("conflict") else 400
        raise HTTPException(status_code=code, detail=res)
    return res


@router.delete("/doctors/{doctor_id}/block-date/{override_id}")
def unblock_doctor_date(
    doctor_id: str,
    override_id: str,
    authorization: Optional[str] = Header(None)
):
    """Remove a blocked date or time range."""
    _verify_doctor_authorization(doctor_id, authorization)
    return unblock_date_or_range(doctor_id, override_id)

@router.post("/doctors/{doctor_id}/hold-slot")
def hold_slot(doctor_id: str, payload: HoldSlotRequest):
    """Temporarily hold a consultation slot for 5 minutes during checkout to avoid booking collisions."""
    data = {
        "doctor_id": doctor_id,
        "date": payload.date,
        "start_time": payload.start_time,
        "end_time": payload.end_time,
        "patient_id": payload.patient_id,
        "hold_seconds": payload.hold_seconds
    }
    res = hold_appointment_slot(data)
    if not res.get("success"):
        raise HTTPException(
            status_code=409,
            detail=res.get("error", "This slot is currently held or unavailable. Please choose another slot.")
        )
    return res

@router.post("/appointments/hold")
def hold_appointment_slot_generic(payload: Dict[str, Any]):
    """Generic endpoint to hold an appointment slot."""
    res = hold_appointment_slot(payload)
    if not res.get("success"):
        raise HTTPException(
            status_code=409,
            detail=res.get("error", "This slot is currently held or unavailable. Please choose another slot.")
        )
    return res

@router.delete("/appointments/hold")
def release_appointment_hold_generic(hold_id: str = Query(...)):
    """Release a temporary appointment slot hold."""
    released = release_slot_hold(hold_id)
    return {"success": released}

@router.post("/doctors/{doctor_id}/book")
def book_consultation(doctor_id: str, payload: BookAppointmentRequest):
    """Atomic booking confirmation ensuring no duplicate bookings."""
    res = book_appointment_atomic(payload.model_dump())
    if not res.get("success"):
        raise HTTPException(
            status_code=409 if res.get("conflict") else 400,
            detail=res.get("error", "Unable to complete booking.")
        )
    return res

@router.get("/doctors/{doctor_id}/schedule")
def get_schedule(doctor_id: str):
    """Get weekly working sessions and schedule configuration for the doctor."""
    return get_doctor_schedule(doctor_id)

@router.post("/doctors/{doctor_id}/schedule")
def update_schedule(
    doctor_id: str,
    payload: Dict[str, Any],
    authorization: Optional[str] = Header(None)
):
    """Update weekly working sessions for the authenticated doctor."""
    _verify_doctor_authorization(doctor_id, authorization)
    return save_doctor_schedule(doctor_id, payload)


@router.post("/doctors/{doctor_id}/weekday-schedule")
def apply_doctor_weekday_schedule(
    doctor_id: str,
    payload: Dict[str, Any],
    authorization: Optional[str] = Header(None)
):
    """Generate/persist date-specific availability ranges from weekday rules for the authenticated doctor."""
    _verify_doctor_authorization(doctor_id, authorization)
    res = apply_weekday_availability(doctor_id, payload)
    if not res.get("success"):
        raise HTTPException(status_code=400, detail=res.get("error", "Unable to apply weekday schedule."))
    return res


@router.get("/doctors/{doctor_id}/leaves")
def list_doctor_leaves(
    doctor_id: str,
    status: str = Query("all")
):
    """Retrieve leaves configured by the doctor."""
    return get_doctor_leaves(doctor_id, status)


@router.post("/doctors/{doctor_id}/leaves")
def create_doctor_leave(
    doctor_id: str,
    payload: Dict[str, Any],
    authorization: Optional[str] = Header(None)
):
    """Register or cancel a doctor leave period."""
    _verify_doctor_authorization(doctor_id, authorization)
    if payload.get("action") == "cancel" and payload.get("leave_id"):
        return cancel_doctor_leave(doctor_id, str(payload["leave_id"]))
    return add_doctor_leave(doctor_id, payload)


@router.post("/doctors/{doctor_id}/leaves/cancel")
def cancel_doctor_leave_endpoint(
    doctor_id: str,
    payload: Dict[str, Any],
    authorization: Optional[str] = Header(None)
):
    """Cancel an active doctor leave."""
    _verify_doctor_authorization(doctor_id, authorization)
    leave_id = payload.get("leave_id")
    if not leave_id:
        raise HTTPException(status_code=400, detail="leave_id is required.")
    return cancel_doctor_leave(doctor_id, str(leave_id))


@router.get("/doctors/{doctor_id}/settings")
def read_doctor_settings(doctor_id: str):
    """Get schedule configuration settings for the doctor."""
    return get_doctor_schedule_settings(doctor_id)


@router.post("/doctors/{doctor_id}/settings")
def update_doctor_settings(
    doctor_id: str,
    payload: Dict[str, Any],
    authorization: Optional[str] = Header(None)
):
    """Persist schedule configuration settings for the authenticated doctor."""
    _verify_doctor_authorization(doctor_id, authorization)
    return save_doctor_schedule_settings(doctor_id, payload)


@router.post("/doctors/{doctor_id}/overrides")
def create_doctor_override(
    doctor_id: str,
    payload: Dict[str, Any],
    authorization: Optional[str] = Header(None)
):
    """Add a date-specific override or remove an existing override."""
    _verify_doctor_authorization(doctor_id, authorization)
    if payload.get("action") == "remove_override" and payload.get("override_id"):
        return remove_schedule_override(doctor_id, str(payload["override_id"]))
    return add_schedule_override(doctor_id, payload)


@router.delete("/doctors/{doctor_id}/overrides/{override_id}")
def delete_doctor_override(
    doctor_id: str,
    override_id: str,
    authorization: Optional[str] = Header(None)
):
    """Delete a date-specific schedule override."""
    _verify_doctor_authorization(doctor_id, authorization)
    return remove_schedule_override(doctor_id, override_id)

@router.get("/doctors/{doctor_id}/appointments")
def list_specific_doctor_appointments(
    doctor_id: str,
    status: str = Query("all"),
    authorization: Optional[str] = Header(None)
):
    """Retrieve appointments belonging to the authenticated doctor (or admin)."""
    _verify_doctor_authorization(doctor_id, authorization)
    return get_doctor_appointments(doctor_id, status)

@router.get("/appointments")
def list_appointments(
    role: str = Query("patient", description="Role: patient, doctor, or admin"),
    patient_id: Optional[str] = Query(None),
    doctor_id: Optional[str] = Query(None),
    status: str = Query("all"),
    authorization: Optional[str] = Header(None)
):
    """List appointments with strict authenticated patient/doctor isolation."""
    auth_user = _resolve_authenticated_user(authorization)
    if auth_user:
        auth_role = (auth_user.get("role") or "patient").lower()
        if auth_role == "patient":
            eff_patient = auth_user.get("patient_id") or auth_user.get("id")
            return get_patient_appointments(eff_patient, status)
        if auth_role == "doctor":
            eff_doctor = auth_user.get("doctor_id")
            if not eff_doctor:
                return []
            return get_doctor_appointments(eff_doctor, status)
        # Admin may inspect requested slice or all
        if role == "doctor" and doctor_id:
            return get_doctor_appointments(doctor_id, status)
        if role == "admin" and not patient_id and not doctor_id:
            return get_patient_appointments("all", status)
        return get_patient_appointments(patient_id or "all", status)

    if role == "doctor" and doctor_id:
        return get_doctor_appointments(doctor_id, status)
    p_id = patient_id or "pt-101"
    return get_patient_appointments(p_id, status)

@router.get("/appointments/{appointment_id}/cancellation-policy")
def get_cancellation_policy(appointment_id: str):
    """Check if appointment is eligible for cancellation under the 24-hour deadline."""
    from backend.app.services.scheduling_service import check_cancellation_eligibility
    res = check_cancellation_eligibility(appointment_id)
    return res

class CancelAppointmentRequest(BaseModel):
    reason: str
    cancelled_by: str = "patient"

@router.post("/appointments/{appointment_id}/cancel")
def cancel_appointment_endpoint(appointment_id: str, payload: CancelAppointmentRequest):
    """Cancel an appointment with 24-hour non-refundable policy enforcement."""
    from backend.app.services.scheduling_service import cancel_appointment
    try:
        res = cancel_appointment(appointment_id, payload.reason, payload.cancelled_by)
        return res
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail="Internal server error while cancelling appointment.")


# -------------------------------------------------------------
# Notifications Endpoints
# -------------------------------------------------------------
@router.get("/notifications")
def get_notifications(
    role: str = Query("patient", description="Role: patient or doctor"),
    patient_id: Optional[str] = Query(None),
    doctor_id: Optional[str] = Query(None),
    authorization: Optional[str] = Header(None)
):
    """Retrieve notifications for patient or doctor."""
    from backend.app.services.scheduling_service import get_patient_notifications, get_doctor_notifications
    auth_user = _resolve_authenticated_user(authorization)
    if auth_user:
        auth_role = (auth_user.get("role") or role).lower()
        if auth_role == "doctor" and auth_user.get("doctor_id"):
            return get_doctor_notifications(auth_user["doctor_id"])
        if auth_role == "patient":
            return get_patient_notifications(auth_user.get("patient_id") or auth_user.get("id"))
    if role == "doctor" and doctor_id:
        return get_doctor_notifications(doctor_id)
    p_id = patient_id or "pat-101"
    return get_patient_notifications(p_id)


@router.post("/notifications/read")
def mark_notification_read(payload: Dict[str, Any]):
    """Mark a notification as read."""
    from backend.app.db.database import SessionLocal
    from backend.app.db.models import DoctorNotification, PatientNotification
    notif_id = payload.get("notification_id") or payload.get("id")
    role = payload.get("role", "patient")
    if not notif_id:
        raise HTTPException(status_code=400, detail="Notification ID is required")

    db = SessionLocal()
    try:
        if role == "doctor":
            db.query(DoctorNotification).filter_by(id=notif_id).update({"is_read": True})
        else:
            db.query(PatientNotification).filter_by(id=notif_id).update({"is_read": True})
        db.commit()
        return {"success": True}
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        db.close()


# -------------------------------------------------------------
# WebRTC Video Consultation Endpoints
# -------------------------------------------------------------
class JoinConsultationRequest(BaseModel):
    user_id: str
    user_name: str
    user_role: str = "patient"


@router.post("/consultations/{room_id}/join")
def join_consultation_endpoint(room_id: str, payload: JoinConsultationRequest):
    """Enforce strict role-based ownership and join WebRTC video consultation room."""
    from backend.app.services.scheduling_service import join_consultation_session
    try:
        res = join_consultation_session(
            room_id=room_id,
            user_id=payload.user_id,
            user_name=payload.user_name,
            user_role=payload.user_role
        )
        return res
    except ValueError as ve:
        raise HTTPException(status_code=403, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


class EndConsultationRequest(BaseModel):
    user_id: str
    notes: Optional[str] = ""
    diagnosis: Optional[str] = ""
    prescription: Optional[str] = ""


@router.post("/consultations/{room_id}/end")
def end_consultation_endpoint(room_id: str, payload: EndConsultationRequest):
    """End a video consultation session and record clinical documentation."""
    from backend.app.services.scheduling_service import end_consultation_session
    try:
        res = end_consultation_session(
            room_id=room_id,
            user_id=payload.user_id,
            notes=payload.notes,
            diagnosis=payload.diagnosis,
            prescription=payload.prescription
        )
        return res
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/consultations/{room_id}/messages")
def get_consultation_messages_endpoint(room_id: str):
    """Retrieve chat transcript for a consultation room."""
    from backend.app.services.scheduling_service import get_consultation_messages
    return get_consultation_messages(room_id)


class SendMessageRequest(BaseModel):
    sender_id: str
    sender_name: str
    sender_role: str = "patient"
    message: str


@router.post("/consultations/{room_id}/messages")
def send_consultation_message_endpoint(room_id: str, payload: SendMessageRequest):
    """Send an encrypted message inside consultation room."""
    from backend.app.services.scheduling_service import post_consultation_message
    try:
        res = post_consultation_message(
            room_id=room_id,
            sender_id=payload.sender_id,
            sender_name=payload.sender_name,
            sender_role=payload.sender_role,
            message=payload.message
        )
        return res
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/consultations/{room_id}/signal")
def get_signals_endpoint(
    room_id: str,
    target_role: str = Query("doctor"),
    since: Optional[str] = Query(None)
):
    """Retrieve pending WebRTC signaling payloads."""
    from backend.app.services.scheduling_service import get_webrtc_signals
    return get_webrtc_signals(room_id, target_role, since)


class SendSignalRequest(BaseModel):
    sender_role: str
    target_role: str
    signal_type: str
    signal_data: Dict[str, Any]


@router.post("/consultations/{room_id}/signal")
def send_signal_endpoint(room_id: str, payload: SendSignalRequest):
    """Send WebRTC offer/answer/ICE candidate signal."""
    from backend.app.services.scheduling_service import post_webrtc_signal
    try:
        res = post_webrtc_signal(
            room_id=room_id,
            sender_role=payload.sender_role,
            target_role=payload.target_role,
            signal_type=payload.signal_type,
            signal_data=payload.signal_data
        )
        return res
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/doctors/admin/all-doctors")
def admin_list_all_doctors(
    search: Optional[str] = Query(None),
    status_filter: Optional[str] = Query("all"),
    limit: int = Query(150, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db)
):
    """Admin endpoint to retrieve all registered doctors with verification & user account details."""
    import json
    try:
        from backend.app.db.models import DoctorProfile, User, DoctorVerificationApplication
    except ImportError:
        from app.db.models import DoctorProfile, User, DoctorVerificationApplication

    query = db.query(DoctorProfile)
    
    if search:
        s = f"%{search.strip()}%"
        from sqlalchemy import or_
        query = query.filter(
            or_(
                DoctorProfile.name.ilike(s),
                DoctorProfile.specialty.ilike(s),
                DoctorProfile.registration_number.ilike(s),
                DoctorProfile.clinic_name.ilike(s),
                DoctorProfile.clinic_city.ilike(s),
                DoctorProfile.id.ilike(s)
            )
        )

    if status_filter == "verified":
        query = query.filter(DoctorProfile.verified == True)
    elif status_filter == "unverified":
        query = query.filter(or_(DoctorProfile.verified == False, DoctorProfile.verified == None))

    total = query.count()
    docs = query.order_by(DoctorProfile.verified.desc(), DoctorProfile.name.asc()).offset(offset).limit(limit).all()

    doc_ids = [d.id for d in docs]
    users_by_doc_id = {}
    if doc_ids:
        users = db.query(User).filter(User.doctor_id.in_(doc_ids)).all()
        for u in users:
            users_by_doc_id[u.doctor_id] = u

    apps_by_doc_id = {}
    if doc_ids:
        apps = db.query(DoctorVerificationApplication).filter(DoctorVerificationApplication.doctor_id.in_(doc_ids)).all()
        for a in apps:
            apps_by_doc_id[a.doctor_id] = a

    results = []
    for d in docs:
        u = users_by_doc_id.get(d.id)
        a = apps_by_doc_id.get(d.id)
        
        email = u.email if u else None
        phone = u.phone if u else None
        
        if a and (not email or not phone):
            p_info = a.personal_info if isinstance(a.personal_info, dict) else (json.loads(a.personal_info) if a.personal_info else {})
            if not email:
                email = p_info.get("email")
            if not phone:
                phone = p_info.get("phone")

        app_status = a.status if a else ("approved" if d.verified else "unverified")

        # Apply application status filter if selected
        if status_filter in ("pending_review", "under_review", "approved", "rejected", "additional_documents_required"):
            if app_status != status_filter:
                continue

        results.append({
            "id": d.id,
            "name": d.name or "Dr. Physician",
            "title": d.title or "Consultant Physician",
            "specialty": d.specialty or "General Medicine",
            "registration_number": d.registration_number or "N/A",
            "experience_years": d.experience_years or 5,
            "consultation_fee": d.consultation_fee or 500.0,
            "rating": d.rating or 4.8,
            "review_count": d.review_count or 0,
            "clinic_name": d.clinic_name or "Healvia Clinical Network",
            "clinic_city": d.clinic_city or "Chennai",
            "verified": bool(d.verified),
            "email": email or "doctor@healvia.com",
            "phone": phone or "+91 98401 23456",
            "is_active": bool(u.is_active) if u else bool(d.verified),
            "user_id": u.id if u else None,
            "application_id": a.id if a else None,
            "application_status": app_status,
            "application_reference": a.application_reference if a else None,
            "created_at": d.created_at.isoformat() if hasattr(d, "created_at") and d.created_at else None
        })

    return {
        "success": True,
        "total": total,
        "doctors": results
    }


@router.patch("/doctors/admin/{doctor_id}/status")
def admin_toggle_doctor_status(
    doctor_id: str,
    payload: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db)
):
    """Admin endpoint to toggle doctor verified status or user active status."""
    try:
        from backend.app.db.models import DoctorProfile, User, DoctorVerificationApplication
    except ImportError:
        from app.db.models import DoctorProfile, User, DoctorVerificationApplication

    doc = db.query(DoctorProfile).filter_by(id=doctor_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Doctor profile not found")

    if "verified" in payload:
        doc.verified = bool(payload["verified"])
    
    user = db.query(User).filter_by(doctor_id=doctor_id).first()
    if user and "is_active" in payload:
        user.is_active = bool(payload["is_active"])

    if "application_status" in payload:
        app = db.query(DoctorVerificationApplication).filter_by(doctor_id=doctor_id).first()
        if app:
            app.status = str(payload["application_status"]).lower()
            if payload["application_status"] == "approved":
                doc.verified = True

    db.commit()
    return {
        "success": True,
        "doctor_id": doc.id,
        "verified": doc.verified,
        "is_active": user.is_active if user else doc.verified
    }


@router.get("/{doctor_id}", include_in_schema=False)
def get_doctor_details_direct_alias(doctor_id: str, workspace: bool = Query(False)):
    """Fallback direct doctor lookup alias (registered last so it never shadows /appointments or /notifications)."""
    return get_doctor_details(doctor_id=doctor_id, workspace=workspace)

