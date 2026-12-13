"""
Patient Profile and Geospatial Health Services for MediVerse
Handles:
- Patient Profile retrieval, updates, and persistence in PostgreSQL / SQLite
- Automatic Age calculation from Date of Birth (Years or Months for pediatric patients)
- Locality and Address Geocoding with Google Maps API and curated fallback dictionary
- Profile completion scoring and clinical summary
- Haversine distance calculations
"""

import os
import sys
import json
import math
import uuid
import re
from datetime import datetime, date
from typing import Dict, Any, List, Optional, Tuple

# Add project root to sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

from backend.app.db.database import SessionLocal
from backend.app.db.models import PatientProfile, User, DoctorProfile, DoctorLocation
from backend.app.services.location_service import (
    forward_geocode,
    haversine_km,
    reverse_geocode,
    validate_coordinates,
)

# =============================================================================
# CURATED INDIAN METROPOLITAN LOCALITY GEO-DICTIONARY
# Provides exact coordinates for instant offline/online location matching
# =============================================================================
LOCALITY_GEO_CACHE: Dict[str, Tuple[float, float, str]] = {
    # Chennai Localities
    "velachery": (12.9815, 80.2180, "Velachery, Chennai, Tamil Nadu"),
    "adyar": (13.0067, 80.2570, "Adyar, Chennai, Tamil Nadu"),
    "greams road": (13.0604, 80.2505, "Greams Road, Thousand Lights, Chennai, Tamil Nadu"),
    "thousand lights": (13.0604, 80.2505, "Thousand Lights, Chennai, Tamil Nadu"),
    "alwarpet": (13.0336, 80.2520, "Alwarpet, Chennai, Tamil Nadu"),
    "anna nagar": (13.0850, 80.2101, "Anna Nagar, Chennai, Tamil Nadu"),
    "t. nagar": (13.0418, 80.2341, "T. Nagar, Chennai, Tamil Nadu"),
    "t nagar": (13.0418, 80.2341, "T. Nagar, Chennai, Tamil Nadu"),
    "perungudi": (12.9654, 80.2461, "Perungudi, Chennai, Tamil Nadu"),
    "omr": (12.9654, 80.2461, "Old Mahabalipuram Road (OMR), Chennai, Tamil Nadu"),
    "manapakkam": (13.0169, 80.1764, "Manapakkam, Chennai, Tamil Nadu"),
    "aminjikarai": (13.0722, 80.2185, "Aminjikarai, Chennai, Tamil Nadu"),
    "mogappair": (13.0850, 80.1812, "Mogappair, Chennai, Tamil Nadu"),
    "mylapore": (13.0368, 80.2676, "Mylapore, Chennai, Tamil Nadu"),
    "nungambakkam": (13.0569, 80.2425, "Nungambakkam, Chennai, Tamil Nadu"),
    "guindy": (13.0067, 80.2025, "Guindy, Chennai, Tamil Nadu"),
    "tambaram": (12.9249, 80.1000, "Tambaram, Chennai, Tamil Nadu"),
    "porur": (13.0382, 80.1565, "Porur, Chennai, Tamil Nadu"),
    "thiruvanmiyur": (12.9830, 80.2594, "Thiruvanmiyur, Chennai, Tamil Nadu"),
    "besant nagar": (13.0001, 80.2667, "Besant Nagar, Chennai, Tamil Nadu"),
    "chennai central": (13.0827, 80.2707, "Central Chennai, Tamil Nadu"),
    "chennai": (13.0827, 80.2707, "Chennai, Tamil Nadu"),

    # Bangalore Localities
    "indiranagar": (12.9784, 77.6408, "Indiranagar, Bangalore, Karnataka"),
    "koramangala": (12.9352, 77.6245, "Koramangala, Bangalore, Karnataka"),
    "whitefield": (12.9698, 77.7500, "Whitefield, Bangalore, Karnataka"),
    "hsr layout": (12.9121, 77.6446, "HSR Layout, Bangalore, Karnataka"),
    "jayanagar": (12.9308, 77.5838, "Jayanagar, Bangalore, Karnataka"),
    "electronic city": (12.8399, 77.6770, "Electronic City, Bangalore, Karnataka"),
    "bellandur": (12.9260, 77.6762, "Bellandur, Bangalore, Karnataka"),
    "bellanduru": (12.9260, 77.6762, "Bellanduru, Bangalore, Karnataka"),
    "sarjapur road": (12.9100, 77.6850, "Sarjapur Road, Bangalore, Karnataka"),
    "marathahalli": (12.9569, 77.7011, "Marathahalli, Bangalore, Karnataka"),
    "bangalore": (12.9716, 77.5946, "Bangalore, Karnataka"),
    "bengaluru": (12.9716, 77.5946, "Bengaluru, Karnataka"),

    # Telangana & Hyderabad Localities
    "banjara hills": (17.4156, 78.4357, "Banjara Hills, Hyderabad, Telangana"),
    "jubilee hills": (17.4319, 78.4073, "Jubilee Hills, Hyderabad, Telangana"),
    "hitec city": (17.4435, 78.3772, "HITEC City, Hyderabad, Telangana"),
    "gachibowli": (17.4401, 78.3489, "Gachibowli, Hyderabad, Telangana"),
    "hyderabad": (17.3850, 78.4867, "Hyderabad, Telangana"),
    "godavarikhani": (18.7621, 79.5065, "Godavarikhani, Ramagundam, Telangana"),
    "ramagundam": (18.7621, 79.5065, "Ramagundam, Telangana"),
    "i.b. nagar": (18.7621, 79.5065, "I.B. Nagar, Godavarikhani, Telangana"),
    "ib nagar": (18.7621, 79.5065, "I.B. Nagar, Godavarikhani, Telangana"),
    "l.b nagar": (18.7621, 79.5065, "I.B. Nagar, Godavarikhani, Telangana"),

    # Mumbai Localities
    "bandra": (19.0596, 72.8295, "Bandra West, Mumbai, Maharashtra"),
    "andheri": (19.1136, 72.8697, "Andheri, Mumbai, Maharashtra"),
    "powai": (19.1176, 72.9060, "Powai, Mumbai, Maharashtra"),
    "mumbai": (19.0760, 72.8777, "Mumbai, Maharashtra"),

    # Delhi NCR Localities
    "connaught place": (28.6315, 77.2167, "Connaught Place, New Delhi"),
    "saket": (28.5244, 77.2066, "Saket, New Delhi"),
    "dwarka": (28.5921, 77.0460, "Dwarka, New Delhi"),
    "noida": (28.5355, 77.3910, "Noida, Uttar Pradesh"),
    "new delhi": (28.6139, 77.2090, "New Delhi, Delhi")
}


