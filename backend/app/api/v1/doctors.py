"""
FastAPI Router: Doctors Discovery, Profile & Dynamic Scheduling
"""

from typing import Optional, List, Dict, Any
from fastapi import APIRouter, Body, Depends, HTTPException, Header, Query, Request, status
from fastapi.responses import JSONResponse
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
    from backend.app.dependencies.auth import (
        get_current_user,
        get_effective_patient_id,
        require_admin,
        require_patient_or_admin,
        resolve_authenticated_user as _resolve_authenticated_user,
        verify_appointment_access,
        verify_consultation_room_access,
        resolve_patient_identifiers,
    )
    from backend.app.db.models import Appointment, AppointmentSlotHold, DoctorNotification, PatientNotification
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
    from app.dependencies.auth import (
        get_current_user,
        get_effective_patient_id,
        require_admin,
        require_patient_or_admin,
        resolve_authenticated_user as _resolve_authenticated_user,
        verify_appointment_access,
        verify_consultation_room_access,
        resolve_patient_identifiers,
    )
    from app.db.models import Appointment, AppointmentSlotHold, DoctorNotification, PatientNotification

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
    patient_id: Optional[str] = None
    patient_name: Optional[str] = None
    patient_email: Optional[str] = None
    patient_phone: Optional[str] = None
    symptoms: Optional[str] = "General consultation"
    notes: Optional[str] = ""
    start_time: Optional[str] = None
    end_time: Optional[str] = None
    hold_id: Optional[str] = None
    shared_document_ids: Optional[List[str]] = None
    share_consent_given: Optional[bool] = False
    share_consent_text: Optional[str] = None
    share_notes: Optional[str] = None

class HoldSlotRequest(BaseModel):
    date: str
    start_time: str
    end_time: str
    patient_id: Optional[str] = None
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

class NearbyDoctorsRequest(BaseModel):
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    specialties: Optional[List[str]] = None
    specialty: Optional[str] = None
    consultation_type: str = "all"
    search: str = ""
    radius_km: float = 5.0
    sort_by: str = "relevance"
    min_exp: Optional[int] = None
    max_fee: Optional[float] = None
    min_rating: Optional[float] = None
    page: int = 1
    limit: int = 20
    min_results: int = 1
    allow_beyond_max_radius: bool = False


def _resolve_discovery_coordinates(
    latitude: Optional[float],
    longitude: Optional[float],
    authorization: Optional[str],
    db: Session,
) -> tuple[float, float]:
    """
    Validates supplied coordinates or reads the authenticated patient's saved DB coordinates.
    Raises HTTP 400 when no location is provided or coordinates are out of bounds — never fakes a city.
    """
    try:
        from backend.app.services.location_service import validate_coordinates
    except ImportError:
        from app.services.location_service import validate_coordinates

    if latitude is not None and longitude is not None:
        try:
            return validate_coordinates(latitude, longitude)
        except ValueError as ve:
            raise HTTPException(status_code=400, detail=str(ve))
    if latitude is not None or longitude is not None:
        raise HTTPException(status_code=400, detail="Both latitude and longitude are required together.")

    if authorization:
        auth_user = _resolve_authenticated_user(authorization)
        if auth_user and (auth_user.get("role") or "").lower() == "patient":
            pat_id = get_effective_patient_id(auth_user, db)
            try:
                from backend.app.services.patient_service import get_patient_location
            except ImportError:
                from app.services.patient_service import get_patient_location
            loc = get_patient_location(pat_id)
            if loc.get("has_location") and loc.get("latitude") is not None and loc.get("longitude") is not None:
                return validate_coordinates(loc["latitude"], loc["longitude"])

    raise HTTPException(
        status_code=400,
        detail="Patient coordinates (latitude and longitude) are required for nearby discovery. Detect GPS or choose a saved location.",
    )


