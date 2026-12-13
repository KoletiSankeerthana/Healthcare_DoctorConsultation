"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import {
  FileText,
  CheckCircle2,
  ShieldCheck,
  Loader2,
  Sparkles,
  Upload,
  AlertCircle
} from "lucide-react";
import { Button } from "@/components/ui/Button";

export interface PatientUploadDocument {
  id: string;
  title: string;
  original_filename: string;
  document_category: string;
  sub_classification?: string | null;
  mime_type?: string;
  file_size_bytes?: number;
  status?: string;
  report_date?: string | null;
  created_at?: string;
}

export const DEFAULT_SHARE_CONSENT_TEXT =
  "By sharing these selected medical reports, you authorize the doctor associated with this appointment to view them for your consultation.";

interface ShareReportsSelectorProps {
  doctorName?: string;
  selectedIds: string[];
  onChangeSelectedIds: (ids: string[]) => void;
  consentChecked: boolean;
  onChangeConsentChecked: (checked: boolean) => void;
  shareNotes?: string;
  onChangeShareNotes?: (notes: string) => void;
  alreadySharedIds?: string[];
  onContinueWithoutSharing?: () => void;
  showContinueWithoutSharing?: boolean;
  compact?: boolean;
}

function getFileTypeLabel(doc: PatientUploadDocument): string {
  const fn = (doc.original_filename || "").toLowerCase();
  const ext = fn.includes(".") ? fn.split(".").pop()?.toUpperCase() : "";
  if (ext) return ext;
  if ((doc.mime_type || "").includes("pdf")) return "PDF";
  if ((doc.mime_type || "").includes("image")) return "IMG";
  return "DOC";
}

function formatShortDate(dateStr?: string | null): string {
  if (!dateStr) return "Recently uploaded";
  try {
    return new Date(dateStr).toLocaleDateString("en-IN", {
      day: "numeric",
      month: "short",
      year: "numeric"
    });
  } catch {
    return dateStr;
  }
}

