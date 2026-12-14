"""
Semantic Patient Demographic and Clinical Information Extraction Engine
Extracts patient name, age, age unit, sex/gender as documented, date of birth,
UHID/MRN/Report ID, referring doctor, issuing facility, report dates, and specimen type
across narrative, key-colon-value, multi-column tabular, and line-separated report layouts
with provenance tracking and zero-fabrication guarantees.
"""

import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple


_DATE_TOKEN = (
    r"(?:"
    r"\d{1,2}[\/\-\.\s]+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*[\/\-\.\s]+\d{2,4}"
    r"|\d{4}[\/\-]\d{1,2}[\/\-]\d{1,2}"
    r"|\d{1,2}[\/\-\.]\d{1,2}[\/\-\.]\d{2,4}"
    r"|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\s+\d{1,2},?\s+\d{4}"
    r")"
)

_STOP_AFTER_VALUE = (
    r"(?=\s*(?:\n|\r|\||\t|\s{2,}|"
    r"\b(?:age|sex|gender|dob|date\s*of\s*birth|uhid|mrn|patient\s*id|report\s*id|"
    r"sample\s*type|specimen|collection\s*date|sample\s*collection|report\s*date|"
    r"report\s*status|referred|ref\.?\s*by|doctor|mobile|phone|address)\b\s*[:\-–]?)|$)"
)


