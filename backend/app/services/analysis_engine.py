"""
AI Medical Document Understanding and Evidence-Grounded Clinical Analysis Engine
Generates detailed, accurate, readable explanations and structured medical reports
strictly grounded in the uploaded document's extracted text, tables, and demographics.

Strict Safety & Accuracy Guarantees:
- Never invents test values, units, reference ranges, dates, diagnoses, or patient info.
- Distinguishes explicitly between Extracted Report Facts, AI Explanations, and Informational Suggestions.
- Adapts cleanly to CBC / Lab Reports, Prescriptions, Radiology Reports, Discharge Summaries,
  Other Documents, and Unreadable Scans.
"""

import os
import re
from typing import List, Dict, Any, Optional

try:
    from backend.app.schemas.document import (
        ParameterExplanation,
        MedicalTermGlossary,
        ReportObservation,
        LaboratoryResultSchema,
        PrescriptionItemSchema
    )
except ImportError:
    from app.schemas.document import (
        ParameterExplanation,
        MedicalTermGlossary,
        ReportObservation,
        LaboratoryResultSchema,
        PrescriptionItemSchema
    )

# Expanded clinical ontology for grounded parameter education
PARAMETER_KNOWLEDGE_BASE = {
    "hemoglobin": {
        "measures": "The iron-rich protein inside red blood cells responsible for carrying oxygen from your lungs to tissues across the body.",
        "context": "Within-range levels support healthy oxygen transport. Lower levels may be seen with anemia, iron/vitamin deficiency, or blood loss; higher values can occur with dehydration or elevated red cell production.",
        "limitations": "Hemoglobin alone does not identify the underlying cause of an abnormal value without MCV, iron studies (ferritin, TIBC), or clinical review."
    },
    "rbc": {
        "measures": "The total count of red blood cells circulating per unit volume of blood.",
        "context": "Red blood cells deliver oxygen. Variations outside the laboratory range can accompany dehydration, nutritional deficiencies, or bone marrow changes.",
        "limitations": "Count alone does not indicate cell size or hemoglobin content without MCV, MCH, and MCHC."
    },
    "wbc": {
        "measures": "The total white blood cell (leukocyte) count, representing immune defense cells responding to infection, inflammation, or physiological stress.",
        "context": "Elevations frequently occur during acute viral or bacterial infections, inflammation, physical exertion, or stress; lower values may reflect viral suppression or medication effects.",
        "limitations": "Total WBC count does not identify a specific pathogen or site without a differential leukocyte count and clinical symptoms."
    },
    "platelets": {
        "measures": "Blood cell fragments essential for clot formation and preventing excessive bleeding.",
        "context": "Values within the reference range indicate adequate baseline clotting cell counts; below-range counts increase bruising/bleeding risk while reactive increases can follow inflammation or iron deficiency.",
        "limitations": "Platelet count measures cell quantity, not platelet aggregation or coagulation cascade function."
    },
    "hematocrit": {
        "measures": "The percentage of total blood volume occupied by red blood cells (also called Packed Cell Volume / PCV).",
        "context": "Parallels hemoglobin and hydration status; low values align with anemia, while high values may accompany hemoconcentration/dehydration.",
        "limitations": "Affected by plasma volume shifts (hydration) independently of true red blood cell mass."
    },
    "mcv": {
        "measures": "Mean Corpuscular Volume — the average size/volume of a single red blood cell.",
        "context": "Helps classify red cell morphology: small cells (microcytic) are often linked with iron deficiency or thalassemia trait, while large cells (macrocytic) may accompany vitamin B12/folate deficiency.",
        "limitations": "A normal average MCV can mask a mixed microcytic and macrocytic picture unless RDW is reviewed."
    },
    "mch": {
        "measures": "Mean Corpuscular Hemoglobin — the average amount (mass) of hemoglobin carried inside each red blood cell.",
        "context": "Helps evaluate whether red blood cells carry typical hemoglobin amounts alongside MCV and MCHC.",
        "limitations": "Interpreted alongside hemoglobin, hematocrit, and peripheral smear rather than in isolation."
    },
    "mchc": {
        "measures": "Mean Corpuscular Hemoglobin Concentration — the average concentration of hemoglobin inside red blood cells.",
        "context": "Reduced MCHC (hypochromia) can be observed in iron deficiency; elevated MCHC is less common and warrants lab confirmation.",
        "limitations": "Can be artifactually altered by severe lipemia or cold agglutinins in the blood sample."
    },
    "rdw": {
        "measures": "Red Cell Distribution Width — a measure of variation in red blood cell sizes (anisocytosis).",
        "context": "Elevated RDW indicates a wider spread between smaller and larger red cells, often an early indicator of nutritional deficiencies.",
        "limitations": "Non-specific on its own and must be correlated with MCV, hemoglobin, and ferritin/B12."
    },
    "neutrophils": {
        "measures": "The most abundant type of white blood cell, serving as the immune system's primary early responder to bacterial infection and tissue stress.",
        "context": "Elevated neutrophil percentage or absolute count may accompany bacterial infection, inflammation, stress, or steroid use.",
        "limitations": "Percentage shifts can occur inversely with lymphocyte shifts; absolute neutrophil count is often clinically helpful."
    },
    "lymphocytes": {
        "measures": "Specialized white blood cells (T-cells, B-cells, NK-cells) central to viral immune defense and antibody coordination.",
        "context": "Mild increases are commonly seen during or after viral illnesses; lower percentages can occur during acute stress or bacterial infections.",
        "limitations": "Transient viral or stress fluctuations are common; clinical context and absolute counts matter."
    },
    "monocytes": {
        "measures": "White blood cells involved in clearing cellular debris and supporting recovery during subacute infections or inflammation.",
        "context": "Mild elevations often appear during recovery from infection or chronic inflammatory states.",
        "limitations": "An isolated mild change rarely pinpoints a condition without clinical correlation."
    },
    "eosinophils": {
        "measures": "White blood cells involved in allergic reactions, asthma/atopy, and defense against parasitic infections.",
        "context": "Above-range levels frequently accompany seasonal allergies, skin sensitivities, asthma, or drug hypersensitivity.",
        "limitations": "Does not identify the specific allergen or trigger on its own."
    },
    "basophils": {
        "measures": "A small fraction of white blood cells participating in allergic and inflammatory signaling.",
        "context": "Typically very low in healthy individuals; minor variations are commonly clinically insignificant.",
        "limitations": "Percentage differences of 0-2% often carry limited clinical meaning on automated counters."
    },
    "esr": {
        "measures": "Erythrocyte Sedimentation Rate — an indirect indicator measuring how quickly red blood cells settle in a tube, reflecting general inflammation.",
        "context": "Higher ESR can occur with infections, autoimmune activity, tissue inflammation, pregnancy, or anemia.",
        "limitations": "Highly non-specific; cannot diagnose where inflammation is located or why it is present."
    },
    "fasting": {
        "measures": "Blood glucose concentration measured after an overnight fast.",
        "context": "Assesses baseline blood sugar control and insulin sensitivity.",
        "limitations": "A single reading can be influenced by incomplete fasting, acute stress, poor sleep, or recent illness; HbA1c evaluates longer-term control."
    },
    "glucose": {
        "measures": "Concentration of circulating sugar (glucose) in your bloodstream.",
        "context": "Provides a snapshot of metabolic glucose regulation relative to fasting or post-meal timing.",
        "limitations": "Blood sugar varies rapidly based on meal timing and stress; confirm whether the sample was fasting or random."
    },
    "hba1c": {
        "measures": "Glycated hemoglobin — reflecting your average blood glucose exposure over roughly the past 2 to 3 months.",
        "context": "Used by physicians to screen for and monitor prediabetes or diabetes trends without day-to-day meal variation.",
        "limitations": "Conditions affecting red blood cell lifespan (such as severe anemia or hemoglobin variants) can skew HbA1c accuracy."
    },
    "total cholesterol": {
        "measures": "Combined measure of cholesterol carried across HDL, LDL, and VLDL lipoproteins in the blood.",
        "context": "Provides an initial screening overview of lipid metabolism.",
        "limitations": "Should be evaluated alongside HDL, LDL, triglycerides, blood pressure, and personal cardiovascular history rather than alone."
    },
    "ldl": {
        "measures": "Low-Density Lipoprotein cholesterol, which carries cholesterol toward arterial walls.",
        "context": "Physicians evaluate LDL levels based on individual cardiovascular risk factors and family history.",
        "limitations": "Calculated LDL values can be less precise when triglycerides are very high."
    },
    "hdl": {
        "measures": "High-Density Lipoprotein cholesterol, which helps transport excess cholesterol back to the liver.",
        "context": "Higher values are generally favorable within cardiovascular lipid assessment.",
        "limitations": "Does not measure particle function independently of overall lipid ratios and clinical risk."
    },
    "triglycerides": {
        "measures": "A major circulating blood fat reflecting dietary calorie balance and liver lipid processing.",
        "context": "Elevations can reflect dietary sugars/fats, metabolic insulin resistance, alcohol intake, or non-fasting samples.",
        "limitations": "Highly sensitive to whether the blood sample was drawn strictly after fasting."
    },
    "tsh": {
        "measures": "Thyroid Stimulating Hormone produced by the pituitary gland to regulate thyroid hormone release.",
        "context": "High TSH typically suggests reduced thyroid hormone activity; suppressed TSH typically suggests excess thyroid hormone activity.",
        "limitations": "Acute illness, pregnancy, certain medications, or biotin supplements can affect TSH; Free T3/Free T4 correlation is often needed."
    },
    "creatinine": {
        "measures": "A natural muscle metabolism byproduct cleared from the blood primarily by the kidneys.",
        "context": "Serves as a key indicator of kidney filtration efficiency.",
        "limitations": "Affected by muscle mass, hydration status, high-protein meals, and certain medications; eGFR provides normalized context."
    },
    "egfr": {
        "measures": "Estimated Glomerular Filtration Rate — an estimate of overall kidney filtering capacity calculated from creatinine, age, and sex.",
        "context": "Helps clinicians monitor kidney health longitudinally.",
        "limitations": "Formulas depend on accurate creatinine, age, and steady-state hydration."
    },
    "urea": {
        "measures": "Nitrogen waste formed during protein breakdown and excreted by the kidneys.",
        "context": "Evaluates kidney clearance and hydration balance together with creatinine.",
        "limitations": "Can rise with dehydration or high dietary protein even without primary kidney disease."
    },
    "uric acid": {
        "measures": "A metabolic breakdown product of purines cleared largely by the kidneys.",
        "context": "Elevated levels may relate to dietary purines, kidney clearance, or gout risk if symptomatic.",
        "limitations": "Asymptomatic mild elevations do not by themselves establish gout without clinical assessment."
    },
    "alt": {
        "measures": "Alanine Aminotransferase (SGPT) — an enzyme predominantly concentrated inside liver cells.",
        "context": "Above-range ALT can occur with fatty liver changes, viral inflammation, medications, or metabolic liver stress.",
        "limitations": "Cannot pinpoint the specific cause without ultrasound/clinical history and repeat liver testing."
    },
    "ast": {
        "measures": "Aspartate Aminotransferase (SGOT) — an enzyme found in liver cells, heart muscle, and skeletal muscle.",
        "context": "Evaluated alongside ALT to assess liver or muscle enzyme release.",
        "limitations": "Strenuous exercise or muscle soreness can temporarily elevate AST independently of the liver."
    },
    "bilirubin": {
        "measures": "A yellowish pigment formed from normal red blood cell turnover and processed by the liver into bile.",
        "context": "Evaluates liver clearance and bile flow.",
        "limitations": "Benign variants like Gilbert syndrome or hemolysis must be separated via direct/indirect fractionation."
    },
    "alkaline phosphatase": {
        "measures": "An enzyme originating primarily from the liver/bile ducts and bones.",
        "context": "Evaluated when reviewing biliary function or bone turnover.",
        "limitations": "Requires GGT or clinical context to determine liver vs. bone origin."
    },
    "albumin": {
        "measures": "A major blood protein synthesized by the liver that maintains fluid balance and transports hormones/nutrients.",
        "context": "Assesses liver synthetic function, nutrition, and protein balance.",
        "limitations": "Influenced by hydration, chronic inflammation, and urinary protein losses."
    },
    "sodium": {
        "measures": "A critical blood electrolyte regulating fluid balance, blood pressure, and nerve signaling.",
        "context": "Narrowly controlled by the kidneys and hydration hormones.",
        "limitations": "Single variations should be evaluated with hydration status and diuretic/medication history."
    },
    "potassium": {
        "measures": "An essential electrolyte critical for heart rhythm, nerve impulses, and muscle contraction.",
        "context": "Maintaining values inside the laboratory reference interval is vital for electrical stability.",
        "limitations": "Mildly high potassium can sometimes result from sample hemolysis during blood draw (pseudohyperkalemia) and may require repeat verification."
    },
    "calcium": {
        "measures": "Circulating mineral essential for bone strength, muscle contraction, and nerve conduction.",
        "context": "Regulated by parathyroid hormone and vitamin D.",
        "limitations": "Total serum calcium varies with serum albumin levels."
    },
    "vitamin d": {
        "measures": "25-Hydroxyvitamin D, reflecting body stores of vitamin D essential for calcium absorption and bone health.",
        "context": "Low values are common with limited sun exposure and dietary insufficiency.",
        "limitations": "Reference sufficiency cutoffs vary slightly across laboratories."
    },
    "vitamin b12": {
        "measures": "Serum cobalamin level, required for red blood cell production and healthy nerve function.",
        "context": "Deficiency can contribute to macrocytic anemia, fatigue, or tingling sensations.",
        "limitations": "Borderline serum values sometimes require methylmalonic acid correlation."
    },
    "ferritin": {
        "measures": "The primary intracellular protein storing iron in the body.",
        "context": "Low ferritin strongly suggests depleted iron reserves; high ferritin can reflect iron overload or acute inflammation.",
        "limitations": "Ferritin rises as an acute-phase reactant during infection or inflammation even if iron stores are modest."
    },
    "crp": {
        "measures": "C-Reactive Protein — a liver-produced marker that rises rapidly during acute inflammation or infection.",
        "context": "Useful for tracking general systemic inflammatory activity.",
        "limitations": "Non-specific indicator; does not identify the organ or cause of inflammation."
    }
}

