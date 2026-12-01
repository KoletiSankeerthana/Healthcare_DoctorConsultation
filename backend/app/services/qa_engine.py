"""
Dynamic Conversational RAG & Patient Question Answering Engine
Handles intent classification, entity extraction, multi-turn conversational context,
panel/concept explanations, organ system clustering, exact source citations,
and structured, report-grounded medical explanations (zero fabricated data).
"""

from typing import List, Dict, Any, Optional, Tuple
import os
import re

try:
    from backend.app.schemas.document import LaboratoryResultSchema, PrescriptionItemSchema
    from backend.app.services.medical_ontology import MedicalOntology, MEDICAL_ONTOLOGY
    from backend.app.services.structurer import MedicalDataStructurer
except ImportError:
    from app.schemas.document import LaboratoryResultSchema, PrescriptionItemSchema
    from app.services.medical_ontology import MedicalOntology, MEDICAL_ONTOLOGY
    from app.services.structurer import MedicalDataStructurer


PANEL_DEFINITIONS: Dict[str, Dict[str, Any]] = {
    "lipid": {
        "title": "Lipid Profile (Cholesterol & Triglycerides Panel)",
        "organ_system": "Lipid & Cardiovascular",
        "meaning": (
            "A **Lipid Profile** is a blood test panel that measures different types of fats (lipids) "
            "circulating in your bloodstream—specifically Total Cholesterol, LDL ('bad') Cholesterol, "
            "HDL ('good') Cholesterol, Triglycerides, and VLDL. Doctors use it to assess cardiovascular "
            "and metabolic risk factors and track lifestyle or treatment response."
        ),
        "specialties": ["General Physician / Internal Medicine", "Cardiologist (Preventive Cardiology)"],
    },
    "cbc": {
        "title": "Complete Blood Count (CBC / Hemogram)",
        "organ_system": "Hematology / Oxygenation",
        "meaning": (
            "A **Complete Blood Count (CBC)** evaluates the three main cellular components of your blood: "
            "Red Blood Cells & Hemoglobin (oxygen delivery), White Blood Cells / Differential (immune defense), "
            "and Platelets (blood clotting)."
        ),
        "specialties": ["General Physician / Internal Medicine", "Hematologist"],
    },
    "liver": {
        "title": "Liver Function Test (LFT / Hepatic Panel)",
        "organ_system": "Hepatic / Liver",
        "meaning": (
            "A **Liver Function Test (LFT)** measures liver enzymes (ALT/SGPT, AST/SGOT, ALP), "
            "bilirubin, and serum proteins (albumin/globulin) to check liver cell integrity, bile flow, and protein synthesis."
        ),
        "specialties": ["General Physician / Internal Medicine", "Gastroenterologist / Hepatologist"],
    },
    "kidney": {
        "title": "Kidney / Renal Function Test (KFT / RFT)",
        "organ_system": "Renal / Kidney",
        "meaning": (
            "A **Kidney Function Test (KFT/RFT)** checks blood markers filtered by the kidneys—such as "
            "Serum Creatinine, Blood Urea Nitrogen (BUN), Uric Acid, and electrolytes—to evaluate kidney filtration and fluid balance."
        ),
        "specialties": ["General Physician / Internal Medicine", "Nephrologist"],
    },
    "thyroid": {
        "title": "Thyroid Profile (TSH / T3 / T4)",
        "organ_system": "Thyroid & Endocrine",
        "meaning": (
            "A **Thyroid Profile** measures thyroid-regulating hormones (TSH, Free T3, Free T4) "
            "to evaluate metabolic rate, energy balance, and thyroid gland activity."
        ),
        "specialties": ["General Physician", "Endocrinologist"],
    },
    "glucose": {
        "title": "Blood Glucose / Diabetes Panel",
        "organ_system": "Endocrine & Glycemic Control",
        "meaning": (
            "A **Glycemic / Diabetes Panel** measures immediate blood sugar (Fasting/Postprandial Glucose) "
            "and/or average 2–3 month blood glucose control (**HbA1c**) to evaluate carbohydrate metabolism."
        ),
        "specialties": ["General Physician", "Endocrinologist / Diabetologist"],
    },
}


