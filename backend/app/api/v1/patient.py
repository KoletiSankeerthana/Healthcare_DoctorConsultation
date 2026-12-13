"""
FastAPI Router: Patient Health Profile & Context
"""

from typing import Optional, Dict, Any, List
from fastapi import APIRouter, HTTPException, Query, Depends, Body, status
from pydantic import BaseModel
from sqlalchemy.orm import Session
from sqlalchemy import or_, desc
try:
    from backend.app.db.database import get_db
    from backend.app.db.models import PatientProfile, User
    from backend.app.services.patient_service import (
        get_patient_location,
        get_patient_profile,
        save_patient_location,
        save_patient_profile,
    )
    from backend.app.dependencies.auth import (
        get_current_user,
        get_effective_patient_id,
        require_admin,
        require_patient_or_admin,
        verify_patient_record_access,
    )
except ImportError:
    from app.db.database import get_db
    from app.db.models import PatientProfile, User
    from app.services.patient_service import (
        get_patient_location,
        get_patient_profile,
        save_patient_location,
        save_patient_profile,
    )
    from app.dependencies.auth import (
        get_current_user,
        get_effective_patient_id,
        require_admin,
        require_patient_or_admin,
        verify_patient_record_access,
    )

router = APIRouter(prefix="/patient", tags=["Patient Health Profile"])
patients_alias_router = APIRouter(prefix="/patients", tags=["Patient Location Alias"])

