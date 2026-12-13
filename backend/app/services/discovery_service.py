"""
Healvia Nearby Doctor & Hospital Discovery Engine
Implements Haversine distance ranking, multi-clinic support, verification enforcement,
progressive radius expansion (5 -> 10 -> 20 -> 30 -> 50 km), real-time slot availability,
and strict separation of Healvia-verified clinics vs external hospital listings.
"""

import json
import math
from typing import Any, Dict, List, Optional
from urllib.parse import quote_plus

from sqlalchemy.orm import Session

try:
    from backend.app.db.database import SessionLocal
    from backend.app.db.models import DoctorLocation, DoctorProfile, DoctorVerificationApplication
    from backend.app.services.location_service import (
        DEFAULT_RADIUS_STAGES_KM,
        discover_external_hospitals,
        haversine_km,
        validate_coordinates,
    )
    from backend.app.services.symptom_service import get_doctor_realtime_availability
    from backend.app.services.demo_doctor import (
        DEMO_DOCTOR_LABEL,
        get_authoritative_consultation_fee,
        get_authoritative_doctor_name,
        is_demo_doctor,
    )
except ImportError:
    from app.db.database import SessionLocal
    from app.db.models import DoctorLocation, DoctorProfile, DoctorVerificationApplication
    from app.services.location_service import (
        DEFAULT_RADIUS_STAGES_KM,
        discover_external_hospitals,
        haversine_km,
        validate_coordinates,
    )
    from app.services.symptom_service import get_doctor_realtime_availability
    from app.services.demo_doctor import (
        DEMO_DOCTOR_LABEL,
        get_authoritative_consultation_fee,
        get_authoritative_doctor_name,
        is_demo_doctor,
    )


def _parse_json_list(raw_val: Any, default: List[str]) -> List[str]:
    if isinstance(raw_val, list):
        return [str(x) for x in raw_val if x]
    if isinstance(raw_val, str) and raw_val.strip().startswith("["):
        try:
            parsed = json.loads(raw_val)
            if isinstance(parsed, list):
                return [str(x) for x in parsed if x]
        except Exception:
            pass
    return list(default)


def _normalize_consult_mode(mode: str) -> str:
    m = (mode or "").strip().lower()
    if m in ("clinic", "in_person", "in-person", "offline"):
        return "in-person"
    if m in ("video", "tele", "online"):
        return "online"
    return m