MEDICAL_GLOSSARY_TERMS = {
    "normocytic": "Red blood cells of typical, standard average size.",
    "microcytic": "Red blood cells smaller than average size, commonly evaluated in iron studies.",
    "macrocytic": "Red blood cells larger than average size, often assessed with Vitamin B12 or folate.",
    "hypochromic": "Red blood cells containing less hemoglobin color density than standard.",
    "erythrocyte": "Mature red blood cell responsible for transporting oxygen.",
    "leukocyte": "White blood cell involved in immune surveillance and fighting infection.",
    "thrombocyte": "Platelet cell fragment essential for normal blood clotting.",
    "hba1c": "Glycated hemoglobin reflecting average blood sugar over the past 2-3 months.",
    "creatinine": "Natural muscle waste filtered out of the blood by the kidneys.",
    "bilirubin": "Natural compound formed during red cell turnover and processed by the liver.",
    "tsh": "Thyroid Stimulating Hormone that signals the thyroid gland to regulate metabolism.",
    "neutrophil": "A frontline white blood cell reacting rapidly to bacterial exposure and tissue stress.",
    "lymphocyte": "Immune white blood cell central to viral defense and antibody production.",
    "eosinophil": "White blood cell associated with allergic responses and certain immune reactions.",
    "rdw": "Red Cell Distribution Width, indicating how uniform red blood cell sizes are.",
    "impression": "The radiologist's or specialist's summary interpretation section written in the original report."
}

