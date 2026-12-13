"use client";

import React, { useState, useEffect } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  FileText,
  Upload,
  Sparkles,
  Search,
  CheckCircle2,
  AlertTriangle,
  Clock,
  BarChart3,
  ChevronRight,
  Download,
  Trash2,
  AlertCircle,
  Eye,
  Share2
} from "lucide-react";
import { Button } from "@/components/ui/Button";
import { Modal } from "@/components/ui/Modal";
import { UploadDocumentDialog } from "@/components/medical-records/UploadDocumentDialog";
import { AuthGateModal } from "@/components/auth/AuthGateModal";
import { useAuthUser } from "@/hooks/useAuthUser";
import { formatDate, formatDocumentFileType, formatFileSize, getClientAuthHeaders } from "@/lib/utils";

interface DocumentSummary {
  id: string;
  patient_id: string;
  title: string;
  original_filename: string;
  document_category: string;
  sub_classification?: string;
  classification_confidence: number;
  issuing_facility?: string;
  report_date?: string;
  page_count: number;
  file_size_bytes: number;
  mime_type: string;
  file_type?: string;
  status: string;
  has_analysis?: boolean;
  ai_summary?: string | null;
  shared_appointments_count?: number;
  error_message?: string;
  created_at: string;
}

const CATEGORIES = [
  "All",
  "Blood test reports",
  "Prescriptions",
  "Radiology reports",
  "Discharge summaries",
  "Diagnostic reports",
  "Other medical documents"
];

