"""
Patient-Controlled Appointment Medical Document Sharing Service.

Enforces explicit appointment-level consent, confirmed/paid booking activation,
revocation, strict patient/doctor ownership isolation, safe file path checks,
audit logging, and dedicated doctor notifications without duplicating stored files.
"""

from __future__ import annotations

import logging
import os
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from fastapi import HTTPException
from sqlalchemy.orm import Session

try:
    from backend.app.config import BASE_DIR, settings
    from backend.app.db.models import (
        Appointment,
        AppointmentDocumentShare,
        DocumentAccessLog,
        DocumentAnalysis,
        DoctorNotification,
        LaboratoryResult,
        MedicalDocument,
        PatientNotification,
        PrescriptionItem,
        User,
    )
    from backend.app.dependencies.auth import (
        is_appointment_confirmed_for_sharing,
        resolve_patient_identifiers,
        verify_appointment_access,
    )
except ImportError:
    from app.config import BASE_DIR, settings
    from app.db.models import (
        Appointment,
        AppointmentDocumentShare,
        DocumentAccessLog,
        DocumentAnalysis,
        DoctorNotification,
        LaboratoryResult,
        MedicalDocument,
        PatientNotification,
        PrescriptionItem,
        User,
    )
    from app.dependencies.auth import (
        is_appointment_confirmed_for_sharing,
        resolve_patient_identifiers,
        verify_appointment_access,
    )

logger = logging.getLogger("healvia.document_sharing")

DEFAULT_SHARE_CONSENT_TEXT = (
    "By sharing these selected medical reports, you authorize the doctor associated "
    "with this appointment to view them for your consultation."
)

ALLOWED_SHARE_EXTENSIONS = {
    ext.lower()
    for ext in getattr(
        settings,
        "ALLOWED_EXTENSIONS",
        {".pdf", ".png", ".jpg", ".jpeg", ".webp", ".txt", ".csv", ".doc", ".docx", ".xlsx", ".dcm", ".dicom"},
    )
}


def resolve_appointment_by_id_or_ref(db: Session, appointment_id: str) -> Optional[Appointment]:
    """Resolves an Appointment by primary key id or appointment_reference."""
    clean = (appointment_id or "").strip()
    if not clean:
        return None
    return (
        db.query(Appointment)
        .filter((Appointment.id == clean) | (Appointment.appointment_reference == clean))
        .first()
    )


def _allowed_storage_roots() -> List[Path]:
    """Returns canonical authorized storage root directories for medical documents."""
    roots = [
        Path(settings.STORAGE_DIR).resolve(),
        (BASE_DIR / "storage" / "documents").resolve(),
        (BASE_DIR / "storage" / "medical_documents").resolve(),
        (BASE_DIR / "uploads").resolve(),
    ]
    deduped: List[Path] = []
    for r in roots:
        if r not in deduped:
            deduped.append(r)
    return deduped


def resolve_safe_document_path(storage_path: Optional[str], patient_id: Optional[str] = None) -> Path:
    """
    Validates that storage_path contains no path traversal and resides strictly
    within an authorized medical document storage root (with safe relocated-root resolution).
    """
    raw = (storage_path or "").strip()
    if not raw:
        raise HTTPException(status_code=404, detail="Stored document file not found.")

    if ".." in Path(raw).parts:
        raise HTTPException(status_code=403, detail="Access denied: invalid storage path traversal.")

    try:
        resolved = Path(raw).resolve()
    except Exception:
        raise HTTPException(status_code=403, detail="Access denied: invalid document path.")

    allowed_roots = _allowed_storage_roots()
    in_allowed_root = any(root == resolved or root in resolved.parents for root in allowed_roots)
    if in_allowed_root and resolved.exists() and resolved.is_file():
        return resolved

    parts_lower = [part.lower() for part in Path(raw).parts]
    if in_allowed_root or "documents" in parts_lower or "uploads" in parts_lower:
        active_root = Path(settings.STORAGE_DIR).resolve()
        folder_candidates: List[str] = []
        if patient_id:
            clean_pid = "".join(c for c in patient_id if c.isalnum() or c in ("-", "_"))
            if clean_pid:
                folder_candidates.append(clean_pid)
        parent_name = Path(raw).parent.name
        if parent_name and parent_name not in {".", ".."}:
            folder_candidates.append("".join(c for c in parent_name if c.isalnum() or c in ("-", "_")))
        fname = Path(raw).name
        for folder in folder_candidates:
            candidate = (active_root / folder / fname).resolve()
            if active_root in candidate.parents and candidate.exists() and candidate.is_file():
                return candidate

    if in_allowed_root:
        return resolved

    raise HTTPException(status_code=403, detail="Access denied: file path outside secure document storage.")