def _get_verified_doctors_with_locations(db: Session) -> List[Dict[str, Any]]:
    """
    Returns verified & approved doctors paired with ALL active practice coordinates.
    Never invents fake coordinates if a doctor lacks latitude/longitude.
    """
    docs = db.query(DoctorProfile).filter(DoctorProfile.verified == True).all()
    if not docs:
        return []

    doc_ids = [d.id for d in docs]
    apps = db.query(DoctorVerificationApplication).filter(
        DoctorVerificationApplication.doctor_id.in_(doc_ids)
    ).order_by(DoctorVerificationApplication.created_at.desc()).all()
    latest_app_status: Dict[str, str] = {}
    for app in apps:
        if app.doctor_id not in latest_app_status:
            latest_app_status[app.doctor_id] = (app.status or "").lower()

    locs = db.query(DoctorLocation).filter(
        DoctorLocation.doctor_id.in_(doc_ids),
        DoctorLocation.is_active == True,
    ).all()
    locs_by_doc: Dict[str, List[DoctorLocation]] = {}
    for loc in locs:
        locs_by_doc.setdefault(loc.doctor_id, []).append(loc)

    verified_records: List[Dict[str, Any]] = []
    seen_reg_numbers = set()
    seen_identity_keys = set()

    # Deterministic preference: records with real registration numbers and specific street addresses first
    sorted_docs = sorted(
        docs,
        key=lambda d: (
            0 if (d.registration_number and not str(d.registration_number).startswith("MMC-AUTO")) else 1,
            0 if (d.clinic_address and d.clinic_address != "Healthcare Medical Complex") else 1,
            str(d.created_at or ""),
            str(d.id or ""),
        ),
    )

    for doc in sorted_docs:
        app_status = latest_app_status.get(doc.id)
        if app_status and app_status != "approved":
            continue

        # Skip synthetic test-only placeholder accounts from leaking into patient recommendations
        name_norm = (doc.name or "").strip().lower()
        reg_norm = (doc.registration_number or "").strip().lower()
        city_norm = (doc.clinic_city or "").strip().lower()
        spec_norm = (doc.specialty or "").strip().lower()

        if "test automated" in name_norm or "dynamic calendar" in name_norm or reg_norm.startswith("mmc-auto"):
            continue
        if reg_norm and reg_norm in seen_reg_numbers:
            continue
        identity_key = (name_norm, spec_norm, city_norm)
        if name_norm and identity_key in seen_identity_keys:
            continue

        if reg_norm:
            seen_reg_numbers.add(reg_norm)
        if name_norm:
            seen_identity_keys.add(identity_key)

        practice_sites: List[Dict[str, Any]] = []
        for loc in locs_by_doc.get(doc.id, []):
            try:
                lat_v, lng_v = validate_coordinates(loc.latitude, loc.longitude)
            except ValueError:
                continue
            practice_sites.append({
                "location_id": loc.id,
                "clinic_name": loc.clinic_name,
                "clinic_address": loc.clinic_address,
                "clinic_locality": loc.locality or "",
                "clinic_district": getattr(loc, "district", None) or "",
                "clinic_city": loc.city,
                "clinic_state": loc.state or "",
                "clinic_country": getattr(loc, "country", None) or getattr(doc, "clinic_country", None) or "",
                "clinic_pincode": loc.postal_code or "",
                "latitude": lat_v,
                "longitude": lng_v,
                "is_primary": bool(getattr(loc, "is_primary", True)),
            })

        if not practice_sites and doc.latitude is not None and doc.longitude is not None:
            try:
                lat_v, lng_v = validate_coordinates(doc.latitude, doc.longitude)
                practice_sites.append({
                    "location_id": f"primary-{doc.id}",
                    "clinic_name": doc.clinic_name or f"{doc.name} Clinic",
                    "clinic_address": doc.clinic_address or "",
                    "clinic_locality": doc.clinic_locality or "",
                    "clinic_district": getattr(doc, "clinic_district", None) or "",
                    "clinic_city": doc.clinic_city or "",
                    "clinic_state": getattr(doc, "clinic_state", None) or "",
                    "clinic_country": getattr(doc, "clinic_country", None) or "",
                    "clinic_pincode": doc.clinic_pincode or "",
                    "latitude": lat_v,
                    "longitude": lng_v,
                    "is_primary": True,
                })
            except ValueError:
                pass

        verified_records.append({
            "doc": doc,
            "practice_sites": practice_sites,
        })

    return verified_records


def _compute_specialty_match(doc_spec: str, expertise: List[str], spec_filters: List[str], query: str) -> float:
    """Returns 1.0 for direct specialty match, 0.5 for secondary keyword match, 0.0 for non-match."""
    spec_l = (doc_spec or "").lower()
    exp_l = " ".join(e.lower() for e in expertise)
    if spec_filters:
        for sf in spec_filters:
            s = sf.lower().strip()
            if s == "all":
                continue
            if s in spec_l or spec_l in s or s in exp_l:
                return 1.0
        return 0.0
    if query:
        q = query.lower().strip()
        if q in spec_l or q in exp_l:
            return 1.0
        return 0.5
    return 1.0


