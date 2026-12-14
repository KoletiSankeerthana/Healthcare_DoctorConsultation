"use client";

import React, { useState, useEffect, useCallback } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import {
  Sparkles,
  AlertTriangle,
  ChevronRight,
  ChevronDown,
  ChevronUp,
  ShieldCheck,
  CheckCircle2,
  Printer,
  HelpCircle,
  BookOpen,
  FileText,
  Activity,
  AlertCircle,
  ExternalLink,
  Info,
  Languages,
  Stethoscope,
  RefreshCw,
  User,
  Pill,
  FileSearch,
  Eye,
  HeartPulse,
} from "lucide-react";
import { Button } from "@/components/ui/Button";
import { getClientAuthHeaders } from "@/lib/utils";
import {
  formatLocalizedStatusBadge,
  getReportUiStrings,
} from "@/lib/medicalReportI18n";

interface ParameterExplanation {
  parameter: string;
  value: string;
  unit?: string;
  reference_range?: string;
  status: string;
  what_it_measures: string;
  clinical_context: string;
  what_it_cannot_establish: string;
}

interface MedicalTermGlossary {
  term: string;
  simple_explanation: string;
}

interface ReportObservation {
  type: string;
  observation: string;
  severity: string;
}

interface AnalysisSectionData {
  section_index: number;
  section_type: string;
  title: string;
  content_text: string;
  structured_items: Record<string, any>;
  source_citations: Array<Record<string, any>>;
}

interface DocumentAnalysis {
  id: string;
  document_id: string;
  language?: string;
  simple_summary: string;
  detailed_explanation?: string;
  important_findings: string[];
  parameter_explanations: ParameterExplanation[];
  medical_terminology: MedicalTermGlossary[];
  report_observations: ReportObservation[];
  what_patient_should_understand: string;
  questions_for_doctor: string[];
  suggested_next_steps: string[];
  emergency_warning?: string | null;
  disclaimer: string;
  translated_raw_text?: string | null;
  model_used: string;
  sections?: AnalysisSectionData[];
  created_at: string;
}

interface DocumentDetailMeta {
  id: string;
  title: string;
  document_category: string;
  sub_classification?: string;
  issuing_facility?: string;
  report_date?: string;
  status: string;
  error_message?: string;
  raw_text?: string;
  demographics?: Record<string, any>;
  demographics_json?: Record<string, any>;
  laboratory_results?: Array<Record<string, any>>;
  prescription_items?: Array<Record<string, any>>;
  radiology?: Record<string, any> | null;
  discharge_summary?: Record<string, any> | null;
  verification?: Record<string, any> | null;
}

const NOT_AVAILABLE = "Not available in the uploaded report.";

function renderTaggedText(text?: string) {
  if (!text) return null;
  const blocks = text.split(/\n{2,}/).filter((b) => b.trim().length > 0);
  return (
    <div className="space-y-4">
      {blocks.map((block, idx) => {
        const trimmed = block.trim();
        let badge: { label: string; cls: string } | null = null;
        let body = trimmed;

        const tagMatch = trimmed.match(/^\[([^\]]+)\]\s*/);
        if (tagMatch) {
          const rawTag = tagMatch[1];
          const tagLower = rawTag.toLowerCase();
          body = trimmed.slice(tagMatch[0].length);
          if (
            tagLower.startsWith("extracted fact") ||
            tagLower.startsWith("extracted text") ||
            tagLower.includes("निकाला गया") ||
            tagLower.includes("సేకరించిన") ||
            tagLower.includes("பிரித்தெடுக்கப்பட்ட")
          ) {
            badge = {
              label: rawTag,
              cls: "bg-[#E8F3FC] text-[#163B63] border-[#BAE0FC]",
            };
          } else if (tagLower.includes("ai")) {
            badge = {
              label: rawTag,
              cls: "bg-[#F0FDF9] text-[#0F766E] border-[#99F6E4]",
            };
          } else {
            badge = {
              label: rawTag,
              cls: "bg-slate-100 text-slate-700 border-slate-200",
            };
          }
        }

        return (
          <div
            key={idx}
            className="p-4 rounded-xl bg-white border border-slate-100 shadow-sm space-y-2"
          >
            {badge && (
              <span
                className={`inline-block text-[10px] font-bold uppercase tracking-wider px-2.5 py-0.5 rounded-full border ${badge.cls}`}
              >
                {badge.label}
              </span>
            )}
            <p className="text-sm text-[#1E293B] leading-relaxed whitespace-pre-line">
              {body}
            </p>
          </div>
        );
      })}
    </div>
  );
}

