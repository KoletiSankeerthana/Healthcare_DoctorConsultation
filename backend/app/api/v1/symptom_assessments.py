"""
FastAPI Router: AI Symptom Assessment & Clinical Triage
"""

from typing import Optional, List, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy.orm import Session
try:
    from backend.app.db.database import get_db
    from backend.app.dependencies.auth import (
        get_current_user,
        get_effective_patient_id,
        require_patient_or_admin,
        verify_patient_record_access,
    )
    from backend.app.services.symptom_service import (
        generate_dynamic_symptom_suggestions,
        create_symptom_assessment,
        get_assessment_details,
        list_patient_assessments,
        submit_follow_up_answer,
        complete_symptom_assessment,
        send_assessment_message,
        get_assessment_doctors,
        find_nearby_doctors,
        delete_assessment
    )
except ImportError:
    from app.db.database import get_db
    from app.dependencies.auth import (
        get_current_user,
        get_effective_patient_id,
        require_patient_or_admin,
        verify_patient_record_access,
    )
    from app.services.symptom_service import (
        generate_dynamic_symptom_suggestions,
        create_symptom_assessment,
        get_assessment_details,
        list_patient_assessments,
        submit_follow_up_answer,
        complete_symptom_assessment,
        send_assessment_message,
        get_assessment_doctors,
        find_nearby_doctors,
        delete_assessment
    )

router = APIRouter(prefix="/symptom-assessments", tags=["AI Symptom Assessment"])

class DynamicSymptomsRequest(BaseModel):
    description: str
    patient_context: Optional[Dict[str, Any]] = None

class AssessmentCreateRequest(BaseModel):
    patient_id: Optional[str] = None
    primary_concern: Optional[str] = None
    description: str
    selected_symptoms: List[str] = []
    duration: str = "2-3 days"
    severity: str = "Moderate"
    progression: str = "unchanged"
    started_at: Optional[str] = "Gradual onset"
    patient_context: Optional[Dict[str, Any]] = None
    include_medical_documents: bool = False
    patient_latitude: Optional[float] = 12.9815
    patient_longitude: Optional[float] = 80.2180
    patient_locality: Optional[str] = "Velachery"
    patient_city: Optional[str] = "Chennai"

class FollowupAnswerRequest(BaseModel):
    question: str
    answer: str

class ChatMessageRequest(BaseModel):
    message: str


def _resolve_target_patient_id(
    current_user: Dict[str, Any],
    db: Session,
    requested_patient_id: Optional[str] = None,
) -> str:
    role = (current_user.get("role") or "").lower()
    if role == "admin" and requested_patient_id:
        return requested_patient_id
    if role == "doctor":
        if not requested_patient_id:
            raise HTTPException(status_code=400, detail="patient_id is required for doctor access.")
        verify_patient_record_access(db, current_user, requested_patient_id)
        return requested_patient_id
    if requested_patient_id:
        verify_patient_record_access(db, current_user, requested_patient_id)
    return get_effective_patient_id(current_user, db)


@router.post("/suggest-symptoms")
def suggest_dynamic_symptoms(
    payload: DynamicSymptomsRequest,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """Extract clinical symptom suggestions from authenticated patient's health concern."""
    return generate_dynamic_symptom_suggestions(payload.description, payload.patient_context or {})

@router.post("")
def create_assessment(
    payload: AssessmentCreateRequest,
    current_user: Dict[str, Any] = Depends(require_patient_or_admin),
    db: Session = Depends(get_db),
):
    """Initiate a full clinical symptom assessment for the authenticated patient."""
    eff_patient_id = _resolve_target_patient_id(current_user, db, payload.patient_id)
    patient_ctx = dict(payload.patient_context or {})
    if payload.patient_city and "city" not in patient_ctx:
        patient_ctx["city"] = payload.patient_city
    if payload.patient_locality and "locality" not in patient_ctx:
        patient_ctx["locality"] = payload.patient_locality
    if payload.patient_latitude is not None and "latitude" not in patient_ctx:
        patient_ctx["latitude"] = payload.patient_latitude
    if payload.patient_longitude is not None and "longitude" not in patient_ctx:
        patient_ctx["longitude"] = payload.patient_longitude
    try:
        return create_symptom_assessment(
            patient_id=eff_patient_id,
            description=payload.description,
            selected_symptoms=payload.selected_symptoms,
            duration=payload.duration,
            severity=payload.severity,
            progression=payload.progression,
            started_at=payload.started_at,
            patient_context_overrides=patient_ctx,
            include_medical_documents=bool(payload.include_medical_documents),
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))