@router.get("/profile")
def get_profile(
    patient_id: Optional[str] = Query(None, description="Patient identifier"),
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Retrieve patient health profile strictly enforcing ownership or clinical appointment access."""
    role = (current_user.get("role") or "").lower()
    if role == "patient":
        own_id = get_effective_patient_id(current_user, db)
        if patient_id:
            verify_patient_record_access(db, current_user, patient_id)
            target_id = patient_id
        else:
            target_id = own_id
    elif role == "doctor":
        if not patient_id:
            raise HTTPException(status_code=400, detail="patient_id query parameter is required.")
        verify_patient_record_access(db, current_user, patient_id)
        target_id = patient_id
    elif role == "admin":
        target_id = patient_id or get_effective_patient_id(current_user, db)
    else:
        raise HTTPException(status_code=403, detail="Forbidden.")

    profile = get_patient_profile(target_id)
    if not profile:
        raise HTTPException(status_code=404, detail="Patient profile not found")
    return profile

@router.post("/profile")
def update_profile(
    payload: Dict[str, Any],
    current_user: Dict[str, Any] = Depends(require_patient_or_admin),
    db: Session = Depends(get_db),
):
    """Update patient health profile strictly for the authenticated patient (or admin)."""
    role = (current_user.get("role") or "").lower()
    sanitized = dict(payload or {})
    if role != "admin":
        requested_pid = (sanitized.get("patient_id") or "").strip()
        if requested_pid:
            verify_patient_record_access(db, current_user, requested_pid)
        sanitized["patient_id"] = get_effective_patient_id(current_user, db)
        sanitized["user_id"] = current_user["id"]
    elif not (sanitized.get("patient_id") or "").strip():
        sanitized["patient_id"] = get_effective_patient_id(current_user, db)

    res = save_patient_profile(sanitized["patient_id"], sanitized)
    if not res.get("success"):
        if res.get("error_code") == "GEOCODING_FAILED":
            raise HTTPException(
                status_code=422,
                detail={"error_code": "GEOCODING_FAILED", "message": res.get("error", "Geocoding failed.")},
            )
        raise HTTPException(status_code=400, detail=res.get("error", "Failed to update profile"))
    return res


@router.get("/location")
def get_own_location(
    current_user: Dict[str, Any] = Depends(require_patient_or_admin),
    db: Session = Depends(get_db),
):
    """Returns saved/detected location strictly for the authenticated patient."""
    own_id = get_effective_patient_id(current_user, db)
    return get_patient_location(own_id)


@router.put("/location")
@router.post("/location")
def update_own_location(
    payload: Dict[str, Any] = Body(...),
    current_user: Dict[str, Any] = Depends(require_patient_or_admin),
    db: Session = Depends(get_db),
):
    """Saves/updates GPS or manual location strictly for the authenticated patient."""
    role = (current_user.get("role") or "").lower()
    sanitized = dict(payload or {})
    if role != "admin":
        requested_pid = (sanitized.get("patient_id") or "").strip()
        if requested_pid:
            verify_patient_record_access(db, current_user, requested_pid)
        target_id = get_effective_patient_id(current_user, db)
    else:
        target_id = (sanitized.get("patient_id") or "").strip() or get_effective_patient_id(current_user, db)

    try:
        res = save_patient_location(target_id, sanitized)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    if not res.get("success"):
        if res.get("error_code") == "GEOCODING_FAILED":
            raise HTTPException(
                status_code=422,
                detail={"error_code": "GEOCODING_FAILED", "message": res.get("error", "Geocoding failed.")},
            )
        raise HTTPException(status_code=400, detail=res.get("error", "Failed to update location."))
    return res


@patients_alias_router.get("/me/location")
def get_me_location_alias(
    current_user: Dict[str, Any] = Depends(require_patient_or_admin),
    db: Session = Depends(get_db),
):
    """REST alias /api/v1/patients/me/location for retrieving the authenticated patient's saved location."""
    return get_own_location(current_user=current_user, db=db)


@patients_alias_router.put("/me/location")
@patients_alias_router.post("/me/location")
def update_me_location_alias(
    payload: Dict[str, Any] = Body(...),
    current_user: Dict[str, Any] = Depends(require_patient_or_admin),
    db: Session = Depends(get_db),
):
    """REST alias /api/v1/patients/me/location for updating the authenticated patient's location."""
    return update_own_location(payload=payload, current_user=current_user, db=db)

@router.get("/admin/all-patients")
def list_all_patients(
    search: Optional[str] = Query(None),
    status_filter: Optional[str] = Query("all"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    current_user: Dict[str, Any] = Depends(require_admin),
    db: Session = Depends(get_db)
):
    """Admin endpoint to retrieve real registered patients from database."""
    query = db.query(PatientProfile)
    
    if search:
        s = f"%{search.strip()}%"
        query = query.filter(
            or_(
                PatientProfile.full_name.ilike(s),
                PatientProfile.email.ilike(s),
                PatientProfile.phone.ilike(s),
                PatientProfile.city.ilike(s),
                PatientProfile.id.ilike(s)
            )
        )
    
    if status_filter == "completed":
        query = query.filter(PatientProfile.profile_completed == True)
    elif status_filter == "incomplete":
        query = query.filter(or_(PatientProfile.profile_completed == False, PatientProfile.profile_completed == None))

    total_count = query.count()
    patient_records = query.order_by(desc(PatientProfile.created_at)).offset(offset).limit(limit).all()
    
    # Collect associated user_ids
    user_ids = [p.user_id for p in patient_records if p.user_id]
    user_map = {}
    if user_ids:
        users = db.query(User).filter(User.id.in_(user_ids)).all()
        for u in users:
            user_map[u.id] = u

    results = []
    for p in patient_records:
        user = user_map.get(p.user_id)
        results.append({
            "id": p.id,
            "user_id": p.user_id,
            "full_name": p.full_name or (user.full_name if user else "Patient"),
            "email": p.email or (user.email if user else "N/A"),
            "phone": p.phone or (user.phone if user else "N/A"),
            "gender": p.gender or "Unspecified",
            "date_of_birth": p.date_of_birth,
            "blood_group": p.blood_group or "N/A",
            "city": p.city or "Chennai",
            "state": p.state or "Tamil Nadu",
            "locality": p.locality,
            "street_address": p.street_address or p.address,
            "emergency_contact": p.emergency_contact,
            "emergency_contact_phone": p.emergency_contact_phone,
            "profile_completed": bool(p.profile_completed),
            "is_active": bool(user.is_active) if user else True,
            "created_at": p.created_at.isoformat() if p.created_at else None,
            "updated_at": p.updated_at.isoformat() if p.updated_at else None,
        })
    
    return {
        "success": True,
        "total": total_count,
        "patients": results
    }

@router.patch("/admin/patient/{patient_id_or_user_id}/status")
def toggle_patient_status(
    patient_id_or_user_id: str,
    payload: Dict[str, Any] = Body(...),
    current_user: Dict[str, Any] = Depends(require_admin),
    db: Session = Depends(get_db)
):
    """Admin endpoint to toggle patient account active status."""
    is_active = payload.get("is_active", True)
    
    # Try finding patient profile
    prof = db.query(PatientProfile).filter(
        or_(PatientProfile.id == patient_id_or_user_id, PatientProfile.user_id == patient_id_or_user_id)
    ).first()
    
    user = None
    if prof and prof.user_id:
        user = db.query(User).filter_by(id=prof.user_id).first()
    if not user:
        user = db.query(User).filter_by(id=patient_id_or_user_id).first()
        
    if not user:
        raise HTTPException(status_code=404, detail="User account for patient not found")
        
    user.is_active = bool(is_active)
    db.commit()
    return {
        "success": True,
        "patient_id": prof.id if prof else patient_id_or_user_id,
        "user_id": user.id,
        "is_active": user.is_active
    }