export default function DocumentAnalysisPage() {
  const params = useParams();
  const id = params?.id as string;

  const [analysis, setAnalysis] = useState<DocumentAnalysis | null>(null);
  const [docMeta, setDocMeta] = useState<DocumentDetailMeta | null>(null);
  const [selectedLanguage, setSelectedLanguage] = useState<string>(() => {
    if (typeof window !== "undefined") {
      const q = new URLSearchParams(window.location.search).get("lang")?.toLowerCase();
      if (q && ["en", "hi", "te", "ta", "kn", "ml"].includes(q)) return q;
    }
    return "en";
  });
  const [loading, setLoading] = useState(true);
  const [rerunning, setRerunning] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [showDetailedNarrative, setShowDetailedNarrative] = useState(true);
  const [showRawText, setShowRawText] = useState(false);
  const [showOriginalEnglishRaw, setShowOriginalEnglishRaw] = useState(false);
  const [expandedParam, setExpandedParam] = useState<string | null>(null);
  const ui = getReportUiStrings(selectedLanguage);

  const loadAnalysisData = useCallback(
    async (lang: string = "en") => {
      if (!id) return;
      try {
        setLoading(true);
        setErrorMsg(null);

        const [analysisRes, docRes] = await Promise.all([
          fetch(`/api/medical-documents/${id}/analysis?language=${lang}`, {
            headers: getClientAuthHeaders(),
            credentials: "include",
            cache: "no-store"
          }),
          fetch(`/api/medical-documents/${id}`, {
            headers: getClientAuthHeaders(),
            credentials: "include",
            cache: "no-store"
          }),
        ]);

        if (docRes.ok) {
          const d = await docRes.json();
          setDocMeta(d);
        }

        if (analysisRes.ok) {
          const a = await analysisRes.json();
          setAnalysis(a);
        } else {
          let detail = "Analysis is not yet available for this document.";
          try {
            const errJson = await analysisRes.json();
            if (errJson?.detail) detail = String(errJson.detail);
            else if (errJson?.error) detail = String(errJson.error);
          } catch {
            // ignore non-json
          }
          setAnalysis(null);
          setErrorMsg(detail);
        }
      } catch (err) {
        console.error("Failed to fetch analysis", err);
        setErrorMsg("Unable to reach the analysis service. Please try again.");
      } finally {
        setLoading(false);
      }
    },
    [id]
  );

  useEffect(() => {
    if (id) {
      loadAnalysisData(selectedLanguage);
    }
  }, [id, selectedLanguage, loadAnalysisData]);

  const handleRerunAnalysis = async () => {
    if (!id) return;
    try {
      setRerunning(true);
      setErrorMsg(null);
      const res = await fetch(
        `/api/medical-documents/${id}/analyze?language=${selectedLanguage}`,
        {
          method: "POST",
          headers: getClientAuthHeaders(),
          credentials: "include"
        }
      );
      if (res.ok) {
        await loadAnalysisData(selectedLanguage);
      } else {
        let detail = "Re-running analysis failed. Please try again.";
        try {
          const errJson = await res.json();
          if (errJson?.detail) detail = String(errJson.detail);
        } catch {
          // ignore
        }
        setErrorMsg(detail);
      }
    } catch {
      setErrorMsg("Network error while re-running AI analysis.");
    } finally {
      setRerunning(false);
    }
  };

  const handlePrint = () => {
    window.print();
  };

  useEffect(() => {
    if (selectedLanguage !== "en") {
      setShowRawText(true);
      setShowOriginalEnglishRaw(false);
    }
  }, [selectedLanguage]);

  if (loading) {
    return (
      <div className="min-h-screen bg-[#F5F9FC] py-24 text-center px-4">
        <div className="w-10 h-10 border-2 border-[#258FE5] border-t-transparent rounded-full animate-spin mx-auto mb-4" />
        <h3 className="text-base font-serif text-[#163B63]">
          {ui.loadingLabel}
        </h3>
        <p className="text-xs text-[#64748B] mt-1">
          Reading verified parameters, patient demographics, and source citations from your uploaded file
        </p>
      </div>
    );
  }

  if (!analysis) {
    return (
      <div className="min-h-screen bg-[#F5F9FC] py-16 px-4">
        <div className="max-w-xl mx-auto bg-white rounded-2xl border border-slate-200 p-8 text-center space-y-5 shadow-sm">
          <div className="w-12 h-12 rounded-full bg-amber-50 text-amber-600 flex items-center justify-center mx-auto">
            <AlertTriangle className="w-6 h-6" />
          </div>
          <div className="space-y-2">
            <h2 className="text-xl font-serif text-[#163B63]">
              Medical Report Analysis Unavailable
            </h2>
            <p className="text-sm text-[#475569] leading-relaxed">
              {errorMsg ||
                docMeta?.error_message ||
                "We could not load an analysis for this document."}
            </p>
          </div>
          <div className="flex flex-wrap items-center justify-center gap-3 pt-2">
            <Button
              variant="primary"
              size="sm"
              onClick={handleRerunAnalysis}
              disabled={rerunning}
            >
              <RefreshCw
                className={`w-4 h-4 mr-1.5 ${rerunning ? "animate-spin" : ""}`}
              />
              {rerunning ? "Re-running Analysis..." : "Retry / Run AI Analysis"}
            </Button>
            <Link href={`/patient/medical-records/${id}`}>
              <Button variant="outline" size="sm">
                <FileText className="w-4 h-4 mr-1.5" />
                View Extracted Data
              </Button>
            </Link>
            <a
              href={`/api/medical-documents/${id}/download?inline=true`}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center px-3.5 py-2 text-xs font-medium rounded-lg border border-slate-200 text-[#163B63] hover:bg-slate-50 transition-colors"
            >
              <Eye className="w-4 h-4 mr-1.5" />
              View Original File
            </a>
          </div>
        </div>
      </div>
    );
  }

  // Index the 8 structured sections returned by the backend
  const sectionMap = new Map<string, AnalysisSectionData>();
  (analysis.sections || []).forEach((s) => {
    sectionMap.set(s.section_type, s);
  });

  const sec1Overview = sectionMap.get("document_overview")?.structured_items || {
    title: docMeta?.title || "Uploaded Medical Document",
    category: docMeta?.document_category || NOT_AVAILABLE,
    sub_classification: docMeta?.sub_classification || NOT_AVAILABLE,
    issuing_facility: docMeta?.issuing_facility || NOT_AVAILABLE,
    report_date: docMeta?.report_date || NOT_AVAILABLE,
    verification_status: docMeta?.verification?.verification_status || "unknown",
    accuracy_score: docMeta?.verification?.accuracy_score ?? null,
    is_unreadable: false,
  };

  const demographicsSource =
    docMeta?.demographics || docMeta?.demographics_json || {};
  const sec2Patient = sectionMap.get("extracted_patient_info")?.structured_items || {
    patient_name: demographicsSource.patient_name || NOT_AVAILABLE,
    age: demographicsSource.age || NOT_AVAILABLE,
    sex: demographicsSource.sex || NOT_AVAILABLE,
    patient_or_report_id:
      demographicsSource.patient_id ||
      demographicsSource.uhid ||
      demographicsSource.report_id ||
      NOT_AVAILABLE,
    hospital_or_lab_name:
      demographicsSource.hospital_name ||
      docMeta?.issuing_facility ||
      NOT_AVAILABLE,
    doctor_name: demographicsSource.referring_doctor || NOT_AVAILABLE,
    report_title: docMeta?.title || NOT_AVAILABLE,
    report_category:
      docMeta?.sub_classification || docMeta?.document_category || NOT_AVAILABLE,
    sample_collection_date:
      demographicsSource.sample_collection_date || NOT_AVAILABLE,
    report_generation_date:
      demographicsSource.report_date || docMeta?.report_date || NOT_AVAILABLE,
    specimen_type: demographicsSource.specimen_type || NOT_AVAILABLE,
    clinical_history: demographicsSource.clinical_history || NOT_AVAILABLE,
  };

  const sec3Structured = sectionMap.get("structured_parameters")
    ?.structured_items || {
    parameters: (docMeta?.laboratory_results || []).map((r) => ({
      id: r.id,
      parameter: r.parameter_name,
      observed_value: r.value,
      unit: r.unit,
      reference_range: r.reference_range,
      status: r.flag === "unspecified" ? "unspecified" : r.flag,
      flag: r.flag,
      page_number: r.page_number,
      source_text: r.raw_line,
      confidence: r.confidence_score,
    })),
    prescriptions: docMeta?.prescription_items || [],
    radiology: docMeta?.radiology || null,
    discharge_summary: docMeta?.discharge_summary || null,
  };

  const sec4Summary = sectionMap.get("ai_summary")?.structured_items || {
    ai_summary: analysis.simple_summary,
    detailed_text_explanation: analysis.detailed_explanation,
    important_findings: analysis.important_findings || [],
    terminology: analysis.medical_terminology || [],
    patient_understanding: analysis.what_patient_should_understand,
  };

  const sec5Findings = sectionMap.get("detailed_findings")?.structured_items || {
    parameter_explanations: analysis.parameter_explanations || [],
    report_observations: analysis.report_observations || [],
    original_report_statements: [],
  };

  const sec6Suggestions = sectionMap.get("ai_suggestions")?.structured_items || {
    relevant_specialty: "General Medicine / Primary Care",
    suggested_next_steps: analysis.suggested_next_steps || [],
    questions_for_doctor: analysis.questions_for_doctor || [],
    informational_notice:
      "AI suggestions are for educational preparation only and do not constitute medical diagnosis or treatment.",
  };

  const sec7DoctorReview = sectionMap.get("doctor_review")?.structured_items || {
    items_requiring_review: [],
    emergency_warning: analysis.emergency_warning,
    isolation_warning:
      "An isolated abnormal laboratory value or imaging observation cannot establish a medical diagnosis on its own.",
  };

  const sec8Traceability = sectionMap.get("source_traceability")
    ?.structured_items || {
    total_pages: docMeta?.verification?.total_pages ?? "Not available",
    processed_pages: docMeta?.verification?.processed_pages ?? "Not available",
    failed_pages: docMeta?.verification?.failed_pages || [],
    uncertain_fields_count:
      docMeta?.verification?.uncertain_fields_count ?? 0,
    verification_status:
      docMeta?.verification?.verification_status || "unknown",
    accuracy_score: docMeta?.verification?.accuracy_score ?? null,
    raw_text_preview: docMeta?.raw_text?.slice(0, 1200) || "",
  };

  const parametersList: Array<Record<string, any>> =
    sec3Structured.parameters || [];
  const prescriptionsList: Array<Record<string, any>> =
    sec3Structured.prescriptions || [];
  const radiologyData = sec3Structured.radiology;
  const dischargeData = sec3Structured.discharge_summary;
  const isUnreadable = Boolean(sec1Overview.is_unreadable);
  const rawFullText = docMeta?.raw_text || sec8Traceability.raw_text_preview || "";
  const translatedRawText =
    analysis.translated_raw_text || sec8Traceability.translated_raw_text || "";

  return (
    <div className="min-h-screen bg-[#F5F9FC] py-8 lg:py-12 text-left print:bg-white print:py-2">
      <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 space-y-6">
        {/* Navigation & Action Toolbar (hidden in print) */}
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 print:hidden">
          <div className="flex items-center flex-wrap gap-1.5 text-xs font-medium text-[#64748B]">
            <Link
              href="/patient/dashboard"
              className="hover:text-[#258FE5] transition-colors"
            >
              Patient Sanctuary
            </Link>
            <ChevronRight className="w-3.5 h-3.5 text-[#20B8AD]" />
            <Link
              href="/patient/medical-records"
              className="hover:text-[#258FE5] transition-colors"
            >
              Medical Records
            </Link>
            <ChevronRight className="w-3.5 h-3.5 text-[#20B8AD]" />
            <Link
              href={`/patient/medical-records/${id}`}
              className="hover:text-[#258FE5] transition-colors"
            >
              Extracted Data
            </Link>
            <ChevronRight className="w-3.5 h-3.5 text-[#20B8AD]" />
            <span className="text-[#163B63] font-semibold">
              AI Medical Report Analysis
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {/* Language Selector */}
            <div className="flex items-center gap-1 bg-white border border-slate-200 rounded-lg px-2 py-1 shadow-sm">
              <Languages className="w-3.5 h-3.5 text-[#258FE5]" />
              {(["en", "hi", "te", "ta"] as const).map((lang) => (
                <button
                  key={lang}
                  type="button"
                  onClick={() => setSelectedLanguage(lang)}
                  className={`px-2 py-0.5 rounded text-[11px] font-semibold uppercase transition-colors ${
                    selectedLanguage === lang
                      ? "bg-[#258FE5] text-white"
                      : "text-[#64748B] hover:text-[#163B63]"
                  }`}
                >
                  {lang}
                </button>
              ))}
            </div>

            <a
              href={`/api/medical-documents/${id}/download?inline=true`}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center px-3 py-1.5 text-xs font-medium rounded-lg border border-slate-200 bg-white text-[#163B63] hover:bg-slate-50 transition-colors"
            >
              <ExternalLink className="w-3.5 h-3.5 mr-1.5 text-[#258FE5]" />
              View Original File
            </a>

            <Link
              href={`/patient/medical-records/${id}`}
              className="inline-flex items-center px-3 py-1.5 text-xs font-medium rounded-lg border border-slate-200 bg-white text-[#163B63] hover:bg-slate-50 transition-colors"
            >
              <FileSearch className="w-3.5 h-3.5 mr-1.5 text-[#20B8AD]" />
              View Extracted Data
            </Link>

            <Button
              variant="outline"
              size="sm"
              onClick={handleRerunAnalysis}
              disabled={rerunning}
              className="bg-white text-xs"
            >
              <RefreshCw
                className={`w-3.5 h-3.5 mr-1.5 ${rerunning ? "animate-spin" : ""}`}
              />
              {rerunning ? "Re-analyzing..." : "Re-run Analysis"}
            </Button>

            <Button variant="primary" size="sm" onClick={handlePrint} className="text-xs">
              <Printer className="w-3.5 h-3.5 mr-1.5" />
              Print / Save PDF
            </Button>
          </div>
        </div>

        {/* Unreadable / Action-Needed Warning Banner */}
        {(isUnreadable ||
          sec1Overview.verification_status === "action_needed") && (
          <div className="bg-amber-50 border border-amber-200 rounded-2xl p-5 flex items-start gap-3">
            <AlertTriangle className="w-5 h-5 text-amber-700 shrink-0 mt-0.5" />
            <div className="space-y-1">
              <h3 className="text-sm font-semibold text-amber-900">
                Document Text Could Not Be Reliably Extracted
              </h3>
              <p className="text-xs text-amber-800 leading-relaxed">
                This file appears to be an image-based or low-clarity scan without readable embedded text, or OCR could not read it reliably. No medical values have been guessed or fabricated. Please upload a clearer PDF/image or verify the original document directly.
              </p>
            </div>
          </div>
        )}

        {/* Section 1: Document Overview */}
        <section className="bg-white rounded-2xl border border-slate-200 shadow-sm overflow-hidden">
          <div className="bg-[#163B63] bg-gradient-to-r from-[#163B63] to-[#1D4E85] text-white px-6 py-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
            <div className="space-y-1">
              <div className="flex items-center gap-2 text-[11px] font-semibold uppercase tracking-wider text-sky-200">
                <Sparkles className="w-3.5 h-3.5" />
                <span>{ui.section1Kicker}</span>
              </div>
              <h1 className="text-xl sm:text-2xl font-serif font-semibold text-white">
                {sec1Overview.title || docMeta?.title || "Medical Report"}
              </h1>
              <p className="text-xs text-sky-100">
                {ui.facility}: {sec1Overview.issuing_facility || ui.notAvailable} • {ui.date}:{" "}
                {sec1Overview.report_date || ui.notAvailable}
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <span className="px-3 py-1 rounded-full bg-white/15 border border-white/30 text-xs font-medium text-white">
                {sec1Overview.sub_classification ||
                  sec1Overview.category ||
                  "Medical Document"}
              </span>
              <span
                className={`px-3 py-1 rounded-full text-xs font-semibold border shadow-sm ${
                  sec1Overview.verification_status === "verified"
                    ? "bg-emerald-100 text-emerald-950 border-emerald-400"
                    : "bg-amber-100 text-amber-950 border-amber-400"
                }`}
              >
                {sec1Overview.verification_status === "verified"
                  ? ui.verifiedBadge
                  : sec1Overview.verification_status === "action_needed"
                  ? ui.actionNeededBadge
                  : ui.requiresVerificationBadge}
              </span>
            </div>
          </div>

          <div className="px-6 py-4 bg-[#F8FBFE] border-t border-slate-100 flex items-start gap-2.5 text-xs text-[#475569]">
            <ShieldCheck className="w-4 h-4 text-[#20B8AD] shrink-0 mt-0.5" />
            <p>
              <strong>{ui.policyLabel}</strong> {ui.policyBodyBefore}{" "}
              <code className="px-1 py-0.5 bg-slate-100 rounded text-[11px]">
                {ui.notAvailable}
              </code>{" "}
              {ui.policyBodyAfter}
            </p>
          </div>
        </section>

        {/* Section 2: Extracted Patient & Document Information */}
        <section className="bg-white rounded-2xl border border-slate-200 p-6 shadow-sm space-y-4">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <User className="w-4 h-4 text-[#258FE5]" />
              <h2 className="text-base font-serif font-semibold text-[#163B63]">
                {sectionMap.get("extracted_patient_info")?.title || "2. Extracted Patient Information"}
              </h2>
            </div>
            <span className="text-[10px] font-bold uppercase tracking-wider px-2.5 py-0.5 rounded-full bg-[#E8F3FC] text-[#163B63] border border-[#BAE0FC]">
              {ui.extractedBadge}
            </span>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3 text-sm">
            {[
              { label: ui.sec2Fields.patientName, val: sec2Patient.patient_name },
              { label: ui.sec2Fields.age, val: sec2Patient.age },
              { label: ui.sec2Fields.sex, val: sec2Patient.sex },
              { label: ui.sec2Fields.patientId, val: sec2Patient.patient_or_report_id },
              { label: ui.sec2Fields.facility, val: sec2Patient.hospital_or_lab_name },
              { label: ui.sec2Fields.doctorName, val: sec2Patient.doctor_name },
              { label: ui.sec2Fields.sampleDate, val: sec2Patient.sample_collection_date },
              { label: ui.sec2Fields.reportDate, val: sec2Patient.report_generation_date },
              { label: ui.sec2Fields.specimenType, val: sec2Patient.specimen_type },
            ].map((field) => {
              const display = field.val || ui.notAvailable;
              const isMissing =
                display === NOT_AVAILABLE || display === ui.notAvailable;
              return (
                <div
                  key={field.label}
                  className="p-3 rounded-xl bg-slate-50/70 border border-slate-100"
                >
                  <div className="text-[11px] font-medium text-[#64748B] uppercase tracking-wide">
                    {field.label}
                  </div>
                  <div
                    className={`mt-0.5 text-sm font-medium ${
                      isMissing ? "text-slate-500 italic" : "text-[#163B63]"
                    }`}
                  >
                    {isMissing ? ui.notAvailable : display}
                  </div>
                </div>
              );
            })}
          </div>

          {sec2Patient.clinical_history &&
            sec2Patient.clinical_history !== NOT_AVAILABLE &&
            sec2Patient.clinical_history !== ui.notAvailable && (
              <div className="p-3 rounded-xl bg-slate-50 border border-slate-100 text-xs text-[#334155]">
                <span className="font-semibold text-[#163B63]">
                  {ui.sec2Fields.clinicalHistory}{" "}
                </span>
                {sec2Patient.clinical_history}
              </div>
            )}
        </section>

        {/* Section 3: Structured Medical Parameters */}
        <section className="bg-white rounded-2xl border border-slate-200 p-6 shadow-sm space-y-5">
          <div className="flex items-center justify-between gap-2 flex-wrap">
            <div className="flex items-center gap-2">
              <Activity className="w-4 h-4 text-[#258FE5]" />
              <h2 className="text-base font-serif font-semibold text-[#163B63]">
                {sectionMap.get("structured_parameters")?.title || "3. Structured Medical Parameters"}
              </h2>
            </div>
            <span className="text-[10px] font-bold uppercase tracking-wider px-2.5 py-0.5 rounded-full bg-[#E8F3FC] text-[#163B63] border border-[#BAE0FC]">
              {ui.extractedBadge}
            </span>
          </div>

          {/* 3A: Lab Parameters Table */}
          {parametersList.length > 0 && (
            <div className="overflow-x-auto rounded-xl border border-slate-200">
              <table className="w-full text-left border-collapse text-sm">
                <thead>
                  <tr className="bg-[#F5F9FC] border-b border-slate-200 text-[11px] font-bold uppercase tracking-wider text-[#475569]">
                    <th className="py-3 px-4">{ui.sec3Table.parameter}</th>
                    <th className="py-3 px-4">{ui.sec3Table.observedValue}</th>
                    <th className="py-3 px-4">{ui.sec3Table.unit}</th>
                    <th className="py-3 px-4">{ui.sec3Table.referenceRange}</th>
                    <th className="py-3 px-4">{ui.sec3Table.status}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {parametersList.map((row, idx) => {
                    const badge = formatLocalizedStatusBadge(
                      row.status,
                      row.flag,
                      selectedLanguage
                    );
                    const hasUnit =
                      row.unit &&
                      row.unit !== "Not stated" &&
                      row.unit !== ui.sec3Table.notAvailableShort;
                    const hasRange =
                      row.reference_range &&
                      row.reference_range !== "Not stated in report";
                    return (
                      <tr key={row.id || idx} className="hover:bg-slate-50/70 align-top">
                        <td className="py-3 px-4">
                          <div className="font-semibold text-[#163B63]">
                            {row.parameter}
                          </div>
                          {row.source_text && (
                            <div className="text-[11px] text-slate-400 mt-0.5 font-mono truncate max-w-xs" title={row.source_text}>
                              {row.page_number ? `Page ${row.page_number}: ` : ""}
                              {row.source_text}
                            </div>
                          )}
                        </td>
                        <td className="py-3 px-4 font-semibold text-[#0F172A]">
                          {row.observed_value || ui.notAvailable}
                        </td>
                        <td className="py-3 px-4 text-[#475569]">
                          {hasUnit ? (
                            row.unit
                          ) : (
                            <span className="text-slate-400 italic text-xs">
                              {ui.sec3Table.notAvailableShort}
                            </span>
                          )}
                        </td>
                        <td className="py-3 px-4 text-[#475569]">
                          {hasRange ? (
                            row.reference_range
                          ) : (
                            <span className="text-slate-400 italic text-xs">
                              {ui.sec3Table.noRangePrinted}
                            </span>
                          )}
                        </td>
                        <td className="py-3 px-4">
                          <span
                            className={`inline-block text-[11px] font-semibold px-2.5 py-0.5 rounded-full border ${badge.cls}`}
                          >
                            {badge.label}
                          </span>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}

          {/* 3B: Medications / Prescriptions */}
          {prescriptionsList.length > 0 && (
            <div className="space-y-3">
              <div className="flex items-center gap-2 text-sm font-semibold text-[#163B63]">
                <Pill className="w-4 h-4 text-[#20B8AD]" />
                <span>Extracted Medications / Prescriptions</span>
              </div>
              <div className="overflow-x-auto rounded-xl border border-slate-200">
                <table className="w-full text-left border-collapse text-sm">
                  <thead>
                    <tr className="bg-[#F5F9FC] border-b border-slate-200 text-[11px] font-bold uppercase tracking-wider text-[#475569]">
                      <th className="py-2.5 px-4">Medication</th>
                      <th className="py-2.5 px-4">Dosage</th>
                      <th className="py-2.5 px-4">Frequency</th>
                      <th className="py-2.5 px-4">Duration</th>
                      <th className="py-2.5 px-4">Verification</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {prescriptionsList.map((med, idx) => {
                      const needsVerify =
                        med.needs_verification ||
                        (typeof med.confidence_score === "number" &&
                          med.confidence_score < 0.75);
                      return (
                        <tr key={med.id || idx} className="hover:bg-slate-50/70">
                          <td className="py-3 px-4 font-semibold text-[#163B63]">
                            {med.medication_name || med.name || NOT_AVAILABLE}
                            {med.instructions && (
                              <div className="text-xs font-normal text-[#64748B] mt-0.5">
                                {med.instructions}
                              </div>
                            )}
                          </td>
                          <td className="py-3 px-4 text-[#334155]">
                            {med.dosage || (
                              <span className="text-slate-400 italic text-xs">
                                Not available
                              </span>
                            )}
                          </td>
                          <td className="py-3 px-4 text-[#334155]">
                            {med.frequency || (
                              <span className="text-slate-400 italic text-xs">
                                Not available
                              </span>
                            )}
                          </td>
                          <td className="py-3 px-4 text-[#334155]">
                            {med.duration || (
                              <span className="text-slate-400 italic text-xs">
                                Not available
                              </span>
                            )}
                          </td>
                          <td className="py-3 px-4">
                            <span
                              className={`inline-block text-[11px] font-semibold px-2 py-0.5 rounded-full border ${
                                needsVerify
                                  ? "bg-orange-50 text-orange-800 border-orange-200"
                                  : "bg-emerald-50 text-emerald-700 border-emerald-200"
                              }`}
                            >
                              {needsVerify ? "Requires verification" : "Extracted"}
                            </span>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* 3C: Radiology Report Structure */}
          {radiologyData &&
            (radiologyData.findings ||
              radiologyData.impression ||
              radiologyData.modality) && (
              <div className="p-4 rounded-xl bg-slate-50 border border-slate-200 space-y-3">
                <div className="text-sm font-semibold text-[#163B63]">
                  Radiology / Imaging Report Extract
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
                  <div>
                    <span className="font-semibold text-[#475569]">Modality / Study: </span>
                    <span className="text-[#163B63]">
                      {radiologyData.modality || NOT_AVAILABLE}
                    </span>
                  </div>
                  <div>
                    <span className="font-semibold text-[#475569]">Technique: </span>
                    <span className="text-[#163B63]">
                      {radiologyData.technique || NOT_AVAILABLE}
                    </span>
                  </div>
                </div>
                <div className="space-y-1 text-sm">
                  <div className="text-xs font-bold uppercase text-[#475569]">
                    Findings (Verbatim)
                  </div>
                  <p className="text-[#1E293B] whitespace-pre-line bg-white p-3 rounded-lg border border-slate-200">
                    {radiologyData.findings || NOT_AVAILABLE}
                  </p>
                </div>
                <div className="space-y-1 text-sm">
                  <div className="text-xs font-bold uppercase text-[#475569]">
                    Impression (Verbatim)
                  </div>
                  <p className="text-[#1E293B] whitespace-pre-line bg-white p-3 rounded-lg border border-slate-200">
                    {radiologyData.impression || NOT_AVAILABLE}
                  </p>
                </div>
                <div className="space-y-1 text-sm">
                  <div className="text-xs font-bold uppercase text-[#475569]">
                    Recommendations in Report
                  </div>
                  <p className="text-[#475569] whitespace-pre-line bg-white p-3 rounded-lg border border-slate-200">
                    {radiologyData.recommendations || NOT_AVAILABLE}
                  </p>
                </div>
              </div>
            )}

          {/* 3D: Discharge Summary Structure */}
          {dischargeData &&
            (dischargeData.discharge_diagnosis ||
              dischargeData.admission_diagnosis ||
              dischargeData.follow_up_instructions) && (
              <div className="p-4 rounded-xl bg-slate-50 border border-slate-200 space-y-3">
                <div className="text-sm font-semibold text-[#163B63]">
                  Discharge Summary Extract
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
                  <div>
                    <span className="font-semibold text-[#475569]">Admission Date: </span>
                    <span>{dischargeData.admission_date || NOT_AVAILABLE}</span>
                  </div>
                  <div>
                    <span className="font-semibold text-[#475569]">Discharge Date: </span>
                    <span>{dischargeData.discharge_date || NOT_AVAILABLE}</span>
                  </div>
                  <div className="sm:col-span-2">
                    <span className="font-semibold text-[#475569]">
                      Admission Diagnosis:{" "}
                    </span>
                    <span>{dischargeData.admission_diagnosis || NOT_AVAILABLE}</span>
                  </div>
                  <div className="sm:col-span-2">
                    <span className="font-semibold text-[#475569]">
                      Discharge Diagnosis:{" "}
                    </span>
                    <span>{dischargeData.discharge_diagnosis || NOT_AVAILABLE}</span>
                  </div>
                  {dischargeData.procedures && (
                    <div className="sm:col-span-2">
                      <span className="font-semibold text-[#475569]">
                        Procedures / Hospital Course:{" "}
                      </span>
                      <span>{dischargeData.procedures}</span>
                    </div>
                  )}
                  <div className="sm:col-span-2">
                    <span className="font-semibold text-[#475569]">
                      Follow-Up Instructions:{" "}
                    </span>
                    <span>
                      {dischargeData.follow_up_instructions || NOT_AVAILABLE}
                    </span>
                  </div>
                </div>
              </div>
            )}

          {parametersList.length === 0 &&
            prescriptionsList.length === 0 &&
            !(
              radiologyData &&
              (radiologyData.findings ||
                radiologyData.impression ||
                radiologyData.modality)
            ) &&
            !(
              dischargeData &&
              (dischargeData.discharge_diagnosis ||
                dischargeData.admission_diagnosis ||
                dischargeData.follow_up_instructions)
            ) && (
              <div className="p-5 rounded-xl bg-slate-50 border border-slate-200 text-sm text-[#475569]">
                No structured laboratory parameters, prescriptions, radiology findings, or discharge fields were identified in the uploaded document text. Review Section 8 (Source Document & Raw Extracted Text) or open the original file directly.
              </div>
            )}
        </section>

        {/* Section 4: AI Summary & Detailed Text-Based Explanation */}
        <section className="bg-white rounded-2xl border border-slate-200 p-6 shadow-sm space-y-5">
          <div className="flex items-center justify-between gap-2 flex-wrap">
            <div className="flex items-center gap-2">
              <BookOpen className="w-4 h-4 text-[#20B8AD]" />
              <h2 className="text-base font-serif font-semibold text-[#163B63]">
                {sectionMap.get("ai_summary")?.title || "4. AI Summary & Detailed Explanation"}
              </h2>
            </div>
            <span className="text-[10px] font-bold uppercase tracking-wider px-2.5 py-0.5 rounded-full bg-[#F0FDF9] text-[#0F766E] border border-[#99F6E4]">
              {ui.aiEduBadge}
            </span>
          </div>

          <div className="p-4 rounded-xl bg-[#F5F9FC] border border-[#DCEBF9] space-y-2">
            <div className="text-xs font-bold uppercase tracking-wider text-[#163B63]">
              {ui.sec4.executiveSummary}
            </div>
            <p className="text-sm text-[#1E293B] leading-relaxed whitespace-pre-line">
              {sec4Summary.ai_summary || analysis.simple_summary}
            </p>
          </div>

          {(sec4Summary.important_findings || []).length > 0 && (
            <div className="space-y-2">
              <div className="text-xs font-bold uppercase tracking-wider text-[#475569]">
                {ui.sec4.keyObservations}
              </div>
              <ul className="space-y-1.5">
                {(sec4Summary.important_findings || []).map(
                  (finding: string, idx: number) => (
                    <li
                      key={idx}
                      className="flex items-start gap-2 text-sm text-[#1E293B]"
                    >
                      <CheckCircle2 className="w-4 h-4 text-[#258FE5] shrink-0 mt-0.5" />
                      <span>{finding}</span>
                    </li>
                  )
                )}
              </ul>
            </div>
          )}

          {/* Detailed Text-Based Explanation (Expandable) */}
          {(sec4Summary.detailed_text_explanation ||
            analysis.detailed_explanation) && (
            <div className="border border-slate-200 rounded-xl overflow-hidden bg-slate-50/50">
              <button
                type="button"
                onClick={() => setShowDetailedNarrative(!showDetailedNarrative)}
                className="w-full px-4 py-3 flex items-center justify-between text-left bg-slate-100/70 hover:bg-slate-100 transition-colors"
              >
                <span className="text-sm font-semibold text-[#163B63] flex items-center gap-2">
                  <FileText className="w-4 h-4 text-[#258FE5]" />
                  {ui.sec4.detailedNarrativeToggle}
                </span>
                {showDetailedNarrative ? (
                  <ChevronUp className="w-4 h-4 text-[#64748B]" />
                ) : (
                  <ChevronDown className="w-4 h-4 text-[#64748B]" />
                )}
              </button>
              {showDetailedNarrative && (
                <div className="p-4">
                  {renderTaggedText(
                    sec4Summary.detailed_text_explanation ||
                      analysis.detailed_explanation
                  )}
                </div>
              )}
            </div>
          )}

          {(sec4Summary.patient_understanding ||
            analysis.what_patient_should_understand) && (
            <div className="p-4 rounded-xl bg-slate-50 border border-slate-100 space-y-1">
              <div className="text-xs font-bold uppercase tracking-wider text-[#475569]">
                {ui.sec4.whatMeansForYou}
              </div>
              <p className="text-sm text-[#334155] leading-relaxed">
                {sec4Summary.patient_understanding ||
                  analysis.what_patient_should_understand}
              </p>
            </div>
          )}

          {(sec4Summary.terminology || analysis.medical_terminology || []).length >
            0 && (
            <div className="space-y-2">
              <div className="text-xs font-bold uppercase tracking-wider text-[#475569]">
                {ui.sec4.terminologyTitle}
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                {(sec4Summary.terminology || analysis.medical_terminology).map(
                  (t: MedicalTermGlossary, i: number) => (
                    <div
                      key={i}
                      className="p-3 rounded-xl bg-slate-50 border border-slate-100 text-xs space-y-1"
                    >
                      <div className="font-semibold text-[#163B63]">
                        {t.term}
                      </div>
                      <p className="text-[#475569] leading-relaxed">
                        {t.simple_explanation}
                      </p>
                    </div>
                  )
                )}
              </div>
            </div>
          )}
        </section>

        {/* Section 5: Detailed Findings and Observations */}
        <section className="bg-white rounded-2xl border border-slate-200 p-6 shadow-sm space-y-5">
          <div className="flex items-center justify-between gap-2 flex-wrap">
            <div className="flex items-center gap-2">
              <HeartPulse className="w-4 h-4 text-[#258FE5]" />
              <h2 className="text-base font-serif font-semibold text-[#163B63]">
                {sectionMap.get("detailed_findings")?.title || "5. Detailed Findings and Observations"}
              </h2>
            </div>
            <span className="text-[10px] font-bold uppercase tracking-wider px-2.5 py-0.5 rounded-full bg-[#F0FDF9] text-[#0F766E] border border-[#99F6E4]">
              {ui.paramContextBadge}
            </span>
          </div>

          {(sec5Findings.parameter_explanations || []).length > 0 ? (
            <div className="space-y-3">
              {(sec5Findings.parameter_explanations || []).map(
                (p: ParameterExplanation, idx: number) => {
                  const badge = formatLocalizedStatusBadge(
                    p.status,
                    undefined,
                    selectedLanguage
                  );
                  const isOpen =
                    expandedParam === p.parameter ||
                    (expandedParam === null && idx < 4);
                  return (
                    <div
                      key={`${p.parameter}-${idx}`}
                      className="border border-slate-200 rounded-xl overflow-hidden"
                    >
                      <button
                        type="button"
                        onClick={() =>
                          setExpandedParam(isOpen ? "__none__" : p.parameter)
                        }
                        className="w-full px-4 py-3 flex items-center justify-between gap-3 bg-slate-50/70 hover:bg-slate-50 text-left"
                      >
                        <div className="flex items-center flex-wrap gap-2">
                          <span className="font-semibold text-sm text-[#163B63]">
                            {p.parameter}
                          </span>
                          <span className="text-xs font-mono text-[#0F172A] bg-white px-2 py-0.5 rounded border border-slate-200">
                            {p.value} {p.unit || ""}
                          </span>
                          {p.reference_range && (
                            <span className="text-[11px] text-[#64748B]">
                              Ref: {p.reference_range}
                            </span>
                          )}
                        </div>
                        <div className="flex items-center gap-2 shrink-0">
                          <span
                            className={`text-[11px] font-semibold px-2.5 py-0.5 rounded-full border ${badge.cls}`}
                          >
                            {badge.label}
                          </span>
                          {isOpen ? (
                            <ChevronUp className="w-4 h-4 text-[#64748B]" />
                          ) : (
                            <ChevronDown className="w-4 h-4 text-[#64748B]" />
                          )}
                        </div>
                      </button>

                      {isOpen && (
                        <div className="p-4 space-y-2.5 text-xs text-[#334155] bg-white border-t border-slate-100">
                          <p>
                            <strong className="text-[#163B63]">
                              {ui.sec5.whatItMeasures}{" "}
                            </strong>
                            {p.what_it_measures}
                          </p>
                          <p>
                            <strong className="text-[#163B63]">
                              {ui.sec5.clinicalContext}{" "}
                            </strong>
                            {p.clinical_context}
                          </p>
                          <p className="text-[#64748B]">
                            <strong className="text-[#475569]">
                              {ui.sec5.limitation}{" "}
                            </strong>
                            {p.what_it_cannot_establish}
                          </p>
                        </div>
                      )}
                    </div>
                  );
                }
              )}
            </div>
          ) : (
            <p className="text-sm text-[#64748B]">
              {ui.sec5.noQuantitativeParams}
            </p>
          )}

          {(sec5Findings.report_observations || []).length > 0 && (
            <div className="space-y-2 pt-2">
              <div className="text-xs font-bold uppercase tracking-wider text-[#475569]">
                {ui.sec5.docObservations}
              </div>
              <div className="space-y-2">
                {(sec5Findings.report_observations || []).map(
                  (obs: ReportObservation, i: number) => (
                    <div
                      key={i}
                      className="p-3 rounded-xl bg-slate-50 border border-slate-100 flex items-start gap-2.5 text-xs text-[#1E293B]"
                    >
                      <Info className="w-4 h-4 text-[#258FE5] shrink-0 mt-0.5" />
                      <div>
                        <span className="font-semibold text-[#163B63] capitalize">
                          {obs.type}:{" "}
                        </span>
                        {obs.observation}
                      </div>
                    </div>
                  )
                )}
              </div>
            </div>
          )}
        </section>

        {/* Section 6: AI Suggestions and Next Steps */}
        <section className="bg-white rounded-2xl border border-slate-200 p-6 shadow-sm space-y-5">
          <div className="flex items-center justify-between gap-2 flex-wrap">
            <div className="flex items-center gap-2">
              <Stethoscope className="w-4 h-4 text-[#20B8AD]" />
              <h2 className="text-base font-serif font-semibold text-[#163B63]">
                {sectionMap.get("ai_suggestions")?.title || "6. AI Suggestions and Next Steps"}
              </h2>
            </div>
            <span className="text-[10px] font-bold uppercase tracking-wider px-2.5 py-0.5 rounded-full bg-slate-100 text-slate-700 border border-slate-200">
              {ui.infoOnlyBadge}
            </span>
          </div>

          {sec6Suggestions.relevant_specialty && (
            <div className="p-3.5 rounded-xl bg-[#F5F9FC] border border-[#DCEBF9] text-xs text-[#163B63]">
              <strong>{ui.sec6.suggestedSpecialty} </strong>
              {sec6Suggestions.relevant_specialty}
            </div>
          )}

          <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
            <div className="space-y-2.5">
              <div className="text-xs font-bold uppercase tracking-wider text-[#475569]">
                {ui.sec6.nextSteps}
              </div>
              <ul className="space-y-2">
                {(sec6Suggestions.suggested_next_steps || []).map(
                  (step: string, i: number) => (
                    <li
                      key={i}
                      className="flex items-start gap-2 text-xs text-[#1E293B] bg-slate-50 p-2.5 rounded-lg border border-slate-100"
                    >
                      <CheckCircle2 className="w-4 h-4 text-[#20B8AD] shrink-0 mt-0.5" />
                      <span>{step}</span>
                    </li>
                  )
                )}
              </ul>
            </div>

            <div className="space-y-2.5">
              <div className="text-xs font-bold uppercase tracking-wider text-[#475569] flex items-center gap-1.5">
                <HelpCircle className="w-3.5 h-3.5 text-[#258FE5]" />
                <span>{ui.sec6.questionsForDoctor}</span>
              </div>
              <ul className="space-y-2">
                {(sec6Suggestions.questions_for_doctor || []).map(
                  (q: string, i: number) => (
                    <li
                      key={i}
                      className="flex items-start gap-2 text-xs text-[#1E293B] bg-slate-50 p-2.5 rounded-lg border border-slate-100"
                    >
                      <span className="font-bold text-[#258FE5]">{i + 1}.</span>
                      <span>{q}</span>
                    </li>
                  )
                )}
              </ul>
            </div>
          </div>
        </section>

        {/* Section 7: Important Information Requiring Doctor Review */}
        <section className="bg-white rounded-2xl border border-slate-200 p-6 shadow-sm space-y-4">
          <div className="flex items-center gap-2">
            <AlertCircle className="w-4 h-4 text-amber-600" />
            <h2 className="text-base font-serif font-semibold text-[#163B63]">
              {sectionMap.get("doctor_review")?.title || "7. Important Information Requiring Doctor Review"}
            </h2>
          </div>

          {sec7DoctorReview.emergency_warning && (
            <div className="p-4 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-800 space-y-1">
              <div className="font-bold uppercase tracking-wide">
                {ui.sec7.urgentNote}
              </div>
              <p className="leading-relaxed">
                {sec7DoctorReview.emergency_warning}
              </p>
            </div>
          )}

          {(sec7DoctorReview.items_requiring_review || []).length > 0 ? (
            <div className="space-y-2">
              {(sec7DoctorReview.items_requiring_review || []).map(
                (item: Record<string, any>, idx: number) => (
                  <div
                    key={idx}
                    className="p-3.5 rounded-xl bg-amber-50/60 border border-amber-200/80 text-xs space-y-1"
                  >
                    <div className="font-semibold text-amber-900">
                      {item.item || "Item Requiring Verification"}
                      {item.detail ? ` — ${item.detail}` : ""}
                    </div>
                    {item.reason && (
                      <p className="text-amber-800">{item.reason}</p>
                    )}
                  </div>
                )
              )}
            </div>
          ) : (
            <p className="text-xs text-[#475569]">
              {ui.sec7.noUrgentFlags}
            </p>
          )}

          {sec7DoctorReview.isolation_warning && (
            <p className="text-xs text-[#64748B] italic">
              {sec7DoctorReview.isolation_warning}
            </p>
          )}
        </section>

        {/* Section 8: Source Document and Extraction Notes */}
        <section className="bg-white rounded-2xl border border-slate-200 p-6 shadow-sm space-y-4">
          <div className="flex items-center justify-between gap-2 flex-wrap">
            <div className="flex items-center gap-2">
              <FileSearch className="w-4 h-4 text-[#258FE5]" />
              <h2 className="text-base font-serif font-semibold text-[#163B63]">
                {sectionMap.get("source_traceability")?.title || "8. Source Document and Extraction Notes"}
              </h2>
            </div>
            <span className="text-[11px] text-[#64748B]">
              Engine: {analysis.model_used}
            </span>
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
            <div className="p-3 rounded-xl bg-slate-50 border border-slate-100">
              <div className="text-[#64748B]">{ui.sec8.pagesProcessed}</div>
              <div className="font-semibold text-[#163B63] mt-0.5">
                {sec8Traceability.processed_pages} / {sec8Traceability.total_pages}
              </div>
            </div>
            <div className="p-3 rounded-xl bg-slate-50 border border-slate-100">
              <div className="text-[#64748B]">{ui.sec8.verificationStatus}</div>
              <div className="font-semibold text-[#163B63] mt-0.5 capitalize">
                {sec8Traceability.verification_status === "verified"
                  ? ui.verifiedBadge
                  : String(sec8Traceability.verification_status || "unknown").replace(
                      "_",
                      " "
                    )}
              </div>
            </div>
            <div className="p-3 rounded-xl bg-slate-50 border border-slate-100">
              <div className="text-[#64748B]">{ui.sec8.confidenceAccuracy}</div>
              <div className="font-semibold text-[#163B63] mt-0.5">
                {typeof sec8Traceability.accuracy_score === "number"
                  ? `${Math.round(sec8Traceability.accuracy_score * 100)}%`
                  : ui.sec3Table.notAvailableShort}
              </div>
            </div>
            <div className="p-3 rounded-xl bg-slate-50 border border-slate-100">
              <div className="text-[#64748B]">{ui.sec8.uncertainFields}</div>
              <div className="font-semibold text-[#163B63] mt-0.5">
                {sec8Traceability.uncertain_fields_count ?? 0}
              </div>
            </div>
          </div>

          {Array.isArray(sec8Traceability.failed_pages) &&
            sec8Traceability.failed_pages.length > 0 && (
              <div className="p-3 rounded-xl bg-amber-50 border border-amber-200 text-xs text-amber-800">
                <strong>Unreadable / Low-Text Pages: </strong>
                {JSON.stringify(sec8Traceability.failed_pages)}
              </div>
            )}

          {(rawFullText || translatedRawText) && (
            <div className="border border-slate-200 rounded-xl overflow-hidden">
              <div className="w-full px-4 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs font-semibold text-[#163B63] bg-slate-50">
                <button
                  type="button"
                  onClick={() => setShowRawText(!showRawText)}
                  className="flex items-center gap-2 hover:text-[#258FE5] transition-colors"
                >
                  <span>
                    {selectedLanguage !== "en" && translatedRawText && !showOriginalEnglishRaw
                      ? ui.sec8.viewTranslatedRaw
                      : ui.sec8.viewOriginalRaw}
                  </span>
                  {showRawText ? (
                    <ChevronUp className="w-4 h-4" />
                  ) : (
                    <ChevronDown className="w-4 h-4" />
                  )}
                </button>
                {selectedLanguage !== "en" && translatedRawText && rawFullText && (
                  <button
                    type="button"
                    onClick={() => {
                      setShowOriginalEnglishRaw(!showOriginalEnglishRaw);
                      setShowRawText(true);
                    }}
                    className="px-2.5 py-1 rounded-md border border-slate-200 bg-white text-[11px] font-medium text-[#258FE5] hover:bg-[#EAF5FC] transition-colors"
                  >
                    {showOriginalEnglishRaw
                      ? ui.sec8.viewTranslatedRaw
                      : ui.sec8.viewOriginalRaw}
                  </button>
                )}
              </div>
              {showRawText && (
                <div className="border-t border-slate-200 bg-white">
                  {selectedLanguage !== "en" &&
                    translatedRawText &&
                    !showOriginalEnglishRaw && (
                      <div className="px-4 py-2 bg-[#EAF5FC] border-b border-[#BAE0FC] text-[11px] text-[#163B63]">
                        {ui.sec8.translatedNotice}
                      </div>
                    )}
                  <pre className="p-4 text-[11px] leading-relaxed text-[#334155] overflow-x-auto whitespace-pre-wrap max-h-96 overflow-y-auto font-mono">
                    {selectedLanguage !== "en" &&
                    translatedRawText &&
                    !showOriginalEnglishRaw
                      ? translatedRawText
                      : rawFullText}
                  </pre>
                </div>
              )}
            </div>
          )}
        </section>

        {/* Disclaimer */}
        <footer className="bg-slate-100/80 border border-slate-200 rounded-2xl p-5 text-xs text-[#475569] leading-relaxed space-y-2">
          <div className="font-semibold text-[#163B63]">
            {ui.disclaimerTitle}
          </div>
          <p>{analysis.disclaimer}</p>
        </footer>
      </div>
    </div>
  );
}