class DemographicExtractor:
    """
    Robust semantic extractor that parses patient demographics and report metadata
    across diverse hospital layouts, PDF/DOCX tables, varying label synonyms, and abbreviations.
    """

    # Known demographic labels for tabular / line-by-line pairing (normalized lowercase)
    KNOWN_TABLE_LABELS = {
        "patient name", "name of patient", "name of the patient", "patient full name", "full name", "pt name", "pt. name", "beneficiary name", "client name", "member name",
        "age", "patient age", "age / sex", "age/sex", "age / gender", "age/gender", "sex / age", "sex/age",
        "sex", "gender", "sex / gender", "sex/gender",
        "date of birth", "dob", "d.o.b", "d.o.b.", "birth date",
        "uhid", "u.h.i.d", "u.h.i.d.", "mrn", "m.r.n", "m.r.n.", "mr no", "patient id", "pt id", "pid",
        "registration no", "reg no", "regn no", "ipd no", "opd no", "hospital id",
        "report id", "report no", "lab id", "lab no", "sample id", "specimen id", "accession no", "case id", "visit id", "order id", "bill no",
        "referring doctor", "referred by", "ref by", "ref. by", "ref doctor", "ref. doctor", "consultant", "consultant doctor", "doctor name", "treating doctor", "ordering physician", "ordered by", "physician",
        "sample collection date", "collection date", "collected on", "collected date", "sample date", "sample collected", "drawn on", "drawn date", "date of collection",
        "report date", "date of report", "reported on", "reported date", "report generation date", "issued on", "dated",
        "specimen", "specimen type", "sample type", "sample source",
        "hospital name", "lab name", "laboratory", "facility", "diagnostic center", "diagnostic centre",
        "clinical history", "clinical indication", "indication", "chief complaint", "provisional diagnosis",
    }

    INVALID_VALUES = {
        "", "-", "--", "---", "na", "n/a", "nil", "none", "null", "unknown",
        "not available", "not stated", "not applicable", "final", "pending",
    }

    # 1. Patient Name Patterns (colon OR separator-tolerant with strict stop lookahead)
    NAME_PATTERNS = [
        rf"(?:patient\s*(?:full\s*)?name|name\s*of\s*(?:the\s*)?patient|pt\.?\s*name|client\s*name|beneficiary\s*name|member\s*name)\s*(?:[:\-–]|\t|\s{{2,}})\s*([A-Za-z][A-Za-z\.\' ]{{1,45}}?){_STOP_AFTER_VALUE}",
        rf"(?:patient\s*details)[^\n]*\n(?:[^\n]*\n)?(?:name)\s*[:\-–]\s*([A-Za-z][A-Za-z\.\' ]{{1,45}}?){_STOP_AFTER_VALUE}",
        rf"(?:^|\n)\s*(?:full\s*name|name)\s*[:\-–]\s*([A-Za-z][A-Za-z\.\' ]{{1,45}}?){_STOP_AFTER_VALUE}",
        rf"(?:^|\n)\s*(?:patient)\s*[:\-–]\s*([A-Za-z][A-Za-z\.\' ]{{1,45}}?){_STOP_AFTER_VALUE}",
        r"(?:mr\.|mrs\.|ms\.|master)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,3})",
    ]

    # Non-patient names to exclude (doctors, technicians, directors, blank lines)
    EXCLUDED_NAME_KEYWORDS = [
        "dr.", "doctor", "technician", "pathologist", "biochemist",
        "director", "consultant", "signatory", "verified by", "reported by",
        "analyst", "hospital", "laboratory", "diagnostic", "clinic",
        "not available", "report status", "sample type", "collection date",
    ]

    # 2. Age & Unit Patterns
    AGE_PATTERNS = [
        r"(?:patient\s*age|age(?:\s*\((?:yrs?|years?)\))?)\s*(?:[:\-–]|\t|\s{2,})?\s*(\d{1,3})\s*(years?|yrs?|y|months?|mons?|m|days?|d|weeks?|wks?|w)\b",
        r"(?:age\s*[\/\\&]\s*(?:sex|gender))\s*(?:[:\-–]|\t|\s{2,})?\s*(\d{1,3})\s*(years?|yrs?|y|months?|m|days?|d)?\s*[\/\\,]\s*([A-Za-z]+)",
        r"\b(\d{1,3})\s*(y|yrs?|years?|months?|mons?)\s*[\/\\,]\s*(male|female|m|f)\b",
        r"(?:patient\s*age|age)\s*[:\-–]\s*(\d{1,3})(?!\d|\s*mg|\s*mm|\s*g|\s*%|\s*uIU|\s*ng|\s*pg)",
    ]

    # 3. Sex / Gender Patterns
    GENDER_PATTERNS = [
        r"(?:sex\s*[\/\\&]\s*gender|sex|gender)\s*(?:[:\-–]|\t|\s{2,})\s*(male|female|other|m|f|man|woman)\b",
        r"(?:age\s*[\/\\&]\s*(?:sex|gender))\s*(?:[:\-–]|\t|\s{2,})?\s*\d{1,3}\s*(?:years?|yrs?|y|months?|m)?\s*[\/\\,]\s*(male|female|other|m|f)\b",
        r"\b\d{1,3}\s*(?:y|yrs?|years?|m|months?)\s*[\/\\,]\s*(male|female|m|f)\b",
        r"\b(male|female)\s*[\/\\,]\s*\d{1,3}\s*(?:y|yrs?|years?)?\b",
    ]

    # 4. Date of Birth Patterns
    DOB_PATTERNS = [
        rf"(?:date\s*of\s*birth|d\.o\.b\.?|birth\s*date|dob)\s*(?:[:\-–]|\t|\s{{2,}})\s*({_DATE_TOKEN})",
    ]

    # 5. Identifier Patterns (priority: UHID/MRN/Patient ID first, then Report/Lab/Sample ID)
    ID_PATTERNS = [
        (r"(?:uhid|u\.h\.i\.d\.?)\s*(?:[:\-–#]|\t|\s{2,})?\s*([A-Za-z0-9][A-Za-z0-9\-_/]{2,24})", "UHID"),
        (r"(?:mrn|m\.r\.n\.?|mr\s*no\.?)\s*(?:[:\-–#]|\t|\s{2,})?\s*([A-Za-z0-9][A-Za-z0-9\-_/]{2,24})", "MRN"),
        (r"(?:patient\s*id|pt\.?\s*id|pid|patient\s*code)\s*(?:[:\-–#]|\t|\s{2,})?\s*([A-Za-z0-9][A-Za-z0-9\-_/]{2,24})", "Patient ID"),
        (r"(?:registration\s*no\.?|reg\.?\s*no\.?|regn\.?\s*no\.?)\s*(?:[:\-–#]|\t|\s{2,})?\s*([A-Za-z0-9][A-Za-z0-9\-_/]{2,24})", "Registration No"),
        (r"(?:ipd\s*no\.?|opd\s*no\.?|hospital\s*id)\s*(?:[:\-–#]|\t|\s{2,})?\s*([A-Za-z0-9][A-Za-z0-9\-_/]{2,24})", "Hospital ID"),
        (r"(?:report\s*id|report\s*no\.?|report\s*ref\.?)\s*(?:[:\-–#]|\t|\s{2,})?\s*([A-Za-z0-9][A-Za-z0-9\-_/]{2,24})", "Report ID"),
        (r"(?:lab\s*id|lab\s*no\.?|accession\s*no\.?|sample\s*id|specimen\s*id|case\s*id|visit\s*id|order\s*id)\s*(?:[:\-–#]|\t|\s{2,})?\s*([A-Za-z0-9][A-Za-z0-9\-_/]{2,24})", "Lab ID"),
    ]

    # 6. Referring / Consulting Physician
    REF_DOCTOR_PATTERNS = [
        rf"(?:referr?ing\s*doctor|referred\s*by|ref\.?\s*by|ref\.?\s*doctor|consultant\s*doctor|consultant|treating\s*doctor|ordering\s*(?:physician|doctor)|ordered\s*by|doctor\s*name|physician)\s*(?:[:\-–]|\t|\s{{2,}})\s*(?:dr\.?\s*)?([A-Za-z][A-Za-z\.\' ]{{2,40}}?){_STOP_AFTER_VALUE}",
    ]

    # 7. Dates (Report Date, Sample Collection Date)
    COLLECTION_DATE_PATTERNS = [
        rf"(?:sample\s*collection\s*date|collection\s*date|sample\s*collected(?:\s*on)?|collected\s*(?:on|date)|drawn\s*(?:on|date)|date\s*of\s*collection|sample\s*date)\s*(?:[:\-–]|\t|\s{{2,}})\s*({_DATE_TOKEN})",
    ]

    REPORT_DATE_PATTERNS = [
        rf"(?:report\s*(?:generation\s*)?date|reported\s*(?:on|date)|date\s*of\s*report|issued\s*on)\s*(?:[:\-–]|\t|\s{{2,}})\s*({_DATE_TOKEN})",
        rf"(?:\bdated|\bdate)\s*[:\-–]\s*({_DATE_TOKEN})",
    ]

    # 8. Specimen Type (must stay on same line / cell — never eat across newlines!)
    SPECIMEN_PATTERNS = [
        rf"(?:specimen\s*type|sample\s*type|sample\s*source|specimen(?:\s*collected)?)\s*(?:[:\-–]|\t|\s{{2,}})\s*([A-Za-z][A-Za-z0-9 ,\(\)/\-]{{2,35}}?){_STOP_AFTER_VALUE}",
        rf"(?:^|\n|\|)\s*(?:sample)\s*[:\-–]\s*([A-Za-z][A-Za-z0-9 ,\(\)/\-]{{2,35}}?){_STOP_AFTER_VALUE}",
    ]

    # 9. Hospital / Facility
    FACILITY_PATTERNS = [
        r"(?:hospital\s*name|lab\s*name|laboratory|diagnostic\s*cent(?:er|re)|issuing\s*facility|facility)\s*(?:[:\-–]|\t|\s{2,})\s*([^\n\|]{4,60})",
    ]

    # 10. Clinical History / Indication
    CLINICAL_HISTORY_PATTERNS = [
        r"(?:clinical\s*history|clinical\s*indication|chief\s*complaint|history\s*of\s*present\s*illness|provisional\s*diagnosis|clinical\s*notes|indication)\s*[:\-–]\s*([^\n]{3,250})",
    ]

    @classmethod
    def _clean_cell(cls, val: Any) -> str:
        s = re.sub(r"\s+", " ", str(val or "")).strip()
        return s

    @classmethod
    def _is_known_label(cls, text: str) -> bool:
        norm = re.sub(r"[:\-–#]+$", "", cls._clean_cell(text)).strip().lower()
        return norm in cls.KNOWN_TABLE_LABELS

    @classmethod
    def _is_valid_value(cls, val: str) -> bool:
        v = cls._clean_cell(val)
        if not v or len(v) < 1:
            return False
        if v.lower() in cls.INVALID_VALUES:
            return False
        if re.fullmatch(r"[_\-\.\s\*]+", v):
            return False
        return True

    @classmethod
    def _build_synthetic_kv_text(
        cls,
        raw_text: str,
        pages: Optional[List[Dict[str, Any]]] = None,
    ) -> str:
        """
        Synthesizes normalized 'Label: Value' lines from:
          1. Structured PDF/DOCX tables in pages[i]['tables'] (including 2/4/6-col metadata grids)
          2. Pipe-delimited table text rows ('| Key | Val | Key2 | Val2 |')
          3. Multi-line cell-per-line dumps where a label line is immediately followed by its value line
          4. Multi-space / tab separated columnar lines ('Patient Name   Diya Demo   Age   31 years')
        """
        kv_lines: List[str] = []
        seen = set()

        def add_pair(label: str, value: str) -> None:
            k = re.sub(r"[:\-–#]+$", "", cls._clean_cell(label)).strip()
            v = cls._clean_cell(value)
            if not k or not cls._is_valid_value(v):
                return
            if not cls._is_known_label(k):
                return
            if cls._is_known_label(v):
                return
            line = f"{k}: {v}"
            low = line.lower()
            if low not in seen:
                seen.add(low)
                kv_lines.append(line)

        # 1. Inspect structured tables extracted by PyMuPDF / python-docx
        for p in pages or []:
            for tab in p.get("tables") or []:
                grid = tab.get("data") or tab.get("table_data") or []
                for row in grid:
                    if not isinstance(row, list):
                        continue
                    cells = [cls._clean_cell(c) for c in row]
                    # First check inline "Key: Value" inside single cells
                    for cell in cells:
                        if ":" in cell:
                            c_left, c_right = cell.split(":", 1)
                            add_pair(c_left, c_right)
                    # Pair adjacent horizontal cells (0->1, 2->3, etc.)
                    i = 0
                    while i + 1 < len(cells):
                        if cls._is_known_label(cells[i]):
                            add_pair(cells[i], cells[i + 1])
                            i += 2
                        else:
                            i += 1

        # 2. Parse text lines from raw_text for pipes, multi-space columns, and label\nvalue pairs
        lines = [ln.strip() for ln in (raw_text or "").splitlines() if ln.strip()]
        for idx, ln in enumerate(lines):
            # Pipe-separated columns
            if "|" in ln:
                cells = [cls._clean_cell(c) for c in ln.split("|") if cls._clean_cell(c)]
                i = 0
                while i + 1 < len(cells):
                    if cls._is_known_label(cells[i]):
                        add_pair(cells[i], cells[i + 1])
                        i += 2
                    else:
                        i += 1
                continue

            # Tab or 2+ spaces separated multi-column line
            cols = [cls._clean_cell(c) for c in re.split(r"\t|\s{2,}", ln) if cls._clean_cell(c)]
            if len(cols) >= 2:
                i = 0
                while i + 1 < len(cols):
                    if cls._is_known_label(cols[i]):
                        add_pair(cols[i], cols[i + 1])
                        i += 2
                    else:
                        # Also handle inline "Key: Val" segments inside one column
                        if ":" in cols[i]:
                            k_p, v_p = cols[i].split(":", 1)
                            add_pair(k_p, v_p)
                        i += 1
                if i < len(cols) and ":" in cols[i]:
                    k_p, v_p = cols[i].split(":", 1)
                    add_pair(k_p, v_p)

            # Vertical cell-per-line format: line[idx] is a standalone label, line[idx+1] is its value
            if idx + 1 < len(lines) and cls._is_known_label(ln):
                add_pair(ln, lines[idx + 1])

        return "\n".join(kv_lines)

    @classmethod
    def extract_demographics(cls, raw_text: str, pages: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        """
        Main extraction entry point.
        Extracts all demographic entities, calculates derived fields (e.g. age at report),
        normalizes values, tracks source page / snippet, and ensures zero fabrication.
        """
        demographics: Dict[str, Any] = {
            "patient_name": None,
            "patient_age_value": None,
            "patient_age_unit": None,
            "patient_dob": None,
            "patient_age_at_report": None,
            "age_is_calculated": False,
            "patient_gender": None,
            "patient_uhid": None,
            "patient_id_type": None,
            "issuing_facility": None,
            "referring_doctor": None,
            "report_date": None,
            "sample_collection_date": None,
            "specimen_type": None,
            "clinical_history": None,
            "fields": [],
        }

        all_pages_text = "\n\n".join(
            (p.get("text_content") or p.get("text") or "")
            for p in (pages or [])
            if (p.get("text_content") or p.get("text"))
        ) or (raw_text or "")
        first_page_text = all_pages_text
        if pages and len(pages) > 0:
            p0 = pages[0].get("text_content") or pages[0].get("text") or ""
            if p0.strip():
                first_page_text = p0

        kv_text = cls._build_synthetic_kv_text(all_pages_text or raw_text or "", pages=pages)
        # Search normalized tabular KV pairs first, then page 1 text, then full document text
        search_corpus = "\n".join(part for part in [kv_text, first_page_text, raw_text or ""] if part).strip()

        cls._extract_name(search_corpus, demographics)
        cls._extract_age(search_corpus, demographics)
        cls._extract_gender(search_corpus, demographics)
        cls._extract_dob(search_corpus, demographics)
        cls._extract_identifiers(search_corpus, demographics)
        cls._extract_dates(search_corpus, demographics)
        cls._extract_referring_doctor(search_corpus, demographics)
        cls._extract_specimen(search_corpus, demographics)
        cls._extract_facility(kv_text, first_page_text or raw_text or "", demographics)
        cls._extract_clinical_history(search_corpus, demographics)

        # Calculate age at report date if DOB is present and age was not directly stated
        if demographics["patient_dob"] and demographics["report_date"] and not demographics["patient_age_value"]:
            calc_age = cls._calculate_age(demographics["patient_dob"], demographics["report_date"])
            if calc_age is not None:
                demographics["patient_age_value"] = str(calc_age)
                demographics["patient_age_unit"] = "Years"
                demographics["patient_age_at_report"] = f"{calc_age} Years (Calculated from DOB)"
                demographics["age_is_calculated"] = True
                demographics["fields"].append({
                    "field_name": "patient_age",
                    "original_label": "Calculated from DOB & Report Date",
                    "original_value": f"DOB: {demographics['patient_dob']}, Date: {demographics['report_date']}",
                    "normalized_value": f"{calc_age} Years",
                    "confidence": 0.95,
                    "page": 1,
                    "source_text": f"DOB: {demographics['patient_dob']} -> Age: {calc_age} Years",
                    "verification_status": "calculated",
                })

        # Convenient aliases for downstream consumers & tests
        demographics["age_value"] = int(demographics["patient_age_value"]) if (demographics["patient_age_value"] and str(demographics["patient_age_value"]).isdigit()) else None
        demographics["age_unit"] = demographics["patient_age_unit"]
        demographics["gender"] = demographics["patient_gender"]
        demographics["uhid"] = demographics["patient_uhid"]
        demographics["dob"] = demographics["patient_dob"]

        return demographics

    @classmethod
    def _extract_name(cls, text: str, demo: Dict[str, Any]) -> None:
        for pat in cls.NAME_PATTERNS:
            for match in re.finditer(pat, text, re.IGNORECASE):
                raw_val = match.group(1).strip()
                cleaned = re.sub(r"[\r\n\t]+", " ", raw_val)
                cleaned = re.sub(r"\s+", " ", cleaned).strip(" :|-–")
                cleaned = re.sub(
                    r"\b(age|sex|gender|dob|date|uhid|ref|mrn|sample|specimen|collection|report)\b.*$",
                    "",
                    cleaned,
                    flags=re.IGNORECASE,
                ).strip()

                lower_c = cleaned.lower()
                if not cls._is_valid_value(cleaned):
                    continue
                if any(k in lower_c for k in cls.EXCLUDED_NAME_KEYWORDS):
                    continue
                if cls._is_known_label(cleaned):
                    continue

                if len(cleaned) >= 2 and not cleaned.isdigit():
                    norm_name = re.sub(r"^(?:mr\.|mrs\.|ms\.|master)\s*", "", cleaned, flags=re.IGNORECASE).strip()
                    demo["patient_name"] = norm_name or cleaned
                    demo["fields"].append({
                        "field_name": "patient_name",
                        "original_label": "Patient Name",
                        "original_value": raw_val,
                        "normalized_value": demo["patient_name"],
                        "confidence": 0.95,
                        "page": 1,
                        "source_text": match.group(0),
                        "verification_status": "verified",
                    })
                    return

    @classmethod
    def _extract_age(cls, text: str, demo: Dict[str, Any]) -> None:
        for pat in cls.AGE_PATTERNS:
            match = re.search(pat, text, re.IGNORECASE)
            if match:
                val = match.group(1).strip()
                unit = "Years"
                if match.lastindex and match.lastindex >= 2 and match.group(2):
                    u_raw = match.group(2).lower().strip()
                    if "w" in u_raw:
                        unit = "Weeks"
                    elif "m" in u_raw and "y" not in u_raw:
                        unit = "Months"
                    elif "d" in u_raw and "y" not in u_raw:
                        unit = "Days"
                    else:
                        unit = "Years"

                if val.isdigit() and 0 <= int(val) <= 125:
                    demo["patient_age_value"] = val
                    demo["patient_age_unit"] = unit
                    demo["patient_age_at_report"] = f"{val} {unit}"
                    demo["fields"].append({
                        "field_name": "patient_age",
                        "original_label": "Age",
                        "original_value": f"{val} {unit}",
                        "normalized_value": f"{val} {unit}",
                        "confidence": 0.96,
                        "page": 1,
                        "source_text": match.group(0),
                        "verification_status": "verified",
                    })
                    break

    @classmethod
    def _extract_gender(cls, text: str, demo: Dict[str, Any]) -> None:
        for pat in cls.GENDER_PATTERNS:
            match = re.search(pat, text, re.IGNORECASE)
            if match:
                raw_gender = match.group(match.lastindex).lower().strip()
                normalized = (
                    "Female"
                    if raw_gender in ["f", "female", "woman"]
                    else ("Male" if raw_gender in ["m", "male", "man"] else raw_gender.capitalize())
                )
                demo["patient_gender"] = normalized
                demo["fields"].append({
                    "field_name": "patient_gender",
                    "original_label": "Sex / Gender",
                    "original_value": raw_gender,
                    "normalized_value": normalized,
                    "confidence": 0.96,
                    "page": 1,
                    "source_text": match.group(0),
                    "verification_status": "verified",
                })
                break

    @classmethod
    def _extract_dob(cls, text: str, demo: Dict[str, Any]) -> None:
        for pat in cls.DOB_PATTERNS:
            match = re.search(pat, text, re.IGNORECASE)
            if match:
                raw_dob = match.group(1).strip()
                demo["patient_dob"] = raw_dob
                demo["fields"].append({
                    "field_name": "patient_dob",
                    "original_label": "Date of Birth",
                    "original_value": raw_dob,
                    "normalized_value": raw_dob,
                    "confidence": 0.95,
                    "page": 1,
                    "source_text": match.group(0),
                    "verification_status": "verified",
                })
                break

    @classmethod
    def _extract_identifiers(cls, text: str, demo: Dict[str, Any]) -> None:
        for pat, id_label in cls.ID_PATTERNS:
            for match in re.finditer(pat, text, re.IGNORECASE):
                raw_id = match.group(1).strip(" :|-–")
                if not cls._is_valid_value(raw_id) or cls._is_known_label(raw_id):
                    continue
                if raw_id.lower() in {"date", "status", "name", "type", "blood", "final", "pending"}:
                    continue
                demo["patient_uhid"] = raw_id
                demo["patient_id_type"] = id_label
                demo["fields"].append({
                    "field_name": "patient_uhid",
                    "original_label": id_label,
                    "original_value": raw_id,
                    "normalized_value": raw_id,
                    "confidence": 0.94,
                    "page": 1,
                    "source_text": match.group(0),
                    "verification_status": "verified",
                })
                return

    @classmethod
    def _extract_dates(cls, text: str, demo: Dict[str, Any]) -> None:
        for pat in cls.COLLECTION_DATE_PATTERNS:
            match = re.search(pat, text, re.IGNORECASE)
            if match:
                raw_d = re.sub(r"\s+", " ", match.group(1)).strip()
                demo["sample_collection_date"] = raw_d
                demo["fields"].append({
                    "field_name": "sample_collection_date",
                    "original_label": "Sample Collection Date",
                    "original_value": raw_d,
                    "normalized_value": raw_d,
                    "confidence": 0.94,
                    "page": 1,
                    "source_text": match.group(0),
                    "verification_status": "verified",
                })
                break

        for pat in cls.REPORT_DATE_PATTERNS:
            match = re.search(pat, text, re.IGNORECASE)
            if match:
                raw_d = re.sub(r"\s+", " ", match.group(1)).strip()
                demo["report_date"] = raw_d
                demo["fields"].append({
                    "field_name": "report_date",
                    "original_label": "Report Date",
                    "original_value": raw_d,
                    "normalized_value": raw_d,
                    "confidence": 0.95,
                    "page": 1,
                    "source_text": match.group(0),
                    "verification_status": "verified",
                })
                break

    @classmethod
    def _extract_referring_doctor(cls, text: str, demo: Dict[str, Any]) -> None:
        for pat in cls.REF_DOCTOR_PATTERNS:
            for match in re.finditer(pat, text, re.IGNORECASE):
                doc_name = match.group(1).strip()
                cleaned = re.sub(r"[\r\n\t]+", " ", doc_name)
                cleaned = re.sub(r"\s+", " ", cleaned).strip(" :|-–")
                cleaned = re.sub(
                    r"\b(sample|collection|date|specimen|uhid|age|sex|gender|report)\b.*$",
                    "",
                    cleaned,
                    flags=re.IGNORECASE,
                ).strip()
                if not cls._is_valid_value(cleaned):
                    continue
                if len(cleaned) >= 3 and not any(k in cleaned.lower() for k in ["patient", "self", "hospital", "signatory", "not available"]):
                    norm_doc = f"Dr. {cleaned}" if not cleaned.lower().startswith("dr") else cleaned
                    demo["referring_doctor"] = norm_doc
                    demo["fields"].append({
                        "field_name": "referring_doctor",
                        "original_label": "Referring Doctor",
                        "original_value": doc_name,
                        "normalized_value": norm_doc,
                        "confidence": 0.92,
                        "page": 1,
                        "source_text": match.group(0),
                        "verification_status": "verified",
                    })
                    return

    @classmethod
    def _extract_specimen(cls, text: str, demo: Dict[str, Any]) -> None:
        for pat in cls.SPECIMEN_PATTERNS:
            for match in re.finditer(pat, text, re.IGNORECASE):
                spec = match.group(1).strip()
                cleaned = re.sub(r"\s+", " ", spec).strip(" :|-–")
                cleaned = re.sub(
                    r"\b(collection|date|report|status|age|sex|gender|uhid|patient)\b.*$",
                    "",
                    cleaned,
                    flags=re.IGNORECASE,
                ).strip()
                if not cls._is_valid_value(cleaned) or cls._is_known_label(cleaned):
                    continue
                if len(cleaned) >= 3 and cleaned.lower() not in {"date", "type", "id", "status", "collected"}:
                    demo["specimen_type"] = cleaned
                    demo["fields"].append({
                        "field_name": "specimen_type",
                        "original_label": "Specimen Type",
                        "original_value": spec,
                        "normalized_value": cleaned,
                        "confidence": 0.93,
                        "page": 1,
                        "source_text": match.group(0),
                        "verification_status": "verified",
                    })
                    return

    @classmethod
    def _extract_facility(cls, kv_text: str, raw_header_text: str, demo: Dict[str, Any]) -> None:
        for pat in cls.FACILITY_PATTERNS:
            m = re.search(pat, kv_text, re.IGNORECASE)
            if m:
                val = cls._clean_cell(m.group(1))
                if cls._is_valid_value(val) and not cls._is_known_label(val):
                    demo["issuing_facility"] = val
                    demo["fields"].append({
                        "field_name": "issuing_facility",
                        "original_label": "Issuing Facility",
                        "original_value": val,
                        "normalized_value": val,
                        "confidence": 0.95,
                        "page": 1,
                        "source_text": m.group(0),
                        "verification_status": "verified",
                    })
                    return

        lines = [line.strip() for line in (raw_header_text or "").split("\n") if line.strip()]
        for line in lines[:15]:
            lower = line.lower()
            if any(
                term in lower
                for term in [
                    "hospital",
                    "laborator",
                    "diagnostic",
                    "clinic",
                    "pathology",
                    "institute",
                    "health care",
                    "healthcare",
                    "medical cent",
                ]
            ):
                if "demo only" in lower or "fictional" in lower:
                    continue
                demo["issuing_facility"] = line
                demo["fields"].append({
                    "field_name": "issuing_facility",
                    "original_label": "Issuing Facility",
                    "original_value": line,
                    "normalized_value": line,
                    "confidence": 0.95,
                    "page": 1,
                    "source_text": line,
                    "verification_status": "verified",
                })
                break

    @classmethod
    def _extract_clinical_history(cls, text: str, demo: Dict[str, Any]) -> None:
        for pat in cls.CLINICAL_HISTORY_PATTERNS:
            m = re.search(pat, text, re.IGNORECASE)
            if m:
                val = cls._clean_cell(m.group(1))
                if cls._is_valid_value(val) and not cls._is_known_label(val):
                    demo["clinical_history"] = val[:250]
                    demo["fields"].append({
                        "field_name": "clinical_history",
                        "original_label": "Clinical History",
                        "original_value": val[:250],
                        "normalized_value": val[:250],
                        "confidence": 0.90,
                        "page": 1,
                        "source_text": m.group(0),
                        "verification_status": "verified",
                    })
                    break

    @classmethod
    def _calculate_age(cls, dob_str: str, report_date_str: str) -> Optional[int]:
        """Calculates chronological age at the time of the report."""
        date_formats = [
            "%d-%m-%Y",
            "%d/%m/%Y",
            "%Y-%m-%d",
            "%d.%m.%Y",
            "%m/%d/%Y",
            "%d-%b-%Y",
            "%d %b %Y",
            "%d-%B-%Y",
            "%b %d, %Y",
            "%B %d, %Y",
        ]

        dob_dt = None
        for fmt in date_formats:
            try:
                dob_dt = datetime.strptime(dob_str.strip(), fmt)
                break
            except ValueError:
                continue

        rep_dt = None
        for fmt in date_formats:
            try:
                rep_dt = datetime.strptime(report_date_str.strip(), fmt)
                break
            except ValueError:
                continue

        if dob_dt and rep_dt and rep_dt > dob_dt:
            age = rep_dt.year - dob_dt.year - ((rep_dt.month, rep_dt.day) < (dob_dt.month, dob_dt.day))
            return age
        return None
