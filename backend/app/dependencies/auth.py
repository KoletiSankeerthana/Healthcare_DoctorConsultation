# -*- coding: utf-8 -*-
"""
Centralized Authentication, Role-Based Access Control (RBAC),
and Record Ownership Dependencies for Healvia FastAPI Backend.
"""

import base64
import hashlib
import hmac
import json
import os
import time
from typing import Any, Callable, Dict, Optional, Set
from fastapi import Cookie, Depends, Header, HTTPException
from sqlalchemy.orm import Session

try:
    from backend.app.config import settings
    from backend.app.services.auth_service import get_user_by_session
    from backend.app.db.models import (
        Appointment,
        AppointmentDocumentShare,
        MedicalDocument,
        PatientProfile,
        Payment,
        User,
        VideoConsultation,
    )
except ImportError:
    from app.config import settings
    from app.services.auth_service import get_user_by_session
    from app.db.models import (
        Appointment,
        AppointmentDocumentShare,
        MedicalDocument,
        PatientProfile,
        Payment,
        User,
        VideoConsultation,
    )


def _candidate_auth_secrets():
    """Returns configured secret keys matching Next.js server-auth and FastAPI config."""
    secrets = []
    for candidate in (
        os.getenv("SECRET_KEY", "").strip(),
        getattr(settings, "SECRET_KEY", "").strip(),
        "mediverse-secure-auth-secret-key-2026-healvia",
    ):
        if candidate and candidate not in secrets:
            secrets.append(candidate)
    return secrets


def verify_signed_token_payload(token: str) -> Optional[Dict[str, Any]]:
    """
    Verifies HMAC-SHA256 signature and expiration on signed Next.js `mediverse_auth` tokens
    or short-lived scoped tokens.
    """
    parts = (token or "").split(".")
    if len(parts) != 2:
        return None
    data_str, sig = parts
    if not data_str or not sig:
        return None

    sig_valid = False
    for secret in _candidate_auth_secrets():
        digest = hmac.new(secret.encode("utf-8"), data_str.encode("utf-8"), hashlib.sha256).digest()
        expected_sig = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
        if hmac.compare_digest(sig, expected_sig):
            sig_valid = True
            break

    if not sig_valid:
        return None

    rem = len(data_str) % 4
    padded = data_str + ("=" * (4 - rem) if rem else "")
    payload = json.loads(base64.urlsafe_b64decode(padded.encode("utf-8")).decode("utf-8"))
    exp = payload.get("exp")
    if isinstance(exp, (int, float)) and exp < time.time():
        return None
    return payload


def create_registration_upload_token(application_id: str, doctor_id: str, ttl_seconds: int = 1800) -> str:
    """Creates a short-lived HMAC-signed token scoped strictly to one new doctor application upload."""
    secret = _candidate_auth_secrets()[0]
    payload = {
        "typ": "doc_reg_upload",
        "app_id": application_id,
        "doc_id": doctor_id,
        "iat": int(time.time()),
        "exp": int(time.time()) + ttl_seconds,
    }
    data = base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8")).decode("ascii").rstrip("=")
    sig = base64.urlsafe_b64encode(
        hmac.new(secret.encode("utf-8"), data.encode("utf-8"), hashlib.sha256).digest()
    ).decode("ascii").rstrip("=")
    return f"{data}.{sig}"


def verify_registration_upload_token(token: Optional[str], application_id: str) -> Optional[Dict[str, Any]]:
    """Verifies a registration upload token and checks that it matches the target application_id."""
    if not token:
        return None
    try:
        payload = verify_signed_token_payload(token.strip())
    except Exception:
        return None
    if not payload or payload.get("typ") != "doc_reg_upload":
        return None
    if payload.get("app_id") != application_id:
        return None
    return payload