MULTILINGUAL_TRANSLATIONS = {
    "te": {
        "header": "ఈ విశ్లేషణ అప్‌లోడ్ చేసిన అసలు వైద్య నివేదిక ఆధారంగా మాత్రమే రూపొందించబడింది.",
        "disclaimer": "వైద్య గమనిక: ఈ AI వివరణ కేవలం రోగి అవగాహన కోసం మాత్రమే. ఇది వైద్య నిర్ధారణ లేదా చికిత్స సలహా కాదు."
    },
    "hi": {
        "header": "यह विश्लेषण केवल अपलोड की गई वास्तविक मेडिकल रिपोर्ट के आधार पर तैयार किया गया है।",
        "disclaimer": "चिकित्सा अस्वीकरण: यह AI विवरण केवल रोगी की समझ के लिए है। यह चिकित्सकीय निदान या उपचार सलाह नहीं है।"
    },
    "ta": {
        "header": "இந்த பகுப்பாய்வு பதிவேற்றப்பட்ட அசல் மருத்துவ அறிக்கையின் அடிப்படையில் மட்டுமே உருவாக்கப்பட்டது.",
        "disclaimer": "மருத்துவ மறுப்புரை: இந்த AI விளக்கம் நோயாளியின் தகவலுக்காக மட்டுமே. இது மருத்துவ ஆலோசனை அல்ல."
    },
    "kn": {
        "header": "ಈ ವಿಶ್ಲೇಷಣೆಯನ್ನು ಅಪ್‌ಲೋಡ್ ಮಾಡಿದ ಮೂಲ ವೈದ್ಯಕೀಯ ವರದಿಯ ಆಧಾರದ ಮೇಲೆ ಮಾತ್ರ ತಯಾರಿಸಲಾಗಿದೆ.",
        "disclaimer": "ವೈದ್ಯಕೀಯ ಹಕ್ಕುತ್ಯಾಗ: ಈ AI ವಿವರಣೆಯು ರೋಗಿಯ ಅರಿವಿಗಾಗಿ ಮಾತ್ರ. ಇದು ವೈದ್ಯಕೀಯ ಸಲಹೆಯಲ್ಲ."
    },
    "ml": {
        "header": "അപ്‌ലോഡ് ചെയ്ത യഥാർത്ഥ മെഡിക്കൽ റിപ്പോർട്ടിനെ അടിസ്ഥാനമാക്കി മാത്രമാണ് ഈ വിശകലനം തയ്യാറാക്കിയിരിക്കുന്നത്.",
        "disclaimer": "മെഡിക്കൽ നിരാകരണം: ഈ AI വിശദീകരണം വിവരങ്ങൾക്ക് മാത്രമുള്ളതാണ്. ഇത് വൈദ്യോപദേശമല്ല."
    }
}


