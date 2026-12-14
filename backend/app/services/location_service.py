"""
Healvia Geospatial, Geocoding & Real-Time Healthcare Location Discovery Service.

Providers:
  - Geocoding / Reverse-Geocoding / Autocomplete:
      Primary: OpenStreetMap Nominatim REST API (or Google Geocoding API when GOOGLE_MAPS_API_KEY +
               GEOCODING_PROVIDER=google are configured server-side).
      Offline-resilient fallback: Structured regional gazetteer (only matches genuine known places;
      NEVER silently snaps unrecognized locations to Chennai or mock coordinates).
  - External Hospital / Clinic Places Discovery:
      OpenStreetMap Overpass API (strictly tagged verified_by_healvia=False, distinct from
      Healvia-verified clinics/doctors in SQLite).
"""

import ipaddress
import logging
import math
import os
import re
import time
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote_plus

import requests

logger = logging.getLogger("healvia.location")
logger.setLevel(logging.INFO)

EARTH_RADIUS_KM = 6371.0
DEFAULT_RADIUS_STAGES_KM = [5.0, 10.0, 25.0, 50.0]

# Simple in-memory TTL caches to respect Nominatim / Overpass rate limits
_GEO_CACHE: Dict[str, Tuple[float, Any]] = {}
_HOSPITAL_CACHE: Dict[str, Tuple[float, Any]] = {}
_GEO_CACHE_TTL_SEC = 1800
_HOSPITAL_CACHE_TTL_SEC = 600


def _get_nominatim_base_url() -> str:
    return (os.getenv("NOMINATIM_BASE_URL") or "https://nominatim.openstreetmap.org").strip().rstrip("/")


def _get_overpass_url() -> str:
    return (os.getenv("OVERPASS_API_URL") or "https://overpass-api.de/api/interpreter").strip()


def _get_user_agent() -> str:
    return (os.getenv("GEOCODING_USER_AGENT") or "HealviaHealthcarePlatform/1.0 (https://healthcare-doctor-consultation.vercel.app)").strip()


def _get_google_maps_api_key() -> str:
    for env_name in ("GOOGLE_MAPS_SERVER_API_KEY", "GOOGLE_MAPS_API_KEY"):
        val = (os.getenv(env_name) or "").strip()
        if val and not val.lower().startswith("your_"):
            return val
    return ""


def _should_use_google(google_key: str) -> bool:
    if not google_key:
        return False
    provider_pref = (os.getenv("GEOCODING_PROVIDER") or "auto").strip().lower()
    return provider_pref in ("auto", "google", "")


def validate_coordinates(lat: Any, lng: Any) -> Tuple[float, float]:
    """Validates numeric latitude (-90..90) and longitude (-180..180)."""
    try:
        flat = float(lat)
        flng = float(lng)
    except (TypeError, ValueError) as exc:
        raise ValueError("Latitude and longitude must be valid numeric coordinates.") from exc
    if math.isnan(flat) or math.isnan(flng) or math.isinf(flat) or math.isinf(flng):
        raise ValueError("Latitude and longitude must be finite numbers.")
    if not (-90.0 <= flat <= 90.0):
        raise ValueError("Latitude must be between -90 and 90 degrees.")
    if not (-180.0 <= flng <= 180.0):
        raise ValueError("Longitude must be between -180 and 180 degrees.")
    return round(flat, 7), round(flng, 7)


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """
    Great-circle distance between two coordinates on Earth in kilometres:
      d = 2R * asin(sqrt(sin^2(dphi/2) + cos(phi1)*cos(phi2)*sin^2(dlam/2)))
    """
    phi1, phi2 = math.radians(float(lat1)), math.radians(float(lat2))
    dphi = math.radians(float(lat2) - float(lat1))
    dlam = math.radians(float(lon2) - float(lon1))
    a = (math.sin(dphi / 2.0) ** 2) + math.cos(phi1) * math.cos(phi2) * (math.sin(dlam / 2.0) ** 2)
    a = min(1.0, max(0.0, a))
    return round(2.0 * EARTH_RADIUS_KM * math.asin(math.sqrt(a)), 2)