def is_safe_extension(filename: Optional[str]) -> bool:
    """Checks that filename uses an allowed non-executable medical document extension."""
    ext = Path(filename or "").suffix.lower()
    if not ext:
        return True
    return ext in ALLOWED_SHARE_EXTENSIONS


def log_document_access(
    db: Session,
    *,
    document_id: str,
    patient_id: str,
    accessor_id: str,
    action: str,
    appointment_id: Optional[str] = None,
    details: Optional[str] = None,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> None:
    """Appends an immutable document access or consent audit record."""
    db.add(
        DocumentAccessLog(
            document_id=document_id,
            patient_id=patient_id,
            accessor_id=accessor_id,
            appointment_id=appointment_id,
            action=action,
            details=details,
            ip_address=ip_address,
            user_agent=(user_agent or "")[:255] or None,
            created_at=datetime.utcnow(),
        )
    )


def _normalize_document_ids(raw_ids: Optional[Iterable[Any]]) -> List[str]:
    """Normalizes, deduplicates, and preserves order of requested document IDs."""
    seen: Set[str] = set()
    ordered: List[str] = []
    for item in raw_ids or []:
        doc_id = str(item or "").strip()
        if doc_id and doc_id not in seen:
            seen.add(doc_id)
            ordered.append(doc_id)
    return ordered


def share_documents_for_appointment(
    db: Session,
    *,
    appointment: Appointment,
    document_ids: Iterable[str],
    patient_identifiers: Set[str],
    consent_given: bool,
    consent_text: Optional[str] = None,
    notes: Optional[str] = None,
    accessor_id: Optional[str] = None,
    activate_if_confirmed: bool = True,
) -> Dict[str, Any]:
    """
    Validates patient ownership + explicit consent and attaches existing medical reports
    to the specified Appointment without duplicating files.
    - Confirmed/paid appointments transition shares directly to status='active'.
    - Pending/unpaid appointments hold shares in status='pending_confirmation' until confirmed.
    """
    doc_ids = _normalize_document_ids(document_ids)
    if not doc_ids:
        raise ValueError("Please select at least one medical report to share.")

    if not consent_given:
        raise ValueError("Explicit patient consent is required to share medical reports with a doctor.")

    apt_patient_ids = resolve_patient_identifiers(db, appointment.patient_id or "")
    if not (apt_patient_ids & patient_identifiers):
        raise HTTPException(status_code=403, detail="Forbidden: You can only share reports on your own appointments.")

    if (appointment.status or "").strip().lower() == "cancelled":
        raise ValueError("Cannot share medical reports with a cancelled appointment.")

    docs = (
        db.query(MedicalDocument)
        .filter(
            MedicalDocument.id.in_(doc_ids),
            MedicalDocument.is_deleted == False,
        )
        .all()
    )
    docs_by_id = {d.id: d for d in docs}

    missing = [did for did in doc_ids if did not in docs_by_id]
    if missing:
        raise HTTPException(
            status_code=404,
            detail=f"Selected medical document(s) not found or deleted: {', '.join(missing)}",
        )

    for did in doc_ids:
        doc = docs_by_id[did]
        doc_owner_ids = resolve_patient_identifiers(db, doc.patient_id or "")
        if not (doc_owner_ids & patient_identifiers):
            raise HTTPException(
                status_code=403,
                detail="Forbidden: You may only share your own uploaded medical documents.",
            )
        if not is_safe_extension(doc.original_filename):
            raise HTTPException(status_code=400, detail="Selected file type is not permitted for clinical sharing.")

    confirmed = bool(activate_if_confirmed and is_appointment_confirmed_for_sharing(db, appointment))
    target_status = "active" if confirmed else "pending_confirmation"
    effective_consent_text = (consent_text or "").strip() or DEFAULT_SHARE_CONSENT_TEXT
    clean_notes = (notes or "").strip() or None
    now = datetime.utcnow()
    canonical_patient_id = appointment.patient_id or (next(iter(patient_identifiers), ""))

    saved_shares: List[AppointmentDocumentShare] = []
    newly_activated: List[AppointmentDocumentShare] = []

    for did in doc_ids:
        doc = docs_by_id[did]
        share = (
            db.query(AppointmentDocumentShare)
            .filter(
                AppointmentDocumentShare.appointment_id == appointment.id,
                AppointmentDocumentShare.document_id == did,
            )
            .first()
        )
        was_active = bool(share and share.status == "active" and share.revoked_at is None)

        if share:
            share.doctor_id = appointment.doctor_id
            share.patient_id = canonical_patient_id or doc.patient_id
            share.status = target_status
            share.consent_given = True
            share.consent_text = effective_consent_text
            share.consent_at = now
            share.shared_at = now
            share.activated_at = now if confirmed else None
            share.revoked_at = None
            share.revoked_by = None
            if clean_notes is not None:
                share.notes = clean_notes
            share.updated_at = now
        else:
            share = AppointmentDocumentShare(
                id=f"share-{uuid.uuid4().hex[:12]}",
                appointment_id=appointment.id,
                document_id=did,
                patient_id=canonical_patient_id or doc.patient_id,
                doctor_id=appointment.doctor_id,
                status=target_status,
                consent_given=True,
                consent_text=effective_consent_text,
                consent_at=now,
                shared_at=now,
                activated_at=now if confirmed else None,
                notes=clean_notes,
                created_at=now,
                updated_at=now,
            )
            db.add(share)

        saved_shares.append(share)
        if confirmed and not was_active:
            newly_activated.append(share)

        log_document_access(
            db,
            document_id=doc.id,
            patient_id=doc.patient_id,
            accessor_id=accessor_id or canonical_patient_id,
            appointment_id=appointment.id,
            action="share" if confirmed else "share_pending",
            details=f"Shared with doctor {appointment.doctor_id} (status={target_status})",
        )

    db.flush()
    return {
        "shares": saved_shares,
        "newly_activated": newly_activated,
        "activated": confirmed,
        "status": target_status,
    }


def activate_pending_shares_for_appointment(db: Session, appointment: Appointment) -> List[AppointmentDocumentShare]:
    """
    Promotes any pending_confirmation shares to active once the appointment reaches
    confirmed + paid status. Returns newly activated share rows.
    """
    if not is_appointment_confirmed_for_sharing(db, appointment):
        return []

    pending = (
        db.query(AppointmentDocumentShare)
        .filter(
            AppointmentDocumentShare.appointment_id == appointment.id,
            AppointmentDocumentShare.status == "pending_confirmation",
            AppointmentDocumentShare.consent_given == True,
            AppointmentDocumentShare.revoked_at.is_(None),
        )
        .all()
    )
    if not pending:
        return []

    now = datetime.utcnow()
    activated: List[AppointmentDocumentShare] = []
    for share in pending:
        doc = (
            db.query(MedicalDocument)
            .filter(MedicalDocument.id == share.document_id, MedicalDocument.is_deleted == False)
            .first()
        )
        if not doc:
            continue
        share.status = "active"
        share.activated_at = now
        share.updated_at = now
        activated.append(share)
        log_document_access(
            db,
            document_id=doc.id,
            patient_id=doc.patient_id,
            accessor_id=appointment.patient_id or doc.patient_id,
            appointment_id=appointment.id,
            action="share_activated",
            details=f"Activated sharing for doctor {appointment.doctor_id} on appointment confirmation",
        )
    db.flush()
    return activated


def revoke_shared_document(
    db: Session,
    *,
    appointment: Appointment,
    document_id: str,
    patient_identifiers: Set[str],
    revoked_by_user_id: str,
) -> AppointmentDocumentShare:
    """
    Revokes doctor access to a shared report for a specific appointment while preserving
    the underlying MedicalDocument and audit trail.
    """
    apt_patient_ids = resolve_patient_identifiers(db, appointment.patient_id or "")
    if not (apt_patient_ids & patient_identifiers):
        raise HTTPException(status_code=403, detail="Forbidden: Only the owning patient can revoke access.")

    share = (
        db.query(AppointmentDocumentShare)
        .filter(
            AppointmentDocumentShare.appointment_id == appointment.id,
            AppointmentDocumentShare.document_id == document_id,
        )
        .first()
    )
    if not share:
        raise HTTPException(status_code=404, detail="Shared report record not found for this appointment.")

    now = datetime.utcnow()
    if share.status != "revoked":
        share.status = "revoked"
        share.revoked_at = now
        share.revoked_by = revoked_by_user_id
        share.updated_at = now

        doc = db.query(MedicalDocument).filter(MedicalDocument.id == share.document_id).first()
        log_document_access(
            db,
            document_id=share.document_id,
            patient_id=doc.patient_id if doc else share.patient_id,
            accessor_id=revoked_by_user_id,
            appointment_id=appointment.id,
            action="revoke",
            details=f"Access revoked for doctor {appointment.doctor_id}",
        )
    db.flush()
    return share


def revoke_all_shares_for_deleted_document(
    db: Session,
    *,
    doc: MedicalDocument,
    revoked_by_user_id: str,
) -> int:
    """
    Revokes all active or pending AppointmentDocumentShare links when the owning
    patient deletes a medical report, preserving AppointmentDocumentShare history
    and immutable DocumentAccessLog audit events.
    """
    now = datetime.utcnow()
    shares = (
        db.query(AppointmentDocumentShare)
        .filter(
            AppointmentDocumentShare.document_id == doc.id,
            AppointmentDocumentShare.status != "revoked",
        )
        .all()
    )

    revoked_count = 0
    for share in shares:
        share.status = "revoked"
        share.revoked_at = now
        share.revoked_by = revoked_by_user_id
        share.updated_at = now
        existing_note = (share.notes or "").strip()
        revoke_note = "Automatically revoked when patient deleted this medical report."
        share.notes = f"{existing_note} | {revoke_note}".strip(" |") if existing_note else revoke_note
        revoked_count += 1

        log_document_access(
            db,
            document_id=doc.id,
            patient_id=doc.patient_id,
            accessor_id=revoked_by_user_id,
            appointment_id=share.appointment_id,
            action="revoke",
            details=f"Shared doctor access ({share.doctor_id}) automatically revoked upon report deletion.",
        )

    log_document_access(
        db,
        document_id=doc.id,
        patient_id=doc.patient_id,
        accessor_id=revoked_by_user_id,
        appointment_id=None,
        action="delete",
        details=f"Patient deleted medical report '{doc.original_filename}'; revoked {revoked_count} share(s).",
    )
    db.flush()
    return revoked_count


def serialize_shared_document_record(
    db: Session,
    *,
    share: AppointmentDocumentShare,
    doc: MedicalDocument,
    appointment: Appointment,
    include_clinical_intelligence: bool = False,
) -> Dict[str, Any]:
    """
    Serializes shared document metadata for patient management or doctor clinical review.
    Clearly distinguishes original document metadata, extracted lab/rx values, and
    existing AI summary — never triggers re-analysis or fabricates absent AI summaries.
    """
    file_ext = Path(doc.original_filename or "").suffix.lstrip(".").upper() or "FILE"
    analysis_row = db.query(DocumentAnalysis).filter(DocumentAnalysis.document_id == doc.id).first()

    payload: Dict[str, Any] = {
        "share_id": share.id,
        "appointment_id": appointment.id,
        "appointment_reference": appointment.appointment_reference or appointment.id,
        "doctor_id": appointment.doctor_id,
        "doctor_name": appointment.doctor_name,
        "doctor_specialty": appointment.doctor_specialty,
        "document_id": doc.id,
        "id": doc.id,
        "title": doc.title,
        "original_filename": doc.original_filename,
        "file_type": file_ext,
        "mime_type": doc.mime_type,
        "file_size_bytes": doc.file_size_bytes,
        "document_category": doc.document_category,
        "sub_classification": doc.sub_classification,
        "issuing_facility": doc.issuing_facility,
        "report_date": doc.report_date,
        "document_status": doc.status,
        "has_analysis": bool(analysis_row),
        "analysis_status": "Available" if analysis_row else "Not Generated",
        "upload_date": doc.created_at.isoformat() if doc.created_at else None,
        "share_status": share.status,
        "consent_given": bool(share.consent_given),
        "consent_text": share.consent_text,
        "consent_at": share.consent_at.isoformat() if share.consent_at else None,
        "shared_at": share.shared_at.isoformat() if share.shared_at else None,
        "activated_at": share.activated_at.isoformat() if share.activated_at else None,
        "revoked_at": share.revoked_at.isoformat() if share.revoked_at else None,
        "patient_description": share.notes,
        "view_url": f"/api/appointments/{appointment.id}/shared-documents/{doc.id}/file?inline=1",
        "download_url": f"/api/appointments/{appointment.id}/shared-documents/{doc.id}/file",
    }

    if include_clinical_intelligence:
        labs = (
            db.query(LaboratoryResult)
            .filter(LaboratoryResult.document_id == doc.id)
            .order_by(LaboratoryResult.page_number.asc())
            .all()
        )
        prescriptions = (
            db.query(PrescriptionItem)
            .filter(PrescriptionItem.document_id == doc.id)
            .order_by(PrescriptionItem.page_number.asc())
            .all()
        )

        extracted_labs = [
            {
                "id": lab.id,
                "parameter_name": lab.parameter_name,
                "result_value": lab.result_value,
                "unit": lab.unit,
                "reference_range": lab.reference_range,
                "flag": lab.flag or "unspecified",
            }
            for lab in labs
        ]
        abnormal_flags = [item for item in extracted_labs if (item["flag"] or "").lower() in {"high", "low", "abnormal", "critical"}]

        extracted_rx = [
            {
                "id": rx.id,
                "medication_name": rx.medication_name,
                "dosage": rx.dosage or rx.strength,
                "frequency": rx.frequency,
                "duration": rx.duration,
                "route": rx.route,
            }
            for rx in prescriptions
        ]

        ai_summary = None
        if analysis_row:
            ai_summary = {
                "simple_summary": analysis_row.simple_summary,
                "important_findings": analysis_row.important_findings or [],
                "report_observations": analysis_row.report_observations or [],
                "what_patient_should_understand": analysis_row.what_patient_should_understand,
                "emergency_warning": analysis_row.emergency_warning,
                "model_used": analysis_row.model_used,
                "created_at": analysis_row.created_at.isoformat() if analysis_row.created_at else None,
                "disclaimer": analysis_row.disclaimer,
            }

        payload["extracted_information"] = {
            "laboratory_results": extracted_labs,
            "abnormal_results": abnormal_flags,
            "prescriptions": extracted_rx,
        }
        payload["ai_analysis_summary"] = ai_summary

    return payload


def list_appointment_shared_documents(
    db: Session,
    *,
    appointment: Appointment,
    current_user: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Lists appointment shared medical reports with strict patient vs doctor isolation:
    - Patient: sees active, pending_confirmation, and revoked shares for their appointment.
    - Doctor: requires appointment ownership AND confirmed/paid state; sees ONLY active non-revoked shares.
    - Admin/Other: denied (403).
    """
    role = (current_user.get("role") or "").strip().lower()
    if role == "admin" or role not in {"patient", "doctor"}:
        raise HTTPException(
            status_code=403,
            detail="Forbidden: Medical documents can only be accessed by the owning patient or consulting doctor.",
        )

    verify_appointment_access(db, current_user, appointment)
    confirmed = is_appointment_confirmed_for_sharing(db, appointment)

    if role == "doctor" and not confirmed:
        raise HTTPException(
            status_code=403,
            detail="Forbidden: Shared medical records are accessible to the doctor only after payment and appointment confirmation.",
        )

    query = db.query(AppointmentDocumentShare).filter(
        AppointmentDocumentShare.appointment_id == appointment.id
    )
    if role == "doctor":
        query = query.filter(
            AppointmentDocumentShare.doctor_id == appointment.doctor_id,
            AppointmentDocumentShare.status == "active",
            AppointmentDocumentShare.consent_given == True,
            AppointmentDocumentShare.revoked_at.is_(None),
        )

    shares = query.order_by(AppointmentDocumentShare.created_at.desc()).all()
    items: List[Dict[str, Any]] = []
    for share in shares:
        doc = (
            db.query(MedicalDocument)
            .filter(MedicalDocument.id == share.document_id, MedicalDocument.is_deleted == False)
            .first()
        )
        if not doc:
            continue
        items.append(
            serialize_shared_document_record(
                db,
                share=share,
                doc=doc,
                appointment=appointment,
                include_clinical_intelligence=(role == "doctor"),
            )
        )

    return {
        "appointment_id": appointment.id,
        "appointment_reference": appointment.appointment_reference or appointment.id,
        "doctor_id": appointment.doctor_id,
        "doctor_name": appointment.doctor_name,
        "appointment_status": appointment.status,
        "appointment_confirmed": confirmed,
        "shared_documents": items,
    }


def dispatch_document_shared_notifications(
    appointment: Appointment,
    activated_shares: List[AppointmentDocumentShare],
    *,
    db: Optional[Session] = None,
    notify_patient: bool = False,
) -> Dict[str, Any]:
    """
    Creates idempotent Doctor in-app notification & dedicated doctor email (plus optional
    patient notification for post-booking sharing) when reports are actively shared
    for a confirmed appointment.
    """
    if not activated_shares or not appointment:
        return {"sent": False, "reason": "No newly activated shares."}

    try:
        from backend.app.db.database import SessionLocal
    except ImportError:
        from app.db.database import SessionLocal

    own_db = db is None
    sess = db or SessionLocal()
    try:
        if not is_appointment_confirmed_for_sharing(sess, appointment):
            return {"sent": False, "reason": "Appointment not confirmed/paid."}

        doc_ids = sorted({s.document_id for s in activated_shares})
        docs = sess.query(MedicalDocument).filter(MedicalDocument.id.in_(doc_ids)).all()
        doc_titles = [d.title for d in docs]
        report_count = len(doc_titles)
        batch_sig = ",".join(doc_ids)

        # Prevent duplicate doctor in-app notifications for same batch within same appointment
        existing_notif = (
            sess.query(DoctorNotification)
            .filter(
                DoctorNotification.doctor_id == appointment.doctor_id,
                DoctorNotification.title == "Patient Medical Reports Shared",
                DoctorNotification.message.contains(appointment.appointment_reference or appointment.id),
                DoctorNotification.message.contains(f"{report_count} report"),
            )
            .first()
        )
        if not existing_notif and report_count > 0:
            preview_titles = ", ".join(doc_titles[:3]) + (f" (+{report_count - 3} more)" if report_count > 3 else "")
            sess.add(
                DoctorNotification(
                    id=f"dn-{uuid.uuid4().hex[:12]}",
                    doctor_id=appointment.doctor_id,
                    title="Patient Medical Reports Shared",
                    message=(
                        f"{appointment.patient_name} shared {report_count} report(s) ({preview_titles}) "
                        f"for consultation {appointment.appointment_reference or appointment.id} on {appointment.date} at {appointment.time}."
                    ),
                    type="info",
                    action_url="/doctor/dashboard",
                    created_at=datetime.utcnow(),
                )
            )

        if notify_patient and appointment.patient_id and report_count > 0:
            sess.add(
                PatientNotification(
                    id=f"pn-{uuid.uuid4().hex[:12]}",
                    patient_id=appointment.patient_id,
                    title="Medical Reports Shared With Doctor",
                    message=(
                        f"You shared {report_count} medical report(s) with {appointment.doctor_name} "
                        f"for your consultation on {appointment.date} ({appointment.time})."
                    ),
                    type="success",
                    action_url="/patient/appointments",
                    created_at=datetime.utcnow(),
                )
            )

        doc_user = sess.query(User).filter(User.doctor_id == appointment.doctor_id).first()
        doctor_email = doc_user.email if doc_user else ""
        sess.commit()
    finally:
        if own_db:
            sess.close()

    email_result: Dict[str, Any] = {"skipped": True}
    if doctor_email:
        try:
            try:
                from backend.app.services.email_service import dispatch_doctor_documents_shared_email
            except ImportError:
                from app.services.email_service import dispatch_doctor_documents_shared_email
            email_result = dispatch_doctor_documents_shared_email(
                appointment_id=appointment.id,
                appointment_reference=appointment.appointment_reference or appointment.id,
                doctor_name=appointment.doctor_name,
                doctor_email=doctor_email,
                patient_name=appointment.patient_name,
                date_str=appointment.date,
                time_str=appointment.time,
                report_titles=doc_titles,
                batch_key=batch_sig,
            )
        except Exception as exc:
            logger.warning("[Document Sharing] Non-fatal email notification error: %s", exc)
            email_result = {"success": False, "error": str(exc)}

    return {"sent": True, "report_count": report_count, "email": email_result}
