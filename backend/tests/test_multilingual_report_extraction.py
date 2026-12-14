"""
Automated tests for multilingual medical report extraction & explanation (`en`, `hi`, `te`, `ta`).
Verifies that switching languages translates summary, detailed narrative, findings,
parameter guidance, doctor questions, next steps, disclaimer, section titles, and
extracted report text while preserving exact numeric values and zero-hallucination safety.
"""

import io
import os
import pytest
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.api.v1.medical_documents import process_document_pipeline
from backend.app.schemas.document import LaboratoryResultSchema
from backend.app.services.analysis_engine import MedicalAnalysisEngine
from backend.app.services.document_service import get_document_analysis_data
from backend.app.services.multilingual_translator import normalize_language_code


SAMPLE_REPORT_TEXT = """
METROPOLITAN DIAGNOSTIC LABORATORIES
Patient Name: Ananya Sharma
Age: 34 Years   Sex: Female
Report Date: 2026-04-10
Specimen: Whole Blood EDTA

COMPLETE BLOOD COUNT (CBC)
Parameter                  Result     Unit       Reference Range
Hemoglobin                 10.8       g/dL       12.0 - 15.5      Low
WBC Count                  11.8       thou/uL    4.0 - 10.5       High
Platelets                  245        thou/uL    150 - 450        Normal
Remarks: Mild microcytic pattern noted; clinical correlation recommended.
"""


def _build_sample_labs():
    return [
        LaboratoryResultSchema(
            id="lab-hb-1",
            parameter_name="Hemoglobin",
            normalized_name="hemoglobin",
            result_value="10.8",
            numeric_value=10.8,
            unit="g/dL",
            reference_range="12.0 - 15.5",
            flag="low",
            page_number=1,
            original_text_snippet="Hemoglobin 10.8 g/dL (12.0 - 15.5)",
            confidence=0.96,
            requires_verification=False,
        ),
        LaboratoryResultSchema(
            id="lab-wbc-2",
            parameter_name="WBC Count",
            normalized_name="wbc",
            result_value="11.8",
            numeric_value=11.8,
            unit="thou/uL",
            reference_range="4.0 - 10.5",
            flag="high",
            page_number=1,
            original_text_snippet="WBC Count 11.8 thou/uL (4.0 - 10.5)",
            confidence=0.96,
            requires_verification=False,
        ),
        LaboratoryResultSchema(
            id="lab-plt-3",
            parameter_name="Platelets",
            normalized_name="platelets",
            result_value="245",
            numeric_value=245.0,
            unit="thou/uL",
            reference_range="150 - 450",
            flag="normal",
            page_number=1,
            original_text_snippet="Platelets 245 thou/uL (150 - 450)",
            confidence=0.96,
            requires_verification=False,
        ),
    ]


def test_language_normalization():
    assert normalize_language_code("EN") == "en"
    assert normalize_language_code("hi") == "hi"
    assert normalize_language_code("Hindi") == "hi"
    assert normalize_language_code("te") == "te"
    assert normalize_language_code("Telugu") == "te"
    assert normalize_language_code("ta") == "ta"
    assert normalize_language_code("Tamil") == "ta"
    assert normalize_language_code(None) == "en"


@pytest.mark.parametrize(
    "lang,script_range",
    [
        ("hi", ("\u0900", "\u097f")),
        ("te", ("\u0c00", "\u0c7f")),
        ("ta", ("\u0b80", "\u0bff")),
    ],
)
def test_multilingual_analysis_engine_translates_all_sections(monkeypatch, lang, script_range):
    monkeypatch.setenv("DISABLE_GEMINI_TRANSLATION", "1")
    labs = _build_sample_labs()

    en_res = MedicalAnalysisEngine.generate_analysis(
        document_id="doc-xlat-1",
        category="Laboratory",
        sub_category="Complete Blood Count",
        lab_results=labs,
        prescriptions=[],
        raw_text=SAMPLE_REPORT_TEXT,
        facility="Metropolitan Diagnostic Laboratories",
        report_date="2026-04-10",
        language="en",
        verification={"verification_status": "verified", "accuracy_score": 0.96, "total_pages": 1, "processed_pages": 1},
        title="CBC Report",
    )

    loc_res = MedicalAnalysisEngine.generate_analysis(
        document_id="doc-xlat-1",
        category="Laboratory",
        sub_category="Complete Blood Count",
        lab_results=labs,
        prescriptions=[],
        raw_text=SAMPLE_REPORT_TEXT,
        facility="Metropolitan Diagnostic Laboratories",
        report_date="2026-04-10",
        language=lang,
        verification={"verification_status": "verified", "accuracy_score": 0.96, "total_pages": 1, "processed_pages": 1},
        title="CBC Report",
    )

    lo, hi = script_range
    has_target_script = lambda txt: any(lo <= ch <= hi for ch in (txt or ""))

    assert loc_res["language"] == lang
    assert has_target_script(loc_res["simple_summary"])
    assert has_target_script(loc_res["detailed_explanation"])
    assert has_target_script(loc_res["what_patient_should_understand"])
    assert has_target_script(loc_res["disclaimer"])
    assert has_target_script(loc_res["translated_raw_text"])

    # Every major list field must genuinely translate rather than stay pure English
    assert loc_res["important_findings"] != en_res["important_findings"]
    assert all(has_target_script(f) for f in loc_res["important_findings"])
    assert all(has_target_script(q) for q in loc_res["questions_for_doctor"])
    assert all(has_target_script(s) for s in loc_res["suggested_next_steps"])
    assert all(has_target_script(o["observation"]) for o in loc_res["report_observations"])

    # Parameter explanations must translate status and guidance while keeping exact lab numbers
    for p in loc_res["parameter_explanations"]:
        assert has_target_script(p["status"])
        assert has_target_script(p["what_it_measures"])
        assert has_target_script(p["clinical_context"])
        assert has_target_script(p["what_it_cannot_establish"])

    # Ensure exact measured values and units are never altered or dropped
    combined = loc_res["simple_summary"] + "\n" + loc_res["detailed_explanation"] + "\n" + loc_res["translated_raw_text"]
    assert "10.8" in combined
    assert "11.8" in combined
    assert "g/dL" in combined
    assert "thou/uL" in combined

    # Ensure all 8 sections exist with localized titles
    assert len(loc_res["sections"]) == 8
    assert all(has_target_script(sec["title"]) for sec in loc_res["sections"])