class ConversationalQAEngine:
    """
    Document-grounded Q&A assistant.
    Always checks extracted structured parameters, original notes/impressions,
    and raw document text to deliver structured, accurate answers.
    """

    @classmethod
    def answer_question(
        cls,
        question: str,
        raw_text: str,
        lab_results: List[LaboratoryResultSchema],
        prescriptions: List[PrescriptionItemSchema],
        pages: List[Dict[str, Any]],
        category: str,
        demographics: Optional[Dict[str, Any]] = None,
        conversation_history: Optional[List[Dict[str, str]]] = None,
        facility: Optional[str] = None,
        report_date: Optional[str] = None
    ) -> Dict[str, Any]:
        q_raw = question.strip()
        q_lower = q_raw.lower()
        history = conversation_history or []

        # Normalize lab flags on the fly if any legacy record has 'unspecified' despite a parseable range
        normalized_labs = cls._normalize_lab_flags(lab_results)

        # Resolve anaphoric references ("why is that high?", "is it normal?")
        resolved_context_param = cls._resolve_anaphoric_reference(q_lower, history, normalized_labs)

        # Detect explicit panel/concept explanation request (e.g., "what do u mean by lipid profile")
        panel_key = cls._detect_panel_query(q_lower)

        # Intent & entity detection
        intent = cls._classify_intent(q_lower, resolved_context_param)
        matched_ontology = MedicalOntology.resolve_term(q_lower) or (
            MedicalOntology.resolve_term(resolved_context_param) if resolved_context_param else None
        )
        detected_organ_system = MedicalOntology.detect_organ_system(q_lower)

        citations: List[Dict[str, Any]] = []
        answer = ""
        found_in_doc = True
        suggested_followups: List[str] = []
        recommended_specialties: List[str] = []

        # 1. Explicit Panel / Concept Meaning ("what do u mean by lipid profile", "explain cbc")
        if panel_key and cls._is_concept_explanation_question(q_lower):
            intent = "PANEL_MEANING"
            answer, citations, suggested_followups, found_in_doc = cls._handle_panel_meaning_intent(
                panel_key=panel_key,
                lab_results=normalized_labs,
                raw_text=raw_text,
                category=category,
                pages=pages,
            )

        # 2. Diagnosis / Impression / Conclusion Inquiry ("what is the diagnosis from this report")
        elif intent == "DIAGNOSIS_QUERY":
            answer, citations, suggested_followups, found_in_doc = cls._handle_diagnosis_intent(
                q_raw=q_raw,
                raw_text=raw_text,
                lab_results=normalized_labs,
                prescriptions=prescriptions,
                pages=pages,
                category=category,
                facility=facility,
                report_date=report_date,
            )

        # 3. Overview & General Report Summary
        elif intent in ["REPORT_OVERVIEW", "HEALTH_CONDITION"]:
            answer, citations, suggested_followups = cls._handle_overview_intent(
                category=category,
                facility=facility,
                report_date=report_date,
                demographics=demographics,
                lab_results=normalized_labs,
                prescriptions=prescriptions,
                raw_text=raw_text,
                pages=pages,
            )

        # 4. Key Insights & Takeaways
        elif intent == "KEY_INSIGHTS":
            answer, citations, suggested_followups = cls._handle_insights_intent(
                lab_results=normalized_labs,
                prescriptions=prescriptions,
                category=category,
                raw_text=raw_text,
                pages=pages,
            )

        # 5. Abnormalities & Out-of-Range Check
        elif intent == "ABNORMALITIES_CHECK":
            answer, citations, suggested_followups = cls._handle_abnormalities_intent(
                lab_results=normalized_labs,
                prescriptions=prescriptions,
                pages=pages,
            )

        # 6. Doctor Discussion, Specialist Recommendation & Seriousness Inquiry
        elif intent in ["DOCTOR_DISCUSSION", "SPECIALIST_RECOMMENDATION", "SERIOUSNESS_CHECK"]:
            answer, citations, suggested_followups, recommended_specialties = cls._handle_doctor_intent(
                intent=intent,
                q_lower=q_lower,
                lab_results=normalized_labs,
                prescriptions=prescriptions,
                category=category,
                raw_text=raw_text,
                pages=pages,
            )

        # 7. Specific Parameter Explanation ("total cholesterol", "hemoglobin", etc.)
        elif matched_ontology or resolved_context_param:
            intent = "PARAMETER_INQUIRY"
            param_key = matched_ontology["canonical"].lower() if matched_ontology else (resolved_context_param or "")
            answer, citations, suggested_followups, found_in_doc = cls._handle_parameter_intent(
                param_key=param_key,
                ontology_entry=matched_ontology,
                q_lower=q_lower,
                lab_results=normalized_labs,
                pages=pages,
            )

        # 8. Organ System Query
        elif detected_organ_system:
            intent = "ORGAN_SYSTEM_QUERY"
            answer, citations, suggested_followups, found_in_doc = cls._handle_organ_system_intent(
                organ_system=detected_organ_system,
                lab_results=normalized_labs,
                pages=pages,
            )

        # 9. Demographics Query
        elif intent == "DEMOGRAPHICS":
            answer, citations, suggested_followups = cls._handle_demographics_intent(
                demographics=demographics,
                facility=facility,
                report_date=report_date,
                pages=pages,
            )

        # 10. Medications / Prescriptions
        elif intent == "MEDICATIONS":
            answer, citations, suggested_followups = cls._handle_medications_intent(
                prescriptions=prescriptions,
                pages=pages,
            )

        # 11. Precautions & Next Steps
        elif intent == "PRECAUTIONS":
            answer, citations, suggested_followups = cls._handle_precautions_intent(
                lab_results=normalized_labs,
                category=category,
                raw_text=raw_text,
                pages=pages,
            )

        # 12. Full-Document Retrieval Fallback (strictly honest, structured)
        else:
            answer, citations, suggested_followups, found_in_doc = cls._handle_text_retrieval(
                q_raw=q_raw,
                q_lower=q_lower,
                pages=pages,
                raw_text=raw_text,
                category=category,
                lab_results=normalized_labs,
                prescriptions=prescriptions,
            )

        # Optional LLM polish ONLY if GEMINI_API_KEY is configured cleanly on host
        llm_answer = cls._try_gemini_qa(
            q_raw=q_raw,
            raw_text=raw_text,
            lab_results=normalized_labs,
            prescriptions=prescriptions,
            demographics=demographics,
            category=category,
            history=history,
        )
        if llm_answer:
            answer = llm_answer

        return {
            "question": q_raw,
            "answer": answer,
            "intent": intent,
            "source_citations": citations,
            "confidence": 0.98 if found_in_doc else 0.85,
            "found_in_document": found_in_doc,
            "suggested_followups": suggested_followups[:4],
            "recommended_specialties": recommended_specialties,
        }

    # =========================================================================
    # NORMALIZATION & INTENT DETECTION HELPERS
    # =========================================================================

    @classmethod
    def _normalize_lab_flags(cls, lab_results: List[LaboratoryResultSchema]) -> List[LaboratoryResultSchema]:
        """Re-evaluates flag using enhanced _parse_reference_range if stored flag is 'unspecified'."""
        out: List[LaboratoryResultSchema] = []
        for lab in lab_results:
            flag = (lab.flag or "unspecified").lower()
            if flag == "unspecified" and lab.reference_range and lab.numeric_value is not None:
                r_low, r_high = MedicalDataStructurer._parse_reference_range(lab.reference_range)
                if r_low is not None or r_high is not None:
                    recomputed = MedicalDataStructurer._compute_abnormality_flag(
                        lab.numeric_value, r_low, r_high, None
                    )
                    cloned = lab.model_copy(update={"flag": recomputed, "ref_low": r_low, "ref_high": r_high})
                    out.append(cloned)
                    continue
            out.append(lab)
        return out

    @staticmethod
    def _format_status_label(flag: Optional[str], reference_range: Optional[str]) -> str:
        fl = (flag or "unspecified").lower()
        if fl == "high":
            return "High (Above Reference)"
        if fl == "low":
            return "Low (Below Reference)"
        if fl == "abnormal":
            return "Outside Reference Range"
        if fl == "critical":
            return "Critical — Prompt Review"
        if fl == "normal":
            return "Normal (Within Reference)"
        if reference_range:
            return f"Requires Verification (Ref: {reference_range})"
        return "Reference Range Not Stated"

    @staticmethod
    def _detect_panel_query(q: str) -> Optional[str]:
        if any(k in q for k in ("lipid profile", "lipid panel", "cholesterol profile", "cholesterol test")):
            return "lipid"
        if any(k in q for k in ("cbc", "complete blood count", "hemogram", "blood count")):
            return "cbc"
        if any(k in q for k in ("liver function", "lft", "hepatic panel", "liver profile")):
            return "liver"
        if any(k in q for k in ("kidney function", "kft", "rft", "renal panel", "renal function")):
            return "kidney"
        if any(k in q for k in ("thyroid profile", "thyroid panel", "thyroid function")):
            return "thyroid"
        if any(k in q for k in ("glucose panel", "sugar test", "diabetes profile", "diabetic panel")):
            return "glucose"
        return None

    @staticmethod
    def _is_concept_explanation_question(q: str) -> bool:
        return any(
            p in q
            for p in (
                "what do u mean",
                "what do you mean",
                "what is meant by",
                "what is a ",
                "what is ",
                "meaning of",
                "explain ",
                "define ",
                "tell me about ",
            )
        )

    @classmethod
    def _classify_intent(cls, q: str, resolved_context: Optional[str]) -> str:
        if any(
            p in q
            for p in (
                "diagnosis",
                "diagnose",
                "what condition",
                "what disease",
                "impression",
                "conclusion from this",
                "what is wrong with me",
                "do i have",
            )
        ):
            return "DIAGNOSIS_QUERY"
        if any(
            p in q
            for p in (
                "what is my report about",
                "about my report",
                "explain my report",
                "what does this report show",
                "overall health",
                "health condition",
                "summary of this report",
                "summarize this report",
            )
        ):
            return "REPORT_OVERVIEW"
        if any(p in q for p in ("insight", "takeaway", "what should i understand", "summarize", "key finding", "highlights")):
            return "KEY_INSIGHTS"
        if any(p in q for p in ("abnormal", "outside range", "concerning", "is anything wrong", "out of range", "high or low", "flagged", "elevated")):
            return "ABNORMALITIES_CHECK"
        if any(p in q for p in ("patient name", "whose report", "patient age", "patient sex", "patient gender", "when was this", "date of report", "hospital name", "lab name")):
            return "DEMOGRAPHICS"
        if any(p in q for p in ("medicine", "medication", "prescription", "tablet", "dosage", "drug", "prescribed")):
            return "MEDICATIONS"
        if any(p in q for p in ("is it serious", "dangerous", "should i worry", "worry", "critical", "severe")):
            return "SERIOUSNESS_CHECK"
        if any(p in q for p in ("discuss with my doctor", "questions for doctor", "ask my doctor", "questions to ask")):
            return "DOCTOR_DISCUSSION"
        if any(p in q for p in ("specialist", "which doctor", "who should i see", "who can i consult", "can i consult", "consult a doctor", "see a doctor", "recommend a doctor")):
            return "SPECIALIST_RECOMMENDATION"
        if any(p in q for p in ("precaution", "what should i do", "next step", "lifestyle", "diet", "advice")):
            return "PRECAUTIONS"
        return "GENERAL_QUERY"

    @classmethod
    def _resolve_anaphoric_reference(
        cls,
        q: str,
        history: List[Dict[str, str]],
        lab_results: List[LaboratoryResultSchema]
    ) -> Optional[str]:
        if not history:
            return None
        anaphoric_triggers = ("that", "it", "this value", "the other one", "why is it", "why is that")
        if not any(t in q for t in anaphoric_triggers):
            return None
        for msg in reversed(history):
            text = (msg.get("text") or msg.get("message_text") or "").lower()
            for lab in lab_results:
                if lab.parameter_name.lower() in text or lab.normalized_name.lower() in text:
                    return lab.parameter_name.lower()
        return None

    @staticmethod
    def _extract_written_impressions(raw_text: str) -> List[str]:
        notes: List[str] = []
        if not raw_text:
            return notes
        for line in raw_text.splitlines():
            clean = line.strip()
            if re.match(r"^(?:diagnosis|impression|conclusion|interpretation|clinical\s*note|comments?|note)\s*[:\-–]", clean, re.IGNORECASE):
                if "not a real patient" not in clean.lower() and "all values are fictional" not in clean.lower():
                    notes.append(clean)
        return notes[:6]

    @staticmethod
    def _infer_specialties_for_report(
        abnormal_labs: List[LaboratoryResultSchema],
        all_labs: List[LaboratoryResultSchema],
        prescriptions: List[PrescriptionItemSchema],
        category: str,
        raw_text: str,
    ) -> Tuple[str, str, str]:
        """Returns (primary_specialty, secondary_note, rationale) strictly derived from document evidence."""
        check_labs = abnormal_labs if abnormal_labs else all_labs
        names_joined = " ".join((l.normalized_name or l.parameter_name or "").lower() for l in check_labs)
        raw_lower = (raw_text or "").lower()

        if any(k in names_joined for k in ("cholesterol", "ldl", "hdl", "vldl", "triglyceride")) or "lipid" in raw_lower:
            if abnormal_labs:
                abn = ", ".join(f"{l.parameter_name} ({l.result_value} {l.unit or ''})".strip() for l in abnormal_labs[:3])
                return (
                    "General Physician / Internal Medicine or Cardiologist",
                    "Preventive Cardiology / Internal Medicine",
                    f"Your report shows out-of-range lipid marker(s): **{abn}**. A General Physician or Cardiologist can evaluate your overall cardiovascular risk profile alongside diet, lifestyle, and medical history.",
                )
            return (
                "General Physician / Internal Medicine (or Preventive Cardiologist)",
                "Preventive Cardiology",
                "This report is a Lipid Profile evaluating cholesterol and cardiovascular risk markers. A General Physician can review your results routinely, or a Cardiologist if you have heart-risk factors.",
            )

        if any(k in names_joined for k in ("thyroid", "tsh", "t3", "t4")) or "thyroid" in raw_lower:
            return (
                "General Physician or Endocrinologist",
                "Endocrinology",
                "Because this report evaluates thyroid hormone parameters, an Endocrinologist or General Physician is best suited to interpret hormone balance.",
            )

        if any(k in names_joined for k in ("glucose", "sugar", "hba1c", "fbs", "ppbs")):
            return (
                "General Physician or Endocrinologist / Diabetologist",
                "Diabetology / Endocrinology",
                "Because your report evaluates glycemic (blood sugar / HbA1c) markers, a Diabetologist, Endocrinologist, or General Physician can advise on metabolic targets.",
            )

        if any(k in names_joined for k in ("creatinine", "bun", "urea", "uric")) or "renal" in raw_lower or "kidney" in raw_lower:
            return (
                "General Physician or Nephrologist",
                "Nephrology",
                "Because your report measures kidney filtration markers, a General Physician or Nephrologist is appropriate to assess renal health.",
            )

        if any(k in names_joined for k in ("alt", "ast", "sgpt", "sgot", "bilirubin", "alkaline")) or "liver" in raw_lower:
            return (
                "General Physician or Gastroenterologist / Hepatologist",
                "Hepatology / Gastroenterology",
                "Because your report covers liver function markers, a Gastroenterologist/Hepatologist or General Physician can correlate enzyme and bilirubin levels.",
            )

        if any(k in names_joined for k in ("hemoglobin", "wbc", "rbc", "platelet", "mcv")) or "cbc" in raw_lower or "blood count" in raw_lower:
            if abnormal_labs:
                return (
                    "General Physician / Internal Medicine (or Hematologist)",
                    "Hematology",
                    "For blood count variations outside the reference range, start with a General Physician; persistent blood count abnormalities can be reviewed with a Hematologist.",
                )
            return (
                "General Physician / Internal Medicine",
                "Primary Care",
                "A General Physician / Internal Medicine specialist is best suited to review Complete Blood Count results in context of your symptoms and health history.",
            )

        return (
            "General Physician / Internal Medicine",
            "Primary Care",
            f"A General Physician can review this **{category}** alongside your medical history and recommend any specialist follow-up if required.",
        )

    # =========================================================================
    # STRUCTURED INTENT HANDLERS
    # =========================================================================

    @classmethod
    def _handle_diagnosis_intent(
        cls,
        q_raw: str,
        raw_text: str,
        lab_results: List[LaboratoryResultSchema],
        prescriptions: List[PrescriptionItemSchema],
        pages: List[Dict[str, Any]],
        category: str,
        facility: Optional[str],
        report_date: Optional[str],
    ) -> Tuple[str, List[Dict[str, Any]], List[str], bool]:
        citations: List[Dict[str, Any]] = []
        abnormal_labs = [l for l in lab_results if l.flag in ("low", "high", "abnormal", "critical")]
        normal_labs = [l for l in lab_results if l.flag == "normal"]
        unspecified_labs = [l for l in lab_results if l.flag not in ("low", "high", "abnormal", "critical", "normal")]

        impressions = cls._extract_written_impressions(raw_text)

        panel_note = category
        raw_lower = (raw_text or "").lower()
        if "lipid" in raw_lower:
            panel_note = f"{category} — Lipid Profile"
        elif "complete blood count" in raw_lower or "cbc" in raw_lower:
            panel_note = f"{category} — Complete Blood Count (CBC)"

        sections: List[str] = [
            f"**1. Report Type & Focus**\n• Document Category: **{panel_note}**"
            + (f"\n• Facility: {facility}" if facility else "")
            + (f"\n• Report Date: {report_date}" if report_date else "")
        ]

        if impressions:
            imp_bullets = "\n".join(f"• {line}" for line in impressions)
            sections.append(f"**2. Written Clinical Note / Impression in Report**\n{imp_bullets}")
            citations.append({
                "page_number": 1,
                "section": "Documented Impression",
                "text_snippet": impressions[0][:180]
            })
        else:
            sections.append(
                "**2. Stated Diagnosis in Uploaded Report**\n"
                "• **Not stated in report:** Laboratory test reports provide objective measurements rather than a formal medical diagnosis. "
                "No diagnostic conclusion is printed in this document."
            )

        finding_lines: List[str] = []
        if abnormal_labs:
            for l in abnormal_labs:
                status = cls._format_status_label(l.flag, l.reference_range)
                finding_lines.append(
                    f"• **{l.parameter_name}**: **{l.result_value} {l.unit or ''}** (Ref: {l.reference_range or 'N/A'}) — **{status}**"
                )
                citations.append({
                    "page_number": l.page_number or 1,
                    "section": f"Out-of-Range Parameter: {l.parameter_name}",
                    "text_snippet": f"{l.parameter_name}: {l.result_value} {l.unit or ''} (Ref: {l.reference_range or 'N/A'})"
                })
        elif lab_results:
            finding_lines.append(f"• **No values flagged outside the printed reference ranges** ({len(normal_labs)} normal parameter(s)).")
            if unspecified_labs:
                finding_lines.append(f"• {len(unspecified_labs)} parameter(s) did not list a machine-comparable numeric interval and should be checked directly.")
            citations.append({
                "page_number": 1,
                "section": "Measured Parameters",
                "text_snippet": f"{lab_results[0].parameter_name}: {lab_results[0].result_value} {lab_results[0].unit or ''}"
            })
        elif prescriptions:
            finding_lines.append(f"• Document lists **{len(prescriptions)} medication item(s)** without a written diagnostic label.")

        if finding_lines:
            sections.append("**3. Measured Results Observed in Your Report**\n" + "\n".join(finding_lines))

        sections.append(
            "**4. Clinical Context**\n"
            "• Isolated lab measurements cannot establish a diagnosis on their own. Please share this report with a qualified doctor who can interpret these values alongside your symptoms, age, and overall health history."
        )

        followups = [
            "Which parameters are out of range?",
            "Which doctor can I consult?",
            "What questions should I ask my doctor?",
        ]
        return "\n\n".join(sections), citations, followups, True

    @classmethod
    def _handle_panel_meaning_intent(
        cls,
        panel_key: str,
        lab_results: List[LaboratoryResultSchema],
        raw_text: str,
        category: str,
        pages: List[Dict[str, Any]],
    ) -> Tuple[str, List[Dict[str, Any]], List[str], bool]:
        pdef = PANEL_DEFINITIONS[panel_key]
        citations: List[Dict[str, Any]] = []

        matching_labs: List[LaboratoryResultSchema] = []
        for lab in lab_results:
            ont = MedicalOntology.resolve_term(lab.normalized_name) or MedicalOntology.resolve_term(lab.parameter_name)
            if ont and ont.get("organ_system") == pdef["organ_system"]:
                matching_labs.append(lab)
        if not matching_labs and lab_results and panel_key in (raw_text or "").lower():
            matching_labs = lab_results

        sections: List[str] = [
            f"**1. What Is a {pdef['title']}?**\n{pdef['meaning']}"
        ]

        if matching_labs:
            abn = [l for l in matching_labs if l.flag in ("low", "high", "abnormal", "critical")]
            rows: List[str] = []
            for l in matching_labs:
                status = cls._format_status_label(l.flag, l.reference_range)
                ref_part = f" (Ref: {l.reference_range})" if l.reference_range else ""
                rows.append(
                    f"• **{l.parameter_name}**: **{l.result_value} {l.unit or ''}**{ref_part} — **{status}** *(Page {l.page_number or 1})*"
                )
                citations.append({
                    "page_number": l.page_number or 1,
                    "section": f"{pdef['title']} — {l.parameter_name}",
                    "text_snippet": f"{l.parameter_name}: {l.result_value} {l.unit or ''} ({l.reference_range or 'N/A'})"
                })
            sections.append("**2. Your Measured Parameters From This Report**\n" + "\n".join(rows))

            if abn:
                abn_summary = ", ".join(f"**{l.parameter_name}** ({l.result_value} {l.unit or ''})" for l in abn)
                sections.append(
                    f"**3. Key Takeaway From Your Report**\n"
                    f"• **{len(abn)} marker(s) are outside the printed reference range:** {abn_summary}.\n"
                    f"• Remaining tested markers fall within their reference thresholds. Discuss these findings with a **{pdef['specialties'][0]}**."
                )
            else:
                norm_cnt = sum(1 for l in matching_labs if l.flag == "normal")
                unspec_cnt = len(matching_labs) - norm_cnt
                msg = (
                    f"• All **{norm_cnt}** parameter(s) with numeric thresholds are within their printed reference limits."
                    if unspec_cnt == 0
                    else f"• **{norm_cnt}** parameter(s) are within printed limits; **{unspec_cnt}** require verification against printed reference thresholds."
                )
                sections.append(f"**3. Key Takeaway From Your Report**\n{msg}")
        else:
            sections.append(
                f"**2. Report Check**\n• Specific parameters for **{pdef['title']}** were not found in this uploaded **{category}**."
            )

        return "\n\n".join(sections), citations, [
            "What is the diagnosis from this report?",
            "Which parameters are out of range?",
            "Which doctor can I consult?",
        ], bool(matching_labs)

    @classmethod
    def _handle_overview_intent(
        cls,
        category: str,
        facility: Optional[str],
        report_date: Optional[str],
        demographics: Optional[Dict[str, Any]],
        lab_results: List[LaboratoryResultSchema],
        prescriptions: List[PrescriptionItemSchema],
        raw_text: str,
        pages: List[Dict[str, Any]],
    ) -> Tuple[str, List[Dict[str, Any]], List[str]]:
        citations: List[Dict[str, Any]] = []
        p_name = demographics.get("patient_name") if demographics else None
        p_age = demographics.get("patient_age_at_report") if demographics else None
        fac = facility or "Not stated in report"
        date_str = report_date or "Not stated in report"

        abnormal_labs = [l for l in lab_results if l.flag in ("low", "high", "abnormal", "critical")]
        normal_labs = [l for l in lab_results if l.flag == "normal"]
        unspec_labs = [l for l in lab_results if l.flag not in ("low", "high", "abnormal", "critical", "normal")]

        sections: List[str] = [
            f"**1. Report Overview**\n"
            f"• **Category:** {category}\n"
            f"• **Facility:** {fac}\n"
            f"• **Report Date:** {date_str}"
            + (f"\n• **Patient:** {p_name}" if p_name else "")
            + (f" ({p_age})" if p_age else "")
        ]

        summary_bullets: List[str] = [
            f"• **{len(lab_results)} laboratory parameter(s)** extracted from your uploaded document."
        ]
        if abnormal_labs:
            ab_str = ", ".join(
                f"**{l.parameter_name}** ({l.result_value} {l.unit or ''}, Ref: {l.reference_range or 'N/A'})"
                for l in abnormal_labs[:4]
            )
            summary_bullets.append(f"• **{len(abnormal_labs)} outside reference range:** {ab_str}.")
            for l in abnormal_labs:
                citations.append({
                    "page_number": l.page_number or 1,
                    "section": f"Out-of-Range: {l.parameter_name}",
                    "text_snippet": f"{l.parameter_name}: {l.result_value} {l.unit or ''} (Ref: {l.reference_range or 'N/A'})"
                })
        if normal_labs:
            summary_bullets.append(f"• **{len(normal_labs)} within printed reference limits.**")
        if unspec_labs:
            summary_bullets.append(f"• **{len(unspec_labs)} parameter(s)** did not list a numeric reference threshold.")
        if prescriptions:
            summary_bullets.append(f"• **{len(prescriptions)} prescribed medication(s)** documented.")

        if not citations and lab_results:
            citations.append({
                "page_number": 1,
                "section": "Laboratory Findings",
                "text_snippet": f"{len(lab_results)} parameter(s) extracted ({len(normal_labs)} within range)."
            })

        sections.append("**2. Summary of Findings**\n" + "\n".join(summary_bullets))
        sections.append("**3. Suggested Next Step**\n• Review these findings with a qualified physician for clinical correlation.")

        return "\n\n".join(sections), citations, [
            "Which parameters are out of range?",
            "What is the diagnosis from this report?",
            "Which doctor can I consult?",
            "What questions should I ask my doctor?",
        ]

    @classmethod
    def _handle_insights_intent(
        cls,
        lab_results: List[LaboratoryResultSchema],
        prescriptions: List[PrescriptionItemSchema],
        category: str,
        raw_text: str,
        pages: List[Dict[str, Any]],
    ) -> Tuple[str, List[Dict[str, Any]], List[str]]:
        citations: List[Dict[str, Any]] = []
        abnormal_labs = [l for l in lab_results if l.flag in ("low", "high", "abnormal", "critical")]
        normal_labs = [l for l in lab_results if l.flag == "normal"]

        sections: List[str] = []
        if abnormal_labs:
            abn_lines = []
            for l in abnormal_labs:
                dir_label = "above" if l.flag == "high" else ("below" if l.flag == "low" else "outside")
                abn_lines.append(
                    f"• **{l.parameter_name}: {l.result_value} {l.unit or ''}** (Ref: {l.reference_range or 'N/A'}) — Measured {dir_label} the printed reference range."
                )
                citations.append({
                    "page_number": l.page_number or 1,
                    "section": f"Parameter: {l.parameter_name}",
                    "text_snippet": f"{l.parameter_name}: {l.result_value} {l.unit or ''} (Ref: {l.reference_range or 'N/A'})"
                })
            sections.append("**1. Key Findings Requiring Attention**\n" + "\n".join(abn_lines))
        elif lab_results:
            sections.append(
                f"**1. Overall Range Status**\n• All **{len(normal_labs)}** comparable parameter(s) are within the printed reference limits."
            )
        else:
            sections.append(f"**1. Report Insights**\n• This **{category}** does not contain tabular laboratory biomarkers.")

        if normal_labs:
            sections.append(
                "**2. Parameters Within Reference Range**\n• " + ", ".join(l.parameter_name for l in normal_labs[:6])
            )

        impressions = cls._extract_written_impressions(raw_text)
        if impressions:
            sections.append("**3. Notes Written in Report**\n" + "\n".join(f"• {n}" for n in impressions))

        sections.append(
            "**4. Main Takeaway**\n• Share the full report with your physician so results are interpreted together with your symptoms and medical history."
        )
        return "\n\n".join(sections), citations, [
            "What is the diagnosis from this report?",
            "Which doctor can I consult?",
            "What questions should I ask my doctor?",
        ]

    @classmethod
    def _handle_abnormalities_intent(
        cls,
        lab_results: List[LaboratoryResultSchema],
        prescriptions: List[PrescriptionItemSchema],
        pages: List[Dict[str, Any]],
    ) -> Tuple[str, List[Dict[str, Any]], List[str]]:
        citations: List[Dict[str, Any]] = []
        abnormal_labs = [l for l in lab_results if l.flag in ("low", "high", "abnormal", "critical")]
        normal_labs = [l for l in lab_results if l.flag == "normal"]

        if abnormal_labs:
            lines = [f"**Out-of-Range Findings ({len(abnormal_labs)} of {len(lab_results)} parameters):**\n"]
            for l in abnormal_labs:
                status = cls._format_status_label(l.flag, l.reference_range)
                lines.append(
                    f"• **{l.parameter_name}**: **{l.result_value} {l.unit or ''}** (Ref: {l.reference_range or 'N/A'}) — **{status}**"
                )
                citations.append({
                    "page_number": l.page_number or 1,
                    "section": f"Out-of-Range: {l.parameter_name}",
                    "text_snippet": f"{l.parameter_name} = {l.result_value} {l.unit or ''} (Ref: {l.reference_range or 'N/A'})"
                })
            lines.append(f"\n**Within Range:** {len(normal_labs)} parameter(s) are within printed reference intervals.")
            followups = [
                f"Why is {abnormal_labs[0].parameter_name} {abnormal_labs[0].flag}?",
                "Is it serious?",
                "Which doctor can I consult?",
            ]
            return "\n".join(lines), citations, followups

        if lab_results:
            answer = (
                f"**Good news: None of your comparable parameters are out of range.**\n\n"
                f"• All **{len(normal_labs)}** numeric value(s) checked against printed intervals fall within normal reference bounds."
            )
            citations.append({
                "page_number": 1,
                "section": "Laboratory Results",
                "text_snippet": f"{len(normal_labs)} parameters within reference bounds."
            })
            return answer, citations, ["What is my report about?", "What are the insights from my report?"]

        return (
            "No quantitative laboratory parameters were extracted from this document to check against reference ranges.",
            [],
            ["What is my report about?"],
        )

    @classmethod
    def _handle_organ_system_intent(
        cls,
        organ_system: str,
        lab_results: List[LaboratoryResultSchema],
        pages: List[Dict[str, Any]],
    ) -> Tuple[str, List[Dict[str, Any]], List[str], bool]:
        citations: List[Dict[str, Any]] = []
        matching_labs: List[LaboratoryResultSchema] = []
        for lab in lab_results:
            ont = MedicalOntology.resolve_term(lab.normalized_name) or MedicalOntology.resolve_term(lab.parameter_name)
            if ont and ont["organ_system"] == organ_system:
                matching_labs.append(lab)

        if not matching_labs:
            answer = (
                f"**Not Found in Uploaded Report**\n\n"
                f"• I could not find **{organ_system}** biomarkers in this uploaded report. Please upload the specific test report if completed separately."
            )
            return answer, [], ["What is my report about?", "Which parameters are abnormal?"], False

        abnormal = [l for l in matching_labs if l.flag in ("low", "high", "abnormal", "critical")]
        normal = [l for l in matching_labs if l.flag == "normal"]

        lines = [f"**{organ_system} Parameters Extracted From Your Report:**\n"]
        for l in matching_labs:
            status_text = cls._format_status_label(l.flag, l.reference_range)
            lines.append(
                f"• **{l.parameter_name}**: **{l.result_value} {l.unit or ''}** — **{status_text}** *(Ref: {l.reference_range or 'N/A'}, Page {l.page_number or 1})*"
            )
            citations.append({
                "page_number": l.page_number or 1,
                "section": f"{organ_system} — {l.parameter_name}",
                "text_snippet": f"{l.parameter_name}: {l.result_value} {l.unit or ''} ({l.reference_range or 'N/A'})"
            })

        if abnormal:
            abn_list = ", ".join(f"{l.parameter_name} ({l.result_value} {l.unit or ''})" for l in abnormal)
            lines.append(f"\n**Summary:** **{len(abnormal)}** parameter(s) are outside printed limits (**{abn_list}**), and **{len(normal)}** are normal. Please discuss this with your doctor.")
        elif len(normal) == len(matching_labs):
            lines.append(f"\n**Summary:** All **{len(normal)}** tested parameter(s) for this system fall within printed reference intervals.")
        else:
            lines.append(f"\n**Summary:** **{len(normal)}** parameter(s) are within printed bounds; remaining parameter(s) require manual range verification.")

        return "\n".join(lines), citations, ["Which doctor can I consult?", "What is the diagnosis from this report?"], True

    @classmethod
    def _handle_parameter_intent(
        cls,
        param_key: str,
        ontology_entry: Optional[Dict[str, Any]],
        q_lower: str,
        lab_results: List[LaboratoryResultSchema],
        pages: List[Dict[str, Any]],
    ) -> Tuple[str, List[Dict[str, Any]], List[str], bool]:
        citations: List[Dict[str, Any]] = []
        matched_lab: Optional[LaboratoryResultSchema] = None
        for lab in lab_results:
            if param_key in lab.parameter_name.lower() or param_key in lab.normalized_name.lower():
                matched_lab = lab
                break
            if ontology_entry and any(s in lab.normalized_name.lower() or s in lab.parameter_name.lower() for s in ontology_entry["synonyms"]):
                matched_lab = lab
                break

        if matched_lab:
            status_label = cls._format_status_label(matched_lab.flag, matched_lab.reference_range)
            ref_str = f" (Reference Range: {matched_lab.reference_range})" if matched_lab.reference_range else ""
            parts = [
                f"**Observed Result ({matched_lab.parameter_name}):**",
                f"• **Value:** **{matched_lab.result_value} {matched_lab.unit or ''}**{ref_str} *(Page {matched_lab.page_number or 1})*\n• **Status:** **{status_label}**",
            ]
            if ontology_entry and ontology_entry.get("clinical_significance"):
                parts.append(f"**What It Measures:**\n• {ontology_entry['clinical_significance']}")

            if matched_lab.flag in ("high", "low", "abnormal", "critical"):
                parts.append(
                    "**Next Step:**\n• Because this result falls outside the printed reference threshold, share it with your physician for proper clinical evaluation and tailored guidance."
                )

            citations.append({
                "page_number": matched_lab.page_number or 1,
                "section": f"Parameter: {matched_lab.parameter_name}",
                "text_snippet": f"{matched_lab.parameter_name}: {matched_lab.result_value} {matched_lab.unit or ''} (Ref: {matched_lab.reference_range or 'N/A'}) [{matched_lab.flag}]"
            })
            return "\n\n".join(parts), citations, [
                "Which parameters are out of range?",
                "Which doctor can I consult?",
                "What questions should I ask my doctor?",
            ], True

        param_name = ontology_entry["canonical"] if ontology_entry else param_key.title()
        return (
            f"I could not find a measurement for **{param_name}** in this uploaded report.",
            [],
            ["What is my report about?", "Which parameters are abnormal?"],
            False,
        )

    @classmethod
    def _handle_demographics_intent(
        cls,
        demographics: Optional[Dict[str, Any]],
        facility: Optional[str],
        report_date: Optional[str],
        pages: List[Dict[str, Any]],
    ) -> Tuple[str, List[Dict[str, Any]], List[str]]:
        if not demographics:
            demographics = {}
        na = "Not available in uploaded report"
        p_name = demographics.get("patient_name") or na
        p_age = demographics.get("patient_age_at_report") or (
            f"{demographics.get('patient_age_value')} {demographics.get('patient_age_unit')}"
            if demographics.get("patient_age_value") else na
        )
        p_gender = demographics.get("patient_gender") or na
        p_dob = demographics.get("patient_dob") or na
        p_id = demographics.get("patient_uhid") or na
        fac = facility or demographics.get("issuing_facility") or na
        rep_date = report_date or demographics.get("report_date") or na
        specimen = demographics.get("specimen_type") or na

        lines = [
            "**Extracted Patient & Report Metadata:**\n",
            f"• **Patient Name:** {p_name}",
            f"• **Age:** {p_age}",
            f"• **Sex / Gender:** {p_gender}",
            f"• **Date of Birth:** {p_dob}",
            f"• **Patient Identifier:** {p_id}",
            f"• **Issuing Facility:** {fac}",
            f"• **Report Date:** {rep_date}",
            f"• **Specimen Type:** {specimen}",
        ]
        citations = [{
            "page_number": 1,
            "section": "Header & Demographics",
            "text_snippet": f"Patient: {p_name}, Age/Sex: {p_age}/{p_gender}, Date: {rep_date}"
        }]
        return "\n".join(lines), citations, ["What are the insights from my report?", "Which parameters are abnormal?"]

    @classmethod
    def _handle_medications_intent(
        cls,
        prescriptions: List[PrescriptionItemSchema],
        pages: List[Dict[str, Any]],
    ) -> Tuple[str, List[Dict[str, Any]], List[str]]:
        citations: List[Dict[str, Any]] = []
        if prescriptions:
            lines = [f"**Prescribed Medications Found in Document ({len(prescriptions)}):**\n"]
            for p in prescriptions:
                unclear_tag = " *(Requires pharmacy/doctor verification)*" if p.requires_verification else ""
                lines.append(
                    f"• **{p.medication_name}** — Dosage: {p.dosage or 'Not stated'} | Frequency: {p.frequency or 'Not stated'} | Duration: {p.duration or 'Not stated'}{unclear_tag}"
                )
                citations.append({
                    "page_number": p.page_number or 1,
                    "section": "Prescription Entry",
                    "text_snippet": f"{p.medication_name}: {p.dosage or ''} {p.frequency or ''}"
                })
            lines.append("\n*Follow only the exact dosing instructions prescribed by your clinician or verified by your pharmacist.*")
            return "\n".join(lines), citations, ["What precautions should I take?", "Which doctor can I consult?"]

        return (
            "No prescription medications or drug orders were found in this uploaded report.",
            [],
            ["What is my report about?", "Which parameters are abnormal?"],
        )

    @classmethod
    def _handle_doctor_intent(
        cls,
        intent: str,
        q_lower: str,
        lab_results: List[LaboratoryResultSchema],
        prescriptions: List[PrescriptionItemSchema],
        category: str,
        raw_text: str,
        pages: List[Dict[str, Any]],
    ) -> Tuple[str, List[Dict[str, Any]], List[str], List[str]]:
        citations: List[Dict[str, Any]] = []
        abnormal_labs = [l for l in lab_results if l.flag in ("low", "high", "abnormal", "critical")]
        primary_spec, secondary_spec, rationale = cls._infer_specialties_for_report(
            abnormal_labs=abnormal_labs,
            all_labs=lab_results,
            prescriptions=prescriptions,
            category=category,
            raw_text=raw_text,
        )

        # Seriousness / worry question grounded strictly in ACTUAL results
        if intent == "SERIOUSNESS_CHECK":
            if abnormal_labs:
                ab_list = "\n".join(
                    f"• **{l.parameter_name}**: **{l.result_value} {l.unit or ''}** (Ref: {l.reference_range or 'N/A'}) — **{cls._format_status_label(l.flag, l.reference_range)}**"
                    for l in abnormal_labs
                )
                answer = (
                    f"**Assessment Grounded in Your Report**\n\n"
                    f"**1. Out-of-Range Findings:**\n{ab_list}\n\n"
                    f"**2. What This Means:**\n• Isolated lab elevations or reductions require clinical interpretation alongside your symptoms, risk factors, and prior tests before determining severity.\n\n"
                    f"**3. Recommended Action:**\n• Schedule a routine consultation with a **{primary_spec}** to review these numbers. Seek urgent medical care only if you experience severe symptoms."
                )
                citations.append({
                    "page_number": abnormal_labs[0].page_number or 1,
                    "section": "Flagged Result Review",
                    "text_snippet": f"{abnormal_labs[0].parameter_name}: {abnormal_labs[0].result_value} {abnormal_labs[0].unit or ''} ({abnormal_labs[0].reference_range or 'N/A'})"
                })
            else:
                answer = (
                    "**Assessment Grounded in Your Report**\n\n"
                    "• All comparable laboratory measurements in this report are within their printed reference limits.\n"
                    "• Share the report at your next routine check-up with a General Physician if you are experiencing any ongoing physical symptoms."
                )
            return answer, citations, ["Which doctor can I consult?", "What questions should I ask my doctor?"], [primary_spec]

        # Questions to ask doctor grounded strictly in ACTUAL results
        if intent == "DOCTOR_DISCUSSION":
            q_list: List[str] = []
            for l in abnormal_labs[:3]:
                q_list.append(
                    f"My **{l.parameter_name}** is **{l.result_value} {l.unit or ''}** (reference: {l.reference_range or 'not stated'}). Should we address this with lifestyle changes or follow-up testing?"
                )
            if not q_list and lab_results:
                q_list.append("All printed values appear within reference intervals — do my personal health factors require different target goals?")
            q_list.append("Based on these results and my medical history, when should I repeat this panel?")
            q_list.append("Are there specific dietary or preventive habits you recommend?")

            formatted_qs = "\n".join(f"{i + 1}. *{qt}*" for i, qt in enumerate(q_list))
            answer = f"**Recommended Questions to Ask Your Doctor**\n\n{formatted_qs}"
            citations.append({
                "page_number": 1,
                "section": "Doctor Consultation Guide",
                "text_snippet": f"Tailored to {len(abnormal_labs)} out-of-range finding(s) in this report."
            })
            return answer, citations, ["Which doctor can I consult?", "What precautions should I take?"], [primary_spec]

        # Specialist Recommendation
        findings_note = (
            f"Based on **{len(abnormal_labs)}** out-of-range finding(s) in your report"
            if abnormal_labs
            else f"Based on your uploaded **{category}** ({len(lab_results)} parameter(s) evaluated)"
        )
        answer = (
            f"**Recommended Specialist to Consult**\n\n"
            f"• **Primary Recommendation:** **{primary_spec}**\n"
            f"• **Why ({findings_note}):** {rationale}\n\n"
            f"**Preparing for Your Visit**\n"
            f"• Open the **Recommended Doctors** tab above to browse verified specialists and book an online or in-person consultation."
        )
        citations.append({
            "page_number": 1,
            "section": "Specialist Navigation",
            "text_snippet": f"{primary_spec} recommended ({findings_note})."
        })
        return answer, citations, ["What questions should I ask my doctor?", "What is the diagnosis from this report?"], [primary_spec]

    @classmethod
    def _handle_precautions_intent(
        cls,
        lab_results: List[LaboratoryResultSchema],
        category: str,
        raw_text: str,
        pages: List[Dict[str, Any]],
    ) -> Tuple[str, List[Dict[str, Any]], List[str]]:
        abnormal_labs = [l for l in lab_results if l.flag in ("low", "high", "abnormal", "critical")]
        guidance = ["**Informational Precautions & Next Steps (Not a Prescription):**\n"]
        if abnormal_labs:
            params = ", ".join(l.parameter_name for l in abnormal_labs[:4])
            guidance.append(f"• **Follow Up on Out-of-Range Values:** Share your results for **{params}** with your doctor to review target goals.")
        guidance.extend([
            "• **Do Not Self-Medicate:** Never start, stop, or alter any medication without physician direction.",
            "• **Balanced Nutrition & Routine Habits:** Maintain steady hydration and discuss tailored dietary habits (e.g., fiber/saturated fat balance for lipid panels) with your clinician.",
            "• **Keep Prior Reports Handy:** Bring past results so your physician can evaluate trends over time.",
            "• **Urgent Warning Signs:** Seek immediate medical evaluation for chest pain, breathing difficulty, fainting, or acute severe symptoms.",
        ])
        citations = [{
            "page_number": 1,
            "section": "Informational Guidance",
            "text_snippet": "Informational guidance tailored to extracted report parameters."
        }]
        return "\n".join(guidance), citations, ["Which doctor can I consult?", "What questions should I ask my doctor?"]

    @classmethod
    def _handle_text_retrieval(
        cls,
        q_raw: str,
        q_lower: str,
        pages: List[Dict[str, Any]],
        raw_text: str,
        category: str,
        lab_results: List[LaboratoryResultSchema],
        prescriptions: List[PrescriptionItemSchema],
    ) -> Tuple[str, List[Dict[str, Any]], List[str], bool]:
        stop_words = {"what", "where", "which", "does", "this", "mean", "tell", "about", "your", "have", "with", "from", "that", "report"}
        tokens = [w for w in re.findall(r"\w+", q_lower) if len(w) > 2 and w not in stop_words]

        best_score = 0
        best_page = 1
        best_lines: List[str] = []

        for p in pages:
            p_num = p.get("page_number", 1)
            text = p.get("text_content") or p.get("text") or ""
            for line in text.split("\n"):
                line_clean = line.strip()
                if len(line_clean) < 6:
                    continue
                score = sum(1 for t in tokens if t in line_clean.lower())
                if score > best_score:
                    best_score = score
                    best_page = p_num
                    best_lines = [line_clean]
                elif score == best_score and score >= 1 and len(best_lines) < 3 and p_num == best_page:
                    best_lines.append(line_clean)

        if best_score >= 1 and best_lines:
            quoted = "\n".join(f"• Page {best_page}: \"{ln}\"" for ln in best_lines)
            answer = (
                f"**Relevant Excerpt From Your Uploaded Document:**\n\n"
                f"{quoted}\n\n"
                f"**Summary:** Review these documented entries with your physician for full clinical interpretation."
            )
            citations = [{
                "page_number": best_page,
                "section": f"Document Page {best_page}",
                "text_snippet": best_lines[0][:180]
            }]
            return answer, citations, ["What are the insights from my report?", "Which parameters are abnormal?"], True

        return (
            f"**Information Not Found in Uploaded Document**\n\n"
            f"• Information matching \"{q_raw}\" was not found or evaluated in this uploaded **{category}**.\n"
            f"• If you have another diagnostic report or prescription covering this topic, please upload that file to analyze it.",
            [],
            ["What is my report about?", "Which parameters are abnormal?"],
            False,
        )

    @classmethod
    def _try_gemini_qa(
        cls,
        q_raw: str,
        raw_text: str,
        lab_results: List[LaboratoryResultSchema],
        prescriptions: List[PrescriptionItemSchema],
        demographics: Optional[Dict[str, Any]],
        category: str,
        history: List[Dict[str, str]],
    ) -> Optional[str]:
        api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
        if not api_key or not raw_text.strip():
            return None
        try:
            import google.generativeai as genai
            genai.configure(api_key=api_key)
            model = genai.GenerativeModel("gemini-2.0-flash")

            structured_facts = {
                "category": category,
                "demographics": demographics or {},
                "laboratory_results": [
                    {
                        "parameter": r.parameter_name,
                        "value": r.result_value,
                        "unit": r.unit,
                        "reference_range": r.reference_range,
                        "status": r.flag,
                        "page": r.page_number,
                    }
                    for r in lab_results
                ],
                "prescriptions": [
                    {
                        "medication": p.medication_name,
                        "dosage": p.dosage,
                        "frequency": p.frequency,
                        "duration": p.duration,
                    }
                    for p in prescriptions
                ],
            }

            prompt = (
                "You are Healvia Medical Assistant. Answer the patient's question strictly using ONLY the uploaded medical document text and extracted JSON below.\n"
                "Rules:\n"
                "- Never invent numbers, ranges, patient details, diagnoses, or medications.\n"
                "- If a diagnosis is not written in the document, explicitly say 'No formal diagnosis is stated in the uploaded report' and summarize observed out-of-range/normal markers instead.\n"
                "- Answer in clean structured markdown headings (**1. ...**, **2. ...**) and bullet points (• ...).\n"
                "- Never prescribe or advise changing medications.\n\n"
                f"Extracted Data:\n{structured_facts}\n\n"
                f"Raw Document Text:\n{raw_text[:8000]}\n\n"
                f"Patient Question: {q_raw}"
            )
            resp = model.generate_content(prompt)
            text = getattr(resp, "text", None)
            return text.strip() if text and text.strip() else None
        except Exception:
            return None