@router.get("/doctors/nearby")
def find_nearby_doctors_get(
    latitude: Optional[float] = Query(None),
    longitude: Optional[float] = Query(None),
    lat: Optional[float] = Query(None),
    lng: Optional[float] = Query(None),
    specialties: Optional[str] = Query(None),
    specialty: Optional[str] = Query(None),
    consultation_type: str = Query("all"),
    search: str = Query(""),
    radius_km: float = Query(5.0, ge=1.0, le=500.0),
    radius: Optional[float] = Query(None, ge=1.0, le=500.0),
    sort_by: str = Query("relevance"),
    min_exp: Optional[int] = Query(None, ge=0, le=80),
    max_fee: Optional[float] = Query(None, ge=0),
    min_rating: Optional[float] = Query(None, ge=0.0, le=5.0),
    page: int = Query(1, ge=1, le=200),
    limit: int = Query(20, ge=1, le=50),
    min_results: int = Query(1, ge=1, le=20),
    allow_beyond_max_radius: bool = Query(False),
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db),
):
    """Discover verified nearby doctors using Haversine distance, progressive radius expansion, and clinical ranking."""
    try:
        from backend.app.services.discovery_service import discover_nearby_doctors
    except ImportError:
        from app.services.discovery_service import discover_nearby_doctors

    raw_lat = latitude if latitude is not None else lat
    raw_lng = longitude if longitude is not None else lng
    eff_lat, eff_lng = _resolve_discovery_coordinates(raw_lat, raw_lng, authorization, db)
    raw_specs = specialties or specialty or ""
    specs_list = [s.strip() for s in raw_specs.split(",") if s.strip()] if raw_specs else []
    eff_radius = radius if radius is not None else radius_km
    try:
        return discover_nearby_doctors(
            latitude=eff_lat,
            longitude=eff_lng,
            radius_km=float(eff_radius),
            specialties=specs_list,
            consultation_type=consultation_type,
            search=search,
            sort_by=sort_by,
            min_exp=min_exp,
            max_fee=max_fee,
            min_rating=min_rating,
            page=page,
            limit=limit,
            min_results=min_results,
            allow_beyond_max_radius=allow_beyond_max_radius,
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@router.post("/doctors/nearby")
def find_nearby_doctors_post(
    payload: NearbyDoctorsRequest,
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db),
):
    """Discover verified nearby doctors using Haversine distance, progressive radius expansion, and clinical ranking."""
    try:
        from backend.app.services.discovery_service import discover_nearby_doctors
    except ImportError:
        from app.services.discovery_service import discover_nearby_doctors

    raw_lat = payload.lat if payload.lat is not None else payload.latitude
    raw_lng = payload.lng if payload.lng is not None else payload.longitude
    eff_lat, eff_lng = _resolve_discovery_coordinates(raw_lat, raw_lng, authorization, db)
    specs_list = payload.specialties or ([payload.specialty] if payload.specialty else [])
    if payload.radius_km < 1.0 or payload.radius_km > 500.0:
        raise HTTPException(status_code=400, detail="radius_km must be between 1 and 500 km.")
    if payload.page < 1 or payload.limit < 1 or payload.limit > 50:
        raise HTTPException(status_code=400, detail="Invalid pagination parameters (page >= 1, 1 <= limit <= 50).")
    try:
        return discover_nearby_doctors(
            latitude=eff_lat,
            longitude=eff_lng,
            radius_km=float(payload.radius_km or 5.0),
            specialties=[s.strip() for s in specs_list if s and s.strip()],
            consultation_type=payload.consultation_type,
            search=payload.search,
            sort_by=payload.sort_by,
            min_exp=payload.min_exp,
            max_fee=payload.max_fee,
            min_rating=payload.min_rating,
            page=payload.page,
            limit=payload.limit,
            min_results=payload.min_results,
            allow_beyond_max_radius=payload.allow_beyond_max_radius,
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@router.get("/doctors/hospitals/nearby")
def find_nearby_hospitals_get(
    latitude: Optional[float] = Query(None),
    longitude: Optional[float] = Query(None),
    lat: Optional[float] = Query(None),
    lng: Optional[float] = Query(None),
    radius_km: float = Query(10.0, ge=1.0, le=50.0),
    include_external: bool = Query(True),
    limit: int = Query(15, ge=1, le=30),
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db),
):
    """Discover Healvia-verified clinic/hospital sites + external OpenStreetMap hospital listings."""
    try:
        from backend.app.services.discovery_service import discover_nearby_hospitals
    except ImportError:
        from app.services.discovery_service import discover_nearby_hospitals

    eff_lat, eff_lng = _resolve_discovery_coordinates(
        latitude if latitude is not None else lat,
        longitude if longitude is not None else lng,
        authorization,
        db,
    )
    try:
        return discover_nearby_hospitals(
            latitude=eff_lat,
            longitude=eff_lng,
            radius_km=float(radius_km),
            include_external=include_external,
            limit=limit,
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@router.get("/location/geocode")
def location_geocode_get(
    q: str = Query("", description="Location autocomplete query"),
    city: str = Query("", description="Optional city hint"),
    limit: int = Query(8, ge=1, le=10),
):
    """Forward geocoding / autocomplete powered by OpenStreetMap Nominatim (or Google Geocoding if configured)."""
    try:
        from backend.app.services.location_service import geocode_autocomplete
    except ImportError:
        from app.services.location_service import geocode_autocomplete
    return geocode_autocomplete(q, city=city or None, limit=limit)


@router.post("/location/geocode")
def location_geocode_post(payload: Dict[str, Any] = Body(...)):
    """Performs forward geocoding (address -> coordinates) or reverse geocoding (coordinates -> address)."""
    try:
        from backend.app.services.location_service import forward_geocode, reverse_geocode
    except ImportError:
        from app.services.location_service import forward_geocode, reverse_geocode

    mode = (payload.get("mode") or "").strip().lower()
    raw_lat = payload.get("latitude") if payload.get("latitude") is not None else payload.get("lat")
    raw_lng = payload.get("longitude") if payload.get("longitude") is not None else payload.get("lng")

    if mode == "reverse" or (raw_lat is not None and raw_lng is not None):
        try:
            res = reverse_geocode(float(raw_lat), float(raw_lng))
        except (TypeError, ValueError) as ve:
            raise HTTPException(status_code=400, detail=str(ve))
        if not res.get("success"):
            return JSONResponse(
                status_code=422,
                content={
                    "detail": res.get("error", "Reverse geocoding failed."),
                    "error_code": res.get("error_code", "REVERSE_GEOCODING_FAILED"),
                    "latitude": res.get("latitude"),
                    "longitude": res.get("longitude"),
                },
            )
        return res

    res = forward_geocode(
        query=payload.get("query") or payload.get("address"),
        street_address=payload.get("street_address"),
        locality=payload.get("locality") or payload.get("area"),
        city=payload.get("city"),
        district=payload.get("district"),
        state=payload.get("state"),
        postal_code=payload.get("postal_code") or payload.get("pincode"),
        country=payload.get("country") or "India",
    )
    if not res.get("success"):
        raise HTTPException(status_code=422, detail=res.get("error", "Could not geocode address."))
    return res


@router.get("/location/ip")
def location_ip_get(request: Request):
    """Resolves approximate network/ISP location from the caller's public IP for Wi-Fi drift cross-verification."""
    try:
        from backend.app.services.location_service import geolocate_client_ip
    except ImportError:
        from app.services.location_service import geolocate_client_ip

    forwarded = (
        request.headers.get("cf-connecting-ip")
        or request.headers.get("x-forwarded-for")
        or request.headers.get("x-real-ip")
        or (request.client.host if request.client else None)
    )
    res = geolocate_client_ip(forwarded)
    if not res.get("success"):
        return JSONResponse(status_code=503, content={"success": False, "error": res.get("error", "IP lookup unavailable.")})
    return res


@router.get("/doctors/{doctor_id}/locations")
def get_doctor_practice_locations(
    doctor_id: str,
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db),
):
    """Returns practice location(s) for the authenticated doctor (or admin)."""
    _verify_doctor_authorization(doctor_id, authorization)
    try:
        from backend.app.db.models import DoctorLocation, DoctorProfile
    except ImportError:
        from app.db.models import DoctorLocation, DoctorProfile

    doc = db.query(DoctorProfile).filter_by(id=doctor_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Doctor profile not found.")

    locs = db.query(DoctorLocation).filter_by(doctor_id=doctor_id, is_active=True).all()
    items = [
        {
            "id": l.id,
            "clinic_name": l.clinic_name,
            "clinic_address": l.clinic_address,
            "locality": l.locality or "",
            "district": getattr(l, "district", None) or "",
            "city": l.city,
            "state": l.state or "",
            "country": getattr(l, "country", None) or getattr(doc, "clinic_country", None) or "",
            "postal_code": l.postal_code or "",
            "latitude": l.latitude,
            "longitude": l.longitude,
            "is_primary": bool(getattr(l, "is_primary", True)),
        }
        for l in locs
    ]
    return {
        "doctor_id": doctor_id,
        "consultation_types": doc.consultation_types or [],
        "primary": {
            "clinic_name": doc.clinic_name or "",
            "clinic_address": doc.clinic_address or "",
            "clinic_locality": doc.clinic_locality or "",
            "clinic_district": getattr(doc, "clinic_district", None) or "",
            "clinic_city": doc.clinic_city or "",
            "clinic_state": getattr(doc, "clinic_state", None) or "",
            "clinic_country": getattr(doc, "clinic_country", None) or "",
            "clinic_pincode": doc.clinic_pincode or "",
            "latitude": doc.latitude,
            "longitude": doc.longitude,
        },
        "locations": items,
    }


@router.put("/doctors/{doctor_id}/location")
@router.post("/doctors/{doctor_id}/locations")
def update_doctor_practice_location(
    doctor_id: str,
    payload: Dict[str, Any] = Body(...),
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db),
):
    """Updates primary practice location (or adds a clinic location) and geocodes its address."""
    _verify_doctor_authorization(doctor_id, authorization)
    try:
        from backend.app.db.models import DoctorLocation, DoctorProfile
        from backend.app.services.location_service import forward_geocode, validate_coordinates
    except ImportError:
        from app.db.models import DoctorLocation, DoctorProfile
        from app.services.location_service import forward_geocode, validate_coordinates
    import uuid

    doc = db.query(DoctorProfile).filter_by(id=doctor_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Doctor profile not found.")

    clinic_name = (payload.get("clinic_name") or doc.clinic_name or f"{doc.name} Clinic").strip()
    clinic_address = (payload.get("clinic_address") or payload.get("address") or "").strip()
    locality = (payload.get("clinic_locality") or payload.get("locality") or payload.get("area") or "").strip()
    district = (payload.get("clinic_district") or payload.get("district") or "").strip()
    city = (payload.get("clinic_city") or payload.get("city") or "").strip()
    state = (payload.get("clinic_state") or payload.get("state") or "").strip()
    country = (payload.get("clinic_country") or payload.get("country") or "").strip()
    pincode = (payload.get("clinic_pincode") or payload.get("postal_code") or "").strip()

    raw_lat = payload.get("latitude")
    raw_lng = payload.get("longitude")
    if raw_lat is not None and raw_lng is not None:
        try:
            lat_v, lng_v = validate_coordinates(raw_lat, raw_lng)
        except ValueError as ve:
            raise HTTPException(status_code=400, detail=str(ve))
    else:
        geo = forward_geocode(
            query=clinic_address or clinic_name,
            locality=locality,
            city=city,
            district=district,
            state=state,
            postal_code=pincode,
            country=country or "India",
        )
        if not geo.get("success"):
            raise HTTPException(status_code=422, detail=geo.get("error", "Could not geocode clinic practice address."))
        lat_v, lng_v = float(geo["latitude"]), float(geo["longitude"])
        locality = locality or (geo.get("locality") or "")
        district = district or (geo.get("district") or "")
        city = city or (geo.get("city") or "")
        state = state or (geo.get("state") or "")
        country = country or (geo.get("country") or "")
        pincode = pincode or (geo.get("postal_code") or "")

    add_secondary = bool(payload.get("add_location"))
    if not add_secondary:
        doc.clinic_name = clinic_name
        if clinic_address:
            doc.clinic_address = clinic_address
        doc.clinic_locality = locality or doc.clinic_locality
        doc.clinic_district = district or getattr(doc, "clinic_district", None)
        doc.clinic_city = city or doc.clinic_city
        doc.clinic_state = state or getattr(doc, "clinic_state", None)
        doc.clinic_country = country or getattr(doc, "clinic_country", None)
        doc.clinic_pincode = pincode or doc.clinic_pincode
        doc.latitude = lat_v
        doc.longitude = lng_v
        if isinstance(payload.get("consultation_types"), list) and payload["consultation_types"]:
            doc.consultation_types = payload["consultation_types"]

        loc_row = db.query(DoctorLocation).filter_by(doctor_id=doctor_id, is_primary=True, is_active=True).first()
        if not loc_row:
            loc_row = db.query(DoctorLocation).filter_by(doctor_id=doctor_id, is_active=True).first()
        if loc_row:
            loc_row.clinic_name = clinic_name
            loc_row.clinic_address = clinic_address or doc.clinic_address or clinic_name
            loc_row.locality = locality or loc_row.locality
            loc_row.district = district or getattr(loc_row, "district", None)
            loc_row.city = city or loc_row.city
            loc_row.state = state or loc_row.state
            loc_row.country = country or getattr(loc_row, "country", None)
            loc_row.postal_code = pincode or loc_row.postal_code
            loc_row.latitude = lat_v
            loc_row.longitude = lng_v
            loc_row.is_primary = True
        else:
            loc_row = DoctorLocation(
                id=f"dloc-{uuid.uuid4().hex[:12]}",
                doctor_id=doctor_id,
                clinic_name=clinic_name,
                clinic_address=clinic_address or doc.clinic_address or clinic_name,
                locality=locality or None,
                district=district or None,
                city=city or "Unknown",
                state=state or "India",
                country=country or None,
                postal_code=pincode or None,
                latitude=lat_v,
                longitude=lng_v,
                is_primary=True,
                is_active=True,
            )
            db.add(loc_row)
    else:
        loc_row = DoctorLocation(
            id=f"dloc-{uuid.uuid4().hex[:12]}",
            doctor_id=doctor_id,
            clinic_name=clinic_name,
            clinic_address=clinic_address or clinic_name,
            locality=locality or None,
            district=district or None,
            city=city or doc.clinic_city or "Unknown",
            state=state or getattr(doc, "clinic_state", None) or "India",
            country=country or getattr(doc, "clinic_country", None) or None,
            postal_code=pincode or None,
            latitude=lat_v,
            longitude=lng_v,
            is_primary=False,
            is_active=True,
        )
        db.add(loc_row)

    db.commit()
    db.refresh(doc)
    return {
        "success": True,
        "doctor_id": doctor_id,
        "latitude": lat_v,
        "longitude": lng_v,
        "clinic_name": doc.clinic_name,
        "clinic_address": doc.clinic_address,
        "clinic_locality": doc.clinic_locality,
        "clinic_district": getattr(doc, "clinic_district", None),
        "clinic_city": doc.clinic_city,
        "clinic_state": getattr(doc, "clinic_state", None),
        "clinic_pincode": doc.clinic_pincode,
        "consultation_types": doc.consultation_types or [],
    }


@router.get("/doctors/{doctor_id}")
def get_doctor_details(
    doctor_id: str,
    workspace: bool = Query(False),
    authorization: Optional[str] = Header(None),
):
    """Retrieve comprehensive physician credentials (public) or private workspace profile (doctor/admin)."""
    if workspace:
        _verify_doctor_authorization(doctor_id, authorization)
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
    mode: str = Query("online", description="Consultation mode: online or in-person"),
    hold_id: Optional[str] = Query(None, description="Caller's own temporary hold ID to exclude from conflict check"),
    patient_id: Optional[str] = Query(None, description="Caller's own patient ID to exclude own holds from conflict check"),
):
    """Retrieve real-time dynamically generated available consultation slots for a specific doctor and date."""
    return get_available_slots(doctor_id, date, mode, hold_id=hold_id, patient_id=patient_id)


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
def hold_slot(
    doctor_id: str,
    payload: HoldSlotRequest,
    current_user: Dict[str, Any] = Depends(require_patient_or_admin),
    db: Session = Depends(get_db),
):
    """Temporarily hold a consultation slot for the authenticated patient (or admin)."""
    role = (current_user.get("role") or "").lower()
    eff_patient_id = (payload.patient_id if (role == "admin" and payload.patient_id) else get_effective_patient_id(current_user, db))
    data = {
        "doctor_id": doctor_id,
        "date": payload.date,
        "start_time": payload.start_time,
        "end_time": payload.end_time,
        "patient_id": eff_patient_id,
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
def hold_appointment_slot_generic(
    payload: Dict[str, Any],
    current_user: Dict[str, Any] = Depends(require_patient_or_admin),
    db: Session = Depends(get_db),
):
    """Generic endpoint to hold an appointment slot for the authenticated user."""
    role = (current_user.get("role") or "").lower()
    data = dict(payload or {})
    if role != "admin" or not data.get("patient_id"):
        data["patient_id"] = get_effective_patient_id(current_user, db)
    res = hold_appointment_slot(data)
    if not res.get("success"):
        raise HTTPException(
            status_code=409,
            detail=res.get("error", "This slot is currently held or unavailable. Please choose another slot.")
        )
    return res

@router.delete("/appointments/hold")
def release_appointment_hold_generic(
    hold_id: str = Query(...),
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Release a temporary appointment slot hold belonging to caller (or admin)."""
    role = (current_user.get("role") or "").lower()
    hold_row = db.query(AppointmentSlotHold).filter_by(id=hold_id).first()
    if hold_row and role != "admin":
        caller_ids = resolve_patient_identifiers(db, get_effective_patient_id(current_user, db))
        if hold_row.patient_id not in caller_ids and hold_row.doctor_id != current_user.get("doctor_id"):
            raise HTTPException(status_code=403, detail="Forbidden: Cannot release another user's hold.")
    released = release_slot_hold(hold_id)
    return {"success": released}

@router.post("/doctors/{doctor_id}/book")
def book_consultation(
    doctor_id: str,
    payload: BookAppointmentRequest,
    current_user: Dict[str, Any] = Depends(require_patient_or_admin),
    db: Session = Depends(get_db),
):
    """Atomic booking confirmation strictly scoped to the authenticated patient (or admin)."""
    role = (current_user.get("role") or "").lower()
    data = payload.model_dump()
    data["doctor_id"] = doctor_id
    data["user_id"] = current_user.get("id")
    if role != "admin" or not data.get("patient_id"):
        data["patient_id"] = get_effective_patient_id(current_user, db)
    data["patient_name"] = data.get("patient_name") or current_user.get("full_name") or "Patient"
    data["patient_email"] = data.get("patient_email") or current_user.get("email") or ""
    data["patient_phone"] = data.get("patient_phone") or current_user.get("phone") or ""

    res = book_appointment_atomic(data)
    if not res.get("success"):
        raise HTTPException(
            status_code=409 if res.get("conflict") else 400,
            detail=res.get("error", "Unable to complete booking.")
        )

    # Dispatch appointment confirmation emails to both patient & doctor (non-fatal, idempotent)
    if res.get("appointment") and (res["appointment"].get("status") or "").lower() == "confirmed":
        try:
            try:
                from backend.app.services.email_service import dispatch_appointment_confirmed_emails
            except ImportError:
                from app.services.email_service import dispatch_appointment_confirmed_emails
            res["email_dispatch"] = dispatch_appointment_confirmed_emails(res["appointment"])
        except Exception as mail_exc:
            import logging
            logging.getLogger("healvia.doctors").warning(f"[Booking] Non-fatal email dispatch error: {mail_exc}")

    return res

@router.get("/doctors/{doctor_id}/schedule")
def get_schedule(doctor_id: str, authorization: Optional[str] = Header(None)):
    """Get weekly working sessions and schedule configuration for the authenticated doctor."""
    _verify_doctor_authorization(doctor_id, authorization)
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
    status: str = Query("all"),
    authorization: Optional[str] = Header(None),
):
    """Retrieve leaves configured by the authenticated doctor."""
    _verify_doctor_authorization(doctor_id, authorization)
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
def read_doctor_settings(doctor_id: str, authorization: Optional[str] = Header(None)):
    """Get schedule configuration settings for the authenticated doctor."""
    _verify_doctor_authorization(doctor_id, authorization)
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
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """List appointments with strict authenticated patient/doctor isolation."""
    auth_role = (current_user.get("role") or "patient").lower()
    if auth_role == "patient":
        eff_patient = current_user.get("patient_id") or current_user.get("id")
        return get_patient_appointments(eff_patient, status)
    if auth_role == "doctor":
        eff_doctor = current_user.get("doctor_id")
        if not eff_doctor:
            return []
        return get_doctor_appointments(eff_doctor, status)
    if auth_role == "admin":
        if role == "doctor" and doctor_id:
            return get_doctor_appointments(doctor_id, status)
        if role == "admin" and not patient_id and not doctor_id:
            return get_patient_appointments("all", status)
        return get_patient_appointments(patient_id or "all", status)
    raise HTTPException(status_code=403, detail="Forbidden.")


@router.get("/appointments/{appointment_id}")
def get_appointment_detail_endpoint(
    appointment_id: str,
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Retrieve a single appointment strictly verifying ownership."""
    apt = db.query(Appointment).filter(
        (Appointment.id == appointment_id) | (Appointment.appointment_reference == appointment_id)
    ).first()
    if not apt:
        raise HTTPException(status_code=404, detail="Appointment not found.")
    verify_appointment_access(db, current_user, apt)
    from backend.app.services.payment_service import _build_appointment_summary
    return _build_appointment_summary(db, apt)


@router.patch("/appointments/{appointment_id}")
def reschedule_appointment_endpoint(
    appointment_id: str,
    payload: Dict[str, Any] = Body(...),
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Reschedule an appointment after strictly verifying ownership."""
    apt = db.query(Appointment).filter(
        (Appointment.id == appointment_id) | (Appointment.appointment_reference == appointment_id)
    ).first()
    if not apt:
        raise HTTPException(status_code=404, detail="Appointment not found.")
    verify_appointment_access(db, current_user, apt)
    new_date = (payload.get("date") or payload.get("new_date") or "").strip()
    new_time = (payload.get("time") or payload.get("new_time") or "").strip()
    new_start = (payload.get("start_time") or payload.get("new_start_time") or "").strip()
    new_end = (payload.get("end_time") or payload.get("new_end_time") or "").strip()
    if not new_date or not new_time:
        raise HTTPException(status_code=400, detail="Both new date and time are required to reschedule.")
    try:
        from backend.app.services.scheduling_service import reschedule_appointment
    except ImportError:
        from app.services.scheduling_service import reschedule_appointment
    try:
        res = reschedule_appointment(apt.id, new_date, new_time, new_start, new_end)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    if not res.get("success"):
        raise HTTPException(status_code=400, detail=res.get("error", "Unable to reschedule appointment."))
    return res


@router.get("/appointments/{appointment_id}/cancellation-policy")
def get_cancellation_policy(
    appointment_id: str,
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Check if appointment is eligible for cancellation strictly for owner/doctor/admin."""
    apt = db.query(Appointment).filter(
        (Appointment.id == appointment_id) | (Appointment.appointment_reference == appointment_id)
    ).first()
    if not apt:
        raise HTTPException(status_code=404, detail="Appointment not found.")
    verify_appointment_access(db, current_user, apt)
    from backend.app.services.scheduling_service import check_cancellation_eligibility
    return check_cancellation_eligibility(appointment_id)


class CancelAppointmentRequest(BaseModel):
    reason: str
    cancelled_by: Optional[str] = None


@router.post("/appointments/{appointment_id}/cancel")
def cancel_appointment_endpoint(
    appointment_id: str,
    payload: CancelAppointmentRequest,
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Cancel an appointment after verifying caller owns or is assigned to the appointment."""
    apt = db.query(Appointment).filter(
        (Appointment.id == appointment_id) | (Appointment.appointment_reference == appointment_id)
    ).first()
    if not apt:
        raise HTTPException(status_code=404, detail="Appointment not found.")
    verify_appointment_access(db, current_user, apt)

    role = (current_user.get("role") or "patient").lower()
    cancelled_by = payload.cancelled_by if role == "admin" and payload.cancelled_by else role
    from backend.app.services.scheduling_service import cancel_appointment
    try:
        res = cancel_appointment(appointment_id, payload.reason, cancelled_by)
        return res
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception:
        raise HTTPException(status_code=500, detail="Internal server error while cancelling appointment.")


# -------------------------------------------------------------
# Notifications Endpoints
# -------------------------------------------------------------
@router.get("/notifications")
def get_notifications(
    role: str = Query("patient", description="Role: patient or doctor"),
    patient_id: Optional[str] = Query(None),
    doctor_id: Optional[str] = Query(None),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """Retrieve notifications strictly for the authenticated user (or target if admin)."""
    from backend.app.services.scheduling_service import get_patient_notifications, get_doctor_notifications
    auth_role = (current_user.get("role") or "patient").lower()
    if auth_role == "doctor" and current_user.get("doctor_id"):
        return get_doctor_notifications(current_user["doctor_id"])
    if auth_role == "patient":
        return get_patient_notifications(current_user.get("patient_id") or current_user.get("id"))
    if auth_role == "admin":
        if role == "doctor" and doctor_id:
            return get_doctor_notifications(doctor_id)
        if patient_id:
            return get_patient_notifications(patient_id)
        return []
    raise HTTPException(status_code=403, detail="Forbidden.")


@router.post("/notifications/read")
def mark_notification_read(
    payload: Dict[str, Any],
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Mark an owned notification as read."""
    notif_id = payload.get("notification_id") or payload.get("id")
    if not notif_id:
        raise HTTPException(status_code=400, detail="Notification ID is required")

    auth_role = (current_user.get("role") or "patient").lower()
    if auth_role == "doctor":
        notif = db.query(DoctorNotification).filter_by(id=notif_id).first()
        if notif and notif.doctor_id != current_user.get("doctor_id"):
            raise HTTPException(status_code=403, detail="Forbidden: Cannot modify another doctor's notification.")
        if notif:
            notif.is_read = True
    elif auth_role == "patient":
        notif = db.query(PatientNotification).filter_by(id=notif_id).first()
        caller_ids = resolve_patient_identifiers(db, current_user.get("patient_id") or current_user.get("id") or "")
        if notif and notif.patient_id not in caller_ids:
            raise HTTPException(status_code=403, detail="Forbidden: Cannot modify another patient's notification.")
        if notif:
            notif.is_read = True
    else:
        db.query(DoctorNotification).filter_by(id=notif_id).update({"is_read": True})
        db.query(PatientNotification).filter_by(id=notif_id).update({"is_read": True})

    db.commit()
    return {"success": True}


# -------------------------------------------------------------
# WebRTC Video Consultation Endpoints
# -------------------------------------------------------------
class JoinConsultationRequest(BaseModel):
    user_id: Optional[str] = None
    user_name: Optional[str] = None
    user_role: Optional[str] = None


@router.post("/consultations/{room_id}/join")
def join_consultation_endpoint(
    room_id: str,
    payload: JoinConsultationRequest = Body(default=JoinConsultationRequest()),
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Enforce strict authenticated participant ownership and join WebRTC video consultation room."""
    verify_consultation_room_access(db, current_user, room_id)
    auth_role = (current_user.get("role") or "patient").lower()
    eff_role = payload.user_role if (auth_role == "admin" and payload.user_role) else auth_role
    eff_id = (
        (payload.user_id if (auth_role == "admin" and payload.user_id) else None)
        or (current_user.get("doctor_id") if eff_role == "doctor" else current_user.get("patient_id"))
        or current_user["id"]
    )
    eff_name = current_user.get("full_name") or payload.user_name or eff_role.title()

    from backend.app.services.scheduling_service import join_video_consultation
    try:
        return join_video_consultation(
            room_id=room_id,
            user_id=eff_id,
            user_name=eff_name,
            user_role=eff_role,
        )
    except ValueError as ve:
        raise HTTPException(status_code=403, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


class EndConsultationRequest(BaseModel):
    user_id: Optional[str] = None
    notes: Optional[str] = ""
    diagnosis: Optional[str] = ""
    prescription: Optional[str] = ""


@router.post("/consultations/{room_id}/end")
def end_consultation_endpoint(
    room_id: str,
    payload: EndConsultationRequest = Body(default=EndConsultationRequest()),
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """End a video consultation session strictly for authorized participants."""
    verify_consultation_room_access(db, current_user, room_id)
    from backend.app.services.scheduling_service import end_video_consultation
    try:
        return end_video_consultation(
            room_id=room_id,
            payload={
                "user_id": current_user["id"],
                "clinical_notes": payload.notes,
                "diagnosis": payload.diagnosis,
                "prescription": payload.prescription,
            },
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/consultations/{room_id}/messages")
def get_consultation_messages_endpoint(
    room_id: str,
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Retrieve chat transcript strictly for authorized consultation participants."""
    verify_consultation_room_access(db, current_user, room_id)
    from backend.app.services.scheduling_service import get_chat_messages
    return get_chat_messages(room_id)


class SendMessageRequest(BaseModel):
    sender_id: Optional[str] = None
    sender_name: Optional[str] = None
    sender_role: Optional[str] = None
    message: str


@router.post("/consultations/{room_id}/messages")
def send_consultation_message_endpoint(
    room_id: str,
    payload: SendMessageRequest,
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Send an authenticated message inside consultation room."""
    verify_consultation_room_access(db, current_user, room_id)
    auth_role = (current_user.get("role") or "patient").lower()
    eff_role = payload.sender_role if (auth_role == "admin" and payload.sender_role) else auth_role
    eff_id = (
        (current_user.get("doctor_id") if eff_role == "doctor" else current_user.get("patient_id"))
        or current_user["id"]
    )
    eff_name = current_user.get("full_name") or payload.sender_name or eff_role.title()
    from backend.app.services.scheduling_service import send_chat_message
    try:
        return send_chat_message(
            room_id=room_id,
            sender_id=eff_id,
            sender_name=eff_name,
            sender_role=eff_role,
            message=payload.message,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/consultations/{room_id}/signal")
def get_signals_endpoint(
    room_id: str,
    target_role: str = Query("doctor"),
    since: Optional[str] = Query(None),
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Retrieve pending WebRTC signaling payloads strictly for authenticated room participants."""
    verify_consultation_room_access(db, current_user, room_id)
    auth_role = (current_user.get("role") or "patient").lower()
    eff_target = target_role if auth_role == "admin" else auth_role
    from backend.app.services.scheduling_service import get_pending_signals
    return get_pending_signals(room_id, eff_target)


class SendSignalRequest(BaseModel):
    sender_role: Optional[str] = None
    target_role: str
    signal_type: str
    signal_data: Dict[str, Any]


@router.post("/consultations/{room_id}/signal")
def send_signal_endpoint(
    room_id: str,
    payload: SendSignalRequest,
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Send WebRTC offer/answer/ICE candidate signal strictly for authenticated room participants."""
    verify_consultation_room_access(db, current_user, room_id)
    auth_role = (current_user.get("role") or "patient").lower()
    eff_sender_role = payload.sender_role if (auth_role == "admin" and payload.sender_role) else auth_role
    from backend.app.services.scheduling_service import send_consultation_signal
    try:
        return send_consultation_signal(
            room_id=room_id,
            sender_role=eff_sender_role,
            target_role=payload.target_role,
            signal_type=payload.signal_type,
            signal_data=payload.signal_data,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/doctors/admin/all-doctors")
def admin_list_all_doctors(
    search: Optional[str] = Query(None),
    status_filter: Optional[str] = Query("all"),
    limit: int = Query(150, ge=1, le=500),
    offset: int = Query(0, ge=0),
    current_user: Dict[str, Any] = Depends(require_admin),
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
    current_user: Dict[str, Any] = Depends(require_admin),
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
def get_doctor_details_direct_alias(
    doctor_id: str,
    workspace: bool = Query(False),
    authorization: Optional[str] = Header(None),
):
    """Fallback direct doctor lookup alias (registered last so it never shadows /appointments or /notifications)."""
    return get_doctor_details(doctor_id=doctor_id, workspace=workspace, authorization=authorization)