def calculate_age_from_dob(dob_str: Optional[str]) -> Tuple[Optional[int], Optional[str]]:
    """
    Calculates exact age from date of birth string.
    Returns (years_int, formatted_age_str) e.g. (36, "36 Years") or (0, "8 Months").
    """
    if not dob_str or not dob_str.strip():
        return None, None

    cleaned = dob_str.strip()
    parsed_date = None

    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d", "%B %d, %Y", "%b %d, %Y"):
        try:
            parsed_date = datetime.strptime(cleaned, fmt).date()
            break
        except ValueError:
            continue

    if not parsed_date:
        # Try regex extract YYYY-MM-DD
        m = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", cleaned)
        if m:
            try:
                parsed_date = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            except ValueError:
                pass

    if not parsed_date:
        return None, None

    today = date.today()
    if parsed_date > today:
        return 0, "0 Months"

    years = today.year - parsed_date.year - ((today.month, today.day) < (parsed_date.month, parsed_date.day))
    if years >= 1:
        return years, f"{years} Years"
    
    # Calculate months for infant
    months = (today.year - parsed_date.year) * 12 + today.month - parsed_date.month
    if today.day < parsed_date.day:
        months -= 1
    months = max(1, months)
    return 0, f"{months} Months"


def geocode_locality_or_address(
    locality: Optional[str],
    city: Optional[str] = None,
    address: Optional[str] = None,
    district: Optional[str] = None,
    state: Optional[str] = None,
    postal_code: Optional[str] = None,
    country: Optional[str] = None,
) -> Tuple[Optional[float], Optional[float], str]:
    """
    Resolves geographic latitude and longitude using external geocoding + verified gazetteer.
    Never silently assigns a hardcoded default city like Chennai to unknown queries.
    """
    res = forward_geocode(
        query=address,
        locality=locality,
        city=city,
        district=district,
        state=state,
        postal_code=postal_code,
        country=country,
    )
    if res.get("success") and res.get("latitude") is not None and res.get("longitude") is not None:
        return float(res["latitude"]), float(res["longitude"]), res.get("formatted_address") or ""
    return None, None, ""


