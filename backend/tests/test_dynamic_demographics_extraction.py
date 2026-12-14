"""
Automated tests for dynamic patient & report metadata extraction across:
1. Multi-column PDF/DOCX tables (exact DEMO-TFT-003 Thyroid layout)
2. Cell-per-line PDF text extraction without explicit colons
3. Pipe-delimited and whitespace-columnar text reports
4. Zero-fabrication guardrails (underscores / empty placeholders never misread)
5. Real PyMuPDF PDF upload + analysis pipeline + backfill for older DB records
"""

import io
import os
import subprocess
import sys
from pathlib import Path

from backend.app.services.demographic_extractor import DemographicExtractor


TFT_TEXT_VERTICAL_CELLS = """HEALVIA
DEMONSTRATION LABORATORY
THYROID FUNCTION TEST (TFT)
Report ID: DEMO-TFT-003   Report Date: 14-Dec-2026
Patient Name
Diya Demo
Age
31 years
Sex
Female
Sample Type
Blood
Collection Date
14-Dec-2026
Report Status
Final
TEST RESULTS
Thyroid Stimulating Hormone (TSH)   2.1   uIU/mL   0.4 - 4.0
Free T4 (FT4)   1.2   ng/dL   0.8 - 1.8
Free T3 (FT3)   3.1   pg/mL   2.3 - 4.2
Authorised Signatory: _______________________
End of Report
"""


def test_tft_tabular_pages_grid_extraction():
    pages = [
        {
            "page_number": 1,
            "text_content": (
                "HEALVIA\nDEMONSTRATION LABORATORY\nTHYROID FUNCTION TEST (TFT)\n"
                "Report ID: DEMO-TFT-003   Report Date: 14-Dec-2026\n"
            ),
            "tables": [
                {
                    "table_index": 1,
                    "headers": ["Patient Name", "Diya Demo", "Age", "31 years"],
                    "data": [
                        ["Patient Name", "Diya Demo", "Age", "31 years"],
                        ["Sex", "Female", "Sample Type", "Blood"],
                        ["Collection Date", "14-Dec-2026", "Report Status", "Final"],
                    ],
                }
            ],
        }
    ]

    demo = DemographicExtractor.extract_demographics(TFT_TEXT_VERTICAL_CELLS, pages=pages)
    assert demo["patient_name"] == "Diya Demo"
    assert demo["patient_age_value"] == "31"
    assert demo["patient_age_unit"] == "Years"
    assert demo["patient_age_at_report"] == "31 Years"
    assert demo["patient_gender"] == "Female"
    assert demo["patient_uhid"] == "DEMO-TFT-003"
    assert demo["sample_collection_date"] == "14-Dec-2026"
    assert demo["report_date"] == "14-Dec-2026"
    assert demo["specimen_type"] == "Blood"
    assert demo["issuing_facility"] == "DEMONSTRATION LABORATORY"
    # Blank signatory line must NOT fabricate a doctor name
    assert demo["referring_doctor"] is None


def test_tft_cell_per_line_pdf_text_without_tables():
    demo = DemographicExtractor.extract_demographics(TFT_TEXT_VERTICAL_CELLS)
    assert demo["patient_name"] == "Diya Demo"
    assert demo["patient_age_value"] == "31"
    assert demo["patient_gender"] == "Female"
    assert demo["patient_uhid"] == "DEMO-TFT-003"
    assert demo["sample_collection_date"] == "14-Dec-2026"
    assert demo["report_date"] == "14-Dec-2026"
    assert demo["specimen_type"] == "Blood"


def test_pipe_and_space_columnar_layouts_with_doctor_and_history():
    report = """
    APEX DIAGNOSTIC CENTRE
    | Patient Name | Karthik Narayanan | Lab ID | LAB-99812 |
    | Age / Gender | 44 Y / Male       | Referred By | Dr. Meera Nair |
    Sample Type     Serum (Fasting)       Collection Date     02-Nov-2026
    Report Date     03-Nov-2026
    Clinical History: Persistent fatigue and weight gain
    """
    demo = DemographicExtractor.extract_demographics(report)
    assert demo["patient_name"] == "Karthik Narayanan"
    assert demo["patient_uhid"] == "LAB-99812"
    assert demo["patient_age_value"] == "44"
    assert demo["patient_gender"] == "Male"
    assert demo["referring_doctor"] == "Dr. Meera Nair"
    assert demo["specimen_type"] == "Serum (Fasting)"
    assert demo["sample_collection_date"] == "02-Nov-2026"
    assert demo["report_date"] == "03-Nov-2026"
    assert demo["clinical_history"] == "Persistent fatigue and weight gain"
    assert "APEX DIAGNOSTIC" in (demo["issuing_facility"] or "")


def test_zero_fabrication_when_metadata_absent():
    minimal = """
    Random Clinical Notes
    Hemoglobin 13.5 g/dL
    Authorised Signatory: _____________________
    """
    demo = DemographicExtractor.extract_demographics(minimal)
    assert demo["patient_name"] is None
    assert demo["patient_age_value"] is None
    assert demo["patient_gender"] is None
    assert demo["patient_uhid"] is None
    assert demo["referring_doctor"] is None
    assert demo["specimen_type"] is None


