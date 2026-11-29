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
    from backend.app.services.patient_service import get_patient_profile, save_patient_profile
except ImportError:
    from app.db.database import get_db
    from app.db.models import PatientProfile, User
    from app.services.patient_service import get_patient_profile, save_patient_profile

router = APIRouter(prefix="/patient", tags=["Patient Health Profile"])

@router.get("/profile")
def get_profile(patient_id: str = Query("pat-101", description="Patient identifier")):
    """Retrieve patient health profile including medical conditions, allergies, and location."""
    profile = get_patient_profile(patient_id)
    if not profile:
        raise HTTPException(status_code=404, detail="Patient profile not found")
    return profile

@router.post("/profile")
def update_profile(payload: Dict[str, Any]):
    """Update patient health profile."""
    res = save_patient_profile(payload)
    if not res.get("success"):
        raise HTTPException(status_code=400, detail=res.get("error", "Failed to update profile"))
    return res

@router.get("/admin/all-patients")
def list_all_patients(
    search: Optional[str] = Query(None),
    status_filter: Optional[str] = Query("all"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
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