export default function MedicalRecordsOverviewPage() {
  const router = useRouter();
  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [selectedCategory, setSelectedCategory] = useState("All");
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedForCompare, setSelectedForCompare] = useState<string[]>([]);
  const [isUploadModalOpen, setIsUploadModalOpen] = useState(false);
  const [authGateOpen, setAuthGateOpen] = useState(false);
  const { isAuthenticated } = useAuthUser();

  const handleUploadClick = () => {
    if (!isAuthenticated) {
      setAuthGateOpen(true);
    } else {
      setIsUploadModalOpen(true);
    }
  };

  // Deletion & notification state
  const [docToDelete, setDocToDelete] = useState<DocumentSummary | null>(null);
  const [isDeleting, setIsDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [fetchError, setFetchError] = useState<string | null>(null);
  const [notification, setNotification] = useState<string | null>(null);
  const [recentUploadedDocId, setRecentUploadedDocId] = useState<string | null>(null);

  useEffect(() => {
    fetchDocuments();
  }, []);

  const fetchDocuments = async (): Promise<boolean> => {
    try {
      setLoading(true);
      setFetchError(null);
      const res = await fetch("/api/medical-documents", {
        headers: getClientAuthHeaders(),
        credentials: "include",
        cache: "no-store"
      });
      if (res.ok) {
        const data = await res.json();
        setDocuments(Array.isArray(data) ? data : []);
        return true;
      }
      const errData = await res.json().catch(() => ({}));
      setFetchError(
        errData?.error ||
          errData?.detail ||
          `Unable to load medical documents right now (HTTP ${res.status}).`
      );
      return false;
    } catch (err) {
      console.error("Failed to load documents", err);
      setFetchError("Network error while loading your medical documents.");
      return false;
    } finally {
      setLoading(false);
    }
  };

  const filteredDocs = documents.filter((doc) => {
    const matchesCat =
      selectedCategory === "All" || doc.document_category === selectedCategory;
    const q = searchQuery.toLowerCase();
    const matchesSearch =
      q === "" ||
      doc.title.toLowerCase().includes(q) ||
      (doc.original_filename && doc.original_filename.toLowerCase().includes(q)) ||
      (doc.issuing_facility && doc.issuing_facility.toLowerCase().includes(q)) ||
      (doc.sub_classification && doc.sub_classification.toLowerCase().includes(q));
    return matchesCat && matchesSearch;
  });

  const toggleSelectForCompare = (id: string) => {
    if (selectedForCompare.includes(id)) {
      setSelectedForCompare(selectedForCompare.filter((item) => item !== id));
    } else {
      if (selectedForCompare.length >= 4) {
        alert("You can compare up to 4 medical reports concurrently.");
        return;
      }
      setSelectedForCompare([...selectedForCompare, id]);
    }
  };

  const launchComparison = () => {
    if (selectedForCompare.length < 2) {
      alert("Please select at least 2 reports to compare longitudinal trends.");
      return;
    }
    router.push(`/patient/medical-records/compare?ids=${selectedForCompare.join(",")}`);
  };

  const handleDownload = async (docId: string, filename: string) => {
    try {
      setFetchError(null);
      const res = await fetch(`/api/medical-documents/${docId}/download`, {
        headers: getClientAuthHeaders(),
        credentials: "include",
        cache: "no-store"
      });
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData?.error || errData?.detail || "Unable to download document file.");
      }
      const blob = await res.blob();
      const blobUrl = window.URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = blobUrl;
      link.download = filename || "medical_report.pdf";
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      setTimeout(() => window.URL.revokeObjectURL(blobUrl), 2000);
    } catch (err: any) {
      setFetchError(err?.message || "Failed to download report.");
    }
  };

  const confirmDelete = async () => {
    if (!docToDelete) return;
    setIsDeleting(true);
    setDeleteError(null);

    const targetName = docToDelete.original_filename || docToDelete.title;
    try {
      const res = await fetch(`/api/medical-documents/${docToDelete.id}`, {
        method: "DELETE",
        headers: getClientAuthHeaders(),
        credentials: "include"
      });

      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.error || errData.detail || "Failed to delete medical document.");
      }

      const payload = await res.json().catch(() => ({}));
      const revokedCount = Number(payload?.revoked_shares_count || 0);

      setDocuments((prev) => prev.filter((d) => d.id !== docToDelete.id));
      setSelectedForCompare((prev) => prev.filter((id) => id !== docToDelete.id));
      setRecentUploadedDocId((prev) => (prev === docToDelete.id ? null : prev));
      setNotification(
        revokedCount > 0
          ? `Report "${targetName}" was permanently deleted and ${revokedCount} doctor share(s) were revoked.`
          : `Report "${targetName}" was permanently deleted from your records.`
      );
      setDocToDelete(null);

      setTimeout(() => setNotification(null), 5000);
    } catch (err: any) {
      setDeleteError(err.message || "Failed to delete document.");
    } finally {
      setIsDeleting(false);
    }
  };

  return (
    <div className="min-h-screen bg-[#EDF5FA] py-10 lg:py-14 text-left font-serif">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 space-y-8">
        {/* Navigation Breadcrumb */}
        <div className="flex items-center gap-2 text-xs font-medium text-[#526A82]">
          <Link href="/patient/dashboard" className="hover:text-[#258FE5] transition-colors">
            Patient Sanctuary
          </Link>
          <ChevronRight className="w-3.5 h-3.5 text-[#20B8AD]" />
          <span className="text-[#163B63] font-semibold">Medical Documents & Health Records</span>
        </div>

        {/* Success notification banner */}
        {notification && (
          <div className="p-4 rounded-2xl bg-[#DCECF8] border border-[#D5E4EF] text-[#163B63] text-xs flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <CheckCircle2 className="w-4 h-4 text-[#20B8AD] shrink-0" />
              <span>{notification}</span>
            </div>
            <div className="flex items-center gap-3">
              {recentUploadedDocId && (
                <Link
                  href={`/patient/medical-records/${recentUploadedDocId}`}
                  className="text-[#258FE5] hover:underline font-semibold"
                >
                  Open Report & AI Insights →
                </Link>
              )}
              <button
                onClick={() => {
                  setNotification(null);
                  setRecentUploadedDocId(null);
                }}
                className="text-[#163B63] hover:text-[#163B63] font-semibold"
              >
                Dismiss
              </button>
            </div>
          </div>
        )}

        {fetchError && (
          <div className="p-4 rounded-2xl bg-rose-50 border border-rose-200 text-rose-700 text-xs flex items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <AlertCircle className="w-4 h-4 shrink-0 text-rose-600" />
              <span>{fetchError}</span>
            </div>
            <button onClick={fetchDocuments} className="font-semibold underline">
              Retry
            </button>
          </div>
        )}

        {/* Header Section */}
        <div className="bg-white rounded-2xl sm:rounded-[32px] p-5 sm:p-8 lg:p-10 border border-[#D5E4EF] shadow-subtle flex flex-col md:flex-row md:items-center justify-between gap-6 relative overflow-hidden">
          <div className="space-y-3 max-w-2xl">
            <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-[#EAF5FC] border border-[#20B8AD]/30 text-[#258FE5] text-xs font-semibold uppercase tracking-wider">
              <Sparkles className="w-3.5 h-3.5" />
              INTELLIGENT CLINICAL VAULT
            </div>
            <h1 className="text-3xl sm:text-4xl font-serif font-normal text-[#163B63] tracking-tight">
              Medical Documents & Health Records
            </h1>
            <p className="text-sm sm:text-base text-[#526A82] font-light leading-relaxed">
              Securely store and understand your diagnostic reports, blood tests, and prescriptions.
              Our medical intelligence engine extracts laboratory parameters, explains terminology in plain language, and preserves records permanently.
            </p>
          </div>

          {/* Primary Action Controls on Right */}
          <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-3 shrink-0">
            <Link href="/patient/medical-records/compare">
              <Button
                variant="outline"
                size="md"
                leftIcon={<BarChart3 className="w-4 h-4 text-[#258FE5]" />}
                className="w-full sm:w-auto"
              >
                Compare Reports
              </Button>
            </Link>
            <Button
              variant="primary"
              size="md"
              leftIcon={<Upload className="w-4 h-4" />}
              onClick={handleUploadClick}
              className="w-full sm:w-auto bg-[#258FE5] hover:bg-[#1D78C4]"
            >
              Upload Medical Report
            </Button>
          </div>
        </div>

        {/* Document Filters and Search Toolbar */}
        <div className="bg-white rounded-2xl p-3 border border-[#D5E4EF] shadow-xs">
          <div className="flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-3">
            {/* Horizontal Category Scroll */}
            <div className="flex items-center gap-1.5 overflow-x-auto pb-1 sm:pb-0 scrollbar-thin">
              {CATEGORIES.map((cat) => (
                <button
                  key={cat}
                  onClick={() => setSelectedCategory(cat)}
                  className={`px-3.5 py-1.5 rounded-full text-xs font-medium whitespace-nowrap transition-all ${
                    selectedCategory === cat
                      ? "bg-[#258FE5] text-white shadow-xs"
                      : "bg-[#F5F9FC] text-[#526A82] hover:text-[#163B63] hover:bg-[#EAF5FC]"
                  }`}
                >
                  {cat}
                </button>
              ))}
            </div>

            {/* Search Input */}
            <div className="relative w-full sm:w-72 shrink-0">
              <Search className="w-4 h-4 text-[#20B8AD] absolute left-3.5 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                placeholder="Search reports or facilities..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                className="w-full pl-9 pr-4 py-2 text-xs rounded-full border border-[#D5E4EF] bg-[#F5F9FC] focus:bg-white focus:outline-none focus:border-[#258FE5] text-[#0F172A] placeholder-[#20B8AD]"
              />
            </div>
          </div>
        </div>

        {/* Floating Multi-Compare Sticky Bar */}
        {selectedForCompare.length > 0 && (
          <div className="sticky top-4 z-30 bg-[#163B63] text-white px-6 py-3.5 rounded-2xl shadow-xl flex items-center justify-between gap-4 border border-[#20B8AD]/30 animate-fade-in">
            <div className="flex items-center gap-3">
              <span className="w-6 h-6 rounded-full bg-[#20B8AD] text-[#163B63] font-bold text-xs flex items-center justify-center">
                {selectedForCompare.length}
              </span>
              <span className="text-xs sm:text-sm font-medium">
                {selectedForCompare.length === 1
                  ? "Select at least 1 more document to compare trajectories"
                  : `${selectedForCompare.length} reports selected for comparative trajectory analysis`}
              </span>
            </div>
            <div className="flex items-center gap-2">
              <button
                onClick={() => setSelectedForCompare([])}
                className="text-xs text-[#20B8AD] hover:text-white underline px-2 py-1"
              >
                Clear
              </button>
              <Button
                size="sm"
                variant="sage"
                disabled={selectedForCompare.length < 2}
                onClick={launchComparison}
                className="text-xs"
              >
                Compare Trajectories
              </Button>
            </div>
          </div>
        )}

        {/* Document Cards List / Empty State */}
        {loading ? (
          <div className="bg-white rounded-3xl p-12 text-center border border-[#D5E4EF] space-y-3">
            <div className="w-8 h-8 border-2 border-[#258FE5] border-t-transparent rounded-full animate-spin mx-auto" />
            <p className="text-xs text-[#526A82]">Loading medical records vault...</p>
          </div>
        ) : filteredDocs.length === 0 ? (
          <div className="bg-white rounded-3xl p-12 text-center border border-[#D5E4EF] space-y-3 max-w-lg mx-auto">
            <div className="w-12 h-12 rounded-2xl bg-[#EAF5FC] text-[#258FE5] flex items-center justify-center mx-auto">
              <FileText className="w-6 h-6" />
            </div>
            <div className="space-y-1.5">
              <h3 className="text-base font-serif font-normal text-[#163B63]">No documents found</h3>
              <p className="text-xs text-[#526A82] leading-relaxed">
                {searchQuery
                  ? "Try adjusting your search query or selected category filter."
                  : "You haven't uploaded any medical documents yet. Upload a report to securely store and access your records anytime."}
              </p>
            </div>
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5">
            {filteredDocs.map((doc) => {
              const isSelected = selectedForCompare.includes(doc.id);
              const isVerified = doc.status === "completed";
              const needsReview = doc.status === "verification_required";
              const isFailed = doc.status === "failed";
              const fileTypeBadge = doc.file_type || formatDocumentFileType(doc.original_filename, doc.mime_type);
              const uploadDateFormatted = formatDate(doc.created_at);
              const sharedCount = doc.shared_appointments_count || 0;

              return (
                <div
                  key={doc.id}
                  className={`bg-white rounded-3xl p-6 border transition-all duration-200 flex flex-col justify-between space-y-5 hover:shadow-md ${
                    isSelected ? "border-[#258FE5] ring-2 ring-[#258FE5]/10" : "border-[#D5E4EF]"
                  }`}
                >
                  <div className="space-y-3.5">
                    {/* Header: Category + File Type Badge & Compare Checkbox */}
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-1.5 flex-wrap min-w-0">
                        <span className="text-[11px] font-semibold tracking-wider uppercase px-2.5 py-0.5 rounded-full bg-[#EAF5FC] text-[#258FE5] border border-[#20B8AD]/30 truncate max-w-[170px]">
                          {doc.sub_classification || doc.document_category}
                        </span>
                        <span className="text-[10px] font-mono font-bold px-2 py-0.5 rounded-full bg-[#F5F9FC] text-[#163B63] border border-[#D5E4EF]">
                          {fileTypeBadge}
                        </span>
                      </div>
                      <div className="flex items-center gap-2 shrink-0">
                        <label className="flex items-center gap-1.5 cursor-pointer text-[11px] text-[#526A82] hover:text-[#163B63]">
                          <input
                            type="checkbox"
                            checked={isSelected}
                            onChange={() => toggleSelectForCompare(doc.id)}
                            className="w-3.5 h-3.5 rounded text-[#258FE5] focus:ring-[#258FE5] border-[#D5E4EF]"
                          />
                          <span>Compare</span>
                        </label>
                      </div>
                    </div>

                    {/* Document Title, Original Filename & Issuing Facility */}
                    <div className="space-y-1">
                      <h3 className="text-base font-medium text-[#163B63] line-clamp-1 hover:text-[#258FE5] transition-colors">
                        <Link href={`/patient/medical-records/${doc.id}`}>{doc.title}</Link>
                      </h3>
                      <p className="text-[11px] font-mono text-[#526A82] truncate" title={doc.original_filename}>
                        File: {doc.original_filename}
                      </p>
                      <p className="text-xs text-[#526A82] truncate">
                        {doc.issuing_facility || "Facility not specified in report"}
                      </p>
                    </div>

                    {/* Upload Date, Report Date & File Size Metadata */}
                    <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-[11px] text-[#526A82] pt-2 border-t border-[#D5E4EF]/60">
                      <span>Uploaded: <strong className="text-[#163B63] font-medium">{uploadDateFormatted}</strong></span>
                      {doc.report_date && (
                        <>
                          <span>•</span>
                          <span>Report: <strong className="text-[#163B63] font-medium">{doc.report_date}</strong></span>
                        </>
                      )}
                      <span>•</span>
                      <span>{doc.page_count} page{doc.page_count > 1 ? "s" : ""}</span>
                      <span>•</span>
                      <span className="font-mono">{formatFileSize(doc.file_size_bytes)}</span>
                    </div>

                    {/* Analysis Status, AI Summary Status & Doctor Sharing Status */}
                    <div className="space-y-1.5">
                      <div className="flex flex-wrap items-center gap-2">
                        {isVerified ? (
                          <span className="inline-flex items-center gap-1 text-[11px] text-[#258FE5] font-medium">
                            <CheckCircle2 className="w-3.5 h-3.5 text-[#258FE5]" />
                            <span>{doc.has_analysis ? "AI Summary Ready" : "Extraction Complete"}</span>
                          </span>
                        ) : needsReview ? (
                          <span className="inline-flex items-center gap-1 text-[11px] text-amber-700 font-medium">
                            <AlertTriangle className="w-3.5 h-3.5 text-amber-600" />
                            <span>Requires Verification</span>
                          </span>
                        ) : isFailed ? (
                          <span className="inline-flex items-center gap-1 text-[11px] text-amber-700 font-medium">
                            <AlertTriangle className="w-3.5 h-3.5 text-amber-600" />
                            <span>Original Saved (Retry AI)</span>
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1 text-[11px] text-[#526A82] font-medium">
                            <Clock className="w-3.5 h-3.5 animate-spin" />
                            <span>Processing ({doc.status})...</span>
                          </span>
                        )}
                        {sharedCount > 0 && (
                          <span className="inline-flex items-center gap-1 text-[10px] font-semibold px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200">
                            <Share2 className="w-2.5 h-2.5" />
                            Shared ({sharedCount})
                          </span>
                        )}
                      </div>
                      {doc.ai_summary && (
                        <p className="text-[11px] text-[#526A82] line-clamp-2 bg-[#F8FBFE] border border-[#E6EFF6] rounded-xl px-2.5 py-1.5 leading-relaxed">
                          {doc.ai_summary}
                        </p>
                      )}
                    </div>
                  </div>

                  {/* Action CTAs */}
                  <div className="pt-3 border-t border-[#D5E4EF] space-y-2">
                    <div className="grid grid-cols-2 gap-2">
                      <Link href={`/patient/medical-records/${doc.id}`} className="w-full">
                        <Button
                          variant="outline"
                          size="sm"
                          leftIcon={<Eye className="w-3 h-3 text-[#258FE5]" />}
                          className="w-full text-xs h-8"
                        >
                          View Report
                        </Button>
                      </Link>
                      <Link href={`/patient/medical-records/${doc.id}/analysis`} className="w-full">
                        <Button
                          variant="sage"
                          size="sm"
                          leftIcon={<Sparkles className="w-3 h-3 text-[#258FE5]" />}
                          className="w-full text-xs h-8"
                        >
                          Analyze with AI
                        </Button>
                      </Link>
                    </div>

                    <div className="grid grid-cols-2 gap-2">
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => handleDownload(doc.id, doc.original_filename)}
                        leftIcon={<Download className="w-3.5 h-3.5 text-[#526A82]" />}
                        className="w-full text-xs h-8 text-[#526A82] hover:text-[#163B63] hover:bg-[#F1F5F9]"
                      >
                        Download
                      </Button>
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => {
                          setDeleteError(null);
                          setDocToDelete(doc);
                        }}
                        leftIcon={<Trash2 className="w-3.5 h-3.5 text-rose-600" />}
                        className="w-full text-xs h-8 text-rose-600 hover:text-rose-700 hover:bg-rose-50"
                      >
                        Delete Report
                      </Button>
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Upload Document Modal Dialog */}
      <UploadDocumentDialog
        isOpen={isUploadModalOpen}
        onClose={() => setIsUploadModalOpen(false)}
        onSuccess={async (firstDocId, allDocIds) => {
          setIsUploadModalOpen(false);
          setNotification(null);
          const loaded = await fetchDocuments();
          if (loaded) {
            setRecentUploadedDocId(firstDocId || null);
            setNotification(
              allDocIds.length > 1
                ? `${allDocIds.length} medical reports saved permanently to your vault.`
                : "Medical report uploaded and saved permanently to your vault."
            );
            setTimeout(() => setNotification(null), 8000);
          } else {
            setRecentUploadedDocId(null);
          }
        }}
      />

      {/* Confirmation Modal for Document Deletion */}
      <Modal
        isOpen={Boolean(docToDelete)}
        onClose={() => !isDeleting && setDocToDelete(null)}
        title="Delete Medical Report"
        description="Remove this medical report permanently from your active health records vault."
        size="md"
        className="max-w-md bg-white"
      >
        <div className="space-y-4 pt-1">
          {deleteError && (
            <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-700 flex items-center gap-2">
              <AlertCircle className="w-4 h-4 shrink-0 text-rose-600" />
              <span>{deleteError}</span>
            </div>
          )}

          <p className="text-xs sm:text-sm text-[#475569] leading-relaxed">
            Are you sure you want to delete{" "}
            <strong className="font-mono text-[#163B63] break-all">
              {docToDelete?.original_filename || docToDelete?.title}
            </strong>
            ? This file and its extracted findings will be removed from your active records list, and this action cannot be undone.
          </p>

          {(docToDelete?.shared_appointments_count || 0) > 0 && (
            <div className="p-3 rounded-xl bg-amber-50 border border-amber-200 text-xs text-amber-800 flex items-start gap-2">
              <AlertTriangle className="w-4 h-4 shrink-0 text-amber-600 mt-0.5" />
              <span>
                This report is currently shared with {docToDelete?.shared_appointments_count} booked consultation(s).
                Deleting it will immediately revoke doctor access to this report while preserving your appointment and clinical audit history.
              </span>
            </div>
          )}

          <div className="flex items-center justify-end gap-2.5 pt-3 border-t border-[#D5E4EF]">
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={isDeleting}
              onClick={() => setDocToDelete(null)}
              className="text-xs h-9"
            >
              Cancel
            </Button>
            <Button
              type="button"
              variant="danger"
              size="sm"
              isLoading={isDeleting}
              onClick={confirmDelete}
              className="text-xs h-9 bg-rose-600 hover:bg-rose-700 text-white"
            >
              Delete Report
            </Button>
          </div>
        </div>
      </Modal>

      {/* Auth Gate Modal for visitors needing account */}
      <AuthGateModal
        isOpen={authGateOpen}
        onClose={() => setAuthGateOpen(false)}
        featureName="Medical Document Intelligence Vault"
        title="Your Health Information Deserves a Secure Space"
        description="Sign in or register to securely upload diagnostic tests, analyze clinical parameters, and store your health records encrypted under ISO 27001 standards."
        redirectPath="/patient/medical-records"
      />
    </div>
  );
}
