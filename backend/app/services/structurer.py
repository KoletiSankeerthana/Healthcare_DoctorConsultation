"""
Comprehensive Structured Information Extraction Engine (Zero-Fabrication)
Extracts validated laboratory parameters, prescriptions, radiology findings,
and discharge summaries with page-level provenance, exact reference ranges,
and ambiguity flagging — strictly grounded in the uploaded document text.
"""

import re
import uuid
from typing import Dict, Any, List, Optional, Tuple


class MedicalDataStructurer:
    """
    Extracts validated structured laboratory values, prescriptions, radiology findings,
    and discharge summaries from parsed document text and tables, with page-level
    provenance and verification flags. Never invents units or reference ranges.
    """

    # Ordered/canonical biomarker catalog (matching runs longest-key-first to prevent prefix collisions)
    KNOWN_LAB_PARAMETERS = {
        # Complete Blood Count (CBC) & Hematology
        "mean corpuscular hemoglobin concentration": {"canonical": "MCHC", "norm": "mchc"},
        "mean corpuscular hemoglobin": {"canonical": "Mean Corpuscular Hemoglobin (MCH)", "norm": "mch"},
        "mean corpuscular volume": {"canonical": "Mean Corpuscular Volume (MCV)", "norm": "mcv"},
        "red cell distribution width": {"canonical": "Red Cell Distribution Width (RDW)", "norm": "rdw"},
        "packed cell volume": {"canonical": "Packed Cell Volume (PCV / Hematocrit)", "norm": "hematocrit"},
        "total leukocyte count": {"canonical": "Total Leukocyte Count (WBC)", "norm": "wbc"},
        "total wbc count": {"canonical": "Total Leukocyte Count (WBC)", "norm": "wbc"},
        "white blood cell count": {"canonical": "Total Leukocyte Count (WBC)", "norm": "wbc"},
        "white blood cells": {"canonical": "Total Leukocyte Count (WBC)", "norm": "wbc"},
        "red blood cell count": {"canonical": "Red Blood Cell Count (RBC)", "norm": "rbc"},
        "red blood cells": {"canonical": "Red Blood Cell Count (RBC)", "norm": "rbc"},
        "erythrocyte sedimentation rate": {"canonical": "Erythrocyte Sedimentation Rate (ESR)", "norm": "esr"},
        "absolute neutrophil count": {"canonical": "Absolute Neutrophil Count (ANC)", "norm": "anc"},
        "absolute lymphocyte count": {"canonical": "Absolute Lymphocyte Count (ALC)", "norm": "alc"},
        "mean platelet volume": {"canonical": "Mean Platelet Volume (MPV)", "norm": "mpv"},
        "platelet distribution width": {"canonical": "Platelet Distribution Width (PDW)", "norm": "pdw"},
        "platelet count": {"canonical": "Platelet Count", "norm": "platelets"},
        "hemoglobin a1c": {"canonical": "HbA1c (Glycated Hemoglobin)", "norm": "hba1c"},
        "glycated hemoglobin": {"canonical": "HbA1c (Glycated Hemoglobin)", "norm": "hba1c"},
        "hemoglobin": {"canonical": "Hemoglobin", "norm": "hemoglobin"},
        "haemoglobin": {"canonical": "Hemoglobin", "norm": "hemoglobin"},
        "hematocrit": {"canonical": "Hematocrit (PCV)", "norm": "hematocrit"},
        "haematocrit": {"canonical": "Hematocrit (PCV)", "norm": "hematocrit"},
        "neutrophils": {"canonical": "Neutrophils", "norm": "neutrophils"},
        "lymphocytes": {"canonical": "Lymphocytes", "norm": "lymphocytes"},
        "monocytes": {"canonical": "Monocytes", "norm": "monocytes"},
        "eosinophils": {"canonical": "Eosinophils", "norm": "eosinophils"},
        "basophils": {"canonical": "Basophils", "norm": "basophils"},
        "platelets": {"canonical": "Platelet Count", "norm": "platelets"},
        "platelet": {"canonical": "Platelet Count", "norm": "platelets"},
        "rdw-cv": {"canonical": "RDW-CV", "norm": "rdw-cv"},
        "rdw-sd": {"canonical": "RDW-SD", "norm": "rdw-sd"},
        "mchc": {"canonical": "MCHC", "norm": "mchc"},
        "mcv": {"canonical": "Mean Corpuscular Volume (MCV)", "norm": "mcv"},
        "mch": {"canonical": "Mean Corpuscular Hemoglobin (MCH)", "norm": "mch"},
        "rdw": {"canonical": "Red Cell Distribution Width (RDW)", "norm": "rdw"},
        "pcv": {"canonical": "Packed Cell Volume (PCV)", "norm": "hematocrit"},
        "rbc count": {"canonical": "Red Blood Cell Count (RBC)", "norm": "rbc"},
        "rbc": {"canonical": "Red Blood Cell Count (RBC)", "norm": "rbc"},
        "wbc count": {"canonical": "Total Leukocyte Count (WBC)", "norm": "wbc"},
        "wbc": {"canonical": "Total Leukocyte Count (WBC)", "norm": "wbc"},
        "tlc": {"canonical": "Total Leukocyte Count (TLC)", "norm": "wbc"},
        "mpv": {"canonical": "Mean Platelet Volume (MPV)", "norm": "mpv"},
        "pdw": {"canonical": "Platelet Distribution Width (PDW)", "norm": "pdw"},
        "pct": {"canonical": "Plateletcrit (PCT)", "norm": "pct"},
        "esr": {"canonical": "Erythrocyte Sedimentation Rate (ESR)", "norm": "esr"},
        "hb": {"canonical": "Hemoglobin", "norm": "hemoglobin"},

        # Diabetes & Glycemic Panel
        "fasting blood sugar": {"canonical": "Fasting Blood Sugar", "norm": "fasting blood sugar"},
        "fasting plasma glucose": {"canonical": "Fasting Plasma Glucose", "norm": "fasting glucose"},
        "postprandial blood sugar": {"canonical": "Postprandial Blood Sugar", "norm": "postprandial glucose"},
        "postprandial blood glucose": {"canonical": "Postprandial Blood Glucose", "norm": "postprandial glucose"},
        "random blood sugar": {"canonical": "Random Blood Sugar", "norm": "random glucose"},
        "estimated average glucose": {"canonical": "Estimated Average Glucose (eAG)", "norm": "eag"},
        "fasting insulin": {"canonical": "Fasting Insulin", "norm": "fasting insulin"},
        "hba1c": {"canonical": "HbA1c (Glycated Hemoglobin)", "norm": "hba1c"},
        "fbs": {"canonical": "Fasting Blood Sugar (FBS)", "norm": "fasting blood sugar"},
        "ppbs": {"canonical": "Postprandial Blood Sugar (PPBS)", "norm": "postprandial glucose"},
        "rbs": {"canonical": "Random Blood Sugar (RBS)", "norm": "random glucose"},
        "glucose": {"canonical": "Blood Glucose", "norm": "glucose"},

        # Lipid Profile
        "total cholesterol": {"canonical": "Total Cholesterol", "norm": "total cholesterol"},
        "non-hdl cholesterol": {"canonical": "Non-HDL Cholesterol", "norm": "non-hdl cholesterol"},
        "hdl cholesterol": {"canonical": "HDL Cholesterol", "norm": "hdl cholesterol"},
        "ldl cholesterol": {"canonical": "LDL Cholesterol", "norm": "ldl cholesterol"},
        "vldl cholesterol": {"canonical": "VLDL Cholesterol", "norm": "vldl cholesterol"},
        "triglycerides": {"canonical": "Triglycerides", "norm": "triglycerides"},
        "cholesterol / hdl ratio": {"canonical": "Total Cholesterol / HDL Ratio", "norm": "chol/hdl ratio"},
        "ldl / hdl ratio": {"canonical": "LDL / HDL Ratio", "norm": "ldl/hdl ratio"},
        "cholesterol": {"canonical": "Total Cholesterol", "norm": "total cholesterol"},
        "hdl": {"canonical": "HDL Cholesterol", "norm": "hdl cholesterol"},
        "ldl": {"canonical": "LDL Cholesterol", "norm": "ldl cholesterol"},
        "vldl": {"canonical": "VLDL Cholesterol", "norm": "vldl cholesterol"},

        # Thyroid Function
        "thyroid stimulating hormone": {"canonical": "Thyroid Stimulating Hormone (TSH)", "norm": "tsh"},
        "free triiodothyronine": {"canonical": "Free T3", "norm": "free t3"},
        "free thyroxine": {"canonical": "Free T4", "norm": "free t4"},
        "free t3": {"canonical": "Free T3", "norm": "free t3"},
        "free t4": {"canonical": "Free T4", "norm": "free t4"},
        "total t3": {"canonical": "Total T3", "norm": "t3"},
        "total t4": {"canonical": "Total T4", "norm": "t4"},
        "tsh": {"canonical": "Thyroid Stimulating Hormone (TSH)", "norm": "tsh"},
        "ft3": {"canonical": "Free T3", "norm": "free t3"},
        "ft4": {"canonical": "Free T4", "norm": "free t4"},

        # Kidney Function & Electrolytes
        "serum creatinine": {"canonical": "Serum Creatinine", "norm": "creatinine"},
        "blood urea nitrogen": {"canonical": "Blood Urea Nitrogen (BUN)", "norm": "bun"},
        "blood urea": {"canonical": "Blood Urea", "norm": "blood urea"},
        "serum uric acid": {"canonical": "Serum Uric Acid", "norm": "uric acid"},
        "uric acid": {"canonical": "Serum Uric Acid", "norm": "uric acid"},
        "creatinine": {"canonical": "Serum Creatinine", "norm": "creatinine"},
        "egfr": {"canonical": "Estimated GFR (eGFR)", "norm": "egfr"},
        "bun": {"canonical": "Blood Urea Nitrogen (BUN)", "norm": "bun"},
        "urea": {"canonical": "Blood Urea", "norm": "blood urea"},
        "serum sodium": {"canonical": "Serum Sodium", "norm": "sodium"},
        "serum potassium": {"canonical": "Serum Potassium", "norm": "potassium"},
        "serum chloride": {"canonical": "Serum Chloride", "norm": "chloride"},
        "serum calcium": {"canonical": "Serum Calcium", "norm": "calcium"},
        "sodium": {"canonical": "Serum Sodium", "norm": "sodium"},
        "potassium": {"canonical": "Serum Potassium", "norm": "potassium"},
        "chloride": {"canonical": "Serum Chloride", "norm": "chloride"},
        "calcium": {"canonical": "Serum Calcium", "norm": "calcium"},
        "phosphorus": {"canonical": "Serum Phosphorus", "norm": "phosphorus"},
        "magnesium": {"canonical": "Serum Magnesium", "norm": "magnesium"},

        # Liver Function Test (LFT)
        "total bilirubin": {"canonical": "Total Bilirubin", "norm": "bilirubin"},
        "direct bilirubin": {"canonical": "Direct Bilirubin", "norm": "direct bilirubin"},
        "indirect bilirubin": {"canonical": "Indirect Bilirubin", "norm": "indirect bilirubin"},
        "alkaline phosphatase": {"canonical": "Alkaline Phosphatase (ALP)", "norm": "alkaline phosphatase"},
        "gamma glutamyl transferase": {"canonical": "GGT", "norm": "ggt"},
        "total protein": {"canonical": "Total Protein", "norm": "total protein"},
        "serum albumin": {"canonical": "Serum Albumin", "norm": "albumin"},
        "albumin": {"canonical": "Serum Albumin", "norm": "albumin"},
        "globulin": {"canonical": "Serum Globulin", "norm": "globulin"},
        "a/g ratio": {"canonical": "Albumin / Globulin (A/G) Ratio", "norm": "a/g ratio"},
        "bilirubin": {"canonical": "Total Bilirubin", "norm": "bilirubin"},
        "sgot": {"canonical": "SGOT (AST)", "norm": "ast"},
        "sgpt": {"canonical": "SGPT (ALT)", "norm": "alt"},
        "ast": {"canonical": "AST (SGOT)", "norm": "ast"},
        "alt": {"canonical": "ALT (SGPT)", "norm": "alt"},
        "alp": {"canonical": "Alkaline Phosphatase (ALP)", "norm": "alkaline phosphatase"},
        "ggt": {"canonical": "GGT", "norm": "ggt"},

        # Vitamins, Iron & Inflammatory Markers
        "vitamin d (25-oh)": {"canonical": "Vitamin D (25-OH)", "norm": "vitamin d"},
        "25-oh vitamin d": {"canonical": "Vitamin D (25-OH)", "norm": "vitamin d"},
        "vitamin d": {"canonical": "Vitamin D (25-OH)", "norm": "vitamin d"},
        "vitamin b12": {"canonical": "Vitamin B12", "norm": "vitamin b12"},
        "vitamin b-12": {"canonical": "Vitamin B12", "norm": "vitamin b12"},
        "serum ferritin": {"canonical": "Serum Ferritin", "norm": "ferritin"},
        "serum iron": {"canonical": "Serum Iron", "norm": "serum iron"},
        "ferritin": {"canonical": "Serum Ferritin", "norm": "ferritin"},
        "folate": {"canonical": "Serum Folate", "norm": "folate"},
        "tibc": {"canonical": "Total Iron Binding Capacity (TIBC)", "norm": "tibc"},
        "hs-crp": {"canonical": "High-Sensitivity CRP (hs-CRP)", "norm": "crp"},
        "c-reactive protein": {"canonical": "C-Reactive Protein (CRP)", "norm": "crp"},
        "crp": {"canonical": "C-Reactive Protein (CRP)", "norm": "crp"},
        "d-dimer": {"canonical": "D-Dimer", "norm": "d-dimer"},
        "prothrombin time": {"canonical": "Prothrombin Time (PT)", "norm": "pt"},
        "inr": {"canonical": "INR", "norm": "inr"},
        "psa": {"canonical": "Prostate-Specific Antigen (PSA)", "norm": "psa"},
    }

    NON_PARAMETER_PREFIXES = {
        "patient", "name", "age", "sex", "gender", "dob", "date", "reported", "collected",
        "sample", "specimen", "uhid", "mrn", "pid", "registration", "reg", "phone", "mobile",
        "email", "address", "doctor", "ref", "referred", "consultant", "hospital", "clinic",
        "lab", "laboratory", "page", "report", "method", "instrument", "comment", "note",
        "notes", "interpretation", "disclaimer", "signature", "department", "serial", "s.no",
        "sr.no", "id", "test", "parameter", "investigation", "analyte", "result", "observed"
    }

    COMMON_UNIT_REGEX = (
        r"(?:10\^[0-9]+/[a-zA-Zµu]+|mill(?:ion)?/[a-zA-Z0-9µ^]+|lakhs?/[a-zA-Z0-9]+|"
        r"thou/[a-zA-Z0-9µ]+|cells/[a-zA-Z0-9]+|gm?/d[lL]|mg/d[lL]|mcg/d[lL]|ug/d[lL]|"
        r"ng/m[lL]|pg/m[lL]|µIU/m[lL]|uIU/m[lL]|mIU/m[lL]|mIU/[lL]|mEq/[lL]|mmol/[lL]|"
        r"umol/[lL]|mm/hr|mm/1st\s*hr|U/[lL]|IU/[lL]|K/u[lL]|M/u[lL]|/[cC]umm|/u[lL]|"
        r"f[lL]|p[gG]|sec|s|%|Ratio)"
    )

    @classmethod
    def structure_medical_text(
        cls,
        raw_text: str,
        tables: Optional[List[Dict[str, Any]]] = None,
        category: str = "Blood test reports"
    ) -> Dict[str, Any]:
        """Convenience method accepting raw_text and tables directly."""
        return cls.structure_document(
            {
                "raw_text": raw_text,
                "tables": tables or [],
                "pages": [{"page": 1, "page_number": 1, "text": raw_text, "text_content": raw_text}]
            },
            category=category
        )

    @classmethod
    def structure_document(cls, extracted_result: Dict[str, Any], category: str) -> Dict[str, Any]:
        """
        Structures extracted raw text and tables into laboratory results,
        prescriptions, radiology findings, or discharge summaries without fabricating fields.
        """
        raw_text = extracted_result.get("raw_text", "") or ""
        pages = extracted_result.get("pages", [])
        tables = extracted_result.get("tables", [])

        lab_results: List[Dict[str, Any]] = []
        prescription_items: List[Dict[str, Any]] = []
        radiology_data: Optional[Dict[str, Any]] = None
        discharge_data: Optional[Dict[str, Any]] = None
        medical_fields: List[Dict[str, Any]] = []
        uncertain_count = 0

        cat_lower = (category or "").lower()

        # If text is empty / unreadable, return empty structured lists immediately without guessing
        if not raw_text.strip() and not tables:
            return {
                "laboratory_results": [],
                "prescription_items": [],
                "radiology_data": None,
                "discharge_summary_data": None,
                "medical_fields": [],
                "uncertain_fields_count": 1
            }

        # 1. Laboratory extraction (Blood test, Diagnostic, Discharge, or Other)
        if any(k in cat_lower for k in ("blood", "diagnostic", "pathology", "other", "discharge")) or tables:
            lab_results, uncertain_lab = cls._extract_lab_results(raw_text, pages, tables)
            uncertain_count += uncertain_lab

        # 2. Prescription extraction (only for Prescriptions, Discharge summaries, or documents with explicit Rx cues)
        has_rx_markers = bool(re.search(r"\b(?:rx|prescription|tab\.?|tablet|cap\.?|capsule|syp\.?|syrup|inj\.?|once daily|twice daily|bd|tds|hs|dispense)\b", raw_text, re.IGNORECASE))
        if any(k in cat_lower for k in ("prescription", "discharge")) or ("other" in cat_lower and has_rx_markers):
            prescription_items, uncertain_rx = cls._extract_prescriptions(raw_text, pages)
            uncertain_count += uncertain_rx

        # 3. Radiology extraction
        if any(k in cat_lower for k in ("radiology", "mri", "ct", "x-ray", "ultrasound", "imaging", "ecg")):
            radiology_data = cls._extract_radiology_report(raw_text)

        # 4. Discharge summary extraction
        if "discharge" in cat_lower:
            discharge_data = cls._extract_discharge_summary(raw_text)

        # Build normalized medical fields list
        for l in lab_results:
            medical_fields.append({
                "id": str(uuid.uuid4()),
                "field_category": "laboratory",
                "field_name": l["parameter_name"],
                "raw_value": str(l["result_value"]),
                "normalized_value": str(l["numeric_value"]) if l.get("numeric_value") is not None else str(l["result_value"]),
                "unit": l.get("unit"),
                "reference_range": l.get("reference_range"),
                "source_text": l.get("original_text_snippet"),
                "page_number": l.get("page_number", 1),
                "confidence": l.get("confidence", 1.0),
                "requires_verification": l.get("requires_verification", False)
            })

        for p in prescription_items:
            medical_fields.append({
                "id": str(uuid.uuid4()),
                "field_category": "prescription",
                "field_name": p["medication_name"],
                "raw_value": f"{p.get('dosage') or ''} {p.get('frequency') or ''}".strip() or p["medication_name"],
                "normalized_value": p.get("strength"),
                "unit": None,
                "reference_range": None,
                "source_text": p.get("special_instructions"),
                "page_number": p.get("page_number", 1),
                "confidence": p.get("confidence", 1.0),
                "requires_verification": p.get("requires_verification", False)
            })

        return {
            "laboratory_results": lab_results,
            "prescription_items": prescription_items,
            "radiology_data": radiology_data,
            "discharge_summary_data": discharge_data,
            "medical_fields": medical_fields,
            "uncertain_fields_count": uncertain_count
        }

    # -------------------------------------------------------------------------
    # Laboratory Results Extraction (Zero-Fabrication)
    # -------------------------------------------------------------------------
    @classmethod
    def _extract_lab_results(
        cls,
        text: str,
        pages: List[Dict[str, Any]],
        tables: List[Dict[str, Any]]
    ) -> Tuple[List[Dict[str, Any]], int]:
        """
        Extracts verified laboratory parameters with exact observed values, original units,
        and printed reference ranges. Never invents units or reference ranges.
        """
        results: List[Dict[str, Any]] = []
        seen_keys = set()
        uncertain_count = 0

        # Step 1: Extract from structured PDF/DOCX/CSV tables
        for tab in tables:
            grid = tab.get("data", [])
            if not grid:
                continue
            page_num = tab.get("page_number", tab.get("page", 1))
            headers = [str(h or "").strip().lower() for h in (tab.get("headers") or grid[0])]

            # Detect column layout from headers dynamically
            col_param, col_val, col_unit, col_ref, col_flag = cls._detect_table_columns(headers)
            start_row = 1 if len(grid) > 1 and cls._looks_like_header_row(grid[0]) else 0

            for row in grid[start_row:]:
                cells = [str(c or "").strip() for c in row]
                if len(cells) < 2:
                    continue
                param_cand = cells[col_param] if col_param < len(cells) else cells[0]
                val_cand = cells[col_val] if col_val < len(cells) else cells[1]
                unit_cand = cells[col_unit] if (col_unit is not None and col_unit < len(cells)) else None
                ref_cand = cells[col_ref] if (col_ref is not None and col_ref < len(cells)) else None
                flag_cand = cells[col_flag] if (col_flag is not None and col_flag < len(cells)) else None

                if not param_cand or not val_cand or cls._is_non_parameter_label(param_cand):
                    continue

                matched = cls._match_lab_parameter(param_cand)
                parsed_val, num_val, is_uncertain = cls._parse_value(val_cand)

                # Accept either known biomarker OR clearly numeric table row with valid parameter name
                is_valid_dynamic_row = (num_val is not None) and len(param_cand) >= 2 and not param_cand.replace(".", "").isdigit()
                if not matched and not is_valid_dynamic_row:
                    continue

                param_display = matched["canonical"] if matched else cls._clean_param_title(param_cand)
                norm_key = matched["norm"] if matched else param_display.lower()
                if norm_key in seen_keys or parsed_val is None:
                    continue

                seen_keys.add(norm_key)

                # Strictly preserve ONLY printed unit and reference range (never fabricate defaults!)
                unit = cls._clean_optional_field(unit_cand)
                ref_range = cls._clean_optional_field(ref_cand)
                ref_low, ref_high = cls._parse_reference_range(ref_range) if ref_range else (None, None)
                explicit_flag = cls._parse_printed_flag(" ".join(cells))
                flag = cls._compute_abnormality_flag(num_val, ref_low, ref_high, explicit_flag)

                if is_uncertain:
                    uncertain_count += 1

                results.append({
                    "id": f"lab_{uuid.uuid4().hex[:12]}",
                    "parameter_name": param_display,
                    "normalized_name": norm_key,
                    "result_value": parsed_val,
                    "numeric_value": num_val,
                    "unit": unit,
                    "reference_range": ref_range,
                    "ref_low": ref_low,
                    "ref_high": ref_high,
                    "flag": flag,
                    "specimen": None,
                    "page_number": page_num,
                    "original_text_snippet": " | ".join([c for c in cells if c]),
                    "confidence": 0.78 if is_uncertain else 0.98,
                    "requires_verification": is_uncertain,
                    "user_corrected": False
                })

        # Step 2: Line-by-line scanning across pages (sorted longest biomarker key first)
        sorted_keys = sorted(cls.KNOWN_LAB_PARAMETERS.keys(), key=len, reverse=True)
        page_items = pages if pages else [{"page_number": 1, "text": text, "text_content": text}]

        for p in page_items:
            page_num = p.get("page_number", 1)
            p_text = p.get("text_content") or p.get("text") or ""
            lines = p_text.split("\n")

            for line in lines:
                line_str = line.strip()
                if not line_str or len(line_str) < 4:
                    continue
                if cls._is_non_parameter_label(line_str.split(":")[0].split("  ")[0]):
                    # Still allow lines where label isn't metadata
                    first_tok = line_str.split(":")[0].strip().lower()
                    if first_tok in cls.NON_PARAMETER_PREFIXES:
                        continue

                matched_line = False
                for key in sorted_keys:
                    meta = cls.KNOWN_LAB_PARAMETERS[key]
                    if meta["norm"] in seen_keys:
                        continue

                    # Look for parameter key followed by separator/whitespace and numeric value
                    pattern = (
                        rf"(?i)(?:^|\b){re.escape(key)}\b(?:\s*\([^)]*\))?"
                        rf"(?:\s*[:\-–=]\s*|\s{{1,}})"
                        rf"([><~]?\s*\d+(?:,\d{{2,3}})*(?:\.\d+)?\??)"
                        rf"(?:\s+({cls.COMMON_UNIT_REGEX}))?"
                        rf"(?:\s*(.*))?$"
                    )
                    m = re.search(pattern, line_str)
                    if m:
                        val_raw = m.group(1).strip()
                        unit_raw = m.group(2).strip() if m.group(2) else None
                        tail_str = (m.group(3) or "").strip()

                        # Check if tail actually starts with a unit when regex didn't bind it
                        if not unit_raw and tail_str:
                            um = re.match(rf"^({cls.COMMON_UNIT_REGEX})\b\s*(.*)$", tail_str, re.IGNORECASE)
                            if um:
                                unit_raw = um.group(1).strip()
                                tail_str = um.group(2).strip()

                        # Extract printed reference range ONLY if explicitly present in tail_str
                        ref_raw = cls._extract_ref_range_from_tail(tail_str)
                        explicit_flag = cls._parse_printed_flag(tail_str)

                        parsed_val, num_val, is_uncertain = cls._parse_value(val_raw)
                        if parsed_val is not None:
                            seen_keys.add(meta["norm"])
                            ref_low, ref_high = cls._parse_reference_range(ref_raw) if ref_raw else (None, None)
                            flag = cls._compute_abnormality_flag(num_val, ref_low, ref_high, explicit_flag)

                            if is_uncertain:
                                uncertain_count += 1

                            results.append({
                                "id": f"lab_{uuid.uuid4().hex[:12]}",
                                "parameter_name": meta["canonical"],
                                "normalized_name": meta["norm"],
                                "result_value": parsed_val,
                                "numeric_value": num_val,
                                "unit": unit_raw,
                                "reference_range": ref_raw,
                                "ref_low": ref_low,
                                "ref_high": ref_high,
                                "flag": flag,
                                "specimen": None,
                                "page_number": page_num,
                                "original_text_snippet": line_str,
                                "confidence": 0.78 if is_uncertain else 0.95,
                                "requires_verification": is_uncertain,
                                "user_corrected": False
                            })
                            matched_line = True
                            break

                # Step 2b: Generic column-aligned lab line parser for parameters not in KNOWN_LAB_PARAMETERS
                # Matches e.g. "Serum Potassium   4.1   mEq/L   3.5 - 5.1   Normal" or "Lactate Dehydrogenase   195   U/L   125 - 220"
                if not matched_line:
                    gen_m = re.match(
                        rf"^\s*([A-Za-z][A-Za-z0-9\s\-\(\)/]{{2,45}}?)\s{{2,}}"
                        rf"([><~]?\s*\d+(?:,\d{{2,3}})*(?:\.\d+)?\??)"
                        rf"(?:\s+({cls.COMMON_UNIT_REGEX}))?"
                        rf"(?:\s+(.+))?$",
                        line_str
                    )
                    if gen_m:
                        p_name = gen_m.group(1).strip()
                        if cls._is_non_parameter_label(p_name):
                            continue
                        norm_p = p_name.lower()
                        if norm_p in seen_keys:
                            continue
                        val_raw = gen_m.group(2).strip()
                        unit_raw = gen_m.group(3).strip() if gen_m.group(3) else None
                        tail_str = (gen_m.group(4) or "").strip()
                        ref_raw = cls._extract_ref_range_from_tail(tail_str)
                        explicit_flag = cls._parse_printed_flag(tail_str)

                        # Only capture unrecognized lines if there is clear lab structure (unit or reference range or flag)
                        if unit_raw or ref_raw or explicit_flag:
                            parsed_val, num_val, is_uncertain = cls._parse_value(val_raw)
                            if parsed_val is not None:
                                seen_keys.add(norm_p)
                                ref_low, ref_high = cls._parse_reference_range(ref_raw) if ref_raw else (None, None)
                                flag = cls._compute_abnormality_flag(num_val, ref_low, ref_high, explicit_flag)
                                if is_uncertain:
                                    uncertain_count += 1
                                results.append({
                                    "id": f"lab_{uuid.uuid4().hex[:12]}",
                                    "parameter_name": p_name,
                                    "normalized_name": norm_p,
                                    "result_value": parsed_val,
                                    "numeric_value": num_val,
                                    "unit": unit_raw,
                                    "reference_range": ref_raw,
                                    "ref_low": ref_low,
                                    "ref_high": ref_high,
                                    "flag": flag,
                                    "specimen": None,
                                    "page_number": page_num,
                                    "original_text_snippet": line_str,
                                    "confidence": 0.78 if is_uncertain else 0.90,
                                    "requires_verification": is_uncertain,
                                    "user_corrected": False
                                })

        return results, uncertain_count

    # -------------------------------------------------------------------------
    # Prescription & Medication Extraction (Zero Fabrication)
    # -------------------------------------------------------------------------
    @classmethod
    def _extract_prescriptions(
        cls,
        text: str,
        pages: List[Dict[str, Any]]
    ) -> Tuple[List[Dict[str, Any]], int]:
        """
        Extracts prescribed medications, strength, dosage, frequency, and duration ONLY when written.
        Never invents default frequency, duration, or instructions.
        """
        prescriptions: List[Dict[str, Any]] = []
        uncertain_count = 0
        handwriting_ambiguity_markers = ["?", "~", "unclear", "illegible", "[?]", "scribble"]

        # Extract prescribing doctor from header only if explicitly present
        doc_match = re.search(r"(?:^|\n)\s*(Dr\.?\s+[A-Z][A-Za-z\s\.]{2,40})", text)
        doc_name = doc_match.group(1).strip().split("\n")[0] if doc_match else None

        seen_meds = set()
        page_items = pages if pages else [{"page_number": 1, "text": text, "text_content": text}]
        skip_tokens = {"date", "patient", "name", "doctor", "clinic", "hospital", "rx", "age", "sex", "tab", "tablet", "cap", "capsule", "syp", "syrup", "inj", "injection"}

        for p in page_items:
            p_num = p.get("page_number", 1)
            p_text = p.get("text_content") or p.get("text") or ""

            for raw_line in p_text.splitlines():
                line_context = raw_line.strip()
                if len(line_context) < 4:
                    continue

                is_numbered = bool(re.match(r"^\d+[\.\)]\s+", line_context))
                body = re.sub(r"^\d+[\.\)]\s+", "", line_context).strip()

                form_m = re.match(
                    r"^(Tab|Tablet|Cap|Capsule|Syp|Syrup|Inj|Injection|Drops|Oint)\.?\s+(.+)$",
                    body,
                    re.IGNORECASE,
                )
                has_form = form_m is not None
                clean_body = form_m.group(2).strip() if form_m else body

                # Match strength token anywhere in clean_body
                strength_m = re.search(
                    r"\b(\d+(?:,\d+)?(?:\.\d+)?\s*(?:mg|mcg|ml|g|gm|iu|units|%))\b",
                    clean_body,
                    re.IGNORECASE,
                )
                is_ambiguous = any(marker in line_context.lower() for marker in handwriting_ambiguity_markers)
                has_schedule = bool(re.search(r"\b(daily|once|twice|thrice|bedtime|bid|tds|od|prn|sos|dosage|unclear|illegible|scratched)\b", clean_body, re.IGNORECASE))

                if not (has_form or (is_numbered and (strength_m or has_schedule or is_ambiguous))):
                    continue

                strength = strength_m.group(1).strip() if strength_m else None

                # Medication name is everything before strength or schedule/dosage/ambiguity keyword
                if strength_m:
                    med_candidate = clean_body[:strength_m.start()].strip(" -:,.")
                else:
                    stop_m = re.search(
                        r"\b(\d+\s*(?:tab|tablet|cap|capsule)|dosage|unclear|illegible|once|twice|thrice|daily|for\s+\d+|\[)",
                        clean_body,
                        re.IGNORECASE,
                    )
                    med_candidate = clean_body[:stop_m.start()].strip(" -:,.") if stop_m else clean_body.split()[0]

                med_name = med_candidate or clean_body.split()[0]
                full_name = f"{med_name} {strength}".strip() if strength else med_name

                if (
                    len(med_name) < 3
                    or med_name.lower() in skip_tokens
                    or full_name.lower() in seen_meds
                ):
                    continue
                seen_meds.add(full_name.lower())

                # Extract dosage ONLY if explicitly mentioned on this exact line
                dosage = None
                dos_m = re.search(r"\b(\d+(?:/\d+)?\s*(?:tablet|tablets|tab|capsule|capsules|cap|ml|tsp|drop|drops|puff|puffs))\b", clean_body, re.IGNORECASE)
                if dos_m:
                    dosage = dos_m.group(1).strip()
                elif is_ambiguous:
                    dosage = "Unclear – requires verification"

                # Extract frequency ONLY if explicitly written on this exact line
                freq = None
                if re.search(r"\b(once\s*daily|od|1-0-0|0-0-1|once\s*a\s*day)\b", line_context, re.IGNORECASE):
                    freq = "Once daily"
                elif re.search(r"\b(twice\s*daily|bd|bid|1-0-1|twice\s*a\s*day)\b", line_context, re.IGNORECASE):
                    freq = "Twice daily"
                elif re.search(r"\b(thrice\s*daily|tds|tid|1-1-1|three\s*times)\b", line_context, re.IGNORECASE):
                    freq = "Thrice daily"
                elif re.search(r"\b(at\s*night|bedtime|hs|qhs)\b", line_context, re.IGNORECASE):
                    freq = "At bedtime"
                elif re.search(r"\b(once\s*weekly|weekly)\b", line_context, re.IGNORECASE):
                    freq = "Once weekly"
                elif re.search(r"\b(sos|as\s*needed|when\s*required|prn)\b", line_context, re.IGNORECASE):
                    freq = "As needed (SOS)"
                elif is_ambiguous:
                    freq = "Unclear – requires verification"

                # Extract duration ONLY if explicitly written on this exact line
                duration = None
                dur_m = re.search(r"(?:for\s+)?(\d+\s*(?:days?|weeks?|months?))\b", line_context, re.IGNORECASE)
                if dur_m:
                    duration = dur_m.group(1).strip()
                elif is_ambiguous:
                    duration = "Unclear – requires verification"

                # Extract special instructions ONLY if explicitly written on this exact line
                instructions = None
                if re.search(r"\b(before\s*food|empty\s*stomach|ac)\b", line_context, re.IGNORECASE):
                    instructions = "Before food / empty stomach"
                elif re.search(r"\b(after\s*food|with\s*meals?|after\s*meals?|pc)\b", line_context, re.IGNORECASE):
                    instructions = "With / after meals"

                if is_ambiguous:
                    uncertain_count += 1

                prescriptions.append({
                    "id": f"rx_{uuid.uuid4().hex[:12]}",
                    "medication_name": full_name,
                    "generic_name": None,
                    "strength": strength or ("Unclear" if is_ambiguous else "Not specified"),
                    "dosage": dosage or "Not stated in report",
                    "frequency": freq or "Not stated in report",
                    "duration": duration or "Not stated in report",
                    "route": "Oral" if re.search(r"\b(tab|tablet|cap|capsule|syp|syrup)\b", line_context, re.IGNORECASE) else "As written in report",
                    "special_instructions": instructions or f"Source line (Page {p_num}): {line_context}",
                    "prescribing_doctor": doc_name or "Not stated in report",
                    "page_number": p_num,
                    "confidence": 0.65 if is_ambiguous else 0.95,
                    "requires_verification": is_ambiguous,
                    "user_corrected": False
                })

        return prescriptions, uncertain_count

    # -------------------------------------------------------------------------
    # Radiology Report Schema Extraction (Zero Fabrication)
    # -------------------------------------------------------------------------
    @classmethod
    def _extract_radiology_report(cls, text: str) -> Dict[str, Any]:
        """
        Extracts modality, body part, clinical indication, findings, and impression
        strictly preserving the radiologist's exact wording without fabricating missing fields.
        """
        modality = "Not specified in report"
        if re.search(r"\bmri\b|magnetic resonance", text, re.IGNORECASE):
            modality = "MRI (Magnetic Resonance Imaging)"
        elif re.search(r"\bct\b|computed tomography", text, re.IGNORECASE):
            modality = "CT Scan (Computed Tomography)"
        elif re.search(r"x-ray|radiograph", text, re.IGNORECASE):
            modality = "X-Ray (Radiograph)"
        elif re.search(r"ultrasound|ultrasonography|usg", text, re.IGNORECASE):
            modality = "Ultrasonography (USG)"
        elif re.search(r"electrocardiogram|\becg\b|\bekg\b", text, re.IGNORECASE):
            modality = "Electrocardiogram (ECG)"

        body_part = "Not specified in report"
        for part in ["Brain", "Chest", "Abdomen", "Pelvis", "Lumbar Spine", "Cervical Spine", "Thoracic Spine", "Spine", "Knee", "Shoulder", "Neck"]:
            if re.search(rf"\b{re.escape(part)}\b", text, re.IGNORECASE):
                body_part = part
                break

        ind_m = re.search(r"(?:clinical\s*indication|clinical\s*history|history|indication)\s*[:\-]\s*([^\n]+)", text, re.IGNORECASE)
        indication = ind_m.group(1).strip() if ind_m else "Not available in the uploaded report."

        tech_m = re.search(r"(?:technique|protocol)\s*[:\-]\s*([^\n]+)", text, re.IGNORECASE)
        technique = tech_m.group(1).strip() if tech_m else "Not available in the uploaded report."

        find_m = re.search(r"(?:findings|observations)\s*[:\-](.*?)(?:impression|conclusion|opinion|recommendation|$)", text, re.IGNORECASE | re.DOTALL)
        findings = find_m.group(1).strip()[:2000] if find_m and find_m.group(1).strip() else "Not clearly segmented under a Findings heading in the uploaded report."

        imp_m = re.search(r"(?:impression|conclusion|opinion)\s*[:\-](.*?)(?:recommendation|advice|note|signature|$)", text, re.IGNORECASE | re.DOTALL)
        impression = imp_m.group(1).strip()[:1200] if imp_m and imp_m.group(1).strip() else "Not clearly stated under an Impression/Conclusion heading in the uploaded report."

        rec_m = re.search(r"(?:recommendation|recommendations|advice)\s*[:\-]\s*([^\n]+(?:\n[^\n:]+)*)", text, re.IGNORECASE)
        recommendations = rec_m.group(1).strip()[:600] if rec_m and rec_m.group(1).strip() else "Not available in the uploaded report."

        rad_m = re.search(r"(?:reported\s*by|radiologist|dr\.?)\s*[:\-]?\s*(Dr\.?\s+[A-Za-z\.\s]{3,40})", text, re.IGNORECASE)
        radiologist_info = rad_m.group(1).strip() if rad_m else "Not available in the uploaded report."

        return {
            "modality": modality,
            "body_part": body_part,
            "clinical_indication": indication,
            "technique": technique,
            "findings": findings,
            "impression": impression,
            "recommendations": recommendations,
            "radiologist_info": radiologist_info
        }

    # -------------------------------------------------------------------------
    # Discharge Summary Schema Extraction (Zero Fabrication)
    # -------------------------------------------------------------------------
    @classmethod
    def _extract_discharge_summary(cls, text: str) -> Dict[str, Any]:
        """
        Extracts hospital admission/discharge dates, diagnoses, procedures,
        and follow-up instructions strictly as documented in the uploaded summary.
        """
        hospital_name = "Not available in the uploaded report."
        lines = [l.strip() for l in text.split("\n")[:10] if l.strip()]
        for l in lines:
            if re.search(r"(hospital|institute|medical\s*center|clinic)", l, re.IGNORECASE):
                hospital_name = l
                break

        adm_m = re.search(r"(?:date\s*of\s*admission|doa|admission\s*date|admitted\s*on)\s*[:\-]\s*([^\n]+)", text, re.IGNORECASE)
        adm_date = adm_m.group(1).strip() if adm_m else "Not available in the uploaded report."

        dis_m = re.search(r"(?:date\s*of\s*discharge|dod|discharge\s*date|discharged\s*on)\s*[:\-]\s*([^\n]+)", text, re.IGNORECASE)
        dis_date = dis_m.group(1).strip() if dis_m else "Not available in the uploaded report."

        diagnoses: List[str] = []
        diag_m = re.search(r"(?:final\s*diagnosis|admission\s*diagnosis|diagnosis)\s*[:\-](.*?)(?:course\s*in\s*hospital|hospital\s*course|treatment|procedures|medication|discharge\s*advice|$)", text, re.IGNORECASE | re.DOTALL)
        if diag_m:
            diagnoses = [d.strip("•-* \t") for d in diag_m.group(1).strip().split("\n") if len(d.strip()) > 2][:8]
        if not diagnoses:
            diagnoses = ["Not available in the uploaded report."]

        proc_m = re.search(r"(?:procedures?|surgery|surgical\s*notes)\s*[:\-](.*?)(?:course|treatment|medication|discharge\s*advice|$)", text, re.IGNORECASE | re.DOTALL)
        procedures = [p.strip("•-* \t") for p in proc_m.group(1).strip().split("\n") if len(p.strip()) > 2][:6] if proc_m else []

        treat_m = re.search(r"(?:treatment\s*(?:given|administered)|course\s*in\s*hospital|hospital\s*course)\s*[:\-](.*?)(?:discharge\s*(?:advice|instructions|medications)|follow[\s\-]*up|$)", text, re.IGNORECASE | re.DOTALL)
        treatments = [t.strip("•-* \t") for t in treat_m.group(1).strip().split("\n") if len(t.strip()) > 2][:8] if treat_m else []

        inst_m = re.search(r"(?:discharge\s*(?:advice|instructions)|advice\s*on\s*discharge)\s*[:\-](.*?)(?:follow[\s\-]*up|signature|$)", text, re.IGNORECASE | re.DOTALL)
        instructions = [i.strip("•-* \t") for i in inst_m.group(1).strip().split("\n") if len(i.strip()) > 2][:8] if inst_m else []

        fu_m = re.search(r"(?:follow[\s\-]*up\s*(?:advice|instructions|plan)?)\s*[:\-](.*?)(?:signature|$)", text, re.IGNORECASE | re.DOTALL)
        follow_up = [f.strip("•-* \t") for f in fu_m.group(1).strip().split("\n") if len(f.strip()) > 2][:5] if fu_m else []

        return {
            "hospital_name": hospital_name,
            "admission_date": adm_date,
            "discharge_date": dis_date,
            "diagnoses": diagnoses,
            "procedures": procedures,
            "treatments": treatments,
            "discharge_instructions": instructions,
            "follow_up_recommendations": follow_up
        }

    # -------------------------------------------------------------------------
    # Helpers
    # -------------------------------------------------------------------------
    @classmethod
    def _detect_table_columns(cls, headers: List[str]) -> Tuple[int, int, Optional[int], Optional[int], Optional[int]]:
        col_param, col_val, col_unit, col_ref, col_flag = 0, 1, 2, 3, 4
        if len(headers) >= 2:
            for idx, h in enumerate(headers):
                hl = h.lower()
                if any(k in hl for k in ("test", "parameter", "investigation", "analyte", "name")):
                    col_param = idx
                elif any(k in hl for k in ("result", "observed", "value", "finding")):
                    col_val = idx
                elif "unit" in hl:
                    col_unit = idx
                elif any(k in hl for k in ("ref", "range", "normal", "biological", "interval")):
                    col_ref = idx
                elif any(k in hl for k in ("flag", "status", "remark")):
                    col_flag = idx
        return (
            col_param,
            col_val,
            col_unit if len(headers) > col_unit else None,
            col_ref if len(headers) > col_ref else None,
            col_flag if len(headers) > col_flag else None,
        )

    @staticmethod
    def _looks_like_header_row(row: List[Any]) -> bool:
        joined = " ".join(str(c or "").lower() for c in row)
        return any(k in joined for k in ("parameter", "test", "result", "observed", "unit", "reference", "range"))

    @classmethod
    def _is_non_parameter_label(cls, label: str) -> bool:
        clean = re.sub(r"[:\-\s]+$", "", (label or "").strip().lower())
        if not clean or len(clean) < 2:
            return True
        first_word = clean.split()[0] if clean.split() else clean
        return clean in cls.NON_PARAMETER_PREFIXES or first_word in cls.NON_PARAMETER_PREFIXES

    @staticmethod
    def _clean_param_title(text: str) -> str:
        return re.sub(r"\s+", " ", text).strip(" :-\t")

    @staticmethod
    def _clean_optional_field(val: Optional[str]) -> Optional[str]:
        if not val:
            return None
        s = val.strip()
        if not s or s in ("-", "—", "N/A", "na", "None"):
            return None
        return s

    @classmethod
    def _match_lab_parameter(cls, candidate: str) -> Optional[Dict[str, Any]]:
        cand_clean = candidate.lower().strip()
        for key in sorted(cls.KNOWN_LAB_PARAMETERS.keys(), key=len, reverse=True):
            if re.search(rf"\b{re.escape(key)}\b", cand_clean):
                return cls.KNOWN_LAB_PARAMETERS[key]
        return None

    @staticmethod
    def _extract_ref_range_from_tail(tail_str: str) -> Optional[str]:
        if not tail_str:
            return None
        # Check for range patterns like "13.0 - 17.0", "(4.0 - 10.5)", "4,000 - 11,000", "< 200", "Less than 200", "Above 40", "Up to 40"
        patterns = [
            r"\(?\s*(\d+(?:,\d{2,3})*(?:\.\d+)?\s*[\-\–]\s*\d+(?:,\d{2,3})*(?:\.\d+)?)\s*\)?",
            r"(?i)((?:less\s*than|below|under|above|greater\s*than|more\s*than|up\s*to)\s*\d+(?:,\d{2,3})*(?:\.\d+)?)",
            r"([<>≤≥]\s*=?\s*\d+(?:,\d{2,3})*(?:\.\d+)?)",
        ]
        for pat in patterns:
            m = re.search(pat, tail_str)
            if m:
                return m.group(1).strip()
        return None

    @staticmethod
    def _parse_printed_flag(text_chunk: str) -> Optional[str]:
        if not text_chunk:
            return None
        if re.search(r"(?i)(?:\[\s*high\s*\]|\(\s*H\s*\)|\bHIGH\b|\bELEVATED\b)", text_chunk):
            return "high"
        if re.search(r"(?i)(?:\[\s*low\s*\]|\(\s*L\s*\)|\bLOW\b)", text_chunk):
            return "low"
        if re.search(r"(?i)(?:\[\s*abnormal\s*\]|\bABNORMAL\b|\bBORDERLINE\b)", text_chunk):
            return "abnormal"
        if re.search(r"(?i)(?:\[\s*normal\s*\]|\bNORMAL\b)", text_chunk):
            return "normal"
        return None

    @staticmethod
    def _parse_value(val_str: str) -> Tuple[Optional[str], Optional[float], bool]:
        if not val_str:
            return None, None, False

        val_clean = val_str.strip()
        is_uncertain = bool(re.search(r"[\?\~]|unclear|illegible", val_clean, re.IGNORECASE))

        num_match = re.search(r"(\d+(?:,\d{2,3})*(?:\.\d+)?)", val_clean)
        num_val = float(num_match.group(1).replace(",", "")) if num_match else None

        # Strip trailing ? marker from display only via flag, keep original text faithfully
        return val_clean, num_val, is_uncertain

    @staticmethod
    def _parse_reference_range(range_str: Optional[str]) -> Tuple[Optional[float], Optional[float]]:
        if not range_str:
            return None, None

        m_between = re.search(r"(\d+(?:,\d{2,3})*(?:\.\d+)?)\s*[\-\–\to]+\s*(\d+(?:,\d{2,3})*(?:\.\d+)?)", range_str)
        if m_between:
            return (
                float(m_between.group(1).replace(",", "")),
                float(m_between.group(2).replace(",", ""))
            )

        m_less = re.search(
            r"(?:<|≤|up\s*to|less\s*than|below|under|desirable\s*<?|optimal\s*<?)\s*=?\s*(\d+(?:,\d{2,3})*(?:\.\d+)?)",
            range_str,
            re.IGNORECASE
        )
        if m_less:
            return None, float(m_less.group(1).replace(",", ""))

        m_greater = re.search(
            r"(?:>|≥|above|greater\s*than|more\s*than)\s*=?\s*(\d+(?:,\d{2,3})*(?:\.\d+)?)",
            range_str,
            re.IGNORECASE
        )
        if m_greater:
            return float(m_greater.group(1).replace(",", "")), None

        return None, None

    @staticmethod
    def _compute_abnormality_flag(
        numeric_val: Optional[float],
        ref_low: Optional[float],
        ref_high: Optional[float],
        explicit_printed_flag: Optional[str] = None
    ) -> str:
        """
        Determines low/normal/high strictly from the printed reference range or printed flag.
        Never assumes normal/abnormal without reference range evidence.
        """
        if numeric_val is not None and (ref_low is not None or ref_high is not None):
            if ref_low is not None and numeric_val < ref_low:
                return "low"
            if ref_high is not None and numeric_val > ref_high:
                return "high"
            return "normal"
        if explicit_printed_flag:
            return explicit_printed_flag
        return "unspecified"


# Alias for architectural compatibility
MedicalStructurer = MedicalDataStructurer
