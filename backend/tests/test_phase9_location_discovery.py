"""
Phase 9 Complete Location-Based Doctor, Clinic & Hospital Discovery Tests.
Covers TEST 1 through TEST 7 in isolated tmp_path SQLite databases so the
local/production database is never modified.
"""

import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_phase9_location_discovery_end_to_end(tmp_path: Path):
    db_path = tmp_path / "phase9_location_test.db"
    storage_dir = tmp_path / "storage" / "documents"
    creds_dir = tmp_path / "storage" / "doctor_credentials"
    storage_dir.mkdir(parents=True)
    creds_dir.mkdir(parents=True)

    env = os.environ.copy()
    for k in ("RENDER", "RENDER_SERVICE_ID", "ENVIRONMENT", "DATABASE_URL"):
        env.pop(k, None)
    env["SQLITE_DB_PATH"] = str(db_path)
    env["STORAGE_DIR"] = str(storage_dir)
    env["DOCTOR_CREDENTIALS_DIR"] = str(creds_dir)
    env["STRICT_DB_PERSISTENCE"] = "true"
    env["ALLOW_NEW_PRODUCTION_DB"] = "true"
    env["PAYMENT_MODE"] = "mock"
    env["SECRET_KEY"] = "test-phase9-secret-key-0123456789abcdef"
    env["PYTHONPATH"] = str(REPO_ROOT)

    script = r'''
import json
import math
import uuid
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.db.database import SessionLocal
from backend.app.db.models import (
    User,
    UserSession,
    PatientProfile,
    DoctorProfile,
    DoctorLocation,
    DoctorVerificationApplication,
)
from backend.app.services.auth_service import hash_password
from backend.app.services.location_service import haversine_km


def approx_km(lat1, lng1, lat2, lng2):
    r = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlng = math.radians(lng2 - lng1)
    a = math.sin(dlat / 2) ** 2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlng / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


db = SessionLocal()
try:
    def create_user(uid, email, role, doctor_id=None, name="Test User", password="LocationPass@2026"):
        user = User(
            id=uid,
            email=email,
            phone=f"+9198{uuid.uuid4().hex[:8]}",
            password_hash=hash_password(password),
            role=role,
            full_name=name,
            doctor_id=doctor_id,
            is_active=True,
            is_verified=True,
        )
        db.add(user)
        token = uuid.uuid4().hex + uuid.uuid4().hex
        db.add(
            UserSession(
                id=f"sess-{uuid.uuid4().hex[:8]}",
                user_id=uid,
                session_token=token,
                role=role,
                is_revoked=False,
                expires_at=datetime.utcnow() + timedelta(days=2),
            )
        )
        return token

    pat_a_tok = create_user("pat-loc-a", "patient.a@healvia.test", "patient", name="Ananya Patient")
    pat_b_tok = create_user("pat-loc-b", "patient.b@healvia.test", "patient", name="Vikram Patient")
    doc_owner_tok = create_user("usr-doc-maha", "doc.maha@healvia.test", "doctor", doctor_id="doc-maha-1", name="Dr. Mahabalipuram")
    doc_other_tok = create_user("usr-doc-coimb", "doc.coimb@healvia.test", "doctor", doctor_id="doc-coimb-1", name="Dr. Coimbatore")

    db.add(PatientProfile(id="pat-loc-a", user_id="pat-loc-a", full_name="Ananya Patient", email="patient.a@healvia.test"))
    db.add(PatientProfile(id="pat-loc-b", user_id="pat-loc-b", full_name="Vikram Patient", email="patient.b@healvia.test", city="Madurai", locality="KK Nagar", home_latitude=9.9252, home_longitude=78.1198))

    doctors_seed = [
        # 1) Mahabalipuram verified doctor (~0.2 km from center 12.6208, 80.1945)
        dict(
            id="doc-maha-1",
            name="Dr. Priya Shorecare",
            title="Dr. Priya Shorecare, MD",
            specialty="General Medicine",
            clinic_name="Shorecare Coastal Clinic",
            clinic_address="24 East Raja Street",
            clinic_locality="Mahabalipuram",
            clinic_city="Mahabalipuram",
            clinic_district="Chengalpattu",
            clinic_state="Tamil Nadu",
            clinic_pincode="603104",
            lat=12.6225,
            lng=80.1950,
            rating=4.9,
            approved=True,
        ),
        # 2) Tiruporur verified doctor (~11.3 km from Mahabalipuram)
        dict(
            id="doc-tiru-1",
            name="Dr. Arjun Tiruporur",
            title="Dr. Arjun Tiruporur, MBBS",
            specialty="Cardiology",
            clinic_name="Tiruporur Heart & Ortho Hospital",
            clinic_address="10 OMR Highway",
            clinic_locality="Tiruporur",
            clinic_city="Tiruporur",
            clinic_district="Chengalpattu",
            clinic_state="Tamil Nadu",
            clinic_pincode="603110",
            lat=12.7222,
            lng=80.1886,
            rating=4.7,
            approved=True,
        ),
        # 3) Multi-clinic doctor: primary profile in Chennai, second DoctorLocation in Kelambakkam (~18.5 km)
        dict(
            id="doc-multi-1",
            name="Dr. Meera MultiClinic",
            title="Dr. Meera MultiClinic, MD",
            specialty="General Medicine",
            clinic_name="Chennai Central Specialty Hospital",
            clinic_address="88 Cathedral Road",
            clinic_locality="Gopalapuram",
            clinic_city="Chennai",
            clinic_district="Chennai",
            clinic_state="Tamil Nadu",
            clinic_pincode="600086",
            lat=13.0487,
            lng=80.2586,
            rating=4.8,
            approved=True,
        ),
        # 4) Chennai Adyar doctor (~43.4 km from Mahabalipuram)
        dict(
            id="doc-adyar-1",
            name="Dr. Kavitha Adyar",
            title="Dr. Kavitha Adyar, MD",
            specialty="Dermatology",
            clinic_name="Adyar Skin Clinic",
            clinic_address="5 Gandhi Nagar",
            clinic_locality="Adyar",
            clinic_city="Chennai",
            clinic_district="Chennai",
            clinic_state="Tamil Nadu",
            clinic_pincode="600020",
            lat=13.0067,
            lng=80.2570,
            rating=4.6,
            approved=True,
        ),
        # 5) Coimbatore doctor (>330 km away from Mahabalipuram)
        dict(
            id="doc-coimb-1",
            name="Dr. Karthik Kovai",
            title="Dr. Karthik Kovai, MD",
            specialty="General Medicine",
            clinic_name="Kovai Care Hospital",
            clinic_address="15 Race Course Road",
            clinic_locality="Race Course",
            clinic_city="Coimbatore",
            clinic_district="Coimbatore",
            clinic_state="Tamil Nadu",
            clinic_pincode="641018",
            lat=11.0183,
            lng=76.9725,
            rating=4.9,
            approved=True,
        ),
        # 6) Unverified doctor right next to Mahabalipuram -> MUST NEVER appear in discovery
        dict(
            id="doc-unverified-maha",
            name="Dr. Unverified Near",
            title="Dr. Unverified Near",
            specialty="General Medicine",
            clinic_name="Unverified Rooms",
            clinic_address="1 Beach Road",
            clinic_locality="Mahabalipuram",
            clinic_city="Mahabalipuram",
            clinic_district="Chengalpattu",
            clinic_state="Tamil Nadu",
            clinic_pincode="603104",
            lat=12.6209,
            lng=80.1945,
            rating=5.0,
            approved=False,
        ),
    ]

    for d in doctors_seed:
        db.add(
            DoctorProfile(
                id=d["id"],
                name=d["name"],
                title=d["title"],
                specialty=d["specialty"],
                specialty_slug=d["specialty"].lower().replace(" ", "-"),
                qualifications=["MBBS", "MD"],
                experience_years=10,
                rating=d["rating"],
                review_count=20,
                consultation_fee=700,
                consultation_types=["online", "in-person"],
                languages=["English", "Tamil"],
                clinic_name=d["clinic_name"],
                clinic_address=d["clinic_address"],
                clinic_locality=d["clinic_locality"],
                clinic_city=d["clinic_city"],
                clinic_district=d["clinic_district"],
                clinic_state=d["clinic_state"],
                clinic_pincode=d["clinic_pincode"],
                latitude=d["lat"],
                longitude=d["lng"],
                registration_number=f"REG-{d['id']}",
                about="Verified specialist",
                verified=d["approved"],
            )
        )
        db.add(
            DoctorVerificationApplication(
                id=f"app-{d['id']}",
                application_reference=f"APP-{d['id']}",
                doctor_id=d["id"],
                status="approved" if d["approved"] else "submitted",
                personal_info={"full_name": d["name"], "email": f"{d['id']}@healvia.test", "residential_address": "PRIVATE HOME 99 SECRET LANE"},
                professional_info={"specialty": d["specialty"]},
                registration_info={"registration_number": f"REG-{d['id']}"},
                eligibility_checklist={"mandatory_info_completed": True},
                submitted_at=datetime.utcnow(),
            )
        )
        db.add(
            DoctorLocation(
                id=f"loc-{d['id']}-1",
                doctor_id=d["id"],
                clinic_name=d["clinic_name"],
                clinic_address=d["clinic_address"],
                locality=d["clinic_locality"],
                city=d["clinic_city"],
                district=d["clinic_district"],
                state=d["clinic_state"],
                postal_code=d["clinic_pincode"],
                latitude=d["lat"],
                longitude=d["lng"],
                is_primary=True,
                is_active=True,
            )
        )

    # Secondary branch for multi-clinic doctor in Kelambakkam (~18.5 km from Mahabalipuram)
    db.add(
        DoctorLocation(
            id="loc-doc-multi-1-branch",
            doctor_id="doc-multi-1",
            clinic_name="Kelambakkam Satellite Clinic",
            clinic_address="42 Vandalur-Kelambakkam Road",
            locality="Kelambakkam",
            city="Kelambakkam",
            district="Chengalpattu",
            state="Tamil Nadu",
            postal_code="603103",
            latitude=12.7850,
            longitude=80.2215,
            is_primary=False,
            is_active=True,
        )
    )
    db.commit()
finally:
    db.close()

client = TestClient(app)

# ---------------------------------------------------------------------------
# TEST 1: Mahabalipuram Patient -> Nearby Doctor & Hospital Ranking + Privacy
# ---------------------------------------------------------------------------
res1 = client.get(
    "/api/v1/doctors/nearby",
    params={"latitude": 12.6208, "longitude": 80.1945, "radius_km": 50, "sort_by": "nearest"},
)
assert res1.status_code == 200, res1.text
d1 = res1.json()
doc_ids_1 = [doc["id"] for doc in d1["doctors"]]
assert "doc-unverified-maha" not in doc_ids_1, "Unverified doctor appeared in discovery!"
assert "doc-coimb-1" not in doc_ids_1, "Coimbatore doctor (>330 km) leaked into 50 km Mahabalipuram search!"
assert doc_ids_1[:3] == ["doc-maha-1", "doc-tiru-1", "doc-multi-1"], f"Unexpected order: {doc_ids_1}"
assert "doc-adyar-1" in doc_ids_1
assert doc_ids_1.index("doc-multi-1") < doc_ids_1.index("doc-adyar-1")

# Check Haversine distances & multi-clinic closest site selection
expected_maha = round(approx_km(12.6208, 80.1945, 12.6225, 80.1950), 2)
expected_tiru = round(approx_km(12.6208, 80.1945, 12.7222, 80.1886), 2)
expected_kela = round(approx_km(12.6208, 80.1945, 12.7850, 80.2215), 2)
assert abs(d1["doctors"][0]["distance_km"] - expected_maha) < 0.1
assert abs(d1["doctors"][1]["distance_km"] - expected_tiru) < 0.2
assert abs(d1["doctors"][2]["distance_km"] - expected_kela) < 0.2
assert d1["doctors"][2]["clinic_name"] == "Kelambakkam Satellite Clinic"
# Ensure private patient addresses NEVER leak in public doctor discovery
serialized_1 = json.dumps(d1)
assert "PRIVATE HOME 99 SECRET LANE" not in serialized_1
assert "Madurai" not in serialized_1
assert "patient.b@healvia.test" not in serialized_1

# Check hospitals & clinics separation (verified Healvia vs External OSM)
mock_osm = [
    {
        "id": "osm-node-901",
        "name": "Mammallapuram Government Hospital",
        "facility_type": "hospital",
        "address": "ECR Main Road, Mahabalipuram",
        "locality": "Mahabalipuram",
        "city": "Mahabalipuram",
        "district": "Chengalpattu",
        "state": "Tamil Nadu",
        "postal_code": "603104",
        "latitude": 12.6219,
        "longitude": 80.1930,
        "distance_km": round(haversine_km(12.6208, 80.1945, 12.6219, 80.1930), 2),
        "phone": None,
        "website": None,
        "opening_hours": "24/7",
        "verified_by_healvia": False,
        "verification_status": "External Listing (Not Verified by Healvia)",
        "provider_source": "OpenStreetMap Overpass",
        "directions_url": "https://www.openstreetmap.org/directions?from=12.6208%2C80.1945&to=12.6219%2C80.1930",
    }
]
with patch(
    "backend.app.services.discovery_service.discover_external_hospitals",
    return_value={
        "hospitals": mock_osm,
        "provider": "openstreetmap_overpass",
        "status": "ok",
        "attribution": "© OpenStreetMap contributors",
    },
):
    hosp_res = client.get(
        "/api/v1/doctors/hospitals/nearby",
        params={"latitude": 12.6208, "longitude": 80.1945, "radius_km": 20},
    )
assert hosp_res.status_code == 200, hosp_res.text
hosp_data = hosp_res.json()
assert len(hosp_data["verified_clinics"]) >= 2
assert all(c["verified_by_healvia"] is True for c in hosp_data["verified_clinics"])
assert len(hosp_data["external_hospitals"]) == 1
assert hosp_data["external_hospitals"][0]["verified_by_healvia"] is False
assert "Not Verified by Healvia" in hosp_data["external_hospitals"][0]["verification_status"]
assert "OpenStreetMap" in hosp_data["attribution"]

# ---------------------------------------------------------------------------
# TEST 2: Location Change Refreshes Results Dynamically (Coimbatore)
# ---------------------------------------------------------------------------
res2 = client.get(
    "/api/v1/doctors/nearby",
    params={"latitude": 11.0168, "longitude": 76.9558, "radius_km": 10},
)
assert res2.status_code == 200, res2.text
d2 = res2.json()
assert [doc["id"] for doc in d2["doctors"]] == ["doc-coimb-1"]
assert d2["doctors"][0]["distance_km"] < 3.0

# ---------------------------------------------------------------------------
# TEST 3 & TEST 4: GPS Reverse Geocode & Manual Forward Geocode Without Fake Default
# ---------------------------------------------------------------------------
fake_reverse = {
    "display_name": "Tiruporur, Chengalpattu, Tamil Nadu, 603110, India",
    "address": {
        "town": "Tiruporur",
        "county": "Chengalpattu District",
        "state": "Tamil Nadu",
        "postcode": "603110",
        "country": "India",
    },
}
mock_rev_resp = MagicMock()
mock_rev_resp.ok = True
mock_rev_resp.json.return_value = fake_reverse
with patch("backend.app.services.location_service.requests.get", return_value=mock_rev_resp):
    rev_res = client.post(
        "/api/v1/location/geocode",
        json={"mode": "reverse", "latitude": 12.7222, "longitude": 80.1886},
    )
assert rev_res.status_code == 200, rev_res.text
rev_json = rev_res.json()
assert rev_json["city"] == "Tiruporur"
assert rev_json["state"] == "Tamil Nadu"
assert rev_json["postal_code"] == "603110"

# Dynamic forward geocode using town gazetteer (Mahabalipuram) without Nominatim fallback to Chennai
mock_fwd_resp = MagicMock()
mock_fwd_resp.ok = True
mock_fwd_resp.json.return_value = []
with patch("backend.app.services.location_service.requests.get", return_value=mock_fwd_resp):
    fwd_maha = client.post(
        "/api/v1/location/geocode",
        json={"mode": "forward", "locality": "Mahabalipuram", "city": "Mahabalipuram", "state": "Tamil Nadu"},
    )
assert fwd_maha.status_code == 200, fwd_maha.text
assert abs(fwd_maha.json()["latitude"] - 12.6208) < 0.05

# Unknown unresolved query MUST return 422 instead of fake Chennai default
with patch("backend.app.services.location_service.requests.get", return_value=mock_fwd_resp):
    fwd_bad = client.post(
        "/api/v1/location/geocode",
        json={"mode": "forward", "query": "NonexistentZzzTown99999"},
    )
assert fwd_bad.status_code == 422, f"Expected 422 for unresolved address, got {fwd_bad.status_code}: {fwd_bad.text}"

# ---------------------------------------------------------------------------
# TEST 5: Save Patient GPS Location + Persistence Across Logout & Re-Login
# ---------------------------------------------------------------------------
put_loc = client.put(
    "/api/v1/patient/location",
    headers={"Authorization": f"Bearer {pat_a_tok}"},
    json={
        "latitude": 12.6208,
        "longitude": 80.1945,
        "address": "12 Kovalam Road, Mahabalipuram",
        "locality": "Mahabalipuram",
        "city": "Mahabalipuram",
        "district": "Chengalpattu",
        "state": "Tamil Nadu",
        "postal_code": "603104",
        "location_source": "GPS",
        "accuracy": 14,
        "detected_at": "2026-12-02T07:00:00Z",
    },
)
assert put_loc.status_code == 200, put_loc.text
assert put_loc.json()["location"]["location_source"] == "GPS"
assert put_loc.json()["location"]["current_accuracy"] == 14

# Logout and re-login cleanly
logout_res = client.post("/api/v1/auth/logout", headers={"Authorization": f"Bearer {pat_a_tok}"})
assert logout_res.status_code == 200
login_res = client.post(
    "/api/v1/auth/login",
    json={"email": "patient.a@healvia.test", "password": "LocationPass@2026"},
)
assert login_res.status_code == 200, login_res.text
fresh_tok = login_res.json()["session_token"]

get_loc = client.get("/api/v1/patient/location", headers={"Authorization": f"Bearer {fresh_tok}"})
assert get_loc.status_code == 200, get_loc.text
gl = get_loc.json()
assert gl["has_location"] is True
assert gl["city"] == "Mahabalipuram"
assert gl["district"] == "Chengalpattu"
assert gl["location_source"] == "GPS"
assert abs(gl["latitude"] - 12.6208) < 0.001

# Calling /doctors/nearby authenticated WITHOUT explicit lat/lng uses Patient A's persisted GPS coordinates
saved_nearby = client.get(
    "/api/v1/doctors/nearby",
    headers={"Authorization": f"Bearer {fresh_tok}"},
)
assert saved_nearby.status_code == 200, saved_nearby.text
assert saved_nearby.json()["doctors"][0]["id"] == "doc-maha-1"

# ---------------------------------------------------------------------------
# TEST 6: Progressive Radius Expansion & Empty Results Handling
# ---------------------------------------------------------------------------
# Point ~24 km south of Mahabalipuram (Kalpakkam / ECR 12.5000, 80.1500 -> ~14.3 km to Mahabalipuram, 25 km to Tiruporur)
# Specifically check ~23 km north-west of doc-coimb-1: (11.2000, 76.8700) -> ~23.1 km to Coimbatore doctor
exp_res = client.get(
    "/api/v1/doctors/nearby",
    params={"latitude": 11.2000, "longitude": 76.8700, "radius_km": 5},
)
assert exp_res.status_code == 200, exp_res.text
exp_data = exp_res.json()
assert exp_data["is_expanded"] is True
assert exp_data["radius_used_km"] == 25.0
assert [d["id"] for d in exp_data["doctors"]] == ["doc-coimb-1"]
assert "expanded search to 25" in exp_data["expansion_message"]

# Remote location with zero verified doctors within 50 km -> empty clean message (NO fake doctors)
empty_res = client.get(
    "/api/v1/doctors/nearby",
    params={"latitude": 28.6139, "longitude": 77.2090, "radius_km": 5},
)
assert empty_res.status_code == 200, empty_res.text
ed = empty_res.json()
assert ed["doctors"] == []
assert ed["total_found"] == 0
assert ed["radius_used_km"] == 50.0
assert "No verified doctors found within 50" in ed["expansion_message"]

# ---------------------------------------------------------------------------
# TEST 7: Security, Validation & Doctor Practice Location Updates
# ---------------------------------------------------------------------------
# Unauthenticated patient location must be 401
assert client.get("/api/v1/patient/location").status_code == 401
assert client.put("/api/v1/patient/location", json={"latitude": 12.6, "longitude": 80.2}).status_code == 401

# Unauthenticated /doctors/nearby without coordinates must NOT default to Chennai -> returns 400
assert client.get("/api/v1/doctors/nearby").status_code == 400

# Out-of-range coordinates rejected with 400
assert client.get("/api/v1/doctors/nearby", params={"latitude": 99.0, "longitude": 80.0}).status_code == 400
assert client.get("/api/v1/doctors/nearby", params={"latitude": 12.0, "longitude": 200.0}).status_code == 400

# Patient A cannot access/modify Patient B
forbidden_pat = client.get("/api/v1/patient/profile", params={"patient_id": "pat-loc-b"}, headers={"Authorization": f"Bearer {fresh_tok}"})
assert forbidden_pat.status_code == 403
forbidden_put = client.put(
    "/api/v1/patient/location",
    headers={"Authorization": f"Bearer {fresh_tok}"},
    json={"patient_id": "pat-loc-b", "latitude": 12.6, "longitude": 80.2},
)
assert forbidden_put.status_code == 403
# Patient B location remains completely untouched (Madurai)
b_loc = client.get("/api/v1/patient/location", headers={"Authorization": f"Bearer {pat_b_tok}"}).json()
assert b_loc["city"] == "Madurai"

# Another doctor cannot overwrite Dr. Mahabalipuram's clinic location
other_doc_edit = client.put(
    "/api/v1/doctors/doc-maha-1/location",
    headers={"Authorization": f"Bearer {doc_other_tok}"},
    json={"clinic_name": "Hijacked Clinic", "clinic_city": "Chennai"},
)
assert other_doc_edit.status_code == 403

# Owner doctor moves clinic from Mahabalipuram to Kelambakkam via practice update & geocode
with patch("backend.app.services.location_service.requests.get", return_value=mock_fwd_resp):
    own_edit = client.put(
        "/api/v1/doctors/doc-maha-1/location",
        headers={"Authorization": f"Bearer {doc_owner_tok}"},
        json={
            "clinic_name": "Shorecare Kelambakkam Wing",
            "clinic_address": "101 OMR Main Road",
            "clinic_locality": "Kelambakkam",
            "clinic_city": "Kelambakkam",
            "clinic_district": "Chengalpattu",
            "clinic_state": "Tamil Nadu",
            "clinic_pincode": "603103",
            "consultation_types": ["in-person"],
        },
    )
assert own_edit.status_code == 200, own_edit.text
assert abs(own_edit.json()["latitude"] - 12.7850) < 0.05

# Re-querying Mahabalipuram with radius 5 km shows moved doctor is no longer inside 5 km
after_move = client.get(
    "/api/v1/doctors/nearby",
    params={"latitude": 12.6208, "longitude": 80.1945, "radius_km": 5, "allow_beyond_max_radius": False},
)
# Expanded to 20 km since 5/10 km are now empty, Tiruporur (~11.3 km) is #1 ahead of Kelambakkam (~18.5 km)
assert after_move.status_code == 200
assert after_move.json()["doctors"][0]["id"] == "doc-tiru-1"

# ---------------------------------------------------------------------------
# TEST 8: User Reported GPS (12.84705, 80.22009), Deduplication, Profile Edit Re-Geocode & Bengaluru Test
# ---------------------------------------------------------------------------
# 1) Exact GPS coordinates (12.84705, 80.22009) resolve Navalur & discover Kelambakkam/Tiruporur/Chennai doctors (never Bengaluru)
gps_nearby = client.get(
    "/api/v1/doctors/nearby",
    params={"latitude": 12.84705, "longitude": 80.22009, "radius_km": 5, "sort_by": "nearest"},
)
assert gps_nearby.status_code == 200, gps_nearby.text
gps_nd = gps_nearby.json()
assert gps_nd["diagnostic_code"] == "OK"
assert gps_nd["total_found"] > 0
assert all(d["clinic_city"] != "Bangalore" for d in gps_nd["doctors"]), "Bangalore doctors leaked into Navalur/Chennai search!"
# Ascending distance check (TEST D)
dists = [d["distance_km"] for d in gps_nd["doctors"]]
assert dists == sorted(dists), f"Nearest-first distances not sorted ascending: {dists}"

# 2) Reverse geocode failure outside >3 km gazetteer returns 422 with REVERSE_GEOCODING_FAILED and preserves GPS coords without random city fallback
mock_fail_resp = MagicMock()
mock_fail_resp.ok = False
mock_fail_resp.status_code = 503
with patch("backend.app.services.location_service.requests.get", return_value=mock_fail_resp):
    rev_fail = client.post(
        "/api/v1/location/geocode",
        json={"mode": "reverse", "latitude": 15.1234, "longitude": 79.5678},
    )
assert rev_fail.status_code == 422, rev_fail.text
rf_json = rev_fail.json()
assert rf_json["error_code"] == "REVERSE_GEOCODING_FAILED"
assert abs(rf_json["latitude"] - 15.1234) < 0.001
assert abs(rf_json["longitude"] - 79.5678) < 0.001

# 3) Empty diagnostic code distinguishes no approved doctors vs places empty/unavailable
assert ed["diagnostic_code"] == "NO_APPROVED_DOCTORS_IN_RADIUS"
assert ed["total_found"] == 0
# Demo doctor (Dr. Sankeerthana (Demo), ₹1 fee) remains separately visible even when 0 doctors are nearby
demo_doc = ed.get("demo_doctor")
assert demo_doc is not None, "Expected separate demo_doctor section in nearby discovery response"
assert demo_doc["id"] == "doc-sankeerthana"
assert demo_doc["name"] == "Dr. Sankeerthana (Demo)"
assert demo_doc["consultation_fee"] == 1.0
assert demo_doc["is_demo"] is True
assert demo_doc["demo_label"] == "Demo Doctor"
assert demo_doc["within_search_radius"] is False
assert demo_doc["id"] not in {d["id"] for d in ed["doctors"]}

# And in GPS Navalur/Chennai search, Demo Doctor is in Section B, NEVER counted in Section A nearby doctors
assert "doc-sankeerthana" not in {d["id"] for d in gps_nd["doctors"]}
assert gps_nd.get("demo_doctor", {}).get("id") == "doc-sankeerthana"
assert gps_nd["total_found"] == len(gps_nd["doctors"])

# Catalog endpoint /api/v1/doctors exposes Dr. Sankeerthana (Demo) with ₹1 fee & demo flag
cat_docs = client.get("/api/v1/doctors").json()
demo_catalog = [d for d in cat_docs if d["id"] == "doc-sankeerthana"]
assert len(demo_catalog) == 1
assert demo_catalog[0]["name"] == "Dr. Sankeerthana (Demo)"
assert demo_catalog[0]["consultationFee"] == 1.0
assert demo_catalog[0]["isDemo"] is True

# Authoritative backend fee: spoofed client amount=9999 for demo doctor is ignored; consultation subtotal stays ₹1.0
r_demo_ord = client.post(
    "/api/v1/payments/create-order",
    headers={"Authorization": f"Bearer {fresh_tok}"},
    json={"service_type": "doctor_consultation", "doctor_id": "doc-sankeerthana", "amount": 9999.0},
)
assert r_demo_ord.status_code == 200, r_demo_ord.text
assert r_demo_ord.json()["breakdown"]["subtotal"] == 1.0
with patch(
    "backend.app.services.discovery_service.discover_external_hospitals",
    return_value={
        "hospitals": [],
        "provider": "openstreetmap_overpass",
        "status": "unavailable",
        "error": "Overpass unreachable",
        "attribution": "© OpenStreetMap contributors",
    },
):
    hosp_unavail = client.get(
        "/api/v1/doctors/hospitals/nearby",
        params={"latitude": 12.84705, "longitude": 80.22009, "radius_km": 10},
    )
assert hosp_unavail.status_code == 200
assert hosp_unavail.json()["external_error_code"] == "PLACES_UNAVAILABLE"

# 4) Duplicate DoctorProfile rows sharing identical registration_number or (name, specialty, city) are deduplicated cleanly (TEST E)
db_dup = SessionLocal()
try:
    for idx, suffix in enumerate(["dup1", "dup2"]):
        doc_dup_id = f"doc-meera-{suffix}"
        db_dup.add(DoctorProfile(
            id=doc_dup_id,
            name="Dr. Meera DupTest",
            title="Dr. Meera DupTest, MD",
            specialty="General Medicine",
            specialty_slug="general-medicine",
            qualifications=["MBBS", "MD"],
            experience_years=9,
            rating=4.8,
            review_count=12,
            consultation_fee=600,
            consultation_types=["online", "in-person"],
            languages=["English"],
            clinic_name="Indiranagar Specialty Clinic",
            clinic_address="100 Feet Road, Indiranagar",
            clinic_locality="Indiranagar",
            clinic_city="Bengaluru",
            clinic_state="Karnataka",
            clinic_pincode="560038",
            latitude=12.9784 + (idx * 0.01),
            longitude=77.6408 + (idx * 0.01),
            registration_number="KMC-DUP-99999",
            verified=True,
        ))
        db_dup.add(DoctorVerificationApplication(
            id=f"app-{doc_dup_id}",
            application_reference=f"APP-{doc_dup_id}",
            doctor_id=doc_dup_id,
            status="approved",
            personal_info={"full_name": "Dr. Meera DupTest"},
            professional_info={"specialty": "General Medicine"},
            registration_info={"registration_number": "KMC-DUP-99999"},
            eligibility_checklist={"mandatory_info_completed": True},
            submitted_at=datetime.utcnow(),
        ))
    db_dup.commit()
finally:
    db_dup.close()

blr_res = client.get(
    "/api/v1/doctors/nearby",
    params={"latitude": 12.9716, "longitude": 77.5946, "radius_km": 10, "sort_by": "nearest"},
)
assert blr_res.status_code == 200, blr_res.text
blr_docs = blr_res.json()["doctors"]
dup_matches = [d for d in blr_docs if d["name"] == "Dr. Meera DupTest"]
assert len(dup_matches) == 1, f"Expected deduplicated single doctor, got {len(dup_matches)}"
assert blr_res.json()["total_found"] == len(blr_docs)

# 5) Editing patient profile address with stale coords in payload automatically clears stale coords and geocodes the new city
with patch("backend.app.services.location_service.requests.get", return_value=mock_fwd_resp):
    prof_edit2 = client.post(
        "/api/v1/patient/profile",
        headers={"Authorization": f"Bearer {fresh_tok}"},
        json={
            "full_name": "Ananya Patient",
            "city": "Coimbatore",
            "locality": "RS Puram",
            "district": "Coimbatore",
            "state": "Tamil Nadu",
            "postal_code": "641002",
            "home_latitude": 12.6208,
            "home_longitude": 80.1945,
            "location_source": "MANUAL",
        },
    )
assert prof_edit2.status_code == 200, prof_edit2.text
loc_after_edit = client.get("/api/v1/patient/location", headers={"Authorization": f"Bearer {fresh_tok}"}).json()
assert loc_after_edit["city"] == "Coimbatore"
assert abs(loc_after_edit["latitude"] - 11.0168) < 0.05, f"Stale coordinates kept instead of re-geocoding Coimbatore: {loc_after_edit}"

# Switching via home_latitude=None + old current_latitude in payload also clears stale GPS and geocodes Ramagundam
with patch("backend.app.services.location_service.requests.get", return_value=mock_fwd_resp):
    prof_edit3 = client.post(
        "/api/v1/patient/profile",
        headers={"Authorization": f"Bearer {fresh_tok}"},
        json={
            "full_name": "Ananya Patient",
            "city": "Ramagundam",
            "locality": "Godavarikhani",
            "district": "Peddapalli",
            "state": "Telangana",
            "postal_code": "505209",
            "home_latitude": None,
            "home_longitude": None,
            "current_latitude": 12.926,
            "current_longitude": 77.6762,
            "location_source": "MANUAL",
        },
    )
assert prof_edit3.status_code == 200, prof_edit3.text
loc_rama = client.get("/api/v1/patient/location", headers={"Authorization": f"Bearer {fresh_tok}"}).json()
assert loc_rama["city"] == "Ramagundam"
assert abs(loc_rama["latitude"] - 18.7556) < 0.05

# 6) End-to-end Dr. Sankeerthana (Demo) availability, ₹1 booking, patient + doctor dashboard, and payment history
sank_dates_res = client.get("/api/v1/doctors/doc-sankeerthana/available-dates")
assert sank_dates_res.status_code == 200, sank_dates_res.text
sank_dates = sank_dates_res.json().get("dates", [])
assert len(sank_dates) >= 7, f"Expected immediate presentation dates for demo doctor, got: {sank_dates}"

demo_book_date = sank_dates[1] if len(sank_dates) > 1 else sank_dates[0]
sank_slots_res = client.get(
    f"/api/v1/doctors/doc-sankeerthana/availability?date={demo_book_date}&mode=online"
)
assert sank_slots_res.status_code == 200 and sank_slots_res.json()["available"] is True
first_slot = sank_slots_res.json()["slots"][0]

# Past date cannot be booked
past_slots = client.get("/api/v1/doctors/doc-sankeerthana/availability?date=2020-01-01&mode=online")
assert past_slots.status_code == 200 and past_slots.json()["available"] is False

# Login as Dr. Sankeerthana (Demo) using seeded demo doctor credentials
sank_login = client.post(
    "/api/v1/auth/login",
    json={"email": "koletisankeerthana@gmail.com", "password": "DoctorPassword@123", "role": "doctor"},
)
assert sank_login.status_code == 200, sank_login.text
sank_tok = sank_login.json()["session_token"]

def _fake_cf_order(*, order_id, amount, currency="INR", customer_details=None, order_meta=None, order_note=None):
    return {"cf_order_id": order_id, "payment_session_id": f"sess_{order_id}", "order_status": "ACTIVE"}

def _fake_cf_get(cf_order_id):
    return {"cf_order_id": cf_order_id, "order_status": "PAID", "order_amount": 11.0, "order_currency": "INR"}

def _fake_cf_pays(cf_order_id):
    return [{"cf_payment_id": f"cf_pay_{cf_order_id[-8:]}", "payment_status": "SUCCESS", "payment_group": "upi"}]

bp_demo = {
    "doctor_id": "doc-sankeerthana",
    "date": demo_book_date,
    "time": first_slot["display_time"],
    "start_time": first_slot["start_time"],
    "end_time": first_slot["end_time"],
    "type": "online",
    "patient_id": "pat-loc-a",
    "symptoms": "General presentation consultation",
}
with patch("backend.app.services.payment_service.create_cashfree_order_api", side_effect=_fake_cf_order), \
     patch("backend.app.services.payment_service.get_cashfree_order_api", side_effect=_fake_cf_get), \
     patch("backend.app.services.payment_service.get_cashfree_payments_api", side_effect=_fake_cf_pays):
    demo_ord = client.post(
        "/api/v1/payments/create-order",
        headers={"Authorization": f"Bearer {fresh_tok}"},
        json={
            "service_type": "doctor_consultation",
            "doctor_id": "doc-sankeerthana",
            "amount": 5000.0,
            "metadata": {"booking_payload": bp_demo},
        },
    )
    assert demo_ord.status_code == 200, demo_ord.text
    d_ord_json = demo_ord.json()
    assert d_ord_json["breakdown"]["subtotal"] == 1.0

    demo_ver = client.post(
        "/api/v1/payments/verify",
        headers={"Authorization": f"Bearer {fresh_tok}"},
        json={
            "order_id": d_ord_json["order_id"],
            "cf_order_id": d_ord_json["cf_order_id"],
            "booking_payload": bp_demo,
        },
    )
    assert demo_ver.status_code == 200, demo_ver.text
    ver_apt = demo_ver.json()["appointment"]
    assert ver_apt["doctor_id"] == "doc-sankeerthana"
    assert ver_apt["consultation_amount"] == 1.0

# Appears in Patient Dashboard & Dr. Sankeerthana's Doctor Dashboard + Payment History
pat_apts = client.get("/api/v1/appointments?patient_id=pat-loc-a", headers={"Authorization": f"Bearer {fresh_tok}"})
assert pat_apts.status_code == 200
assert any(a["id"] == ver_apt["id"] and a["consultation_amount"] == 1.0 for a in pat_apts.json())

doc_apts = client.get("/api/v1/appointments?doctor_id=doc-sankeerthana", headers={"Authorization": f"Bearer {sank_tok}"})
assert doc_apts.status_code == 200
assert any(a["id"] == ver_apt["id"] for a in doc_apts.json())

pay_hist = client.get("/api/v1/payments/history", headers={"Authorization": f"Bearer {fresh_tok}"})
assert pay_hist.status_code == 200
assert any(p.get("consultation_amount") == 1.0 for p in pay_hist.json())

# ---------------------------------------------------------------------------
# TEST 9: Saved Profile Location Priority, Signup Isolation, Temporary GPS/Search,
#         Invalid Address 422 Feedback, Fee/Exp/Rating Sorting & Filtering
# ---------------------------------------------------------------------------
# 9A: Patient registering WITHOUT location gets NO fake Chennai/Tamil Nadu default
reg_no_loc = client.post(
    "/api/v1/auth/register",
    json={
        "full_name": "Noloc Patient",
        "email": "noloc.patient@healvia.test",
        "phone": "9811111111",
        "password": "LocationPass@2026",
        "role": "patient",
    },
)
assert reg_no_loc.status_code == 200, reg_no_loc.text
noloc_tok = reg_no_loc.json()["session_token"]
noloc_get = client.get("/api/v1/patients/me/location", headers={"Authorization": f"Bearer {noloc_tok}"})
assert noloc_get.status_code == 200
assert noloc_get.json()["has_location"] is False
assert (noloc_get.json().get("city") or "") == ""
assert (noloc_get.json().get("state") or "") == ""

# Patient registering WITH Mahabalipuram saved profile location persists exact coords
with patch("backend.app.services.location_service.requests.get", return_value=mock_fwd_resp):
    reg_maha = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Mahabalipuram Patient",
            "email": "maha.patient@healvia.test",
            "phone": "9822222222",
            "password": "LocationPass@2026",
            "role": "patient",
            "country": "India",
            "state": "Tamil Nadu",
            "city": "Mahabalipuram",
            "locality": "Mahabalipuram",
            "postal_code": "603104",
        },
    )
assert reg_maha.status_code == 200, reg_maha.text
maha_tok = reg_maha.json()["session_token"]

maha_loc_res = client.get("/api/v1/patients/me/location", headers={"Authorization": f"Bearer {maha_tok}"})
assert maha_loc_res.status_code == 200
ml = maha_loc_res.json()
assert ml["has_location"] is True
assert ml["is_saved_profile"] is True
assert ml["city"] == "Mahabalipuram"
assert ml["state"] == "Tamil Nadu"
assert abs(ml["latitude"] - 12.6208) < 0.05

# Discovery using saved profile coordinates finds Tiruporur doctor (~11.3 km) in 25 km radius stage
maha_nearby = client.get(
    "/api/v1/doctors/nearby",
    headers={"Authorization": f"Bearer {maha_tok}"},
    params={"radius_km": 5, "sort_by": "nearest"},
)
assert maha_nearby.status_code == 200, maha_nearby.text
mn = maha_nearby.json()
assert mn["radius_used_km"] == 25.0
assert mn["doctors"][0]["id"] == "doc-tiru-1"
assert abs(mn["doctors"][0]["distance_km"] - approx_km(12.6208, 80.1945, 12.7222, 80.1886)) < 0.5

# 9B: Invalid manual address returns 422 GEOCODING_FAILED and preserves saved Mahabalipuram coordinates
with patch("backend.app.services.location_service.requests.get", return_value=mock_fwd_resp):
    bad_edit = client.post(
        "/api/v1/patient/profile",
        headers={"Authorization": f"Bearer {maha_tok}"},
        json={
            "full_name": "Mahabalipuram Patient",
            "country": "India",
            "state": "UnknownStateZzz",
            "city": "NonexistentZzzTown99999",
            "locality": "NonexistentZzzArea99999",
            "postal_code": "000000",
        },
    )
assert bad_edit.status_code == 422, f"Expected 422 on un-geocodable address, got {bad_edit.status_code}: {bad_edit.text}"
assert client.get("/api/v1/patients/me/location", headers={"Authorization": f"Bearer {maha_tok}"}).json()["city"] == "Mahabalipuram"

# Updating profile to Adyar, Chennai immediately shifts nearby doctor ranking to doc-adyar-1
with patch("backend.app.services.location_service.requests.get", return_value=mock_fwd_resp):
    chennai_edit = client.post(
        "/api/v1/patient/profile",
        headers={"Authorization": f"Bearer {maha_tok}"},
        json={
            "full_name": "Mahabalipuram Patient",
            "country": "India",
            "state": "Tamil Nadu",
            "city": "Chennai",
            "locality": "Adyar",
            "postal_code": "600020",
        },
    )
assert chennai_edit.status_code == 200, chennai_edit.text
after_chennai = client.get(
    "/api/v1/doctors/nearby",
    headers={"Authorization": f"Bearer {maha_tok}"},
    params={"radius_km": 5, "sort_by": "nearest"},
)
assert after_chennai.status_code == 200
chennai_docs = after_chennai.json()["doctors"]
assert len(chennai_docs) >= 1
assert chennai_docs[0]["clinic_city"] == "Chennai"
assert chennai_docs[0]["distance_km"] < 2.0
assert "doc-adyar-1" in [d["id"] for d in chennai_docs]

# 9C & 9D: Temporary GPS override (without save_to_profile=True) MUST NOT overwrite saved Chennai profile location
with patch("backend.app.services.location_service.requests.get", return_value=mock_fwd_resp):
    temp_gps = client.put(
        "/api/v1/patients/me/location",
        headers={"Authorization": f"Bearer {maha_tok}"},
        json={
            "latitude": 11.0168,
            "longitude": 76.9558,
            "city": "Coimbatore",
            "locality": "RS Puram",
            "state": "Tamil Nadu",
            "location_source": "GPS",
        },
    )
assert temp_gps.status_code == 200, temp_gps.text
saved_still = client.get("/api/v1/patients/me/location", headers={"Authorization": f"Bearer {maha_tok}"}).json()
assert saved_still["is_saved_profile"] is True
assert saved_still["city"] == "Chennai", f"Temporary GPS overwrote saved profile location: {saved_still}"
assert saved_still["gps_location"] is not None
assert abs(saved_still["gps_location"]["latitude"] - 11.0168) < 0.01

# Unauthenticated / logged-out discovery still requires coordinates (no stale profile bleed)
assert client.get("/api/v1/doctors/nearby").status_code == 400

# 9E: Missing-coordinate doctor exclusion, fee_asc sort, and min_exp/max_fee/min_rating filters
db_extra = SessionLocal()
try:
    db_extra.add(DoctorProfile(
        id="doc-nocoord-1",
        name="Dr. Missing Coords",
        title="Dr. Missing Coords, MBBS",
        specialty="Cardiology",
        specialty_slug="cardiology",
        qualifications=["MBBS"],
        experience_years=15,
        rating=4.9,
        review_count=5,
        consultation_fee=250,
        consultation_types=["online"],
        languages=["English"],
        clinic_name="No Coord Clinic",
        clinic_city="Chennai",
        registration_number="TNMC-NOCOORD-1",
        verified=True,
    ))
    db_extra.add(DoctorProfile(
        id="doc-adyar-budget",
        name="Dr. Budget Adyar",
        title="Dr. Budget Adyar, MBBS",
        specialty="General Medicine",
        specialty_slug="general-medicine",
        qualifications=["MBBS"],
        experience_years=4,
        rating=4.2,
        review_count=10,
        consultation_fee=300,
        consultation_types=["in-person", "online"],
        languages=["English", "Tamil"],
        clinic_name="Adyar Community Clinic",
        clinic_address="15 LB Road, Adyar",
        clinic_locality="Adyar",
        clinic_city="Chennai",
        clinic_state="Tamil Nadu",
        clinic_pincode="600020",
        latitude=13.0020,
        longitude=80.2570,
        registration_number="TNMC-BUDGET-1",
        verified=True,
    ))
    db_extra.commit()
finally:
    db_extra.close()

fee_sorted = client.get(
    "/api/v1/doctors/nearby",
    headers={"Authorization": f"Bearer {maha_tok}"},
    params={"radius_km": 10, "sort_by": "fee_asc"},
).json()
fee_ids = [d["id"] for d in fee_sorted["doctors"]]
assert "doc-nocoord-1" not in fee_ids, "Doctor without coordinates leaked into distance discovery!"
assert fee_ids[0] == "doc-adyar-budget", f"Expected lowest fee doc first, got: {fee_ids}"

filtered_exp = client.get(
    "/api/v1/doctors/nearby",
    headers={"Authorization": f"Bearer {maha_tok}"},
    params={"radius_km": 10, "min_exp": 8, "max_fee": 750, "min_rating": 4.5},
).json()
f_ids = [d["id"] for d in filtered_exp["doctors"]]
assert "doc-adyar-budget" not in f_ids
assert "doc-adyar-1" in f_ids

print("PHASE9_LOCATION_DISCOVERY_ALL_PASSED")
'''

    script_file = tmp_path / "run_phase9.py"
    script_file.write_text(script, encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, str(script_file)],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "PHASE9_LOCATION_DISCOVERY_ALL_PASSED" in proc.stdout