@router.get("")
def list_assessments(
    patient_id: Optional[str] = Query(None, description="Patient identifier"),
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List historical clinical assessments strictly for the authenticated patient."""
    eff_patient_id = _resolve_target_patient_id(current_user, db, patient_id)
    return list_patient_assessments(eff_patient_id)

@router.get("/{assessment_id}")
def get_assessment(
    assessment_id: str,
    patient_id: Optional[str] = Query(None),
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Retrieve full clinical assessment details strictly verifying patient ownership."""
    eff_patient_id = _resolve_target_patient_id(current_user, db, patient_id)
    result = get_assessment_details(assessment_id, eff_patient_id)
    if not result:
        raise HTTPException(status_code=404, detail="Assessment not found")
    return result

@router.post("/{assessment_id}/answers")
def answer_followup(
    assessment_id: str,
    payload: FollowupAnswerRequest,
    patient_id: Optional[str] = Query(None),
    current_user: Dict[str, Any] = Depends(require_patient_or_admin),
    db: Session = Depends(get_db),
):
    """Submit an answer to an AI clarifying follow-up question."""
    eff_patient_id = _resolve_target_patient_id(current_user, db, patient_id)
    try:
        res = submit_follow_up_answer(assessment_id, eff_patient_id, payload.question, payload.answer)
    except ValueError as ve:
        raise HTTPException(status_code=404, detail=str(ve))
    if not res or (isinstance(res, dict) and res.get("error")) or (isinstance(res, dict) and res.get("success") is False):
        raise HTTPException(status_code=400, detail=(res or {}).get("error", "Failed to submit answer"))
    return res

@router.post("/{assessment_id}/complete")
def complete_assessment_endpoint(
    assessment_id: str,
    patient_id: Optional[str] = Query(None),
    current_user: Dict[str, Any] = Depends(require_patient_or_admin),
    db: Session = Depends(get_db),
):
    """Complete assessment follow-ups immediately and synthesize recommendations."""
    eff_patient_id = _resolve_target_patient_id(current_user, db, patient_id)
    try:
        res = complete_symptom_assessment(assessment_id, eff_patient_id)
    except ValueError as ve:
        raise HTTPException(status_code=404, detail=str(ve))
    if isinstance(res, dict) and res.get("error"):
        raise HTTPException(status_code=400, detail=res["error"])
    return res

@router.post("/{assessment_id}/messages")
def send_chat_message(
    assessment_id: str,
    payload: ChatMessageRequest,
    patient_id: Optional[str] = Query(None),
    current_user: Dict[str, Any] = Depends(require_patient_or_admin),
    db: Session = Depends(get_db),
):
    """Send an interactive follow-up question within the active assessment session."""
    eff_patient_id = _resolve_target_patient_id(current_user, db, patient_id)
    try:
        res = send_assessment_message(assessment_id, eff_patient_id, payload.message)
    except ValueError as ve:
        raise HTTPException(status_code=404, detail=str(ve))
    if isinstance(res, dict) and res.get("error"):
        raise HTTPException(status_code=400, detail=res["error"])
    return res

@router.get("/{assessment_id}/doctors")
def get_assessment_recommended_doctors(
    assessment_id: str,
    patient_id: Optional[str] = Query(None),
    city: Optional[str] = Query(None),
    lat: Optional[float] = Query(None, description="Patient GPS latitude"),
    lng: Optional[float] = Query(None, description="Patient GPS longitude"),
    specialties: Optional[str] = Query(None, description="Comma-separated specialty filters"),
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Find verified doctors recommended for the authenticated patient's symptom assessment."""
    eff_patient_id = _resolve_target_patient_id(current_user, db, patient_id)
    if lat is not None and lng is not None:
        specs = [s.strip() for s in specialties.split(",")] if specialties else []
        return find_nearby_doctors(lat=lat, lng=lng, specialties=specs, city=city or "Chennai")
    return get_assessment_doctors(assessment_id, eff_patient_id, city=city)

@router.delete("/{assessment_id}")
def remove_assessment(
    assessment_id: str,
    patient_id: Optional[str] = Query(None),
    current_user: Dict[str, Any] = Depends(require_patient_or_admin),
    db: Session = Depends(get_db),
):
    """Remove a historical assessment strictly belonging to the authenticated patient."""
    eff_patient_id = _resolve_target_patient_id(current_user, db, patient_id)
    res = delete_assessment(assessment_id, eff_patient_id)
    if not res.get("success"):
        raise HTTPException(status_code=404, detail=res.get("error", "Assessment not found"))
    return res