# Verified real coordinates for well-known Indian localities (strictly matched by name/postal code — NO default fallback!)
REGIONAL_GAZETTEER: List[Dict[str, Any]] = [
    # Chengalpattu / OMR South / ECR Coast
    {"name": "Mahabalipuram", "locality": "Mahabalipuram", "city": "Mahabalipuram", "district": "Chengalpattu", "state": "Tamil Nadu", "postal_code": "603104", "lat": 12.6208, "lng": 80.1945},
    {"name": "Mamallapuram", "locality": "Mamallapuram", "city": "Mahabalipuram", "district": "Chengalpattu", "state": "Tamil Nadu", "postal_code": "603104", "lat": 12.6208, "lng": 80.1945},
    {"name": "Tiruporur", "locality": "Tiruporur", "city": "Tiruporur", "district": "Chengalpattu", "state": "Tamil Nadu", "postal_code": "603110", "lat": 12.7222, "lng": 80.1886},
    {"name": "Thiruporur", "locality": "Thiruporur", "city": "Tiruporur", "district": "Chengalpattu", "state": "Tamil Nadu", "postal_code": "603110", "lat": 12.7222, "lng": 80.1886},
    {"name": "Kelambakkam", "locality": "Kelambakkam", "city": "Kelambakkam", "district": "Chengalpattu", "state": "Tamil Nadu", "postal_code": "603103", "lat": 12.7877, "lng": 80.2206},
    {"name": "Manampathy", "locality": "Manampathy", "city": "Thiruporur", "district": "Chengalpattu", "state": "Tamil Nadu", "postal_code": "603105", "lat": 12.7199, "lng": 80.1872},
    {"name": "Manamathy", "locality": "Manamathy", "city": "Thiruporur", "district": "Chengalpattu", "state": "Tamil Nadu", "postal_code": "603105", "lat": 12.7199, "lng": 80.1872},
    {"name": "Kalavakkam", "locality": "Kalavakkam", "city": "Thiruporur", "district": "Chengalpattu", "state": "Tamil Nadu", "postal_code": "603105", "lat": 12.7556, "lng": 80.1943},
    {"name": "Kovalam", "locality": "Kovalam", "city": "Kovalam", "district": "Chengalpattu", "state": "Tamil Nadu", "postal_code": "603112", "lat": 12.7905, "lng": 80.2504},
    {"name": "Chengalpattu", "locality": "Chengalpattu", "city": "Chengalpattu", "district": "Chengalpattu", "state": "Tamil Nadu", "postal_code": "603001", "lat": 12.6921, "lng": 79.9760},
    {"name": "Kalpakkam", "locality": "Kalpakkam", "city": "Kalpakkam", "district": "Chengalpattu", "state": "Tamil Nadu", "postal_code": "603102", "lat": 12.5594, "lng": 80.1753},
    {"name": "Sholinganallur", "locality": "Sholinganallur", "city": "Chennai", "district": "Chennai", "state": "Tamil Nadu", "postal_code": "600119", "lat": 12.9010, "lng": 80.2279},
    {"name": "Navalur", "locality": "Navalur", "city": "Chennai", "district": "Chengalpattu", "state": "Tamil Nadu", "postal_code": "600130", "lat": 12.8459, "lng": 80.2265},
    # Chennai
    {"name": "Velachery", "locality": "Velachery", "city": "Chennai", "district": "Chennai", "state": "Tamil Nadu", "postal_code": "600042", "lat": 12.9815, "lng": 80.2180},
    {"name": "Adyar", "locality": "Adyar", "city": "Chennai", "district": "Chennai", "state": "Tamil Nadu", "postal_code": "600020", "lat": 13.0067, "lng": 80.2570},
    {"name": "Thiruvanmiyur", "locality": "Thiruvanmiyur", "city": "Chennai", "district": "Chennai", "state": "Tamil Nadu", "postal_code": "600041", "lat": 12.9830, "lng": 80.2594},
    {"name": "Perungudi", "locality": "Perungudi", "city": "Chennai", "district": "Chennai", "state": "Tamil Nadu", "postal_code": "600096", "lat": 12.9654, "lng": 80.2461},
    {"name": "Greams Road, Thousand Lights", "locality": "Greams Road", "city": "Chennai", "district": "Chennai", "state": "Tamil Nadu", "postal_code": "600006", "lat": 13.0604, "lng": 80.2505},
    {"name": "Alwarpet", "locality": "Alwarpet", "city": "Chennai", "district": "Chennai", "state": "Tamil Nadu", "postal_code": "600018", "lat": 13.0336, "lng": 80.2520},
    {"name": "Anna Nagar", "locality": "Anna Nagar", "city": "Chennai", "district": "Chennai", "state": "Tamil Nadu", "postal_code": "600040", "lat": 13.0850, "lng": 80.2101},
    {"name": "T. Nagar", "locality": "T. Nagar", "city": "Chennai", "district": "Chennai", "state": "Tamil Nadu", "postal_code": "600017", "lat": 13.0418, "lng": 80.2341},
    {"name": "Mylapore", "locality": "Mylapore", "city": "Chennai", "district": "Chennai", "state": "Tamil Nadu", "postal_code": "600004", "lat": 13.0368, "lng": 80.2676},
    {"name": "Manapakkam", "locality": "Manapakkam", "city": "Chennai", "district": "Chennai", "state": "Tamil Nadu", "postal_code": "600125", "lat": 13.0169, "lng": 80.1764},
    {"name": "Aminjikarai", "locality": "Aminjikarai", "city": "Chennai", "district": "Chennai", "state": "Tamil Nadu", "postal_code": "600029", "lat": 13.0722, "lng": 80.2185},
    {"name": "Mogappair", "locality": "Mogappair", "city": "Chennai", "district": "Chennai", "state": "Tamil Nadu", "postal_code": "600037", "lat": 13.0850, "lng": 80.1812},
    {"name": "Porur", "locality": "Porur", "city": "Chennai", "district": "Chennai", "state": "Tamil Nadu", "postal_code": "600116", "lat": 13.0382, "lng": 80.1565},
    {"name": "Tambaram", "locality": "Tambaram", "city": "Chennai", "district": "Chengalpattu", "state": "Tamil Nadu", "postal_code": "600045", "lat": 12.9249, "lng": 80.1000},
    {"name": "Central Chennai", "locality": "Central Chennai", "city": "Chennai", "district": "Chennai", "state": "Tamil Nadu", "postal_code": "600003", "lat": 13.0827, "lng": 80.2707},
    # Other Tamil Nadu Cities
    {"name": "Coimbatore", "locality": "RS Puram", "city": "Coimbatore", "district": "Coimbatore", "state": "Tamil Nadu", "postal_code": "641002", "lat": 11.0168, "lng": 76.9558},
    {"name": "Madurai", "locality": "KK Nagar", "city": "Madurai", "district": "Madurai", "state": "Tamil Nadu", "postal_code": "625020", "lat": 9.9252, "lng": 78.1198},
    {"name": "Puducherry", "locality": "White Town", "city": "Puducherry", "district": "Puducherry", "state": "Puducherry", "postal_code": "605001", "lat": 11.9416, "lng": 79.8083},
    # Major Indian Metros
    {"name": "Indiranagar", "locality": "Indiranagar", "city": "Bengaluru", "district": "Bengaluru Urban", "state": "Karnataka", "postal_code": "560038", "lat": 12.9784, "lng": 77.6408},
    {"name": "Koramangala", "locality": "Koramangala", "city": "Bengaluru", "district": "Bengaluru Urban", "state": "Karnataka", "postal_code": "560034", "lat": 12.9352, "lng": 77.6245},
    {"name": "Bellandur", "locality": "Bellandur", "city": "Bengaluru", "district": "Bengaluru Urban", "state": "Karnataka", "postal_code": "560103", "lat": 12.9260, "lng": 77.6762},
    {"name": "Bengaluru", "locality": "Bengaluru", "city": "Bengaluru", "district": "Bengaluru Urban", "state": "Karnataka", "postal_code": "560001", "lat": 12.9716, "lng": 77.5946},
    {"name": "Banjara Hills", "locality": "Banjara Hills", "city": "Hyderabad", "district": "Hyderabad", "state": "Telangana", "postal_code": "500034", "lat": 17.4156, "lng": 78.4357},
    {"name": "HITEC City", "locality": "HITEC City", "city": "Hyderabad", "district": "Hyderabad", "state": "Telangana", "postal_code": "500081", "lat": 17.4435, "lng": 78.3772},
    {"name": "Hyderabad", "locality": "Hyderabad", "city": "Hyderabad", "district": "Hyderabad", "state": "Telangana", "postal_code": "500001", "lat": 17.3850, "lng": 78.4867},
    {"name": "Ramagundam", "locality": "Godavarikhani", "city": "Ramagundam", "district": "Peddapalli", "state": "Telangana", "postal_code": "505209", "lat": 18.7556, "lng": 79.4744},
    {"name": "Godavarikhani", "locality": "Godavarikhani", "city": "Ramagundam", "district": "Peddapalli", "state": "Telangana", "postal_code": "505209", "lat": 18.7556, "lng": 79.4744},
    {"name": "Peddapalli", "locality": "Peddapalli", "city": "Peddapalli", "district": "Peddapalli", "state": "Telangana", "postal_code": "505172", "lat": 18.6152, "lng": 79.3792},
    {"name": "Karimnagar", "locality": "Karimnagar", "city": "Karimnagar", "district": "Karimnagar", "state": "Telangana", "postal_code": "505001", "lat": 18.4386, "lng": 79.1288},
    {"name": "Warangal", "locality": "Warangal", "city": "Warangal", "district": "Warangal", "state": "Telangana", "postal_code": "506002", "lat": 17.9689, "lng": 79.5941},
    {"name": "Bandra West", "locality": "Bandra West", "city": "Mumbai", "district": "Mumbai Suburban", "state": "Maharashtra", "postal_code": "400050", "lat": 19.0596, "lng": 72.8295},
    {"name": "Mumbai", "locality": "Mumbai", "city": "Mumbai", "district": "Mumbai", "state": "Maharashtra", "postal_code": "400001", "lat": 19.0760, "lng": 72.8777},
    {"name": "Connaught Place", "locality": "Connaught Place", "city": "New Delhi", "district": "New Delhi", "state": "Delhi", "postal_code": "110001", "lat": 28.6315, "lng": 77.2167},
]