def test_multilingual_api_and_bridge_end_to_end(tmp_path):
    import subprocess
    import sys
    from pathlib import Path

    repo_root = Path(__file__).resolve().parents[2]
    db_file = tmp_path / "multilingual_test.db"
    storage_dir = tmp_path / "storage"
    cred_dir = tmp_path / "doctor_credentials"
    storage_dir.mkdir(parents=True, exist_ok=True)
    cred_dir.mkdir(parents=True, exist_ok=True)

    env = os.environ.copy()
    env.update(
        {
            "DATABASE_URL": f"sqlite:///{db_file.as_posix()}",
            "STORAGE_DIR": str(storage_dir),
            "DOCTOR_CREDENTIALS_DIR": str(cred_dir),
            "ALLOW_NEW_PRODUCTION_DB": "true",
            "STRICT_DB_PERSISTENCE": "false",
            "DISABLE_GEMINI_TRANSLATION": "1",
            "AUTH_SECRET": "multilingual-test-secret-key",
        }
    )

    script = r'''
import io
import uuid
from datetime import datetime, timedelta
from fastapi.testclient import TestClient
from backend.app.main import app
from backend.app.db.database import SessionLocal, Base, engine, ensure_schema_migrations
from backend.app.db.models import PatientProfile, User, UserSession
from backend.app.services.auth_service import hash_password
from backend.app.api.v1.medical_documents import process_document_pipeline
from backend.app.services.document_service import get_document_analysis_data

Base.metadata.create_all(bind=engine)
ensure_schema_migrations(engine)

db = SessionLocal()
try:
    pat_id = f"pat-ml-{uuid.uuid4().hex[:8]}"
    email = f"{pat_id}@example.com"
    tok = uuid.uuid4().hex + uuid.uuid4().hex
    db.add(User(
        id=pat_id,
        email=email,
        phone=f"+9198{uuid.uuid4().hex[:8]}",
        password_hash=hash_password("SecurePass@2026"),
        role="patient",
        full_name="Ananya Sharma",
        is_active=True,
        is_verified=True,
    ))
    db.add(PatientProfile(id=pat_id, user_id=pat_id, full_name="Ananya Sharma", email=email))
    db.add(UserSession(
        id=f"sess-{uuid.uuid4().hex[:8]}",
        user_id=pat_id,
        session_token=tok,
        role="patient",
        is_revoked=False,
        expires_at=datetime.utcnow() + timedelta(days=3),
    ))
    db.commit()
finally:
    db.close()

headers = {"Authorization": f"Bearer {tok}"}
client = TestClient(app)

sample_text = """
METROPOLITAN DIAGNOSTIC LABORATORIES
Patient Name: Ananya Sharma
Age: 34 Years   Sex: Female
Report Date: 2026-04-10
Specimen: Whole Blood EDTA

COMPLETE BLOOD COUNT (CBC)
Parameter                  Result     Unit       Reference Range
Hemoglobin                 10.8       g/dL       12.0 - 15.5      Low
WBC Count                  11.8       thou/uL    4.0 - 10.5       High
Platelets                  245        thou/uL    150 - 450        Normal
Remarks: Mild microcytic pattern noted; clinical correlation recommended.
"""

resp = client.post(
    "/api/v1/medical-documents/upload",
    headers=headers,
    files=[("files", ("cbc_multilang.txt", io.BytesIO(sample_text.encode("utf-8")), "text/plain"))],
    data={"category": "Auto-Detect"},
)
assert resp.status_code == 200, resp.text
doc_id = resp.json()[0]["id"]
process_document_pipeline(doc_id)

for lang, expected_char_range in [("hi", ("\u0900", "\u097f")), ("te", ("\u0c00", "\u0c7f")), ("ta", ("\u0b80", "\u0bff"))]:
    r = client.get(f"/api/v1/medical-documents/{doc_id}/analysis?language={lang}", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    lo, hi = expected_char_range
    assert body["language"] == lang
    assert body.get("translated_raw_text")
    assert any(lo <= c <= hi for c in body["simple_summary"])
    assert any(lo <= c <= hi for c in body["detailed_explanation"])
    assert any(lo <= c <= hi for c in body["translated_raw_text"])

    bridge_data = get_document_analysis_data(doc_id, language=lang, patient_id=pat_id)
    assert bridge_data is not None
    assert bridge_data["language"] == lang
    assert any(lo <= c <= hi for c in bridge_data["simple_summary"])

re_resp = client.post(f"/api/v1/medical-documents/{doc_id}/analyze?language=hi", headers=headers)
assert re_resp.status_code == 200, re_resp.text
assert re_resp.json()["language"] == "hi"
assert any("\u0900" <= c <= "\u097f" for c in re_resp.json()["detailed_explanation"])
print("MULTILINGUAL_E2E_OK")
'''
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(repo_root),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert proc.returncode == 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "MULTILINGUAL_E2E_OK" in proc.stdout