def discover_nearby_doctors(
    *,
    latitude: float,
    longitude: float,
    radius_km: float = 5.0,
    specialties: Optional[List[str]] = None,
    consultation_type: str = "all",
    search: str = "",
    sort_by: str = "relevance",
    min_exp: Optional[int] = None,
    max_fee: Optional[float] = None,
    min_rating: Optional[float] = None,
    page: int = 1,
    limit: int = 20,
    min_results: int = 1,
    allow_beyond_max_radius: bool = False,
) -> Dict[str, Any]:
    """
    Discovers verified doctors near patient coordinates using exact Haversine distance,
    progressive radius stages (5 -> 10 -> 25 -> 50 km), specialty matching,
    real appointment availability, genuine ratings, and consultation mode filtering.
    """
    lat_v, lng_v = validate_coordinates(latitude, longitude)
    req_radius = max(1.0, min(500.0 if allow_beyond_max_radius else 100.0, float(radius_km or 5.0)))
    page_num = max(1, int(page or 1))
    page_limit = max(1, min(50, int(limit or 20)))

    norm_mode = _normalize_consult_mode(consultation_type or "all")
    spec_filters = [s.strip().lower() for s in (specialties or []) if s and s.strip() and s.strip().lower() != "all"]
    search_q = (search or "").strip().lower()
    sort_key = (sort_by or "relevance").strip().lower()

    db = SessionLocal()
    try:
        verified_rows = _get_verified_doctors_with_locations(db)
        candidates: List[Dict[str, Any]] = []
        demo_row: Optional[Dict[str, Any]] = None
        docs_missing_coords = 0

        for row in verified_rows:
            doc: DoctorProfile = row["doc"]
            if is_demo_doctor(doc):
                demo_row = row
                continue

            sites = row["practice_sites"]
            if not sites:
                # Never invent coordinates for doctors lacking verified practice coordinates
                docs_missing_coords += 1
                continue

            consult_types_raw = _parse_json_list(doc.consultation_types, ["online", "in-person"])
            consult_types_norm = {_normalize_consult_mode(t) for t in consult_types_raw}
            if norm_mode and norm_mode != "all":
                if norm_mode not in consult_types_norm:
                    continue

            expertise = _parse_json_list(doc.expertise, [doc.specialty])
            qualifications = _parse_json_list(doc.qualifications, ["MBBS"])

            spec_score = _compute_specialty_match(doc.specialty, expertise, spec_filters, search_q)
            if spec_filters and spec_score <= 0.0:
                continue

            if search_q:
                haystack = " ".join([
                    doc.name or "",
                    doc.specialty or "",
                    doc.clinic_name or "",
                    " ".join(expertise),
                    " ".join(s.get("clinic_locality", "") + " " + s.get("clinic_city", "") for s in sites),
                ]).lower()
                if search_q not in haystack:
                    continue

            if min_exp is not None and int(doc.experience_years or 0) < int(min_exp):
                continue
            doc_fee = get_authoritative_consultation_fee(doc)
            if max_fee is not None and doc_fee > float(max_fee):
                continue
            if min_rating is not None and float(doc.rating or 0.0) < float(min_rating):
                continue

            # Pick closest active clinic location for multi-clinic doctors
            closest_site = None
            min_dist = float("inf")
            for site in sites:
                d = haversine_km(lat_v, lng_v, site["latitude"], site["longitude"])
                if d < min_dist:
                    min_dist = d
                    closest_site = site

            if closest_site is None or math.isinf(min_dist):
                continue

            avail_info = get_doctor_realtime_availability(db, doc.id)
            has_next_slot = bool(avail_info.get("next_available_slot"))
            avail_today = bool(avail_info.get("available_today"))

            # Multi-factor ranking priority:
            # 1) Specialty match, 2) Distance, 3) Verification, 4) Real availability, 5) Genuine rating, 6) Consultation mode
            rating_val = float(doc.rating) if doc.rating is not None else 0.0
            review_cnt = int(doc.review_count) if doc.review_count is not None else 0
            avail_rank = 0 if avail_today else (1 if has_next_slot else 2)

            candidates.append({
                "doc": doc,
                "site": closest_site,
                "location_count": len(sites),
                "distance_km": min_dist,
                "spec_score": spec_score,
                "avail_info": avail_info,
                "avail_rank": avail_rank,
                "rating": rating_val,
                "review_count": review_cnt,
                "qualifications": qualifications,
                "consult_types": consult_types_raw,
                "expertise": expertise,
            })

        # Progressive radius expansion: requested radius -> 5 -> 10 -> 20 -> 30 -> 50 km
        stages = sorted(set([r for r in DEFAULT_RADIUS_STAGES_KM if r >= req_radius] + [req_radius]))
        if req_radius > 50.0 or allow_beyond_max_radius:
            if req_radius not in stages:
                stages.append(req_radius)
            stages.sort()

        selected_radius = stages[0]
        selected_list: List[Dict[str, Any]] = []
        is_expanded = False

        for r_stage in stages:
            in_r = [c for c in candidates if c["distance_km"] <= r_stage]
            if len(in_r) >= max(1, int(min_results)):
                selected_radius = r_stage
                selected_list = in_r
                is_expanded = r_stage > req_radius
                break

        if not selected_list and candidates:
            # Check if ANY results exist within 50km even if below min_results
            within_50 = [c for c in candidates if c["distance_km"] <= 50.0]
            if within_50:
                selected_radius = 50.0
                selected_list = within_50
                is_expanded = selected_radius > req_radius
            elif allow_beyond_max_radius:
                candidates.sort(key=lambda c: c["distance_km"])
                selected_list = candidates
                selected_radius = max(c["distance_km"] for c in selected_list)
                is_expanded = True

        # Determine next expansion radius if user wants to expand further
        larger_stages = [s for s in DEFAULT_RADIUS_STAGES_KM if s > selected_radius]
        next_radius = larger_stages[0] if larger_stages else None

        # Sort according to requested strategy
        if sort_key == "nearest":
            selected_list.sort(key=lambda c: (c["distance_km"], c["avail_rank"], -c["rating"]))
        elif sort_key == "rating":
            selected_list.sort(key=lambda c: (-c["rating"], -c["review_count"], c["distance_km"]))
        elif sort_key in ("fee_asc", "lowest_fee", "price_asc"):
            selected_list.sort(key=lambda c: (get_authoritative_consultation_fee(c["doc"]), c["distance_km"], -c["rating"]))
        elif sort_key in ("soonest", "available_soonest"):
            selected_list.sort(key=lambda c: (c["avail_rank"], c["distance_km"], -c["rating"]))
        else:
            # Default "relevance": specialty match -> distance bucket/proximity -> availability -> rating
            selected_list.sort(
                key=lambda c: (
                    -c["spec_score"],
                    c["distance_km"] + (0.0 if c["avail_rank"] == 0 else (2.5 if c["avail_rank"] == 1 else 6.0)),
                    -c["rating"],
                )
            )

        total_found = len(selected_list)
        total_pages = max(1, math.ceil(total_found / page_limit)) if total_found else 1
        start_idx = (page_num - 1) * page_limit
        paged = selected_list[start_idx : start_idx + page_limit]

        if total_found == 0:
            selected_radius = max(stages)
            if len(verified_rows) > 0 and docs_missing_coords == len(verified_rows):
                diagnostic_code = "NO_DOCTOR_COORDINATES"
                expansion_message = (
                    "Verified doctors exist in Healvia, but none currently have clinic coordinates configured."
                )
            else:
                diagnostic_code = "NO_APPROVED_DOCTORS_IN_RADIUS"
                expansion_message = (
                    f"No verified doctors found within {int(selected_radius)} km of your location ({lat_v:.4f}, {lng_v:.4f})."
                )
        elif is_expanded:
            diagnostic_code = "OK"
            expansion_message = (
                f"No exact match within {int(req_radius)} km — expanded search to {int(selected_radius)} km."
            )
        else:
            diagnostic_code = "OK"
            expansion_message = f"Showing verified doctors within {int(selected_radius)} km."

        def _serialize_candidate(
            *,
            doc: DoctorProfile,
            site: Optional[Dict[str, Any]],
            location_count: int,
            dist_km: Optional[float],
            avail_info: Dict[str, Any],
            qualifications: List[str],
            consult_types: List[str],
            expertise: List[str],
        ) -> Dict[str, Any]:
            demo_flag = is_demo_doctor(doc)
            within_radius = bool(dist_km is not None and dist_km <= selected_radius)
            loc_area = (site.get("clinic_locality") or site.get("clinic_city") or doc.clinic_locality or doc.clinic_city or "") if site else (doc.clinic_locality or doc.clinic_city or "")
            if site:
                loc_parts = [p for p in [site.get("clinic_address"), loc_area, site.get("clinic_district"), site.get("clinic_city"), site.get("clinic_state"), site.get("clinic_pincode")] if p]
            else:
                loc_parts = [p for p in [doc.clinic_address, doc.clinic_locality, getattr(doc, "clinic_district", None), doc.clinic_city, getattr(doc, "clinic_state", None), doc.clinic_pincode] if p]
            full_addr = ", ".join(dict.fromkeys(loc_parts))

            if dist_km is not None:
                if demo_flag and not within_radius:
                    dist_label = f"{dist_km} km away ({doc.clinic_city or loc_area} • Outside {int(selected_radius)} km radius)"
                else:
                    dist_label = f"{dist_km} km away" + (f" • {loc_area}" if loc_area else "")
            else:
                dist_label = doc.clinic_city or "Online Telehealth Demo"

            target_lat = site["latitude"] if site else doc.latitude
            target_lng = site["longitude"] if site else doc.longitude

            return {
                "id": doc.id,
                "name": get_authoritative_doctor_name(doc),
                "title": doc.title or f"Consultant {doc.specialty}",
                "specialty": doc.specialty,
                "specialty_slug": doc.specialty_slug or (doc.specialty or "").lower().replace(" ", "-"),
                "qualifications": qualifications,
                "experience_years": doc.experience_years or 0,
                "rating": doc.rating,
                "review_count": doc.review_count or 0,
                "consultation_fee": get_authoritative_consultation_fee(doc),
                "consultation_types": consult_types,
                "languages": _parse_json_list(doc.languages, ["English"]),
                "expertise": expertise,
                "about": doc.about or "",
                "clinic_name": (site.get("clinic_name") if site else None) or doc.clinic_name or "",
                "clinic_address": (site.get("clinic_address") if site else None) or doc.clinic_address or full_addr,
                "clinic_locality": (site.get("clinic_locality") if site else None) or doc.clinic_locality or "",
                "clinic_district": (site.get("clinic_district") if site else None) or getattr(doc, "clinic_district", None) or "",
                "clinic_city": (site.get("clinic_city") if site else None) or doc.clinic_city or "",
                "clinic_state": (site.get("clinic_state") if site else None) or getattr(doc, "clinic_state", None) or "",
                "clinic_country": (site.get("clinic_country") if site else None) or getattr(doc, "clinic_country", None) or "",
                "clinic_pincode": (site.get("clinic_pincode") if site else None) or doc.clinic_pincode or "",
                "practice_location_count": location_count,
                "latitude": target_lat,
                "longitude": target_lng,
                "distance_km": dist_km,
                "distance_label": dist_label,
                "is_nearby": (not demo_flag) or within_radius,
                "within_search_radius": within_radius,
                "is_demo": demo_flag,
                "demo_label": DEMO_DOCTOR_LABEL if demo_flag else None,
                "available_today": bool(avail_info.get("available_today")),
                "next_available_slot": avail_info.get("next_available_slot"),
                "today_hours": avail_info.get("today_hours"),
                "avatar": doc.avatar or "https://images.unsplash.com/photo-1622253692010-333f2da6031d?auto=format&fit=crop&w=600&q=80",
                "verified": True,
                "verified_by_healvia": True,
                "directions_url": (
                    f"https://www.openstreetmap.org/directions?from={lat_v}%2C{lng_v}&to={target_lat}%2C{target_lng}"
                    if (target_lat is not None and target_lng is not None)
                    else None
                ),
                "recommendation_reason": (
                    f"Demo Doctor • {get_authoritative_doctor_name(doc)} (₹1 Consultation Fee)"
                    if demo_flag
                    else f"Verified {doc.specialty} • {dist_label}"
                ),
            }

        doctors_out: List[Dict[str, Any]] = [
            _serialize_candidate(
                doc=item["doc"],
                site=item["site"],
                location_count=item["location_count"],
                dist_km=item["distance_km"],
                avail_info=item["avail_info"],
                qualifications=item["qualifications"],
                consult_types=item["consult_types"],
                expertise=item["expertise"],
            )
            for item in paged
        ]

        demo_doctor_out: Optional[Dict[str, Any]] = None
        if demo_row is not None:
            d_doc: DoctorProfile = demo_row["doc"]
            d_sites = demo_row["practice_sites"]
            d_site = None
            d_min_dist: Optional[float] = None
            for s_item in d_sites:
                d_val = haversine_km(lat_v, lng_v, s_item["latitude"], s_item["longitude"])
                if d_min_dist is None or d_val < d_min_dist:
                    d_min_dist = d_val
                    d_site = s_item
            d_avail = get_doctor_realtime_availability(db, d_doc.id)
            demo_doctor_out = _serialize_candidate(
                doc=d_doc,
                site=d_site,
                location_count=len(d_sites) if d_sites else (1 if (d_doc.clinic_name or d_doc.clinic_city) else 0),
                dist_km=d_min_dist,
                avail_info=d_avail,
                qualifications=_parse_json_list(d_doc.qualifications, ["MBBS", "MD"]),
                consult_types=_parse_json_list(d_doc.consultation_types, ["online", "in-person"]),
                expertise=_parse_json_list(d_doc.expertise, [d_doc.specialty]),
            )

        return {
            "diagnostic_code": diagnostic_code,
            "doctors_without_coordinates": docs_missing_coords,
            "requested_radius_km": req_radius,
            "radius_used_km": selected_radius,
            "is_expanded": is_expanded,
            "expansion_message": expansion_message,
            "next_radius_km": next_radius,
            "total_found": total_found,
            "page": page_num,
            "limit": page_limit,
            "total_pages": total_pages,
            "sort_by": sort_key,
            "doctors": doctors_out,
            "demo_doctor": demo_doctor_out,
            "demo_doctors": [demo_doctor_out] if demo_doctor_out else [],
        }
    finally:
        db.close()