def _normalize_nominatim_address(addr: Dict[str, Any], display_name: str = "") -> Dict[str, Optional[str]]:
    street_parts = [addr.get("house_number"), addr.get("road")]
    street_address = " ".join(str(p).strip() for p in street_parts if p and str(p).strip()).strip()
    locality = (
        addr.get("neighbourhood")
        or addr.get("suburb")
        or addr.get("residential")
        or addr.get("quarter")
        or addr.get("city_district")
        or addr.get("subdistrict")
        or addr.get("commercial")
        or addr.get("industrial")
        or addr.get("village")
        or addr.get("hamlet")
        or addr.get("town")
        or addr.get("road")
        or ""
    ).strip()
    city = (
        addr.get("city")
        or addr.get("town")
        or addr.get("municipality")
        or addr.get("village")
        or addr.get("city_district")
        or addr.get("county")
        or ""
    ).strip()
    raw_district = (addr.get("state_district") or addr.get("county") or city or "").strip()
    district = raw_district
    if not city and raw_district:
        city = re.sub(r"\s+district$", "", raw_district, flags=re.IGNORECASE).strip() or raw_district
    if not locality and display_name:
        lead = display_name.split(",")[0].strip()
        if lead and not lead.isdigit():
            locality = lead
    state = (addr.get("state") or "").strip()
    postal_code = (addr.get("postcode") or "").strip()
    country = (addr.get("country") or "India").strip()
    formatted = display_name.strip() or ", ".join(p for p in [street_address, locality, city, district, state, postal_code, country] if p)
    return {
        "street_address": street_address,
        "area": locality or city,
        "locality": locality or city,
        "city": city or locality or district,
        "district": district,
        "state": state,
        "postal_code": postal_code,
        "country": country,
        "formatted_address": formatted,
    }


def _match_gazetteer(query: str) -> List[Dict[str, Any]]:
    q = re.sub(r"\s+", " ", (query or "").strip().lower())
    if not q:
        return []
    matches = []
    for item in REGIONAL_GAZETTEER:
        hay = " ".join([
            item["name"], item["locality"], item["city"], item["district"], item["state"], item.get("postal_code", "")
        ]).lower()
        if q in hay or item["name"].lower() in q or (item.get("postal_code") and item["postal_code"] in q):
            formatted = f"{item['locality']}, {item['city']}, {item['district']}, {item['state']} {item['postal_code']}".strip()
            matches.append({
                "name": item["name"],
                "area": item["locality"],
                "locality": item["locality"],
                "city": item["city"],
                "district": item["district"],
                "state": item["state"],
                "postal_code": item.get("postal_code", ""),
                "country": "India",
                "lat": item["lat"],
                "lng": item["lng"],
                "latitude": item["lat"],
                "longitude": item["lng"],
                "formatted": formatted,
                "formatted_address": formatted,
                "provider": "gazetteer",
            })
    return matches