def test_real_tabular_pdf_upload_and_stale_doc_backfill(tmp_path):
    repo_root = Path(__file__).resolve().parents[2]
    db_file = tmp_path / "dynamic_demo_test.db"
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
            "AUTH_SECRET": "dynamic-demo-test-secret",
        }
    )

    script = r'''
import io
import uuid
from datetime import datetime, timedelta
import fitz
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.db.database import SessionLocal, Base, engine, ensure_schema_migrations
from backend.app.db.models import MedicalDocument, PatientProfile, User, UserSession
from backend.app.services.auth_service import hash_password
from backend.app.api.v1.medical_documents import process_document_pipeline

Base.metadata.create_all(bind=engine)
ensure_schema_migrations()

db = SessionLocal()
try:
    pat_id = f"pat-dyn-{uuid.uuid4().hex[:8]}"
    email = f"{pat_id}@example.com"
    tok = uuid.uuid4().hex + uuid.uuid4().hex
    db.add(User(
        id=pat_id,
        email=email,
        phone=f"+9198{uuid.uuid4().hex[:8]}",
        password_hash=hash_password("SecurePass@2026"),
        role="patient",
        full_name="Diya Demo",
        is_active=True,
        is_verified=True,
    ))
    db.add(PatientProfile(id=pat_id, user_id=pat_id, full_name="Diya Demo", email=email))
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

# Build a genuine PDF with drawn 4-column table grid matching user's TFT report
pdf_doc = fitz.open()
page = pdf_doc.new_page(width=595, height=842)
page.insert_text((240, 50), "HEALVIA", fontsize=16)
page.insert_text((40, 80), "DEMONSTRATION LABORATORY", fontsize=11)
page.insert_text((40, 105), "THYROID FUNCTION TEST (TFT)", fontsize=15)
page.insert_text((40, 130), "Report ID: DEMO-TFT-003   Report Date: 14-Dec-2026", fontsize=10)

# Draw 4-col table grid (x: 40..170..300..430..555, y: 150..225)
rows = [
    ["Patient Name", "Diya Demo", "Age", "31 years"],
    ["Sex", "Female", "Sample Type", "Blood"],
    ["Collection Date", "14-Dec-2026", "Report Status", "Final"],
]
xs = [40, 170, 300, 430, 555]
ys = [150, 175, 200, 225]
for y in ys:
    page.draw_line((xs[0], y), (xs[-1], y))
for x in xs:
    page.draw_line((x, ys[0]), (x, ys[-1]))
for r_idx, r_vals in enumerate(rows):
    for c_idx, val in enumerate(r_vals):
        page.insert_text((xs[c_idx] + 6, ys[r_idx] + 17), val, fontsize=10)

page.insert_text((40, 275), "TEST RESULTS", fontsize=12)
page.insert_text((40, 300), "Thyroid Stimulating Hormone (TSH)   2.1   uIU/mL   0.4 - 4.0", fontsize=10)
page.insert_text((40, 320), "Free T4 (FT4)   1.2   ng/dL   0.8 - 1.8", fontsize=10)
page.insert_text((40, 340), "Free T3 (FT3)   3.1   pg/mL   2.3 - 4.2", fontsize=10)
pdf_bytes = pdf_doc.tobytes()
pdf_doc.close()

headers = {"Authorization": f"Bearer {tok}"}
client = TestClient(app)

up = client.post(
    "/api/v1/medical-documents/upload",
    headers=headers,
    files=[("files", ("tft_demo.pdf", io.BytesIO(pdf_bytes), "application/pdf"))],
    data={"category": "Auto-Detect"},
)
assert up.status_code == 200, up.text
doc_id = up.json()[0]["id"]
process_document_pipeline(doc_id)

det = client.get(f"/api/v1/medical-documents/{doc_id}", headers=headers)
assert det.status_code == 200, det.text
d_json = det.json()
assert d_json["patient_name_in_doc"] == "Diya Demo"
assert d_json["patient_age_value"] == "31"
assert d_json["patient_gender"] == "Female"
assert d_json["patient_uhid"] == "DEMO-TFT-003"
assert d_json["sample_collection_date"] == "14-Dec-2026"
assert d_json["specimen_type"] == "Blood"

ana = client.get(f"/api/v1/medical-documents/{doc_id}/analysis?language=en", headers=headers)
assert ana.status_code == 200, ana.text
sec2 = next(s for s in ana.json()["sections"] if s["section_type"] == "extracted_patient_info")["structured_items"]
assert sec2["patient_name"] == "Diya Demo"
assert sec2["age"] == "31 Years"
assert sec2["sex"] == "Female"
assert sec2["patient_or_report_id"] == "DEMO-TFT-003"
assert sec2["sample_collection_date"] == "14-Dec-2026"
assert sec2["specimen_type"] == "Blood"

# Simulate an older pre-fix cached DB document missing extracted demographics
db2 = SessionLocal()
try:
    row = db2.query(MedicalDocument).filter_by(id=doc_id).first()
    row.patient_name_in_doc = None
    row.patient_age_value = None
    row.patient_gender = None
    row.patient_uhid = None
    row.sample_collection_date = None
    row.specimen_type = None
    row.demographics_json = {}
    db2.commit()
finally:
    db2.close()

ana_backfill = client.get(f"/api/v1/medical-documents/{doc_id}/analysis?language=en", headers=headers)
assert ana_backfill.status_code == 200
sec2_bf = next(s for s in ana_backfill.json()["sections"] if s["section_type"] == "extracted_patient_info")["structured_items"]
assert sec2_bf["patient_name"] == "Diya Demo"
assert sec2_bf["age"] == "31 Years"
assert sec2_bf["sex"] == "Female"
assert sec2_bf["patient_or_report_id"] == "DEMO-TFT-003"
assert sec2_bf["specimen_type"] == "Blood"
print("DYNAMIC_DEMO_PDF_OK")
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
    assert "DYNAMIC_DEMO_PDF_OK" in proc.stdout
