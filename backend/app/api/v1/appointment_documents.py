"""
Appointment-Scoped Medical Report Sharing API Router.

Allows authenticated patients to explicitly share and revoke access to existing
medical documents per appointment, and allows the verified consulting doctor of a
confirmed/paid appointment to securely inspect metadata and stream original files.
"""

from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

try:
    from backend.app.db.database import get_db
    from backend.app.db.models import MedicalDocument
    from backend.app.dependencies.auth import (
        get_current_user,
        get_effective_patient_id,
        resolve_patient_identifiers,
        verify_shared_document_access,
    )
    from backend.app.services.document_sharing_service import (
        DEFAULT_SHARE_CONSENT_TEXT,
        dispatch_document_shared_notifications,
        list_appointment_shared_documents,
        log_document_access,
        resolve_appointment_by_id_or_ref,
        resolve_safe_document_path,
        revoke_shared_document,
        share_documents_for_appointment,
    )
except ImportError:
    from app.db.database import get_db
    from app.db.models import MedicalDocument
    from app.dependencies.auth import (
        get_current_user,
        get_effective_patient_id,
        resolve_patient_identifiers,
        verify_shared_document_access,
    )
    from app.services.document_sharing_service import (
        DEFAULT_SHARE_CONSENT_TEXT,
        dispatch_document_shared_notifications,
        list_appointment_shared_documents,
        log_document_access,
        resolve_appointment_by_id_or_ref,
        resolve_safe_document_path,
        revoke_shared_document,
        share_documents_for_appointment,
    )

router = APIRouter(prefix="/appointments", tags=["Appointment Medical Report Sharing"])


class ShareDocumentsRequest(BaseModel):
    document_ids: List[str]
    consent_given: bool = False
    consent_text: Optional[str] = DEFAULT_SHARE_CONSENT_TEXT
    notes: Optional[str] = None


def _require_patient_caller_ids(db: Session, current_user: Dict[str, Any]):
    role = (current_user.get("role") or "").strip().lower()
    if role != "patient":
        raise HTTPException(
            status_code=403,
            detail="Forbidden: Only the owning patient can share or revoke medical reports.",
        )
    caller_ids = resolve_patient_identifiers(db, get_effective_patient_id(current_user, db))
    caller_ids |= resolve_patient_identifiers(db, current_user.get("id") or "")
    return caller_ids


@router.get("/{appointment_id}/shared-documents")
def get_appointment_shared_documents(
    appointment_id: str,
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Lists shared medical reports scoped strictly to the specified appointment."""
    apt = resolve_appointment_by_id_or_ref(db, appointment_id)
    if not apt:
        raise HTTPException(status_code=404, detail="Appointment not found.")

    return list_appointment_shared_documents(db, appointment=apt, current_user=current_user)


@router.post("/{appointment_id}/shared-documents")
def add_appointment_shared_documents(
    appointment_id: str,
    payload: ShareDocumentsRequest,
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Explicitly shares selected patient documents with the doctor of a specific appointment."""
    caller_ids = _require_patient_caller_ids(db, current_user)
    apt = resolve_appointment_by_id_or_ref(db, appointment_id)
    if not apt:
        raise HTTPException(status_code=404, detail="Appointment not found.")

    try:
        res = share_documents_for_appointment(
            db,
            appointment=apt,
            document_ids=payload.document_ids,
            patient_identifiers=caller_ids,
            consent_given=bool(payload.consent_given),
            consent_text=payload.consent_text,
            notes=payload.notes,
            accessor_id=current_user.get("id"),
            activate_if_confirmed=True,
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))

    db.commit()

    newly_activated = res.get("newly_activated") or []
    if res.get("activated") and newly_activated:
        dispatch_document_shared_notifications(
            apt,
            newly_activated,
            db=db,
            notify_patient=True,
        )

    listing = list_appointment_shared_documents(db, appointment=apt, current_user=current_user)
    listing["success"] = True
    listing["activated"] = bool(res.get("activated"))
    listing["share_status"] = res.get("status")
    listing["newly_shared_count"] = len(res.get("shares") or [])
    return listing


@router.delete("/{appointment_id}/shared-documents/{document_id}")
def delete_appointment_shared_document(
    appointment_id: str,
    document_id: str,
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Revokes doctor access to a shared report for the given appointment without deleting the report."""
    caller_ids = _require_patient_caller_ids(db, current_user)
    apt = resolve_appointment_by_id_or_ref(db, appointment_id)
    if not apt:
        raise HTTPException(status_code=404, detail="Appointment not found.")

    share = revoke_shared_document(
        db,
        appointment=apt,
        document_id=document_id,
        patient_identifiers=caller_ids,
        revoked_by_user_id=current_user.get("id") or apt.patient_id or "patient",
    )
    db.commit()
    return {
        "success": True,
        "appointment_id": apt.id,
        "document_id": document_id,
        "share_id": share.id,
        "status": share.status,
        "revoked_at": share.revoked_at.isoformat() if share.revoked_at else None,
        "message": "Doctor access to this report has been revoked for this appointment.",
    }


@router.post("/{appointment_id}/shared-documents/{document_id}/revoke")
def post_revoke_appointment_shared_document(
    appointment_id: str,
    document_id: str,
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """POST alias for revoking appointment-scoped document sharing access."""
    return delete_appointment_shared_document(
        appointment_id=appointment_id,
        document_id=document_id,
        current_user=current_user,
        db=db,
    )


@router.get("/{appointment_id}/shared-documents/{document_id}/file")
def stream_appointment_shared_document_file(
    appointment_id: str,
    document_id: str,
    request: Request,
    inline: bool = Query(False),
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Securely streams or downloads a shared medical document strictly after verifying
    appointment confirmation, ownership, active non-revoked consent, and storage boundary.
    """
    apt = resolve_appointment_by_id_or_ref(db, appointment_id)
    if not apt:
        raise HTTPException(status_code=404, detail="Appointment not found.")

    doc = (
        db.query(MedicalDocument)
        .filter(MedicalDocument.id == document_id, MedicalDocument.is_deleted == False)
        .first()
    )
    if not doc:
        raise HTTPException(status_code=404, detail="Medical document not found.")

    verify_shared_document_access(
        db,
        current_user,
        doc,
        appointment_id=apt.id,
        allow_doctor_read=True,
    )

    safe_path = resolve_safe_document_path(doc.storage_path, patient_id=doc.patient_id)
    if not safe_path.exists() or not safe_path.is_file():
        raise HTTPException(status_code=404, detail="Stored document file not found on disk.")

    role = (current_user.get("role") or "").strip().lower()
    action_label = f"{role}_{'preview' if inline else 'download'}"
    log_document_access(
        db,
        document_id=doc.id,
        patient_id=doc.patient_id,
        accessor_id=current_user.get("id") or "unknown",
        appointment_id=apt.id,
        action=action_label,
        details=f"Served appointment shared document file (inline={inline})",
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )
    db.commit()

    return FileResponse(
        path=str(safe_path),
        media_type=doc.mime_type or "application/octet-stream",
        filename=None if inline else doc.original_filename,
        content_disposition_type="inline" if inline else "attachment",
    )