def calculate_haversine_distance(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance between two points on Earth in kilometers."""
    return haversine_km(lat1, lon1, lat2, lon2)


def calculate_profile_completion(prof: PatientProfile) -> int:
    """Calculates completion percentage of patient health profile (0 to 100)."""
    checks = [
        bool(prof.full_name),
        bool(prof.email),
        bool(prof.phone),
        bool(prof.date_of_birth),
        bool(prof.gender),
        bool(prof.city),
        bool(prof.locality or prof.address),
        bool(prof.blood_group),
        bool(prof.emergency_contact_phone or prof.emergency_contact),
        bool(prof.medical_history and len(prof.medical_history) > 0) or bool(prof.allergies and len(prof.allergies) > 0)
    ]
    completed_fields = sum(1 for c in checks if c)
    return int((completed_fields / len(checks)) * 100)


def get_patient_profile(patient_id_or_user_id: str) -> Dict[str, Any]:
    """
    Retrieves the complete patient health profile by patient_id, user_id, or email.
    If no PatientProfile exists yet, safely initializes one linked to the User.
    """
    db = SessionLocal()
    try:
        prof = db.query(PatientProfile).filter(
            (PatientProfile.id == patient_id_or_user_id) |
            (PatientProfile.user_id == patient_id_or_user_id) |
            (PatientProfile.email == patient_id_or_user_id)
        ).first()

        user = None
        if not prof:
            user = db.query(User).filter(
                (User.id == patient_id_or_user_id) |
                (User.email == patient_id_or_user_id)
            ).first()

            if user:
                prof = PatientProfile(
                    id=f"pat-{uuid.uuid4().hex[:12]}",
                    user_id=user.id,
                    full_name=getattr(user, "full_name", None) or user.email.split("@")[0].capitalize(),
                    email=user.email,
                    phone=user.phone or "",
                    country="India",
                    preferred_language="English",
                    blood_group="O+",
                    profile_completed=False,
                    created_at=datetime.utcnow()
                )
                db.add(prof)
                db.commit()
                db.refresh(prof)

        if not prof:
            return {}

        age_years, age_formatted = calculate_age_from_dob(prof.date_of_birth)
        completion_pct = calculate_profile_completion(prof)

        return _serialize_patient_profile(prof, age_years, age_formatted, completion_pct)
    finally:
        db.close()


def _serialize_patient_profile(
    prof: PatientProfile,
    age_years: Optional[int] = None,
    age_formatted: Optional[str] = None,
    completion_pct: Optional[int] = None,
) -> Dict[str, Any]:
    if age_years is None and age_formatted is None:
        age_years, age_formatted = calculate_age_from_dob(prof.date_of_birth)
    if completion_pct is None:
        completion_pct = calculate_profile_completion(prof)

    # Saved profile coordinates ALWAYS take default priority over temporary/current GPS coordinates
    saved_active_lat = (
        prof.registered_latitude
        if getattr(prof, "registered_latitude", None) is not None
        else prof.home_latitude
    )
    saved_active_lng = (
        prof.registered_longitude
        if getattr(prof, "registered_longitude", None) is not None
        else prof.home_longitude
    )
    active_lat = (
        saved_active_lat
        if saved_active_lat is not None
        else (
            prof.current_latitude
            if prof.current_latitude is not None
            else prof.search_latitude
        )
    )
    active_lng = (
        saved_active_lng
        if saved_active_lng is not None
        else (
            prof.current_longitude
            if prof.current_longitude is not None
            else prof.search_longitude
        )
    )

    return {
        "id": prof.id,
        "user_id": prof.user_id,
        "full_name": prof.full_name,
        "email": prof.email,
        "phone": prof.phone or "",
        "date_of_birth": prof.date_of_birth or "",
        "age": age_years,
        "age_formatted": age_formatted,
        "gender": prof.gender or "Other",
        "preferred_language": prof.preferred_language or "English",
        "country": prof.country or "",
        "state": prof.state or "",
        "district": getattr(prof, "district", None) or "",
        "city": prof.city or "",
        "locality": prof.locality or "",
        "street_address": prof.street_address or "",
        "house_flat": prof.house_flat or "",
        "landmark": prof.landmark or "",
        "postal_code": prof.postal_code or "",
        "address": prof.address or "",
        "home_latitude": prof.home_latitude,
        "home_longitude": prof.home_longitude,
        "preferred_location_latitude": prof.preferred_location_latitude if prof.preferred_location_latitude is not None else prof.home_latitude,
        "preferred_location_longitude": prof.preferred_location_longitude if prof.preferred_location_longitude is not None else prof.home_longitude,
        "preferred_location_address": prof.preferred_location_address or prof.address or "",
        "registered_address": getattr(prof, "registered_address", None) or prof.address or "",
        "registered_locality": getattr(prof, "registered_locality", None) or prof.locality or "",
        "registered_district": getattr(prof, "registered_district", None) or getattr(prof, "district", None) or "",
        "registered_city": getattr(prof, "registered_city", None) or prof.city or "",
        "registered_state": getattr(prof, "registered_state", None) or prof.state or "",
        "registered_postal_code": getattr(prof, "registered_postal_code", None) or prof.postal_code or "",
        "registered_latitude": getattr(prof, "registered_latitude", None) if getattr(prof, "registered_latitude", None) is not None else prof.home_latitude,
        "registered_longitude": getattr(prof, "registered_longitude", None) if getattr(prof, "registered_longitude", None) is not None else prof.home_longitude,
        "current_latitude": getattr(prof, "current_latitude", None),
        "current_longitude": getattr(prof, "current_longitude", None),
        "current_accuracy": getattr(prof, "current_accuracy", None),
        "current_locality": getattr(prof, "current_locality", None) or "",
        "current_district": getattr(prof, "current_district", None) or "",
        "current_city": getattr(prof, "current_city", None) or "",
        "current_state": getattr(prof, "current_state", None) or "",
        "current_postal_code": getattr(prof, "current_postal_code", None) or "",
        "current_address": getattr(prof, "current_address", None) or "",
        "current_detected_at": prof.current_detected_at.isoformat() if getattr(prof, "current_detected_at", None) else None,
        "search_latitude": active_lat,
        "search_longitude": active_lng,
        "search_address": getattr(prof, "search_address", None) or prof.preferred_location_address or prof.address or "",
        "search_city": getattr(prof, "search_city", None) or prof.city or "",
        "search_radius_km": getattr(prof, "search_radius_km", None) or 5.0,
        "location_source": getattr(prof, "location_source", None) or "",
        "location_updated_at": prof.location_updated_at.isoformat() if getattr(prof, "location_updated_at", None) else None,
        "blood_group": prof.blood_group or "O+",
        "allergies": prof.allergies or [],
        "medical_history": prof.medical_history or [],
        "current_medications": prof.current_medications or [],
        "previous_surgeries": prof.previous_surgeries or [],
        "emergency_contact": prof.emergency_contact or "",
        "emergency_contact_name": prof.emergency_contact_name or "",
        "emergency_contact_phone": prof.emergency_contact_phone or "",
        "doctor_notes": prof.doctor_notes or "",
        "profile_completed": bool(prof.profile_completed),
        "completion_percentage": completion_pct,
        "created_at": prof.created_at.isoformat() if prof.created_at else None,
        "updated_at": prof.updated_at.isoformat() if prof.updated_at else None
    }


def save_patient_profile(patient_id_or_user_id: str, data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Saves or updates patient health profile, with coordinate geocoding and completion evaluation.
    """
    db = SessionLocal()
    try:
        prof = db.query(PatientProfile).filter(
            (PatientProfile.id == patient_id_or_user_id) |
            (PatientProfile.user_id == patient_id_or_user_id) |
            (PatientProfile.email == patient_id_or_user_id)
        ).first()

        if not prof:
            # Check user
            user = db.query(User).filter(
                (User.id == patient_id_or_user_id) |
                (User.email == patient_id_or_user_id)
            ).first()

            user_id = user.id if user else (patient_id_or_user_id if patient_id_or_user_id.startswith("usr-") else f"usr-{uuid.uuid4().hex[:12]}")
            prof = PatientProfile(
                id=patient_id_or_user_id if patient_id_or_user_id.startswith("pat-") else f"pat-{uuid.uuid4().hex[:12]}",
                user_id=user_id,
                email=data.get("email") or (user.email if user else f"patient_{uuid.uuid4().hex[:6]}@mediverse.com"),
                full_name=data.get("full_name") or "Patient",
                created_at=datetime.utcnow()
            )
            db.add(prof)

        # Update core personal info
        if "full_name" in data and data["full_name"]:
            prof.full_name = data["full_name"].strip()
        if "phone" in data:
            prof.phone = data["phone"]
        if "date_of_birth" in data:
            prof.date_of_birth = data["date_of_birth"]
        if "gender" in data:
            prof.gender = data["gender"]
        if "preferred_language" in data:
            prof.preferred_language = data["preferred_language"]

        # Snapshot previous residential address fields to detect edits cleanly
        prev_addr_tuple = (
            (prof.country or "").strip().lower(),
            (prof.locality or "").strip().lower(),
            (prof.city or "").strip().lower(),
            (getattr(prof, "district", None) or "").strip().lower(),
            (prof.state or "").strip().lower(),
            (prof.postal_code or "").strip().lower(),
            (prof.street_address or "").strip().lower(),
            (prof.house_flat or "").strip().lower(),
        )
        prev_home_lat, prev_home_lng = prof.home_latitude, prof.home_longitude
        prev_curr_lat, prev_curr_lng = prof.current_latitude, prof.current_longitude

        # Update address
        location_fields_touched = any(
            k in data for k in (
                "country", "state", "district", "city", "locality", "street_address",
                "house_flat", "landmark", "postal_code", "address", "home_latitude",
                "home_longitude", "latitude", "longitude", "current_latitude", "current_longitude",
                "location_source", "search_radius_km"
            )
        )
        address_text_sent = any(
            k in data for k in (
                "country", "state", "district", "city", "locality", "street_address",
                "house_flat", "landmark", "postal_code", "address"
            )
        )
        explicit_location_mode = "latitude" in data and "longitude" in data and "full_name" not in data

        # Only mutate permanent profile address fields when explicitly editing profile or saving location to profile
        source_hint = (data.get("location_source") or "").strip().upper()
        save_to_profile = bool(data.get("save_to_profile") or data.get("persist_to_profile"))
        is_gps_only_update = (
            source_hint == "GPS"
            and not save_to_profile
            and "full_name" not in data
            and "blood_group" not in data
        )

        if not is_gps_only_update:
            old_city_norm = (prof.city or "").strip().lower()
            old_state_norm = (prof.state or "").strip().lower()
            if "country" in data:
                prof.country = (data["country"] or "").strip() or None
            if "state" in data:
                prof.state = (data["state"] or "").strip()
            if "district" in data:
                prof.district = (data["district"] or "").strip()
            elif (
                ("city" in data and (data.get("city") or "").strip().lower() != old_city_norm)
                or ("state" in data and (data.get("state") or "").strip().lower() != old_state_norm)
            ):
                # Clear stale district from previous city so geocoding never anchors to old district
                prof.district = ""
            if "city" in data:
                prof.city = (data["city"] or "").strip()
            if "locality" in data:
                prof.locality = (data["locality"] or "").strip()
            if "street_address" in data:
                prof.street_address = (data["street_address"] or "").strip()
            if "house_flat" in data:
                prof.house_flat = (data["house_flat"] or "").strip()
            if "landmark" in data:
                prof.landmark = (data["landmark"] or "").strip()
            if "postal_code" in data:
                prof.postal_code = (data["postal_code"] or "").strip()

        new_addr_tuple = (
            (prof.country or "").strip().lower(),
            (prof.locality or "").strip().lower(),
            (prof.city or "").strip().lower(),
            (getattr(prof, "district", None) or "").strip().lower(),
            (prof.state or "").strip().lower(),
            (prof.postal_code or "").strip().lower(),
            (prof.street_address or "").strip().lower(),
            (prof.house_flat or "").strip().lower(),
        )
        address_edited = new_addr_tuple != prev_addr_tuple

        # Formulate composite address from current structured fields
        composite_parts = [
            prof.house_flat,
            prof.street_address,
            prof.landmark,
            prof.locality,
            prof.city,
            prof.district,
            prof.state,
            prof.postal_code
        ]
        composite_address = ", ".join([p.strip() for p in composite_parts if p and p.strip()])
        if not is_gps_only_update:
            if address_edited and composite_address:
                # Recompute address whenever structured profile address changed so stale Bengaluru/old text never sticks
                prof.address = composite_address
            elif "address" in data or composite_address:
                prof.address = (data.get("address") or composite_address or "").strip()

        # Coordinates & Geolocation Source handling
        now_utc = datetime.utcnow()
        if "latitude" in data or "longitude" in data:
            raw_lat = data.get("latitude")
            raw_lng = data.get("longitude")
        elif "home_latitude" in data or "home_longitude" in data:
            raw_lat = data.get("home_latitude")
            raw_lng = data.get("home_longitude")
        else:
            raw_lat = data.get("current_latitude")
            raw_lng = data.get("current_longitude")
        source = source_hint

        # If patient edited their residential profile address text manually without choosing a new GPS reading,
        # invalidate stale previous coordinates so the new address gets freshly geocoded.
        if address_edited and source != "GPS" and not explicit_location_mode:
            try:
                if raw_lat is not None and raw_lng is not None:
                    f_lat, f_lng = float(raw_lat), float(raw_lng)
                    matches_old_home = prev_home_lat is not None and abs(f_lat - prev_home_lat) < 1e-4 and abs(f_lng - (prev_home_lng or 0.0)) < 1e-4
                    matches_old_curr = prev_curr_lat is not None and abs(f_lat - prev_curr_lat) < 1e-4 and abs(f_lng - (prev_curr_lng or 0.0)) < 1e-4
                    if matches_old_home or matches_old_curr:
                        raw_lat = None
                        raw_lng = None
            except (TypeError, ValueError):
                raw_lat = None
                raw_lng = None

        if raw_lat is not None and raw_lng is not None:
            valid_lat, valid_lng = validate_coordinates(raw_lat, raw_lng)
            if source == "GPS" and not save_to_profile:
                prof.current_latitude = valid_lat
                prof.current_longitude = valid_lng
                if data.get("accuracy") is not None or data.get("current_accuracy") is not None:
                    try:
                        prof.current_accuracy = float(data.get("accuracy") if data.get("accuracy") is not None else data.get("current_accuracy"))
                    except (TypeError, ValueError):
                        pass
                prof.current_locality = (data.get("locality") or data.get("area") or "").strip() or None
                prof.current_district = (data.get("district") or "").strip() or None
                prof.current_city = (data.get("city") or "").strip() or None
                prof.current_state = (data.get("state") or "").strip() or None
                prof.current_postal_code = (data.get("postal_code") or "").strip() or None
                prof.current_address = (data.get("address") or ", ".join(p for p in [prof.current_locality, prof.current_city, prof.current_district, prof.current_state, prof.current_postal_code] if p)).strip() or None
                prof.current_detected_at = now_utc
                # Only use GPS as active search/source when patient has NOT saved a profile location
                if prof.home_latitude is None or prof.home_longitude is None:
                    prof.search_latitude = valid_lat
                    prof.search_longitude = valid_lng
                    prof.search_address = prof.current_address or ""
                    prof.search_city = prof.current_city or ""
                    prof.preferred_location_latitude = valid_lat
                    prof.preferred_location_longitude = valid_lng
                    prof.preferred_location_address = prof.search_address
                    prof.location_source = "GPS"
                    prof.location_updated_at = now_utc
            else:
                prof.home_latitude = valid_lat
                prof.home_longitude = valid_lng
                prof.registered_latitude = valid_lat
                prof.registered_longitude = valid_lng
                prof.registered_locality = prof.locality or ""
                prof.registered_district = getattr(prof, "district", None) or ""
                prof.registered_city = prof.city or ""
                prof.registered_state = prof.state or ""
                prof.registered_postal_code = prof.postal_code or ""
                prof.registered_address = prof.address or composite_address
                source = "REGISTERED_ADDRESS" if source in ("", "GPS", "MANUAL") and save_to_profile else (source or "MANUAL")
                prof.search_latitude = valid_lat
                prof.search_longitude = valid_lng
                prof.search_address = prof.address or ", ".join(p for p in [prof.locality, prof.city, prof.state] if p)
                prof.search_city = prof.city or ""
                prof.preferred_location_latitude = valid_lat
                prof.preferred_location_longitude = valid_lng
                prof.preferred_location_address = prof.search_address
                prof.location_source = source
                prof.location_updated_at = now_utc
        elif not address_edited and prev_home_lat is not None and prev_home_lng is not None:
            # Address unchanged and coordinates already saved -> avoid redundant geocoding API calls
            pass
        elif location_fields_touched and (prof.locality or prof.city or prof.postal_code or prof.address):
            geo_lat, geo_lng, geo_fmt = geocode_locality_or_address(
                prof.locality,
                prof.city,
                prof.address,
                district=getattr(prof, "district", None),
                state=prof.state,
                postal_code=prof.postal_code,
                country=prof.country,
            )
            if geo_lat is not None and geo_lng is not None:
                prof.home_latitude = geo_lat
                prof.home_longitude = geo_lng
                prof.registered_latitude = geo_lat
                prof.registered_longitude = geo_lng
                prof.registered_address = prof.address or geo_fmt
                prof.registered_locality = prof.locality or ""
                prof.registered_district = getattr(prof, "district", None) or ""
                prof.registered_city = prof.city or ""
                prof.registered_state = prof.state or ""
                prof.registered_postal_code = prof.postal_code or ""
                prof.preferred_location_latitude = geo_lat
                prof.preferred_location_longitude = geo_lng
                prof.preferred_location_address = prof.address or geo_fmt
                prof.search_latitude = geo_lat
                prof.search_longitude = geo_lng
                prof.search_address = prof.address or geo_fmt
                prof.search_city = prof.city or ""
                prof.location_source = "MANUAL" if address_edited else (source or "MANUAL")
                prof.location_updated_at = now_utc
            elif address_edited or address_text_sent:
                db.rollback()
                return {
                    "success": False,
                    "error_code": "GEOCODING_FAILED",
                    "error": "Could not verify coordinates for the entered address. Please check the country, state, city, locality, and postal code.",
                }

        if data.get("search_radius_km") is not None:
            try:
                prof.search_radius_km = max(1.0, min(100.0, float(data["search_radius_km"])))
            except (TypeError, ValueError):
                pass

        # Clinical info
        if "blood_group" in data:
            prof.blood_group = data["blood_group"]

        def _clean_list(val):
            if isinstance(val, list):
                return [str(x).strip() for x in val if str(x).strip()]
            if isinstance(val, str) and val.strip():
                return [s.strip() for s in val.split(",") if s.strip()]
            return []

        if "allergies" in data:
            prof.allergies = _clean_list(data["allergies"])
        if "medical_history" in data:
            prof.medical_history = _clean_list(data["medical_history"])
        if "current_medications" in data:
            prof.current_medications = _clean_list(data["current_medications"])
        if "previous_surgeries" in data:
            prof.previous_surgeries = _clean_list(data["previous_surgeries"])

        if "emergency_contact_name" in data:
            prof.emergency_contact_name = data["emergency_contact_name"]
        if "emergency_contact_phone" in data:
            prof.emergency_contact_phone = data["emergency_contact_phone"]
        if prof.emergency_contact_name or prof.emergency_contact_phone:
            prof.emergency_contact = f"{prof.emergency_contact_name or ''} ({prof.emergency_contact_phone or ''})".strip()

        if "doctor_notes" in data:
            prof.doctor_notes = data["doctor_notes"]

        prof.profile_completed = True
        prof.updated_at = datetime.utcnow()

        db.commit()
        db.refresh(prof)

        return {
            "success": True,
            "profile": _serialize_patient_profile(prof),
        }
    finally:
        db.close()


def get_patient_location(patient_id_or_user_id: str) -> Dict[str, Any]:
    """
    Returns the authenticated patient's saved profile location by default.
    Falls back to stored GPS location only when no saved profile location exists yet.
    """
    prof = get_patient_profile(patient_id_or_user_id)
    if not prof:
        return {"has_location": False}

    raw_source = (prof.get("location_source") or "").strip().upper()
    saved_lat = prof.get("registered_latitude") if prof.get("registered_latitude") is not None else prof.get("home_latitude")
    saved_lng = prof.get("registered_longitude") if prof.get("registered_longitude") is not None else prof.get("home_longitude")

    if saved_lat is not None and saved_lng is not None:
        lat = saved_lat
        lng = saved_lng
        locality = prof.get("locality") or prof.get("registered_locality") or ""
        city = prof.get("city") or prof.get("registered_city") or ""
        district = prof.get("district") or prof.get("registered_district") or ""
        state = prof.get("state") or prof.get("registered_state") or ""
        postal_code = prof.get("postal_code") or prof.get("registered_postal_code") or ""
        address = prof.get("registered_address") or prof.get("address") or prof.get("search_address") or ""
        effective_source = raw_source if raw_source in ("MANUAL", "REGISTERED_ADDRESS", "PROFILE") else "REGISTERED_ADDRESS"
        is_saved_profile = True
    elif raw_source == "GPS" and prof.get("current_latitude") is not None and prof.get("current_longitude") is not None:
        lat = prof.get("current_latitude")
        lng = prof.get("current_longitude")
        locality = prof.get("current_locality") or prof.get("locality") or ""
        city = prof.get("current_city") or prof.get("search_city") or prof.get("city") or ""
        district = prof.get("current_district") or prof.get("district") or ""
        state = prof.get("current_state") or prof.get("state") or ""
        postal_code = prof.get("current_postal_code") or prof.get("postal_code") or ""
        address = prof.get("current_address") or prof.get("search_address") or prof.get("address") or ""
        effective_source = "GPS"
        is_saved_profile = False
    else:
        lat = prof.get("search_latitude")
        lng = prof.get("search_longitude")
        locality = prof.get("locality") or prof.get("registered_locality") or ""
        city = prof.get("city") or prof.get("registered_city") or ""
        district = prof.get("district") or prof.get("registered_district") or ""
        state = prof.get("state") or prof.get("registered_state") or ""
        postal_code = prof.get("postal_code") or prof.get("registered_postal_code") or ""
        address = prof.get("search_address") or prof.get("address") or ""
        effective_source = raw_source or "REGISTERED_ADDRESS"
        is_saved_profile = False

    gps_location = None
    if prof.get("current_latitude") is not None and prof.get("current_longitude") is not None:
        gps_location = {
            "latitude": prof.get("current_latitude"),
            "longitude": prof.get("current_longitude"),
            "locality": prof.get("current_locality") or "",
            "city": prof.get("current_city") or "",
            "district": prof.get("current_district") or "",
            "state": prof.get("current_state") or "",
            "postal_code": prof.get("current_postal_code") or "",
            "address": prof.get("current_address") or "",
            "accuracy": prof.get("current_accuracy"),
            "detected_at": prof.get("current_detected_at"),
        }

    saved_profile_location = None
    if saved_lat is not None and saved_lng is not None:
        saved_profile_location = {
            "latitude": saved_lat,
            "longitude": saved_lng,
            "address": prof.get("registered_address") or prof.get("address") or "",
            "street_address": prof.get("street_address") or "",
            "house_flat": prof.get("house_flat") or "",
            "locality": prof.get("locality") or prof.get("registered_locality") or "",
            "city": prof.get("city") or prof.get("registered_city") or "",
            "district": prof.get("district") or prof.get("registered_district") or "",
            "state": prof.get("state") or prof.get("registered_state") or "",
            "postal_code": prof.get("postal_code") or prof.get("registered_postal_code") or "",
            "country": prof.get("country") or "",
        }

    return {
        "has_location": lat is not None and lng is not None,
        "is_saved_profile": is_saved_profile,
        "patient_id": prof["id"],
        "latitude": lat,
        "longitude": lng,
        "address": address,
        "street_address": prof.get("street_address") or "",
        "house_flat": prof.get("house_flat") or "",
        "locality": locality,
        "area": locality,
        "city": city,
        "district": district,
        "state": state,
        "postal_code": postal_code,
        "country": prof.get("country") or "",
        "location_source": effective_source,
        "location_updated_at": prof.get("location_updated_at"),
        "current_accuracy": prof.get("current_accuracy"),
        "current_detected_at": prof.get("current_detected_at"),
        "search_radius_km": prof.get("search_radius_km") or 5.0,
        "saved_profile_location": saved_profile_location,
        "gps_location": gps_location,
    }


def save_patient_location(patient_id_or_user_id: str, data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Updates strictly the authenticated patient's saved or GPS location.
    If GPS coordinates are provided without address fields, performs reverse geocoding.
    If manual address fields are provided without coordinates, performs forward geocoding.
    Never silently invents fake coordinates.
    """
    payload = dict(data or {})
    source = (payload.get("location_source") or "MANUAL").strip().upper()
    payload["location_source"] = source
    if source != "GPS" and "save_to_profile" not in payload and "persist_to_profile" not in payload:
        payload["save_to_profile"] = True

    raw_lat = payload.get("latitude")
    raw_lng = payload.get("longitude")

    if raw_lat is not None and raw_lng is not None:
        vlat, vlng = validate_coordinates(raw_lat, raw_lng)
        payload["latitude"] = vlat
        payload["longitude"] = vlng
        if source == "GPS" and not (payload.get("city") or payload.get("locality") or payload.get("state")):
            rev = reverse_geocode(vlat, vlng)
            if rev.get("success"):
                payload.setdefault("locality", rev.get("locality") or rev.get("area") or "")
                payload.setdefault("city", rev.get("city") or "")
                payload.setdefault("district", rev.get("district") or "")
                payload.setdefault("state", rev.get("state") or "")
                payload.setdefault("postal_code", rev.get("postal_code") or "")
                payload.setdefault("country", rev.get("country") or "")
                payload.setdefault("address", rev.get("formatted_address") or "")
    else:
        geo = forward_geocode(
            query=payload.get("query") or payload.get("address"),
            street_address=payload.get("street_address"),
            locality=payload.get("locality") or payload.get("area"),
            city=payload.get("city"),
            district=payload.get("district"),
            state=payload.get("state"),
            postal_code=payload.get("postal_code"),
            country=payload.get("country") or "India",
        )
        if not geo.get("success"):
            return {
                "success": False,
                "error_code": "GEOCODING_FAILED",
                "error": geo.get("error") or "Could not determine coordinates for the entered address. Select a suggested locality or refine your address.",
            }
        payload["latitude"] = geo["latitude"]
        payload["longitude"] = geo["longitude"]
        payload["locality"] = payload.get("locality") or geo.get("locality") or ""
        payload["city"] = payload.get("city") or geo.get("city") or ""
        payload["district"] = payload.get("district") or geo.get("district") or ""
        payload["state"] = payload.get("state") or geo.get("state") or ""
        payload["postal_code"] = payload.get("postal_code") or geo.get("postal_code") or ""
        payload["country"] = payload.get("country") or geo.get("country") or ""
        payload["address"] = payload.get("address") or geo.get("formatted_address") or ""

    res = save_patient_profile(patient_id_or_user_id, payload)
    if not res.get("success"):
        return res
    return {
        "success": True,
        "location": get_patient_location(patient_id_or_user_id),
        "profile": res["profile"],
    }