def discover_nearby_hospitals(
    *,
    latitude: float,
    longitude: float,
    radius_km: float = 10.0,
    include_external: bool = True,
    limit: int = 15,
) -> Dict[str, Any]:
    """
    Combines Healvia-verified clinic/hospital locations (strictly from verified doctors in SQLite)
    with external hospital/clinic listings from OpenStreetMap Overpass API.
    Never labels external listings as Healvia-verified.
    """
    lat_v, lng_v = validate_coordinates(latitude, longitude)
    eff_radius = max(1.0, min(50.0, float(radius_km or 10.0)))

    db = SessionLocal()
    try:
        verified_rows = _get_verified_doctors_with_locations(db)
        grouped: Dict[str, Dict[str, Any]] = {}

        for row in verified_rows:
            doc: DoctorProfile = row["doc"]
            for site in row["practice_sites"]:
                dist_km = haversine_km(lat_v, lng_v, site["latitude"], site["longitude"])
                if dist_km > eff_radius:
                    continue
                cname = (site.get("clinic_name") or "").strip() or f"{doc.name} Clinic"
                key = f"{cname.lower()}::{round(site['latitude'], 3)}::{round(site['longitude'], 3)}"
                if key not in grouped:
                    addr_parts = [
                        site.get("clinic_address"),
                        site.get("clinic_locality"),
                        site.get("clinic_district"),
                        site.get("clinic_city"),
                        site.get("clinic_state"),
                        site.get("clinic_pincode"),
                    ]
                    addr_clean = ", ".join(p for p in dict.fromkeys(p for p in addr_parts if p))
                    grouped[key] = {
                        "id": f"healvia-clinic-{site['location_id']}",
                        "name": cname,
                        "facility_type": "clinic_hospital",
                        "address": addr_clean,
                        "locality": site.get("clinic_locality") or None,
                        "city": site.get("clinic_city") or None,
                        "district": site.get("clinic_district") or None,
                        "state": site.get("clinic_state") or None,
                        "postal_code": site.get("clinic_pincode") or None,
                        "latitude": site["latitude"],
                        "longitude": site["longitude"],
                        "distance_km": dist_km,
                        "phone": None,
                        "verified_by_healvia": True,
                        "verification_status": "Healvia Verified Practice",
                        "provider_source": "healvia_verified",
                        "doctor_count": 0,
                        "doctor_ids": [],
                        "specialties": [],
                        "directions_url": f"https://www.openstreetmap.org/directions?from={lat_v}%2C{lng_v}&to={site['latitude']}%2C{site['longitude']}",
                        "google_maps_directions_url": f"https://www.google.com/maps/dir/?api=1&origin={lat_v},{lng_v}&destination={site['latitude']},{site['longitude']}",
                    }
                entry = grouped[key]
                entry["doctor_count"] += 1
                if doc.id not in entry["doctor_ids"]:
                    entry["doctor_ids"].append(doc.id)
                if doc.specialty and doc.specialty not in entry["specialties"]:
                    entry["specialties"].append(doc.specialty)

        verified_clinics = sorted(grouped.values(), key=lambda x: x["distance_km"])[:limit]
    finally:
        db.close()

    external_res: Dict[str, Any] = {
        "hospitals": [],
        "provider": "openstreetmap_overpass",
        "status": "skipped",
        "attribution": "© OpenStreetMap contributors",
    }
    if include_external:
        external_res = discover_external_hospitals(
            latitude=lat_v,
            longitude=lng_v,
            radius_km=eff_radius,
            limit=limit,
        )

    external_hospitals = external_res.get("hospitals", [])
    ext_status = external_res.get("status")
    if ext_status == "ok" and len(external_hospitals) == 0:
        external_error_code = "PLACES_EMPTY"
    elif ext_status in ("unavailable", "error"):
        external_error_code = "PLACES_UNAVAILABLE"
    else:
        external_error_code = "OK" if ext_status == "ok" else "SKIPPED"

    combined = sorted(
        verified_clinics + external_hospitals,
        key=lambda x: (0 if x.get("verified_by_healvia") else 1, x["distance_km"]),
    )
    return {
        "radius_km": eff_radius,
        "verified_clinics": verified_clinics,
        "external_hospitals": external_hospitals,
        "hospitals": combined,
        "external_provider": external_res.get("provider"),
        "external_status": ext_status,
        "external_error_code": external_error_code,
        "external_error": external_res.get("error"),
        "attribution": external_res.get("attribution"),
    }