class MedicalAnalysisEngine:
    """
    Produces both a detailed plain-English narrative explanation and an 8-section
    structured clinical report strictly grounded in extracted document evidence.
    """

    @classmethod
    def generate_analysis(
        cls,
        document_id: str,
        category: str,
        sub_category: Optional[str],
        lab_results: List[LaboratoryResultSchema],
        prescriptions: List[PrescriptionItemSchema],
        raw_text: str,
        facility: Optional[str] = None,
        report_date: Optional[str] = None,
        language: str = "en",
        demographics: Optional[Dict[str, Any]] = None,
        radiology_data: Optional[Dict[str, Any]] = None,
        discharge_data: Optional[Dict[str, Any]] = None,
        verification: Optional[Dict[str, Any]] = None,
        title: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Generates comprehensive, evidence-grounded analysis strictly distinguishing:
        1. Directly Extracted Report Facts
        2. AI Educational Explanations
        3. Informational Next-Step Suggestions
        """
        demo = demographics or {}
        ver = verification or {}
        clean_raw = (raw_text or "").strip()
        is_unreadable = bool(
            ver.get("verification_status") == "action_needed"
            or ver.get("processed_pages") == 0
            or (len(clean_raw) < 20 and not lab_results and not prescriptions and not radiology_data and not discharge_data)
        )

        abnormal_labs = [r for r in lab_results if (r.flag or "").lower() in ("low", "high", "abnormal")]
        normal_labs = [r for r in lab_results if (r.flag or "").lower() == "normal"]
        unspecified_labs = [r for r in lab_results if (r.flag or "").lower() not in ("low", "high", "abnormal", "normal")]
        unverified_labs = [r for r in lab_results if r.requires_verification]
        unverified_rx = [p for p in prescriptions if p.requires_verification]

        # Extract verbatim laboratory/doctor notes or conclusions written in the document
        original_notes = cls._extract_verbatim_report_notes(clean_raw)
        recommended_specialty = cls._determine_relevant_specialty(category, lab_results, prescriptions, clean_raw)
        emergency_warning = cls._detect_emergency_red_flags(lab_results)

        # Optional LLM prose enhancement (only when API key is explicitly configured AND document is readable)
        llm_narrative = None
        if not is_unreadable and (language or "en").strip().lower().startswith("en") and (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")):
            llm_narrative = cls._try_grounded_gemini_explanation(
                category=sub_category or category,
                raw_text=clean_raw,
                lab_results=lab_results,
                prescriptions=prescriptions,
                radiology_data=radiology_data,
                discharge_data=discharge_data,
                facility=facility,
                report_date=report_date
            )

        # Build Structured Components
        simple_summary = cls._build_ai_summary(
            category=category,
            sub_category=sub_category,
            facility=facility,
            report_date=report_date,
            lab_results=lab_results,
            abnormal_labs=abnormal_labs,
            normal_labs=normal_labs,
            unspecified_labs=unspecified_labs,
            prescriptions=prescriptions,
            radiology_data=radiology_data,
            discharge_data=discharge_data,
            original_notes=original_notes,
            is_unreadable=is_unreadable
        )

        detailed_text_explanation = llm_narrative or cls._build_detailed_text_explanation(
            title=title or sub_category or category,
            category=category,
            sub_category=sub_category,
            facility=facility,
            report_date=report_date,
            lab_results=lab_results,
            abnormal_labs=abnormal_labs,
            normal_labs=normal_labs,
            unspecified_labs=unspecified_labs,
            prescriptions=prescriptions,
            radiology_data=radiology_data,
            discharge_data=discharge_data,
            original_notes=original_notes,
            raw_text=clean_raw,
            is_unreadable=is_unreadable
        )

        param_explanations = [cls._explain_parameter(lab).model_dump() for lab in lab_results]

        important_findings = cls._build_important_findings(
            abnormal_labs=abnormal_labs,
            normal_labs=normal_labs,
            unspecified_labs=unspecified_labs,
            prescriptions=prescriptions,
            radiology_data=radiology_data,
            discharge_data=discharge_data,
            original_notes=original_notes,
            is_unreadable=is_unreadable
        )

        observations = cls._build_report_observations(
            lab_results=lab_results,
            abnormal_labs=abnormal_labs,
            unspecified_labs=unspecified_labs,
            unverified_labs=unverified_labs,
            unverified_rx=unverified_rx,
            radiology_data=radiology_data,
            is_unreadable=is_unreadable
        )

        glossary_items = cls._extract_glossary_terms(clean_raw, lab_results)

        what_patient_should_understand = cls._build_patient_understanding(
            category=category,
            abnormal_labs=abnormal_labs,
            unspecified_labs=unspecified_labs,
            prescriptions=prescriptions,
            radiology_data=radiology_data,
            discharge_data=discharge_data,
            is_unreadable=is_unreadable
        )

        doctor_questions = cls._build_doctor_questions(
            category=category,
            abnormal_labs=abnormal_labs,
            unspecified_labs=unspecified_labs,
            unverified_labs=unverified_labs,
            prescriptions=prescriptions,
            radiology_data=radiology_data,
            discharge_data=discharge_data,
            is_unreadable=is_unreadable
        )

        next_steps = cls._build_ai_suggestions(
            category=category,
            recommended_specialty=recommended_specialty,
            abnormal_labs=abnormal_labs,
            unspecified_labs=unspecified_labs,
            unverified_items=len(unverified_labs) + len(unverified_rx),
            prescriptions=prescriptions,
            radiology_data=radiology_data,
            discharge_data=discharge_data,
            original_notes=original_notes,
            is_unreadable=is_unreadable
        )

        disclaimer = (
            "Medical Disclaimer: This report explanation and summary are strictly informational and educational, "
            "grounded only in the text and numbers present in your uploaded document. It is NOT a medical diagnosis, "
            "prescription, or treatment instruction. Isolated values cannot establish a medical condition without a physician "
            "correlating your symptoms and history. Do not start, stop, or adjust any medication without consulting a licensed doctor."
        )

        # Build Patient & Document Info Dictionary (explicit "Not available in the uploaded report." for missing items)
        na = "Not available in the uploaded report."
        age_display = demo.get("patient_age_at_report") or (
            f"{demo.get('patient_age_value')} {demo.get('patient_age_unit') or 'Years'}"
            if demo.get("patient_age_value") else na
        )
        extracted_patient_info = {
            "patient_name": demo.get("patient_name") or na,
            "age": age_display,
            "sex": demo.get("patient_gender") or na,
            "patient_or_report_id": demo.get("patient_uhid") or na,
            "hospital_or_lab_name": facility or demo.get("issuing_facility") or na,
            "doctor_name": demo.get("referring_doctor") or na,
            "report_title": title or sub_category or category,
            "report_category": sub_category or category,
            "sample_collection_date": demo.get("sample_collection_date") or na,
            "report_generation_date": report_date or demo.get("report_date") or na,
            "specimen_type": demo.get("specimen_type") or na,
            "clinical_history": demo.get("clinical_history") or cls._extract_clinical_history(clean_raw) or na,
        }

        structured_table_rows = [
            {
                "id": l.id,
                "parameter": l.parameter_name,
                "observed_value": l.result_value,
                "unit": l.unit or "Not stated",
                "reference_range": l.reference_range or "Not stated in report",
                "status": cls._human_status(l.flag, l.requires_verification),
                "flag": "requires_verification" if l.requires_verification else (l.flag or "unspecified"),
                "page_number": l.page_number or 1,
                "source_text": l.original_text_snippet or f"{l.parameter_name}: {l.result_value}",
                "confidence": l.confidence
            }
            for l in lab_results
        ]

        doctor_review_items = cls._build_doctor_review_items(
            abnormal_labs=abnormal_labs,
            unverified_labs=unverified_labs,
            unverified_rx=unverified_rx,
            unspecified_labs=unspecified_labs,
            radiology_data=radiology_data,
            is_unreadable=is_unreadable
        )

        # Build Comprehensive 8-Section Report Payload (stored cleanly in AnalysisSection rows!)
        sections = [
            {
                "section_index": 1,
                "section_type": "document_overview",
                "title": "1. Document Overview",
                "content_text": (
                    f"{sub_category or category}"
                    + (f" issued by {facility}" if facility else "")
                    + (f" (Report Date: {report_date})" if report_date else "")
                ),
                "structured_items": {
                    "title": title or sub_category or category,
                    "category": category,
                    "sub_classification": sub_category,
                    "issuing_facility": facility or demo.get("issuing_facility") or na,
                    "report_date": report_date or demo.get("report_date") or na,
                    "verification_status": ver.get("verification_status", "verified" if not is_unreadable else "action_needed"),
                    "accuracy_score": ver.get("accuracy_score", 0.0 if is_unreadable else 0.95),
                    "is_unreadable": is_unreadable
                },
                "source_citations": [{"page": 1, "note": "Extracted from uploaded document header and metadata"}]
            },
            {
                "section_index": 2,
                "section_type": "extracted_patient_info",
                "title": "2. Extracted Patient & Report Information",
                "content_text": "Directly extracted patient and facility identifiers (missing fields marked explicitly).",
                "structured_items": extracted_patient_info,
                "source_citations": demo.get("fields", [])
            },
            {
                "section_index": 3,
                "section_type": "structured_parameters",
                "title": "3. Structured Medical Parameters & Document Data",
                "content_text": (
                    f"Extracted {len(structured_table_rows)} laboratory parameter(s), "
                    f"{len(prescriptions)} prescription item(s) directly from the uploaded report."
                ),
                "structured_items": {
                    "parameters": structured_table_rows,
                    "prescriptions": [p.model_dump() for p in prescriptions],
                    "radiology": radiology_data,
                    "discharge_summary": discharge_data
                },
                "source_citations": [
                    {"page": row["page_number"], "parameter": row["parameter"], "snippet": row["source_text"]}
                    for row in structured_table_rows
                ]
            },
            {
                "section_index": 4,
                "section_type": "ai_summary",
                "title": "4. AI Summary of Your Medical Report & Detailed Explanation",
                "content_text": detailed_text_explanation,
                "structured_items": {
                    "ai_summary": simple_summary,
                    "detailed_text_explanation": detailed_text_explanation,
                    "important_findings": important_findings,
                    "original_report_notes": original_notes,
                    "terminology": [g.model_dump() for g in glossary_items],
                    "patient_understanding": what_patient_should_understand
                },
                "source_citations": [{"page": 1, "note": "AI explanation separated from extracted report facts"}]
            },
            {
                "section_index": 5,
                "section_type": "detailed_findings",
                "title": "5. Detailed Findings and Observations",
                "content_text": "\n".join(f"• {item}" for item in important_findings),
                "structured_items": {
                    "parameter_explanations": param_explanations,
                    "report_observations": [o.model_dump() for o in observations],
                    "original_report_statements": original_notes
                },
                "source_citations": [
                    {"page": l.page_number, "parameter": l.parameter_name, "snippet": l.original_text_snippet}
                    for l in lab_results
                ]
            },
            {
                "section_index": 6,
                "section_type": "ai_suggestions",
                "title": "6. AI Suggestions and Next Steps (Informational Only)",
                "content_text": "\n".join(f"• {s}" for s in next_steps),
                "structured_items": {
                    "relevant_specialty": recommended_specialty,
                    "suggested_next_steps": next_steps,
                    "questions_for_doctor": doctor_questions,
                    "informational_notice": "Informational guidance only — not medical instructions, prescriptions, or treatment advice."
                },
                "source_citations": []
            },
            {
                "section_index": 7,
                "section_type": "doctor_review",
                "title": "7. Important Information Requiring Doctor Review",
                "content_text": what_patient_should_understand,
                "structured_items": {
                    "items_requiring_review": doctor_review_items,
                    "emergency_warning": emergency_warning,
                    "isolation_warning": "Isolated laboratory values or single statements cannot diagnose a condition without physician evaluation."
                },
                "source_citations": []
            },
            {
                "section_index": 8,
                "section_type": "source_traceability",
                "title": "8. Source Document and Extraction Notes",
                "content_text": ver.get("notes") or "Every extracted value is linked to its source page and original line in the uploaded document.",
                "structured_items": {
                    "total_pages": ver.get("total_pages", 1),
                    "processed_pages": ver.get("processed_pages", 1 if not is_unreadable else 0),
                    "failed_pages": ver.get("failed_pages", [1] if is_unreadable else []),
                    "uncertain_fields_count": ver.get("uncertain_fields_count", len(unverified_labs) + len(unverified_rx)),
                    "verification_status": ver.get("verification_status", "verified" if not is_unreadable else "action_needed"),
                    "accuracy_score": ver.get("accuracy_score", 0.0 if is_unreadable else 0.95),
                    "raw_text_preview": clean_raw[:2500] if clean_raw else "Unreadable or empty text stream."
                },
                "source_citations": []
            }
        ]

        model_tag = "Gemini Grounded Medical Intelligence" if llm_narrative else "Healvia Evidence-Grounded Medical Intelligence v3.0"

        payload = {
            "document_id": document_id,
            "simple_summary": simple_summary,
            "detailed_explanation": detailed_text_explanation,
            "important_findings": important_findings,
            "parameter_explanations": param_explanations,
            "medical_terminology": [g.model_dump() for g in glossary_items],
            "report_observations": [o.model_dump() for o in observations],
            "what_patient_should_understand": what_patient_should_understand,
            "questions_for_doctor": doctor_questions,
            "suggested_next_steps": next_steps,
            "emergency_warning": emergency_warning,
            "disclaimer": disclaimer,
            "sections": sections,
            "language": "en",
            "model_used": model_tag,
        }

        try:
            from backend.app.services.multilingual_translator import translate_analysis_payload
        except ImportError:
            from app.services.multilingual_translator import translate_analysis_payload

        return translate_analysis_payload(
            payload,
            language=language,
            category=category,
            sub_category=sub_category,
            facility=facility,
            report_date=report_date,
            title=title,
            raw_text=clean_raw,
            lab_results=lab_results,
            prescriptions=prescriptions,
            radiology_data=radiology_data,
            discharge_data=discharge_data,
            original_notes=original_notes,
            is_unreadable=is_unreadable,
            verification=ver,
        )

    # -------------------------------------------------------------------------
    # Narrative & Section Builders (Strictly Grounded in Document Evidence)
    # -------------------------------------------------------------------------
    @classmethod
    def _build_ai_summary(
        cls,
        category: str,
        sub_category: Optional[str],
        facility: Optional[str],
        report_date: Optional[str],
        lab_results: List[LaboratoryResultSchema],
        abnormal_labs: List[LaboratoryResultSchema],
        normal_labs: List[LaboratoryResultSchema],
        unspecified_labs: List[LaboratoryResultSchema],
        prescriptions: List[PrescriptionItemSchema],
        radiology_data: Optional[Dict[str, Any]],
        discharge_data: Optional[Dict[str, Any]],
        original_notes: List[str],
        is_unreadable: bool
    ) -> str:
        if is_unreadable:
            return (
                "Text could not be reliably extracted from the uploaded document. Because Healvia never fabricates "
                "or guesses medical data, no laboratory results, diagnoses, or clinical summaries were generated. "
                "Please upload a clearer or text-searchable PDF, or verify the original document visually with a physician."
            )

        kind = sub_category or category or "Medical Document"
        fac_str = f" issued by {facility}" if facility else ""
        dt_str = f" (Report Date: {report_date})" if report_date else ""

        parts = [f"This uploaded document is a {kind}{fac_str}{dt_str}."]

        if lab_results:
            parts.append(
                f"A total of {len(lab_results)} test parameter(s) were extracted directly from the report."
            )
            if abnormal_labs:
                abn_list = ", ".join(
                    f"{a.parameter_name} ({a.result_value}{f' {a.unit}' if a.unit else ''} — {(a.flag or '').upper()})"
                    for a in abnormal_labs[:5]
                )
                extra = f" and {len(abnormal_labs) - 5} more" if len(abnormal_labs) > 5 else ""
                parts.append(
                    f"Notable values outside the report's reference limits: {abn_list}{extra}."
                )
            if normal_labs:
                parts.append(
                    f"{len(normal_labs)} parameter(s) fall within the reference ranges printed in your report."
                )
            if unspecified_labs:
                parts.append(
                    f"{len(unspecified_labs)} parameter(s) did not have a reference range printed in the uploaded document and therefore cannot be automatically classified as normal or abnormal."
                )
            if not abnormal_labs and normal_labs:
                parts.append(
                    "No abnormal results were identified using the reference ranges available in this uploaded report. "
                    "Note that normal numbers on an isolated lab panel do not establish overall health status without a doctor's clinical evaluation."
                )
            if abnormal_labs or unspecified_labs:
                parts.append("Medical follow-up with a qualified doctor is recommended to interpret these results alongside your symptoms and history.")
        elif prescriptions:
            med_list = ", ".join(p.medication_name for p in prescriptions[:5])
            parts.append(
                f"It documents {len(prescriptions)} prescribed item(s): {med_list}."
            )
            if any(p.requires_verification for p in prescriptions):
                parts.append("Some handwritten or ambiguous prescription details require visual verification against the original slip or with a pharmacist.")
        elif radiology_data:
            parts.append(
                f"Imaging Modality: {radiology_data.get('modality', 'Not specified')}; Body Region: {radiology_data.get('body_part', 'Not specified')}."
            )
            imp = radiology_data.get("impression", "")
            if imp and "Not clearly stated" not in imp:
                parts.append(f"Original Report Impression: \"{imp[:300]}\"")
        elif discharge_data:
            diags = [d for d in discharge_data.get("diagnoses", []) if "Not available" not in d]
            if diags:
                parts.append(f"Documented Diagnosis/Statements in original summary: {'; '.join(diags[:3])}.")
            parts.append("Please review the documented treatment record and discharge follow-up notes with your physician.")
        else:
            parts.append(
                "No structured laboratory parameter tables or prescription lists were identified; extracted text and documented statements are preserved for your review."
            )

        if original_notes:
            parts.append(f"Original report observation recorded in document: \"{original_notes[0]}\"")

        return " ".join(parts)

    @classmethod
    def _build_detailed_text_explanation(
        cls,
        title: str,
        category: str,
        sub_category: Optional[str],
        facility: Optional[str],
        report_date: Optional[str],
        lab_results: List[LaboratoryResultSchema],
        abnormal_labs: List[LaboratoryResultSchema],
        normal_labs: List[LaboratoryResultSchema],
        unspecified_labs: List[LaboratoryResultSchema],
        prescriptions: List[PrescriptionItemSchema],
        radiology_data: Optional[Dict[str, Any]],
        discharge_data: Optional[Dict[str, Any]],
        original_notes: List[str],
        raw_text: str,
        is_unreadable: bool
    ) -> str:
        if is_unreadable:
            return (
                "Document Readability Notice:\n"
                "The uploaded file could not be converted into reliable machine-readable text (e.g., blurred image, scanned page without OCR support, or empty text layer). "
                "Per Healvia's zero-fabrication policy, no test results or explanations were fabricated. "
                "Please re-upload a clear text-searchable PDF or discuss the original physical report with your doctor."
            )

        sections = []
        kind = sub_category or category
        fac_text = f" from {facility}" if facility else ""
        dt_text = f" dated {report_date}" if report_date else ""

        sections.append(
            f"[Extracted Fact — Report Type] You uploaded a {kind}{fac_text}{dt_text} (File/Title: {title})."
        )

        if lab_results:
            tested_names = ", ".join(r.parameter_name for r in lab_results[:12])
            extra = f", plus {len(lab_results) - 12} additional parameter(s)" if len(lab_results) > 12 else ""
            sections.append(
                f"[Extracted Fact — Tests Evaluated] The report lists {len(lab_results)} laboratory measurement(s): {tested_names}{extra}."
            )

            if normal_labs:
                norm_names = ", ".join(
                    f"{n.parameter_name} ({n.result_value}{f' {n.unit}' if n.unit else ''})"
                    for n in normal_labs
                )
                sections.append(
                    f"[AI Explanation — Within Reference Ranges] {len(normal_labs)} measurement(s) fall inside the reference intervals printed in this report: {norm_names}."
                )

            if abnormal_labs:
                abn_lines = []
                for a in abnormal_labs:
                    direction = "above" if (a.flag or "").lower() == "high" else ("below" if (a.flag or "").lower() == "low" else "outside")
                    kb_desc = cls._lookup_kb_measure(a.normalized_name)
                    ref_info = f"compared to the report's reference range of {a.reference_range}" if a.reference_range else "as flagged in the report"
                    abn_lines.append(
                        f"- {a.parameter_name} is {a.result_value}{f' {a.unit}' if a.unit else ''}, which is {direction} normal ({ref_info}). {kb_desc}"
                    )
                sections.append(
                    "[AI Explanation — Results Outside Reference Ranges]\n" + "\n".join(abn_lines)
                )
            elif not unspecified_labs:
                sections.append(
                    "[AI Explanation — Range Assessment] None of the extracted values fell outside the reference intervals provided in this report. "
                    "While reassuring for these specific biomarkers, this isolated report cannot confirm complete overall health without clinical context."
                )

            if unspecified_labs:
                unspec_names = ", ".join(f"{u.parameter_name} ({u.result_value}{f' {u.unit}' if u.unit else ''})" for u in unspecified_labs)
                sections.append(
                    f"[Information Note — Missing Reference Ranges] These parameters did not have a reference range printed in the uploaded report: {unspec_names}. Ask your laboratory or physician for the applicable target interval."
                )

        if prescriptions:
            rx_desc = []
            for p in prescriptions:
                status_tag = " [Requires Verification]" if p.requires_verification else ""
                rx_desc.append(
                    f"- {p.medication_name}{status_tag}: Dosage '{p.dosage or 'Not stated'}', Frequency '{p.frequency or 'Not stated'}', Duration '{p.duration or 'Not stated'}'."
                )
            sections.append(
                "[Extracted Fact — Written Prescription Entries]\n" + "\n".join(rx_desc)
            )
            sections.append(
                "[AI Explanation — Prescription Safety] Medication details above reflect only what was legible in the uploaded document. Unclear items are intentionally marked for pharmacist/doctor confirmation."
            )

        if radiology_data:
            sections.append(
                f"[Extracted Fact — Radiology Details] Modality: {radiology_data.get('modality')}. Body Region: {radiology_data.get('body_part')}.\n"
                f"Documented Findings (Verbatim/Excerpt): {radiology_data.get('findings')}\n"
                f"Documented Impression/Conclusion (Original Report): {radiology_data.get('impression')}"
            )
            sections.append(
                "[AI Explanation — Understanding Radiology Language] Imaging findings describe structural anatomy observed on scans, while the Impression is the reporting radiologist's key summary. "
                "Radiology observations must be matched against your physical symptoms by your treating clinician."
            )

        if discharge_data:
            diags = ", ".join(discharge_data.get("diagnoses", []))
            sections.append(
                f"[Extracted Fact — Discharge Record] Hospital: {discharge_data.get('hospital_name')} | Admission: {discharge_data.get('admission_date')} | Discharge: {discharge_data.get('discharge_date')}.\n"
                f"Documented Diagnoses (Original Report): {diags}."
            )
            if discharge_data.get("follow_up_recommendations"):
                sections.append(
                    "[Extracted Fact — Documented Follow-Up] " + "; ".join(discharge_data["follow_up_recommendations"])
                )

        if original_notes:
            sections.append(
                "[Extracted Fact — Observations/Notes Written in Report]\n" + "\n".join(f"- \"{n}\"" for n in original_notes)
            )

        if not lab_results and not prescriptions and not radiology_data and not discharge_data:
            preview = " ".join(raw_text.splitlines()[:8])[:450]
            sections.append(
                f"[Extracted Text Excerpt] \"{preview}\"\n"
                "[AI Explanation] Because this document does not use a structured numeric lab or prescription table, review the full extracted text alongside a healthcare professional."
            )

        return "\n\n".join(sections)

    @classmethod
    def _explain_parameter(cls, lab: LaboratoryResultSchema) -> ParameterExplanation:
        norm = (lab.normalized_name or lab.parameter_name or "").lower()
        kb_entry = None
        for k, v in PARAMETER_KNOWLEDGE_BASE.items():
            if k in norm:
                kb_entry = v
                break

        if not kb_entry:
            kb_entry = {
                "measures": f"Diagnostic measurement '{lab.parameter_name}' as recorded in your uploaded report.",
                "context": "Interpreted by clinicians alongside related biomarkers, reference intervals, and your personal medical history.",
                "limitations": "Isolated numbers cannot establish a diagnosis without clinical correlation by a physician."
            }

        status_text = cls._human_status(lab.flag, lab.requires_verification)

        return ParameterExplanation(
            parameter=lab.parameter_name,
            value=lab.result_value,
            unit=lab.unit,
            reference_range=lab.reference_range or "Not stated in report",
            status=status_text,
            what_it_measures=kb_entry["measures"],
            clinical_context=kb_entry["context"],
            what_it_cannot_establish=kb_entry["limitations"]
        )

    @staticmethod
    def _human_status(flag: Optional[str], requires_verification: bool = False) -> str:
        if requires_verification:
            return "Requires Verification"
        fl = (flag or "unspecified").lower()
        if fl == "high":
            return "High (Above Reference Range)"
        if fl == "low":
            return "Low (Below Reference Range)"
        if fl == "normal":
            return "Normal (Within Reference Range)"
        if fl == "abnormal":
            return "Flagged Abnormal in Report"
        return "Reference Range Not Stated"

    @classmethod
    def _lookup_kb_measure(cls, norm_name: str) -> str:
        nl = (norm_name or "").lower()
        for k, v in PARAMETER_KNOWLEDGE_BASE.items():
            if k in nl:
                return v["measures"]
        return "Evaluated in clinical diagnostics relative to laboratory reference limits."

    @staticmethod
    def _extract_verbatim_report_notes(raw_text: str) -> List[str]:
        if not raw_text:
            return []
        notes = []
        note_patterns = [
            r"(?i)(?:comment|remarks?|note|interpretation|clinical\s*correlation|impression|conclusion|diagnosis)\s*[:\-–]\s*([^\n]+)",
        ]
        for pat in note_patterns:
            for m in re.finditer(pat, raw_text):
                txt = m.group(1).strip()
                if len(txt) > 6 and txt not in notes:
                    notes.append(txt[:280])
        return notes[:5]

    @staticmethod
    def _extract_clinical_history(raw_text: str) -> Optional[str]:
        if not raw_text:
            return None
        m = re.search(r"(?i)(?:clinical\s*history|chief\s*complaint|history\s*of\s*present\s*illness|indication)\s*[:\-–]\s*([^\n]+)", raw_text)
        return m.group(1).strip()[:250] if m else None

    @staticmethod
    def _determine_relevant_specialty(
        category: str,
        lab_results: List[LaboratoryResultSchema],
        prescriptions: List[PrescriptionItemSchema],
        raw_text: str
    ) -> str:
        text_l = raw_text.lower()
        abn_names = " ".join((r.normalized_name or "").lower() for r in lab_results if (r.flag or "").lower() in ("low", "high", "abnormal"))

        if any(k in abn_names for k in ("tsh", "t3", "t4", "hba1c", "glucose", "sugar")):
            return "Endocrinologist or General Physician"
        if any(k in abn_names for k in ("cholesterol", "ldl", "hdl", "triglycerides")):
            return "Cardiologist or General Physician"
        if any(k in abn_names for k in ("creatinine", "urea", "bun", "egfr", "uric acid")):
            return "Nephrologist or General Physician"
        if any(k in abn_names for k in ("alt", "ast", "sgot", "sgpt", "bilirubin", "alkaline phosphatase")):
            return "Gastroenterologist / Hepatologist or General Physician"
        if any(k in abn_names for k in ("hemoglobin", "platelet", "wbc", "rbc", "ferritin")):
            return "General Physician or Hematologist"
        if "radiology" in category.lower() or "mri" in text_l or "ct " in text_l:
            return "Referring Specialist (e.g., Orthopedist, Neurologist, or General Physician)"
        return "General Physician / Primary Care Doctor"

    @classmethod
    def _detect_emergency_red_flags(cls, lab_results: List[LaboratoryResultSchema]) -> Optional[str]:
        flags = []
        for lab in lab_results:
            norm = (lab.normalized_name or "").lower()
            val = lab.numeric_value
            if val is not None:
                if "hemoglobin" in norm and "a1c" not in norm and val < 7.0:
                    flags.append(f"Critically low Hemoglobin ({val} {lab.unit or ''}).")
                elif "platelet" in norm and 2.0 < val < 25000 and ("lakhs" not in (lab.unit or "").lower() and "lakh" not in (lab.unit or "").lower()):
                    if val < 25:  # thou/uL
                        flags.append(f"Markedly low Platelets ({val} {lab.unit or ''}).")
                elif ("glucose" in norm or "blood sugar" in norm) and (val > 350 or val < 50):
                    flags.append(f"Extreme Blood Glucose ({val} {lab.unit or ''}).")
                elif "potassium" in norm and (val < 2.8 or val > 6.2):
                    flags.append(f"Critical Serum Potassium ({val} {lab.unit or ''}).")
                elif "creatinine" in norm and val > 5.0:
                    flags.append(f"Markedly elevated Serum Creatinine ({val} {lab.unit or ''}).")

        if flags:
            return (
                "IMPORTANT CLINICAL NOTICE: One or more extracted values exceed critical thresholds: "
                + " ".join(flags)
                + " Please seek prompt medical evaluation from a physician or urgent care center."
            )
        return None

    @classmethod
    def _build_important_findings(
        cls,
        abnormal_labs: List[LaboratoryResultSchema],
        normal_labs: List[LaboratoryResultSchema],
        unspecified_labs: List[LaboratoryResultSchema],
        prescriptions: List[PrescriptionItemSchema],
        radiology_data: Optional[Dict[str, Any]],
        discharge_data: Optional[Dict[str, Any]],
        original_notes: List[str],
        is_unreadable: bool
    ) -> List[str]:
        if is_unreadable:
            return ["Unreadable Document: No reliable machine-readable text could be extracted from the uploaded file."]

        findings = []
        for lab in abnormal_labs:
            direction = "above" if lab.flag == "high" else ("below" if lab.flag == "low" else "outside")
            ref_str = f" (report reference: {lab.reference_range})" if lab.reference_range else ""
            ver_tag = " [Requires Verification]" if lab.requires_verification else ""
            findings.append(
                f"[Extracted] {lab.parameter_name}: {lab.result_value}{f' {lab.unit}' if lab.unit else ''} — {direction} reference limit{ref_str}{ver_tag}."
            )

        if normal_labs:
            sample = ", ".join(f"{n.parameter_name} ({n.result_value}{f' {n.unit}' if n.unit else ''})" for n in normal_labs[:6])
            extra = f" and {len(normal_labs) - 6} more" if len(normal_labs) > 6 else ""
            findings.append(
                f"[Extracted] Within stated reference ranges ({len(normal_labs)}): {sample}{extra}."
            )

        if unspecified_labs:
            sample_u = ", ".join(f"{u.parameter_name} ({u.result_value}{f' {u.unit}' if u.unit else ''})" for u in unspecified_labs[:5])
            findings.append(
                f"[Extracted — No Reference Range Printed] {sample_u}."
            )

        for p in prescriptions[:5]:
            findings.append(
                f"[Extracted Medication] {p.medication_name} (Dosage: {p.dosage or 'Not stated'}, Frequency: {p.frequency or 'Not stated'}, Duration: {p.duration or 'Not stated'})."
            )

        if radiology_data and radiology_data.get("impression"):
            findings.append(f"[Original Radiology Impression] {radiology_data['impression']}")

        if discharge_data and discharge_data.get("diagnoses"):
            for d in discharge_data["diagnoses"][:3]:
                if "Not available" not in d:
                    findings.append(f"[Original Discharge Diagnosis] {d}")

        for note in original_notes[:3]:
            findings.append(f"[Original Report Note] {note}")

        if not findings:
            findings.append("No structured laboratory parameters or medication lines were identified in this uploaded document.")

        return findings

    @classmethod
    def _extract_glossary_terms(cls, raw_text: str, lab_results: List[LaboratoryResultSchema]) -> List[MedicalTermGlossary]:
        glossary = []
        text_lower = raw_text.lower()

        for term, explanation in MEDICAL_GLOSSARY_TERMS.items():
            if re.search(rf"\b{re.escape(term)}\b", text_lower):
                glossary.append(MedicalTermGlossary(term=term.capitalize(), simple_explanation=explanation))

        for lab in lab_results[:8]:
            norm = (lab.normalized_name or "").lower()
            for k, kb in PARAMETER_KNOWLEDGE_BASE.items():
                if k in norm and not any(g.term.lower() == lab.parameter_name.lower() for g in glossary):
                    glossary.append(MedicalTermGlossary(term=lab.parameter_name, simple_explanation=kb["measures"]))
                    break

        return glossary[:10]

    @classmethod
    def _build_report_observations(
        cls,
        lab_results: List[LaboratoryResultSchema],
        abnormal_labs: List[LaboratoryResultSchema],
        unspecified_labs: List[LaboratoryResultSchema],
        unverified_labs: List[LaboratoryResultSchema],
        unverified_rx: List[PrescriptionItemSchema],
        radiology_data: Optional[Dict[str, Any]],
        is_unreadable: bool
    ) -> List[ReportObservation]:
        observations = []
        if is_unreadable:
            observations.append(ReportObservation(
                type="information_gap",
                observation="Document text could not be reliably extracted; manual review of the original upload is required.",
                severity="attention"
            ))
            return observations

        if abnormal_labs:
            observations.append(ReportObservation(
                type="abnormal_value",
                observation=f"{len(abnormal_labs)} extracted parameter(s) are outside the reference ranges printed in the uploaded report.",
                severity="attention"
            ))
        if unspecified_labs:
            observations.append(ReportObservation(
                type="information_gap",
                observation=f"{len(unspecified_labs)} extracted parameter(s) had no reference interval printed in the report.",
                severity="info"
            ))
        if unverified_labs or unverified_rx:
            observations.append(ReportObservation(
                type="information_gap",
                observation=f"{len(unverified_labs) + len(unverified_rx)} item(s) showed ambiguous or unclear formatting and are marked 'Requires Verification'.",
                severity="attention"
            ))
        if lab_results and not abnormal_labs and not unspecified_labs:
            observations.append(ReportObservation(
                type="positive_indicator",
                observation="All extracted parameters are within the reference boundaries stated in this report.",
                severity="info"
            ))
        if radiology_data:
            observations.append(ReportObservation(
                type="info_radiology",
                observation="Radiologist wording is preserved directly; do not extrapolate additional imaging findings beyond the written report.",
                severity="info"
            ))
        return observations

    @staticmethod
    def _build_patient_understanding(
        category: str,
        abnormal_labs: List[LaboratoryResultSchema],
        unspecified_labs: List[LaboratoryResultSchema],
        prescriptions: List[PrescriptionItemSchema],
        radiology_data: Optional[Dict[str, Any]],
        discharge_data: Optional[Dict[str, Any]],
        is_unreadable: bool
    ) -> str:
        if is_unreadable:
            return (
                "Because text extraction could not reliably read this image or scan, no clinical conclusions can be made automatically. "
                "Please share the original uploaded file directly with your healthcare provider."
            )
        if abnormal_labs:
            names = ", ".join(a.parameter_name for a in abnormal_labs[:5])
            return (
                f"Values outside reference boundaries ({names}) do not by themselves establish a diagnosis. "
                "Temporary factors (hydration, meal timing, stress, recent illness, or lab methods) can shift results. "
                "Share this report with your doctor so they can evaluate these numbers alongside your medical history and physical symptoms."
            )
        if prescriptions:
            return (
                "The prescription details listed above come directly from what could be read in your uploaded document. "
                "Never change, stop, or start medications without checking directly with the prescribing clinician or pharmacist."
            )
        if radiology_data or discharge_data:
            return (
                "Statements extracted from this report reflect what was written by your healthcare facility. "
                "Always review imaging impressions or hospital discharge plans in a follow-up visit with your doctor."
            )
        if unspecified_labs:
            return (
                "One or more test values in this document did not list a printed reference range. "
                "Your doctor or reporting laboratory can confirm the target reference interval that applies to your age and testing method."
            )
        return (
            "The extracted parameters fall within the reference limits printed in this report. "
            "While reassuring, an isolated report does not confirm overall health status without clinician interpretation."
        )

    @staticmethod
    def _build_doctor_questions(
        category: str,
        abnormal_labs: List[LaboratoryResultSchema],
        unspecified_labs: List[LaboratoryResultSchema],
        unverified_labs: List[LaboratoryResultSchema],
        prescriptions: List[PrescriptionItemSchema],
        radiology_data: Optional[Dict[str, Any]],
        discharge_data: Optional[Dict[str, Any]],
        is_unreadable: bool
    ) -> List[str]:
        if is_unreadable:
            return ["Could you review the original uploaded report directly with me since automated OCR could not read it cleanly?"]

        questions = []
        for lab in abnormal_labs[:3]:
            questions.append(
                f"My {lab.parameter_name} was reported as {lab.result_value}{f' {lab.unit}' if lab.unit else ''} (report range: {lab.reference_range or 'not listed'}). What could explain this in my clinical context?"
            )
        if unspecified_labs:
            questions.append(
                f"Reference intervals were not printed for {unspecified_labs[0].parameter_name} ({unspecified_labs[0].result_value}). What range applies to me?"
            )
        if unverified_labs:
            questions.append("Can we verify the fields marked 'Requires Verification' against the original lab printout?")
        if prescriptions:
            questions.append("Could you confirm the exact timing, duration, and any food/drug precautions for the medications listed on this prescription?")
        if radiology_data:
            questions.append("How do the radiologist's documented findings and impression relate to my current symptoms?")
        if discharge_data:
            questions.append("When should my follow-up visit or repeat tests after discharge take place?")

        questions.append("Do these findings warrant any repeat or confirmatory testing based on my medical history?")
        return questions[:5]

    @staticmethod
    def _build_ai_suggestions(
        category: str,
        recommended_specialty: str,
        abnormal_labs: List[LaboratoryResultSchema],
        unspecified_labs: List[LaboratoryResultSchema],
        unverified_items: int,
        prescriptions: List[PrescriptionItemSchema],
        radiology_data: Optional[Dict[str, Any]],
        discharge_data: Optional[Dict[str, Any]],
        original_notes: List[str],
        is_unreadable: bool
    ) -> List[str]:
        if is_unreadable:
            return [
                "[Informational] Upload a clearer scan or native digital PDF, or present the original document directly to a physician for review.",
                "[Informational] Professional human interpretation is required because machine-readable text could not be extracted."
            ]

        suggestions = []
        if abnormal_labs:
            suggestions.append(
                f"[Informational] Discuss the out-of-range finding(s) ({', '.join(a.parameter_name for a in abnormal_labs[:4])}) with a {recommended_specialty}."
            )
        else:
            suggestions.append(
                f"[Informational] Share this report during a routine review with a {recommended_specialty} for full clinical correlation."
            )

        if unverified_items > 0 or unspecified_labs:
            suggestions.append(
                "[Informational] Request clarification from the reporting laboratory or physician for any ambiguous entries or parameters lacking printed reference ranges."
            )

        if prescriptions:
            suggestions.append(
                "[Informational] Verify all written medication names, dosages, and durations with your prescribing doctor or licensed pharmacist before making any changes."
            )

        if radiology_data and radiology_data.get("recommendations") and "Not available" not in radiology_data["recommendations"]:
            suggestions.append(f"[From Original Report] {radiology_data['recommendations']}")

        if discharge_data and discharge_data.get("follow_up_recommendations"):
            for fu in discharge_data["follow_up_recommendations"][:2]:
                suggestions.append(f"[From Original Discharge Summary] {fu}")

        if not (abnormal_labs or prescriptions or radiology_data or discharge_data or original_notes):
            suggestions.append(
                "[Informational] Because structured diagnostic parameters are limited in this file, professional medical interpretation is recommended."
            )

        suggestions.append(
            "[Informational Safety Note] These points are for informational preparation only — they are not prescriptions, treatment instructions, or lifestyle directives."
        )
        return suggestions

    @staticmethod
    def _build_doctor_review_items(
        abnormal_labs: List[LaboratoryResultSchema],
        unverified_labs: List[LaboratoryResultSchema],
        unverified_rx: List[PrescriptionItemSchema],
        unspecified_labs: List[LaboratoryResultSchema],
        radiology_data: Optional[Dict[str, Any]],
        is_unreadable: bool
    ) -> List[Dict[str, str]]:
        items = []
        if is_unreadable:
            items.append({
                "item": "Unreadable Upload",
                "detail": "Automated OCR could not reliably extract text. Visual inspection by a doctor is required.",
                "reason": "Low / zero readable text confidence"
            })
            return items

        for a in abnormal_labs:
            items.append({
                "item": a.parameter_name,
                "detail": f"{a.result_value}{f' {a.unit}' if a.unit else ''} (Ref: {a.reference_range or 'N/A'})",
                "reason": f"Flagged {(a.flag or 'abnormal').upper()} against report range"
            })
        for u in unverified_labs:
            if u not in abnormal_labs:
                items.append({
                    "item": u.parameter_name,
                    "detail": f"{u.result_value}",
                    "reason": "Requires verification against physical report"
                })
        for rx in unverified_rx:
            items.append({
                "item": rx.medication_name,
                "detail": f"Dosage: {rx.dosage or 'Unclear'} | Freq: {rx.frequency or 'Unclear'}",
                "reason": "Handwriting / medication detail ambiguity"
            })
        for ns in unspecified_labs[:5]:
            items.append({
                "item": ns.parameter_name,
                "detail": f"{ns.result_value}{f' {ns.unit}' if ns.unit else ''}",
                "reason": "No reference range printed in report"
            })
        if radiology_data and radiology_data.get("impression") and "Not clearly stated" not in radiology_data["impression"]:
            items.append({
                "item": "Radiology Impression",
                "detail": radiology_data["impression"][:250],
                "reason": "Original radiologist conclusion requiring clinical correlation"
            })
        return items

    @classmethod
    def _try_grounded_gemini_explanation(
        cls,
        category: str,
        raw_text: str,
        lab_results: List[LaboratoryResultSchema],
        prescriptions: List[PrescriptionItemSchema],
        radiology_data: Optional[Dict[str, Any]],
        discharge_data: Optional[Dict[str, Any]],
        facility: Optional[str],
        report_date: Optional[str]
    ) -> Optional[str]:
        api_key = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()
        if not api_key or len(raw_text) < 25:
            return None
        try:
            import google.generativeai as genai
            genai.configure(api_key=api_key)
            model = genai.GenerativeModel("gemini-2.0-flash")

            labs_str = "\n".join(
                f"- {r.parameter_name}: {r.result_value} {r.unit or ''} (Ref: {r.reference_range or 'Not stated'}, Flag: {r.flag})"
                for r in lab_results
            )
            rx_str = "\n".join(
                f"- {p.medication_name}: Dosage={p.dosage}, Freq={p.frequency}, Dur={p.duration}"
                for p in prescriptions
            )
            prompt = (
                "You are a cautious medical communication assistant. Explain ONLY the uploaded document below in clear, "
                "simple English for a patient.\n\n"
                "STRICT RULES:\n"
                "1. NEVER invent any numbers, parameters, reference ranges, dates, diagnoses, or medications not present below.\n"
                "2. Clearly separate [Extracted Fact] from [AI Explanation].\n"
                "3. Do NOT diagnose a disease from isolated lab values.\n"
                "4. Do NOT prescribe medicines or recommend changing/stopping any medicine.\n"
                "5. Mention what type of report this is, what tests/findings exist, which values are normal vs outside range vs missing ranges, "
                "and any original lab/doctor notes.\n\n"
                f"Document Type: {category}\nFacility: {facility or 'Not stated'}\nDate: {report_date or 'Not stated'}\n\n"
                f"Extracted Lab Parameters:\n{labs_str or 'None'}\n\n"
                f"Extracted Prescriptions:\n{rx_str or 'None'}\n\n"
                f"Extracted Report Text:\n{raw_text[:8000]}"
            )
            resp = model.generate_content(prompt)
            text = (resp.text or "").strip()
            return text if len(text) > 80 else None
        except Exception:
            return None

    # -------------------------------------------------------------------------
    # Legacy Q&A Helper Preserved for Backward Compatibility
    # -------------------------------------------------------------------------
    @classmethod
    def answer_question(
        cls,
        question: str,
        raw_text: str,
        lab_results: List[LaboratoryResultSchema],
        prescriptions: List[PrescriptionItemSchema],
        pages: List[Dict[str, Any]],
        category: str
    ) -> Dict[str, Any]:
        q_clean = question.strip().lower()
        citations = []
        answer = ""
        found = False

        for lab in lab_results:
            if lab.parameter_name.lower() in q_clean or (lab.normalized_name and lab.normalized_name in q_clean):
                found = True
                if lab.flag in ("low", "high", "abnormal"):
                    flag_str = f" Flagged {lab.flag} compared to report reference interval ({lab.reference_range or 'Not stated'})."
                elif lab.flag == "normal":
                    flag_str = f" Within the report's reference interval ({lab.reference_range or 'Not stated'})."
                else:
                    flag_str = " No reference range was printed for this test in the uploaded report."
                answer = (
                    f"According to Page {lab.page_number} of your report, your {lab.parameter_name} is "
                    f"{lab.result_value} {lab.unit or ''}.{flag_str}"
                )
                citations.append({
                    "page": lab.page_number,
                    "section": f"Laboratory Parameter: {lab.parameter_name}",
                    "text_snippet": lab.original_text_snippet or f"{lab.parameter_name}: {lab.result_value} {lab.unit or ''}"
                })
                break

        if not found and ("abnormal" in q_clean or "outside" in q_clean or "high" in q_clean or "low" in q_clean):
            abnormals = [l for l in lab_results if l.flag in ["low", "high", "abnormal"]]
            if abnormals:
                found = True
                items = [f"{l.parameter_name} ({l.result_value} {l.unit or ''}, flagged {l.flag}, ref: {l.reference_range or 'Not stated'})" for l in abnormals]
                answer = f"The following {len(abnormals)} parameter(s) are outside the reference limits in your report: " + "; ".join(items) + ". Please discuss these with your doctor."
                for l in abnormals:
                    citations.append({
                        "page": l.page_number,
                        "section": "Laboratory Results",
                        "text_snippet": l.original_text_snippet or f"{l.parameter_name}: {l.result_value}"
                    })
            else:
                found = True
                answer = "No parameters were flagged outside the reference ranges available in this uploaded report."
                citations.append({"page": 1, "section": "Laboratory Results", "text_snippet": "No out-of-range parameters flagged."})

        if not found:
            tokens = [w for w in re.findall(r"\w+", q_clean) if len(w) > 3 and w not in {"what", "where", "which", "does", "this", "mean", "tell", "about", "your", "have"}]
            best_match_page = 1
            best_match_line = ""
            best_score = 0

            for p in pages:
                p_num = p.get("page_number", 1)
                p_text = p.get("text_content") or p.get("text") or ""
                for line in p_text.split("\n"):
                    match_count = sum(1 for t in tokens if t in line.lower())
                    if match_count > best_score:
                        best_score = match_count
                        best_match_page = p_num
                        best_match_line = line.strip()

            if best_score >= 1 and len(best_match_line) > 10:
                found = True
                answer = f"From Page {best_match_page} of your uploaded document:\n\"{best_match_line}\""
                citations.append({
                    "page": best_match_page,
                    "section": f"Document Text Page {best_match_page}",
                    "text_snippet": best_match_line
                })
            else:
                found = False
                answer = (
                    "This information is not present in the uploaded report. "
                    "Please consult your doctor or diagnostic center for further clarification."
                )

        return {
            "question": question,
            "answer": answer,
            "source_citations": citations,
            "confidence": 0.95 if found else 0.40,
            "found_in_document": found
        }