def geocode_autocomplete(
    query: str,
    city: Optional[str] = None,
    limit: int = 8,
    country: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Forward geocoding autocomplete. Queries OpenStreetMap Nominatim (or Google Geocoding if configured),
    falling back only to exact matches in the regional gazetteer if the external service is unreachable.
    """
    raw_q = (query or "").strip()
    if not raw_q:
        return {"results": [], "provider": "none"}

    full_q = f"{raw_q}, {city.strip()}" if city and city.strip().lower() not in raw_q.lower() else raw_q
    country_key = (country or "").strip().lower()
    cache_key = f"auto:{full_q.lower()}:{country_key}:{limit}"
    now = time.time()
    if cache_key in _GEO_CACHE and (now - _GEO_CACHE[cache_key][0]) < _GEO_CACHE_TTL_SEC:
        return _GEO_CACHE[cache_key][1]

    google_key = _get_google_maps_api_key()
    results: List[Dict[str, Any]] = []
    used_provider = "nominatim"
    provider_error: Optional[str] = None

    if _should_use_google(google_key):
        used_provider = "google"
        try:
            resp = requests.get(
                "https://maps.googleapis.com/maps/api/geocode/json",
                params={"address": full_q, "key": google_key},
                timeout=8,
            )
            if resp.ok:
                data = resp.json()
                for item in (data.get("results") or [])[:limit]:
                    loc = item.get("geometry", {}).get("location") or {}
                    if "lat" not in loc or "lng" not in loc:
                        continue
                    comps = {t: c["long_name"] for c in item.get("address_components", []) for t in c.get("types", [])}
                    locality = comps.get("sublocality_level_1") or comps.get("sublocality") or comps.get("neighborhood") or ""
                    city_v = comps.get("locality") or comps.get("administrative_area_level_3") or ""
                    district_v = comps.get("administrative_area_level_2") or ""
                    state_v = comps.get("administrative_area_level_1") or ""
                    postal_v = comps.get("postal_code") or ""
                    fmt = item.get("formatted_address") or full_q
                    results.append({
                        "name": locality or city_v or raw_q,
                        "area": locality or city_v,
                        "locality": locality or city_v,
                        "city": city_v or locality or district_v,
                        "district": district_v,
                        "state": state_v,
                        "postal_code": postal_v,
                        "country": comps.get("country") or "India",
                        "lat": float(loc["lat"]),
                        "lng": float(loc["lng"]),
                        "latitude": float(loc["lat"]),
                        "longitude": float(loc["lng"]),
                        "formatted": fmt,
                        "formatted_address": fmt,
                        "provider": "google",
                    })
        except Exception as exc:
            provider_error = str(exc)
            logger.warning("[Geocode] Google autocomplete error: %s", exc)

    if not results:
        try:
            resp = requests.get(
                f"{_get_nominatim_base_url()}/search",
                params={
                    "q": full_q,
                    "format": "jsonv2",
                    "addressdetails": 1,
                    "limit": max(1, min(10, limit)),
                },
                headers={"User-Agent": _get_user_agent(), "Accept-Language": "en"},
                timeout=8,
            )
            if resp.ok:
                used_provider = "nominatim"
                for item in resp.json() or []:
                    try:
                        lat_v, lng_v = validate_coordinates(item.get("lat"), item.get("lon"))
                    except ValueError:
                        continue
                    norm = _normalize_nominatim_address(item.get("address") or {}, item.get("display_name") or "")
                    results.append({
                        "name": norm["locality"] or norm["city"] or raw_q,
                        "area": norm["area"],
                        "locality": norm["locality"],
                        "city": norm["city"],
                        "district": norm["district"],
                        "state": norm["state"],
                        "postal_code": norm["postal_code"],
                        "country": norm["country"],
                        "lat": lat_v,
                        "lng": lng_v,
                        "latitude": lat_v,
                        "longitude": lng_v,
                        "formatted": norm["formatted_address"],
                        "formatted_address": norm["formatted_address"],
                        "provider": "nominatim",
                    })
            else:
                provider_error = f"Nominatim HTTP {resp.status_code}"
        except Exception as exc:
            provider_error = str(exc)
            logger.warning("[Geocode] Nominatim autocomplete unavailable: %s", exc)

    if not results:
        pin_match = re.search(r"\b(\d{6})\b", raw_q)
        if pin_match:
            pin_code = pin_match.group(1)
            try:
                pin_resp = requests.get(
                    f"{_get_nominatim_base_url()}/search",
                    params={
                        "postalcode": pin_code,
                        "country": country or "India",
                        "format": "jsonv2",
                        "addressdetails": 1,
                        "limit": max(1, min(6, limit)),
                    },
                    headers={"User-Agent": _get_user_agent(), "Accept-Language": "en"},
                    timeout=6,
                )
                if pin_resp.ok:
                    used_provider = "nominatim_postal"
                    for item in pin_resp.json() or []:
                        try:
                            lat_v, lng_v = validate_coordinates(item.get("lat"), item.get("lon"))
                        except ValueError:
                            continue
                        norm = _normalize_nominatim_address(item.get("address") or {}, item.get("display_name") or "")
                        results.append({
                            "name": norm["locality"] or norm["city"] or pin_code,
                            "area": norm["area"],
                            "locality": norm["locality"],
                            "city": norm["city"],
                            "district": norm["district"],
                            "state": norm["state"],
                            "postal_code": norm["postal_code"] or pin_code,
                            "country": norm["country"],
                            "lat": lat_v,
                            "lng": lng_v,
                            "latitude": lat_v,
                            "longitude": lng_v,
                            "formatted": norm["formatted_address"],
                            "formatted_address": norm["formatted_address"],
                            "provider": "nominatim_postal",
                        })
            except Exception as exc:
                logger.warning("[Geocode] Postal code fallback error: %s", exc)

    if not results:
        if not country or country.strip().lower() in ("india", "in"):
            gaz = _match_gazetteer(raw_q) or (_match_gazetteer(full_q) if full_q != raw_q else [])
            if gaz:
                results = gaz[:limit]
                used_provider = "gazetteer"

    payload: Dict[str, Any] = {
        "results": results[:limit],
        "provider": used_provider,
        "attribution": "© OpenStreetMap contributors" if used_provider in ("nominatim", "openstreetmap") else None,
    }
    if provider_error and not results:
        payload["error"] = f"Unable to geocode '{raw_q}'. Verify spelling or pick from suggested areas."

    if results:
        _GEO_CACHE[cache_key] = (now, payload)
    return payload


def forward_geocode(
    *,
    query: Optional[str] = None,
    street_address: Optional[str] = None,
    locality: Optional[str] = None,
    city: Optional[str] = None,
    district: Optional[str] = None,
    state: Optional[str] = None,
    postal_code: Optional[str] = None,
    country: Optional[str] = "India",
) -> Dict[str, Any]:
    """Forward geocodes a structured or free-text address into coordinates without fake defaults."""
    parts = [p.strip() for p in [query, street_address, locality, city, district, state, postal_code, country] if p and str(p).strip()]
    if not parts:
        return {"success": False, "error": "Address or location query is required for geocoding."}

    # Deduplicate consecutive identical tokens while preserving order
    deduped: List[str] = []
    seen_lower = set()
    for p in parts:
        pl = p.lower()
        if pl not in seen_lower:
            seen_lower.add(pl)
            deduped.append(p)
    combined = ", ".join(deduped)

    auto = geocode_autocomplete(combined, limit=3, country=country)
    if auto.get("results"):
        best = auto["results"][0]
        return {"success": True, **best}

    # Try shorter fallback query (locality, city, state) if full house/street didn't resolve cleanly
    short_parts = [p.strip() for p in [locality, city, district, state, postal_code] if p and str(p).strip()]
    if short_parts and ", ".join(short_parts) != combined:
        auto_short = geocode_autocomplete(", ".join(short_parts), limit=3, country=country)
        if auto_short.get("results"):
            best = auto_short["results"][0]
            return {"success": True, **best}

    return {
        "success": False,
        "error": auto.get("error") or f"Could not resolve coordinates for '{combined}'. Please refine the locality, city, or postal code.",
    }


def _reverse_via_photon(lat_v: float, lng_v: float) -> Optional[Dict[str, Any]]:
    """Secondary OSM Photon reverse geocode lookup when Nominatim is unavailable or sparse."""
    try:
        resp = requests.get(
            "https://photon.komoot.io/reverse",
            params={"lat": lat_v, "lon": lng_v, "lang": "en"},
            headers={"User-Agent": _get_user_agent(), "Accept-Language": "en"},
            timeout=6,
        )
        if not resp.ok:
            return None
        features = (resp.json() or {}).get("features") or []
        if not features:
            return None
        props = (features[0] or {}).get("properties") or {}
        street = " ".join(
            p for p in [props.get("housenumber"), props.get("street") or props.get("name")] if p
        ).strip()
        locality = (
            props.get("district")
            or props.get("locality")
            or props.get("suburb")
            or props.get("name")
            or ""
        ).strip()
        city_v = (props.get("city") or props.get("town") or props.get("village") or locality).strip()
        county_v = (props.get("county") or city_v).strip()
        state_v = (props.get("state") or "").strip()
        postal_v = (props.get("postcode") or "").strip()
        country_v = (props.get("country") or "India").strip()
        if not (locality or city_v or state_v):
            return None
        fmt = ", ".join(p for p in [street, locality, city_v, state_v, postal_v, country_v] if p)
        return {
            "success": True,
            "latitude": lat_v,
            "longitude": lng_v,
            "street_address": street,
            "area": locality or city_v,
            "locality": locality or city_v,
            "city": city_v or locality or county_v,
            "district": county_v,
            "state": state_v,
            "postal_code": postal_v,
            "country": country_v,
            "formatted_address": fmt,
            "provider": "photon",
            "attribution": "© OpenStreetMap contributors",
        }
    except Exception as exc:
        logger.warning("[Geocode] Photon reverse geocode unavailable: %s", exc)
        return None


def _reverse_via_bigdatacloud(lat_v: float, lng_v: float) -> Optional[Dict[str, Any]]:
    """Resilient BigDataCloud reverse geocode lookup when OSM servers rate-limit shared cloud IPs."""
    try:
        resp = requests.get(
            "https://api.bigdatacloud.net/data/reverse-geocode-client",
            params={"latitude": lat_v, "longitude": lng_v, "localityLanguage": "en"},
            headers={"User-Agent": _get_user_agent(), "Accept-Language": "en"},
            timeout=6,
        )
        if not resp.ok:
            return None
        data = resp.json() or {}
        locality = (data.get("locality") or "").strip()
        city_v = (data.get("city") or locality).strip()
        state_v = (data.get("principalSubdivision") or "").strip()
        postal_v = (data.get("postcode") or "").strip()
        country_v = (data.get("countryName") or "India").strip()
        admin = (data.get("localityInfo") or {}).get("administrative") or []
        district_v = ""
        for entry in admin:
            name = (entry or {}).get("name") or ""
            desc = ((entry or {}).get("description") or "").lower()
            if "district" in desc or "district" in name.lower():
                district_v = name.strip()
                break
        if not (locality or city_v or state_v):
            return None
        fmt = ", ".join(p for p in [locality, city_v if city_v != locality else "", district_v, state_v, postal_v, country_v] if p)
        return {
            "success": True,
            "latitude": lat_v,
            "longitude": lng_v,
            "street_address": "",
            "area": locality or city_v,
            "locality": locality or city_v,
            "city": city_v or locality or district_v,
            "district": district_v or city_v,
            "state": state_v,
            "postal_code": postal_v,
            "country": country_v,
            "formatted_address": fmt,
            "provider": "bigdatacloud",
        }
    except Exception as exc:
        logger.warning("[Geocode] BigDataCloud reverse geocode unavailable: %s", exc)
        return None


def reverse_geocode(latitude: float, longitude: float) -> Dict[str, Any]:
    """Reverse geocodes GPS coordinates via Google / Nominatim / Photon / BigDataCloud, never faking a distant city."""
    lat_v, lng_v = validate_coordinates(latitude, longitude)
    cache_key = f"rev:{lat_v:.5f}:{lng_v:.5f}"
    now = time.time()
    if cache_key in _GEO_CACHE and (now - _GEO_CACHE[cache_key][0]) < _GEO_CACHE_TTL_SEC:
        return _GEO_CACHE[cache_key][1]

    google_key = _get_google_maps_api_key()

    if _should_use_google(google_key):
        try:
            resp = requests.get(
                "https://maps.googleapis.com/maps/api/geocode/json",
                params={"latlng": f"{lat_v},{lng_v}", "key": google_key},
                timeout=8,
            )
            if resp.ok:
                data = resp.json()
                first = (data.get("results") or [None])[0]
                if first:
                    comps = {t: c["long_name"] for c in first.get("address_components", []) for t in c.get("types", [])}
                    locality = (
                        comps.get("sublocality_level_2")
                        or comps.get("sublocality_level_1")
                        or comps.get("sublocality")
                        or comps.get("neighborhood")
                        or comps.get("route")
                        or ""
                    )
                    city_v = comps.get("locality") or comps.get("administrative_area_level_3") or ""
                    district_v = comps.get("administrative_area_level_2") or ""
                    state_v = comps.get("administrative_area_level_1") or ""
                    postal_v = comps.get("postal_code") or ""
                    street_v = " ".join(p for p in [comps.get("street_number"), comps.get("route")] if p).strip()
                    out = {
                        "success": True,
                        "latitude": lat_v,
                        "longitude": lng_v,
                        "street_address": street_v,
                        "area": locality or city_v,
                        "locality": locality or city_v,
                        "city": city_v or locality or district_v,
                        "district": district_v,
                        "state": state_v,
                        "postal_code": postal_v,
                        "country": comps.get("country") or "India",
                        "formatted_address": first.get("formatted_address") or "",
                        "provider": "google",
                    }
                    _GEO_CACHE[cache_key] = (now, out)
                    return out
        except Exception as exc:
            logger.warning("[Geocode] Google reverse geocode error: %s", exc)

    nominatim_error: Optional[str] = None
    nom_partial: Optional[Dict[str, Any]] = None
    for attempt in range(2):
        try:
            resp = requests.get(
                f"{_get_nominatim_base_url()}/reverse",
                params={"lat": lat_v, "lon": lng_v, "format": "jsonv2", "addressdetails": 1, "zoom": 18},
                headers={"User-Agent": _get_user_agent(), "Accept-Language": "en"},
                timeout=8,
            )
            if resp.ok:
                data = resp.json() or {}
                if not data.get("error"):
                    norm = _normalize_nominatim_address(data.get("address") or {}, data.get("display_name") or "")
                    nom_partial = {
                        "success": True,
                        "latitude": lat_v,
                        "longitude": lng_v,
                        **norm,
                        "provider": "nominatim",
                        "attribution": "© OpenStreetMap contributors",
                    }
                    if norm.get("city") and norm.get("locality") and norm.get("postal_code"):
                        _GEO_CACHE[cache_key] = (now, nom_partial)
                        return nom_partial
                    break
                nominatim_error = str(data.get("error"))
                break
            nominatim_error = f"Nominatim HTTP {resp.status_code}"
            if resp.status_code not in (429, 502, 503, 504):
                break
        except Exception as exc:
            nominatim_error = str(exc)
            logger.warning("[Geocode] Nominatim reverse geocode unavailable (attempt %s): %s", attempt + 1, exc)
        if attempt == 0:
            time.sleep(0.4)

    # Secondary enrichment / failover providers (Photon & BigDataCloud) when Nominatim is sparse or rate-limited
    for secondary_fn in (_reverse_via_photon, _reverse_via_bigdatacloud):
        sec = secondary_fn(lat_v, lng_v)
        if sec and sec.get("success"):
            if nom_partial:
                # Enrich any missing locality, city, district, state, or postal code on Nominatim output
                for field in ("locality", "area", "city", "district", "state", "postal_code"):
                    if not nom_partial.get(field) and sec.get(field):
                        nom_partial[field] = sec[field]
                if not nom_partial.get("formatted_address") and sec.get("formatted_address"):
                    nom_partial["formatted_address"] = sec["formatted_address"]
                _GEO_CACHE[cache_key] = (now, nom_partial)
                return nom_partial
            _GEO_CACHE[cache_key] = (now, sec)
            return sec

    if nom_partial:
        _GEO_CACHE[cache_key] = (now, nom_partial)
        return nom_partial

    # Immediate same-locality gazetteer proximity (strictly <= 3.0 km) so local hubs still resolve cleanly offline without ever inventing a distant city
    nearest_item = None
    nearest_dist = 99999.0
    for item in REGIONAL_GAZETTEER:
        d = haversine_km(lat_v, lng_v, item["lat"], item["lng"])
        if d < nearest_dist:
            nearest_dist = d
            nearest_item = item

    if nearest_item and nearest_dist <= 3.0:
        fmt = f"{nearest_item['locality']}, {nearest_item['city']}, {nearest_item['district']}, {nearest_item['state']} {nearest_item.get('postal_code', '')}".strip()
        out = {
            "success": True,
            "approximate": True,
            "latitude": lat_v,
            "longitude": lng_v,
            "street_address": "",
            "area": nearest_item["locality"],
            "locality": nearest_item["locality"],
            "city": nearest_item["city"],
            "district": nearest_item["district"],
            "state": nearest_item["state"],
            "postal_code": nearest_item.get("postal_code", ""),
            "country": "India",
            "formatted_address": fmt,
            "provider": "gazetteer_proximity",
        }
        return out

    return {
        "success": False,
        "error_code": "REVERSE_GEOCODING_FAILED",
        "latitude": lat_v,
        "longitude": lng_v,
        "error": (
            "Reverse geocoding failed to resolve street/town details"
            + (f" ({nominatim_error})" if nominatim_error else "")
            + ". Your GPS coordinates are preserved — please enter your area or town manually."
        ),
    }


def _extract_public_ip(raw_ip: Optional[str]) -> Optional[str]:
    if not raw_ip:
        return None
    for part in str(raw_ip).split(","):
        candidate = part.strip()
        if not candidate:
            continue
        try:
            ip_obj = ipaddress.ip_address(candidate)
            if ip_obj.is_global:
                return str(ip_obj)
        except ValueError:
            continue
    return None


def geolocate_client_ip(client_ip: Optional[str] = None) -> Dict[str, Any]:
    """
    Resolves approximate network/ISP coordinates via ipinfo.io / ipwho.is.
    Used to cross-verify desktop Wi-Fi/hotspot BSSID geolocation (when accuracy > 80m)
    or as a user-approved network fallback when browser geolocation is blocked.
    Never overwrites exact hardware GPS silently.
    """
    public_ip = _extract_public_ip(client_ip)
    cache_key = f"ipgeo:{public_ip or 'self'}"
    now = time.time()
    if cache_key in _GEO_CACHE and (now - _GEO_CACHE[cache_key][0]) < 300:
        return _GEO_CACHE[cache_key][1]

    candidates: List[Dict[str, Any]] = []

    # 1. ipinfo.io (often accurate to local broadband/mobile POP tower town + PIN in India)
    try:
        ipinfo_url = f"https://ipinfo.io/{public_ip}/json" if public_ip else "https://ipinfo.io/json"
        r = requests.get(ipinfo_url, headers={"User-Agent": _get_user_agent()}, timeout=4)
        if r.ok:
            data = r.json() or {}
            loc_str = str(data.get("loc") or "")
            if "," in loc_str and not data.get("bogon"):
                lat_s, lng_s = loc_str.split(",", 1)
                lat_v, lng_v = validate_coordinates(lat_s, lng_s)
                city_v = (data.get("city") or "").strip()
                state_v = (data.get("region") or "").strip()
                postal_v = (data.get("postal") or "").strip()
                candidates.append({
                    "latitude": lat_v,
                    "longitude": lng_v,
                    "locality": city_v,
                    "area": city_v,
                    "city": city_v,
                    "district": "",
                    "state": state_v,
                    "postal_code": postal_v,
                    "country": "India" if data.get("country") == "IN" else (data.get("country") or ""),
                    "isp": (data.get("org") or "").strip(),
                    "provider": "ipinfo",
                })
    except Exception as exc:
        logger.warning("[Geocode] ipinfo lookup error: %s", exc)

    # 2. ipwho.is fallback
    if not candidates:
        try:
            ipwho_url = f"https://ipwho.is/{public_ip}" if public_ip else "https://ipwho.is/"
            r = requests.get(ipwho_url, headers={"User-Agent": _get_user_agent()}, timeout=4)
            if r.ok:
                data = r.json() or {}
                if data.get("success", True) and data.get("latitude") is not None and data.get("longitude") is not None:
                    lat_v, lng_v = validate_coordinates(data.get("latitude"), data.get("longitude"))
                    city_v = (data.get("city") or "").strip()
                    state_v = (data.get("region") or "").strip()
                    postal_v = (data.get("postal") or "").strip()
                    candidates.append({
                        "latitude": lat_v,
                        "longitude": lng_v,
                        "locality": city_v,
                        "area": city_v,
                        "city": city_v,
                        "district": "",
                        "state": state_v,
                        "postal_code": postal_v,
                        "country": (data.get("country") or "India").strip(),
                        "isp": ((data.get("connection") or {}).get("isp") or "").strip(),
                        "provider": "ipwhois",
                    })
        except Exception as exc:
            logger.warning("[Geocode] ipwho.is lookup error: %s", exc)

    if not candidates:
        return {"success": False, "error": "Unable to determine live network IP location."}

    best = candidates[0]
    try:
        rev = reverse_geocode(best["latitude"], best["longitude"])
        if rev.get("success"):
            if rev.get("district") and not best["district"]:
                best["district"] = rev["district"]
            if rev.get("postal_code") and not best["postal_code"]:
                best["postal_code"] = rev["postal_code"]
            if rev.get("locality") and not best["locality"]:
                best["locality"] = rev["locality"]
                best["area"] = rev["area"]
    except Exception:
        pass

    fmt = ", ".join(
        p for p in [best["locality"], best["district"], best["state"], best["postal_code"], best["country"]] if p
    )
    out = {
        "success": True,
        **best,
        "ip_queried": public_ip or "server_egress",
        "formatted_address": fmt,
        "location_source": "NETWORK_IP",
    }
    _GEO_CACHE[cache_key] = (now, out)
    return out


def discover_external_hospitals(
    latitude: float,
    longitude: float,
    radius_km: float = 10.0,
    limit: int = 15,
) -> Dict[str, Any]:
    """
    Discovers genuine external hospital & clinic listings from OpenStreetMap Overpass API.
    Strictly labeled verified_by_healvia=False with © OpenStreetMap contributors attribution.
    Never fabricates facilities, phone numbers, or ratings when Overpass is unreachable.
    """
    lat_v, lng_v = validate_coordinates(latitude, longitude)
    eff_radius_km = max(1.0, min(50.0, float(radius_km)))
    radius_m = int(eff_radius_km * 1000)

    cache_key = f"hosp:{lat_v:.3f}:{lng_v:.3f}:{int(eff_radius_km)}:{limit}"
    now = time.time()
    if cache_key in _HOSPITAL_CACHE and (now - _HOSPITAL_CACHE[cache_key][0]) < _HOSPITAL_CACHE_TTL_SEC:
        return _HOSPITAL_CACHE[cache_key][1]

    query = (
        f"[out:json][timeout:12];"
        f"("
        f'node["amenity"~"^(hospital|clinic|doctors)$"](around:{radius_m},{lat_v},{lng_v});'
        f'way["amenity"~"^(hospital|clinic|doctors)$"](around:{radius_m},{lat_v},{lng_v});'
        f'relation["amenity"~"^(hospital|clinic)$"](around:{radius_m},{lat_v},{lng_v});'
        f");"
        f"out center tags {max(10, limit * 3)};"
    )

    try:
        resp = requests.post(
            _get_overpass_url(),
            data={"data": query},
            headers={"User-Agent": _get_user_agent()},
            timeout=12,
        )
        if not resp.ok:
            return {
                "hospitals": [],
                "provider": "openstreetmap_overpass",
                "status": "unavailable",
                "error": f"External hospital directory returned HTTP {resp.status_code}.",
                "attribution": "© OpenStreetMap contributors",
            }
        elements = (resp.json() or {}).get("elements") or []
    except Exception as exc:
        logger.warning("[Hospitals] Overpass API unavailable: %s", exc)
        return {
            "hospitals": [],
            "provider": "openstreetmap_overpass",
            "status": "unavailable",
            "error": "External hospital directory is temporarily unreachable.",
            "attribution": "© OpenStreetMap contributors",
        }

    seen_names = set()
    items: List[Dict[str, Any]] = []
    for el in elements:
        tags = el.get("tags") or {}
        name = (tags.get("name") or tags.get("name:en") or "").strip()
        if not name:
            continue
        el_lat = el.get("lat") if el.get("lat") is not None else (el.get("center") or {}).get("lat")
        el_lng = el.get("lon") if el.get("lon") is not None else (el.get("center") or {}).get("lon")
        try:
            h_lat, h_lng = validate_coordinates(el_lat, el_lng)
        except ValueError:
            continue

        dedup_key = f"{name.lower()}:{round(h_lat, 3)}:{round(h_lng, 3)}"
        if dedup_key in seen_names:
            continue
        seen_names.add(dedup_key)

        addr_parts = [
            tags.get("addr:housenumber"),
            tags.get("addr:street") or tags.get("addr:road"),
            tags.get("addr:suburb") or tags.get("addr:neighbourhood"),
            tags.get("addr:city") or tags.get("addr:town") or tags.get("addr:village"),
            tags.get("addr:district"),
            tags.get("addr:state"),
            tags.get("addr:postcode"),
        ]
        address_str = (tags.get("addr:full") or ", ".join(p.strip() for p in addr_parts if p and str(p).strip())).strip()
        if not address_str:
            address_str = "Address details not listed on OpenStreetMap"

        phone = (tags.get("phone") or tags.get("contact:phone") or tags.get("mobile") or "").strip() or None
        website = (tags.get("website") or tags.get("contact:website") or "").strip() or None
        opening_hours = (tags.get("opening_hours") or "").strip() or None
        dist_km = haversine_km(lat_v, lng_v, h_lat, h_lng)

        items.append({
            "id": f"osm-{el.get('type', 'node')}-{el.get('id')}",
            "name": name,
            "facility_type": tags.get("amenity", "hospital"),
            "address": address_str,
            "locality": (tags.get("addr:suburb") or tags.get("addr:neighbourhood") or "").strip() or None,
            "city": (tags.get("addr:city") or tags.get("addr:town") or "").strip() or None,
            "postal_code": (tags.get("addr:postcode") or "").strip() or None,
            "latitude": h_lat,
            "longitude": h_lng,
            "distance_km": dist_km,
            "phone": phone,
            "website": website,
            "opening_hours": opening_hours,
            "verified_by_healvia": False,
            "verification_status": "External Listing (Not Verified by Healvia)",
            "provider_source": "openstreetmap",
            "directions_url": f"https://www.openstreetmap.org/directions?from={quote_plus(f'{lat_v},{lng_v}')}&to={quote_plus(f'{h_lat},{h_lng}')}",
            "google_maps_directions_url": f"https://www.google.com/maps/dir/?api=1&origin={lat_v},{lng_v}&destination={h_lat},{h_lng}",
        })

    items.sort(key=lambda x: x["distance_km"])
    result = {
        "hospitals": items[:limit],
        "provider": "openstreetmap_overpass",
        "status": "ok",
        "attribution": "© OpenStreetMap contributors",
    }
    _HOSPITAL_CACHE[cache_key] = (now, result)
    return result