export const ShareReportsSelector: React.FC<ShareReportsSelectorProps> = ({
  doctorName = "your doctor",
  selectedIds,
  onChangeSelectedIds,
  consentChecked,
  onChangeConsentChecked,
  shareNotes = "",
  onChangeShareNotes,
  alreadySharedIds = [],
  onContinueWithoutSharing,
  showContinueWithoutSharing = false,
  compact = false
}) => {
  const [documents, setDocuments] = useState<PatientUploadDocument[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    async function loadDocs() {
      try {
        setLoading(true);
        setLoadError(null);
        const token =
          typeof window !== "undefined" ? localStorage.getItem("mediverse_session_token") || "" : "";
        const res = await fetch("/api/medical-documents", {
          headers: token ? { Authorization: `Bearer ${token}` } : {},
          credentials: "include",
          cache: "no-store"
        });
        if (!active) return;
        if (res.ok) {
          const data = await res.json();
          setDocuments(Array.isArray(data) ? data : []);
        } else if (res.status !== 401 && res.status !== 403) {
          setLoadError("Unable to load your uploaded reports right now.");
        }
      } catch {
        if (active) setLoadError("Unable to load your uploaded reports right now.");
      } finally {
        if (active) setLoading(false);
      }
    }
    loadDocs();
    return () => {
      active = false;
    };
  }, []);

  const selectableDocs = documents.filter((d) => !alreadySharedIds.includes(d.id));
  const allSelected =
    selectableDocs.length > 0 && selectableDocs.every((d) => selectedIds.includes(d.id));

  const toggleDoc = (docId: string) => {
    if (alreadySharedIds.includes(docId)) return;
    if (selectedIds.includes(docId)) {
      const next = selectedIds.filter((id) => id !== docId);
      onChangeSelectedIds(next);
      if (next.length === 0) onChangeConsentChecked(false);
    } else {
      onChangeSelectedIds([...selectedIds, docId]);
    }
  };

  const toggleAll = () => {
    if (allSelected) {
      onChangeSelectedIds([]);
      onChangeConsentChecked(false);
    } else {
      onChangeSelectedIds(selectableDocs.map((d) => d.id));
    }
  };

  return (
    <div className={`rounded-2xl border border-[#D5E4EF] bg-[#F8FBFE] ${compact ? "p-3.5" : "p-4"} space-y-3`}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h5 className="text-xs font-bold text-[#163B63] flex items-center gap-1.5">
            <ShieldCheck className="w-4 h-4 text-[#20B8AD]" />
            Share Your Medical Reports With Your Doctor
          </h5>
          <p className="text-[11px] text-[#526A82] mt-0.5">
            Optionally select existing medical records for {doctorName} to review before this consultation.
          </p>
        </div>

        {selectableDocs.length > 0 && (
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={toggleAll}
              className="text-[11px] font-semibold text-[#258FE5] hover:text-[#163B63] px-2.5 py-1 rounded-full bg-white border border-[#D5E4EF]"
            >
              {allSelected ? "Clear All" : `Select All (${selectableDocs.length})`}
            </button>
            {showContinueWithoutSharing && onContinueWithoutSharing && (
              <button
                type="button"
                onClick={() => {
                  onChangeSelectedIds([]);
                  onChangeConsentChecked(false);
                  onContinueWithoutSharing();
                }}
                className="text-[11px] font-medium text-[#526A82] hover:text-[#163B63] underline"
              >
                Continue without sharing
              </button>
            )}
          </div>
        )}
      </div>

      {loading ? (
        <div className="py-4 text-center text-xs text-[#526A82] flex items-center justify-center gap-2">
          <Loader2 className="w-4 h-4 animate-spin text-[#258FE5]" />
          <span>Loading your medical reports...</span>
        </div>
      ) : loadError ? (
        <div className="p-3 rounded-xl bg-amber-50 border border-amber-200 text-[11px] text-amber-800 flex items-center gap-2">
          <AlertCircle className="w-3.5 h-3.5 shrink-0" />
          <span>{loadError} You can still complete booking and share reports afterward.</span>
        </div>
      ) : documents.length === 0 ? (
        <div className="p-3.5 rounded-xl bg-white border border-dashed border-[#D5E4EF] flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="text-[11px] text-[#526A82]">
            <p className="font-semibold text-[#163B63]">No uploaded medical reports yet</p>
            <p>
              You haven&apos;t uploaded any medical reports yet. You can upload reports anytime from Medical Records.
            </p>
          </div>
          <Link href="/patient/medical-records/upload" target="_blank">
            <Button variant="outline" size="sm" leftIcon={<Upload className="w-3 h-3" />} className="text-[11px] shrink-0">
              Upload Reports
            </Button>
          </Link>
        </div>
      ) : (
        <div className="space-y-2 max-h-56 overflow-y-auto pr-1">
          {documents.map((doc) => {
            const isAlreadyShared = alreadySharedIds.includes(doc.id);
            const checked = isAlreadyShared || selectedIds.includes(doc.id);
            const isAnalyzed = (doc.status || "").toLowerCase() === "completed";

            return (
              <label
                key={doc.id}
                className={`flex items-start gap-3 p-3 rounded-xl border transition-all cursor-pointer ${
                  isAlreadyShared
                    ? "bg-emerald-50/70 border-emerald-200 cursor-default"
                    : checked
                      ? "bg-[#EAF5FC] border-[#258FE5]"
                      : "bg-white border-[#D5E4EF] hover:border-[#258FE5]/60"
                }`}
              >
                <input
                  type="checkbox"
                  checked={checked}
                  disabled={isAlreadyShared}
                  onChange={() => toggleDoc(doc.id)}
                  className="mt-0.5 rounded border-[#D5E4EF] text-[#258FE5] focus:ring-[#258FE5]"
                />
                <div className="flex-1 min-w-0">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <FileText className="w-3.5 h-3.5 text-[#258FE5] shrink-0" />
                    <span className="text-xs font-semibold text-[#163B63] truncate">
                      {doc.title || doc.original_filename}
                    </span>
                    <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-slate-100 text-[#526A82] border border-slate-200">
                      {getFileTypeLabel(doc)}
                    </span>
                    {isAlreadyShared && (
                      <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-800">
                        Already Shared
                      </span>
                    )}
                    {isAnalyzed && (
                      <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-[#EAF5FC] text-[#258FE5] border border-[#D5E4EF] inline-flex items-center gap-1">
                        <Sparkles className="w-2.5 h-2.5" /> AI Summary Ready
                      </span>
                    )}
                  </div>
                  <div className="text-[11px] text-[#526A82] mt-0.5 flex flex-wrap items-center gap-2">
                    <span>{doc.document_category || "Medical Report"}</span>
                    <span>•</span>
                    <span>{formatShortDate(doc.report_date || doc.created_at)}</span>
                  </div>
                </div>
              </label>
            );
          })}
        </div>
      )}

      {selectedIds.length > 0 && (
        <div className="space-y-2.5 pt-2 border-t border-[#D5E4EF]">
          {onChangeShareNotes && (
            <div className="space-y-1">
              <label className="text-[11px] font-semibold text-[#163B63] block">
                Brief note for doctor about these reports (optional)
              </label>
              <input
                type="text"
                value={shareNotes}
                onChange={(e) => onChangeShareNotes(e.target.value)}
                placeholder="e.g. Recent fasting blood panel & chest X-ray from last week"
                className="w-full px-3 py-2 rounded-xl border border-[#D5E4EF] bg-white text-xs focus:outline-none focus:border-[#258FE5]"
              />
            </div>
          )}

          <label className="flex items-start gap-2.5 p-3 rounded-xl bg-white border border-[#258FE5]/40 cursor-pointer">
            <input
              type="checkbox"
              checked={consentChecked}
              onChange={(e) => onChangeConsentChecked(e.target.checked)}
              className="mt-0.5 rounded border-[#258FE5] text-[#258FE5] focus:ring-[#258FE5]"
            />
            <span className="text-[11px] leading-relaxed text-[#163B63]">
              {DEFAULT_SHARE_CONSENT_TEXT}{" "}
              <strong className="text-[#20B8AD]">
                ({selectedIds.length} report{selectedIds.length === 1 ? "" : "s"} selected — shared only after booking confirmation)
              </strong>
            </span>
          </label>
        </div>
      )}

      {selectedIds.length === 0 && documents.length > 0 && (
        <div className="flex items-center justify-between text-[11px] text-[#526A82]">
          <span className="flex items-center gap-1">
            <CheckCircle2 className="w-3.5 h-3.5 text-[#20B8AD]" />
            Reports stay private until you select & authorize sharing.
          </span>
        </div>
      )}
    </div>
  );
};