def resolve_authenticated_user(
    authorization: Optional[str] = None,
    mediverse_auth: Optional[str] = None,
    mediverse_session: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Resolves authenticated user from Authorization Bearer token or signed session cookies."""
    token = None
    if authorization:
        raw = authorization.strip()
        token = raw[7:].strip() if raw.lower().startswith("bearer ") else raw
    if not token and mediverse_auth:
        token = mediverse_auth.strip()
    if not token and mediverse_session:
        token = mediverse_session.strip()
    if not token:
        return None

    if "." in token:
        try:
            payload = verify_signed_token_payload(token)
            if payload and not payload.get("typ"):
                st = payload.get("st")
                if st:
                    u = get_user_by_session(st)
                    if u:
                        return u
                u_claim = payload.get("u")
                if isinstance(u_claim, dict) and u_claim.get("id"):
                    return u_claim
        except Exception:
            pass
        return None

    return get_user_by_session(token)


def get_optional_current_user(
    authorization: Optional[str] = Header(None),
    mediverse_auth: Optional[str] = Cookie(None),
    mediverse_session: Optional[str] = Cookie(None),
) -> Optional[Dict[str, Any]]:
    """Optional auth resolver; returns None cleanly if anonymous."""
    return resolve_authenticated_user(
        authorization=authorization,
        mediverse_auth=mediverse_auth,
        mediverse_session=mediverse_session,
    )


def get_current_user(
    authorization: Optional[str] = Header(None),
    mediverse_auth: Optional[str] = Cookie(None),
    mediverse_session: Optional[str] = Cookie(None),
) -> Dict[str, Any]:
    """Requires a valid authenticated user session or HMAC-signed token; else raises HTTP 401."""
    user = resolve_authenticated_user(
        authorization=authorization,
        mediverse_auth=mediverse_auth,
        mediverse_session=mediverse_session,
    )
    if not user or not user.get("id"):
        raise HTTPException(status_code=401, detail="Authentication required.")
    return user


def require_roles(*allowed_roles: str) -> Callable[[Dict[str, Any]], Dict[str, Any]]:
    """Dependency factory enforcing one of the specified lowercase user roles (returns HTTP 403 otherwise)."""
    normalized = {r.lower() for r in allowed_roles}

    def _checker(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        role = (user.get("role") or "").strip().lower()
        if role not in normalized:
            raise HTTPException(
                status_code=403,
                detail=f"Forbidden: Requires {', '.join(sorted(normalized))} privileges.",
            )
        return user

    return _checker


require_admin = require_roles("admin")
require_patient = require_roles("patient")
require_doctor = require_roles("doctor")
require_patient_or_admin = require_roles("patient", "admin")
require_doctor_or_admin = require_roles("doctor", "admin")


def get_effective_patient_id(user: Dict[str, Any], db: Optional[Session] = None) -> str:
    """Resolves the authenticated user's patient_id (falling back to PatientProfile lookup or user.id)."""
    pid = (user.get("patient_id") or "").strip()
    if pid:
        return pid
    uid = (user.get("id") or "").strip()
    if db is not None and uid:
        prof = db.query(PatientProfile).filter(
            (PatientProfile.user_id == uid) | (PatientProfile.id == uid)
        ).first()
        if prof:
            return prof.id
    return uid


def resolve_patient_identifiers(db: Session, identifier: str) -> Set[str]:
    """Returns all linked patient_id / user_id values belonging to the same patient entity."""
    clean = (identifier or "").strip()
    ids: Set[str] = {clean} if clean else set()
    if not clean:
        return ids

    prof = db.query(PatientProfile).filter(
        (PatientProfile.id == clean) | (PatientProfile.user_id == clean)
    ).first()
    if prof:
        ids.add(prof.id)
        if prof.user_id:
            ids.add(prof.user_id)

    usr = db.query(User).filter(User.id == clean).first()
    if usr:
        ids.add(usr.id)
        if usr.id != clean:
            prof2 = db.query(PatientProfile).filter(PatientProfile.user_id == usr.id).first()
            if prof2:
                ids.add(prof2.id)
        elif not prof:
            prof2 = db.query(PatientProfile).filter(PatientProfile.user_id == usr.id).first()
            if prof2:
                ids.add(prof2.id)

    return {i for i in ids if i}


def verify_patient_record_access(db: Session, user: Dict[str, Any], target_patient_id: str) -> None:
    """
    Enforces strict record ownership for patient data & medical records:
    - Admin: allowed
    - Patient: caller must own target_patient_id (across linked user_id / patient_id)
    - Doctor: caller must have an active/non-cancelled Appointment with target_patient_id
    """
    role = (user.get("role") or "").strip().lower()
    if role == "admin":
        return

    target_ids = resolve_patient_identifiers(db, target_patient_id)
    if not target_ids:
        raise HTTPException(status_code=403, detail="Forbidden: Access denied.")

    if role == "patient":
        caller_ids = resolve_patient_identifiers(db, user.get("patient_id") or user.get("id") or "")
        caller_ids |= resolve_patient_identifiers(db, user.get("id") or "")
        if caller_ids & target_ids:
            return
        raise HTTPException(status_code=403, detail="Forbidden: You can only access your own medical records.")

    if role == "doctor":
        doc_id = (user.get("doctor_id") or "").strip()
        if doc_id:
            rel = db.query(Appointment).filter(
                Appointment.doctor_id == doc_id,
                Appointment.patient_id.in_(list(target_ids)),
                Appointment.status != "cancelled",
            ).first()
            if rel:
                return
        raise HTTPException(
            status_code=403,
            detail="Forbidden: Doctor access requires a verified clinical appointment relationship with this patient.",
        )

    raise HTTPException(status_code=403, detail="Forbidden: Insufficient privileges.")


def verify_appointment_access(db: Session, user: Dict[str, Any], appointment: Appointment) -> None:
    """Enforces that caller is the appointment's patient, its assigned doctor, or an admin."""
    role = (user.get("role") or "").strip().lower()
    if role == "admin":
        return
    if role == "patient":
        caller_ids = resolve_patient_identifiers(db, user.get("patient_id") or user.get("id") or "")
        caller_ids |= resolve_patient_identifiers(db, user.get("id") or "")
        apt_pat_ids = resolve_patient_identifiers(db, appointment.patient_id or "")
        if caller_ids & apt_pat_ids:
            return
        raise HTTPException(status_code=403, detail="Forbidden: You do not own this appointment.")
    if role == "doctor":
        doc_id = (user.get("doctor_id") or "").strip()
        if doc_id and appointment.doctor_id == doc_id:
            return
        raise HTTPException(status_code=403, detail="Forbidden: This appointment belongs to another doctor.")
    raise HTTPException(status_code=403, detail="Forbidden: Insufficient privileges.")


def verify_consultation_room_access(db: Session, user: Dict[str, Any], room_id: str) -> Appointment:
    """Resolves the Appointment backing a consultation room and verifies caller participation."""
    vc = db.query(VideoConsultation).filter_by(room_id=room_id).first()
    apt = db.query(Appointment).filter_by(id=vc.appointment_id).first() if vc else None
    if not apt:
        clean_room = (room_id or "").replace("ROOM-", "").strip()
        apt = (
            db.query(Appointment).filter_by(meeting_room_id=room_id).first()
            or db.query(Appointment).filter_by(id=clean_room).first()
            or db.query(Appointment).filter_by(appointment_reference=room_id).first()
        )
    if not apt:
        raise HTTPException(status_code=404, detail="Consultation room not found.")
    verify_appointment_access(db, user, apt)
    return apt


CONFIRMED_DOCUMENT_SHARING_STATUSES = {"confirmed", "upcoming", "in-progress", "completed"}
PAID_PAYMENT_STATUSES = {"SUCCESS", "TEST_SUCCESS", "PAID"}
UNPAID_PAYMENT_STATUSES = {"PENDING", "CREATED", "FAILED", "CANCELLED", "REFUNDED", "USER_DROPPED"}


def is_appointment_confirmed_for_sharing(db: Session, appointment: Optional[Appointment]) -> bool:
    """
    Returns True strictly when the appointment is confirmed/active AND any linked
    payment is verified/paid (never pending, created, failed, cancelled, or refunded).
    """
    if not appointment:
        return False

    apt_status = (appointment.status or "").strip().lower()
    if apt_status not in CONFIRMED_DOCUMENT_SHARING_STATUSES:
        return False

    apt_pay_status = (appointment.payment_status or "").strip().upper()
    if apt_pay_status in UNPAID_PAYMENT_STATUSES:
        return False

    pay = None
    if appointment.payment_id:
        pay = db.query(Payment).filter(Payment.id == appointment.payment_id).first()
    if not pay:
        pay = db.query(Payment).filter(Payment.booking_id == appointment.id).first()
    if not pay and appointment.cf_order_id:
        pay = db.query(Payment).filter(Payment.cf_order_id == appointment.cf_order_id).first()

    if pay:
        pay_status = (pay.payment_status or "").strip().upper()
        if pay_status not in PAID_PAYMENT_STATUSES:
            return False

    return True


def verify_shared_document_access(
    db: Session,
    user: Dict[str, Any],
    document: MedicalDocument,
    *,
    appointment_id: Optional[str] = None,
    allow_doctor_read: bool = True,
) -> Optional[AppointmentDocumentShare]:
    """
    Strict appointment-level medical document authorization:
    - Patient: must own the document (via resolve_patient_identifiers).
    - Doctor: when allow_doctor_read=True, must have an active, non-revoked,
      patient-consented AppointmentDocumentShare linked to a confirmed/paid Appointment
      owned by this exact doctor (and matching appointment_id if supplied).
    - Admin or other roles: strictly denied (403) from reading/downloading private reports.
    """
    role = (user.get("role") or "").strip().lower()
    doc_patient_ids = resolve_patient_identifiers(db, document.patient_id or "")

    if role == "patient":
        caller_ids = resolve_patient_identifiers(db, user.get("patient_id") or user.get("id") or "")
        caller_ids |= resolve_patient_identifiers(db, user.get("id") or "")
        if caller_ids & doc_patient_ids:
            return None
        raise HTTPException(status_code=403, detail="Forbidden: You can only access your own medical records.")

    if role == "doctor":
        if not allow_doctor_read:
            raise HTTPException(status_code=403, detail="Forbidden: Only the owning patient can modify or delete this document.")

        doc_id = (user.get("doctor_id") or "").strip()
        if not doc_id:
            raise HTTPException(status_code=403, detail="Forbidden: Doctor credentials required.")

        share_query = db.query(AppointmentDocumentShare).filter(
            AppointmentDocumentShare.document_id == document.id,
            AppointmentDocumentShare.doctor_id == doc_id,
            AppointmentDocumentShare.status == "active",
            AppointmentDocumentShare.consent_given == True,
            AppointmentDocumentShare.revoked_at.is_(None),
        )

        if appointment_id and appointment_id.strip():
            clean_apt = appointment_id.strip()
            target_apt = db.query(Appointment).filter(
                (Appointment.id == clean_apt) | (Appointment.appointment_reference == clean_apt)
            ).first()
            if not target_apt or target_apt.doctor_id != doc_id:
                raise HTTPException(
                    status_code=403,
                    detail="Forbidden: You are not authorized to access reports for this appointment.",
                )
            share_query = share_query.filter(AppointmentDocumentShare.appointment_id == target_apt.id)

        shares = share_query.order_by(AppointmentDocumentShare.updated_at.desc()).all()
        for share in shares:
            apt = db.query(Appointment).filter(Appointment.id == share.appointment_id).first()
            if not apt or apt.doctor_id != doc_id:
                continue
            apt_pat_ids = resolve_patient_identifiers(db, apt.patient_id or "")
            if not (apt_pat_ids & doc_patient_ids):
                continue
            if is_appointment_confirmed_for_sharing(db, apt):
                return share

        raise HTTPException(
            status_code=403,
            detail="Forbidden: Doctor access requires a confirmed consultation with explicit, active patient consent to share this report.",
        )

    raise HTTPException(
        status_code=403,
        detail="Forbidden: Medical documents can only be accessed by the owning patient or explicitly authorized consulting doctor.",
    )
