"use client";

import React, { useState, useEffect } from "react";
import Link from "next/link";
import Image from "next/image";
import { useRouter } from "next/navigation";
import { useAuth } from "@/contexts/AuthContext";
import {
  Calendar,
  Clock,
  Video,
  Building2,
  AlertCircle,
  CheckCircle2,
  XCircle,
  ChevronRight,
  ShieldAlert,
  ArrowLeft,
  RefreshCw,
  Search,
  ExternalLink,
  Phone,
  FileText,
  ShieldCheck,
  Trash2,
  Eye,
  Download,
  Plus
} from "lucide-react";
import { Button } from "@/components/ui/Button";
import { Badge } from "@/components/ui/Badge";
import { Modal } from "@/components/ui/Modal";
import { formatINR, formatDate, isUpcomingConsultation, isPastOrCompletedConsultation } from "@/lib/utils";
import { SharedAppointmentDocument } from "@/types";
import {
  ShareReportsSelector,
  DEFAULT_SHARE_CONSENT_TEXT
} from "@/components/medical-records/ShareReportsSelector";
import { ClinicalReportPreviewModal } from "@/components/medical-records/ClinicalReportPreviewModal";

interface AppointmentItem {
  id: string;
  appointment_reference?: string;
  doctorId?: string;
  doctor_id?: string;
  doctorName?: string;
  doctor_name?: string;
  doctorSpecialty?: string;
  doctor_specialty?: string;
  doctorAvatar?: string;
  date: string;
  time: string;
  type: "online" | "in-person";
  status: string;
  fee: number;
  consultation_amount?: number;
  platform_fee?: number;
  total_amount?: number;
  payment_status?: string;
  payment_id?: string;
  cf_order_id?: string;
  meeting_room_id?: string;
  symptoms?: string;
  notes?: string;
  cancellation_reason?: string;
  shared_documents_count?: number;
}

interface PolicyState {
  eligible: boolean;
  hours_remaining: number;
  deadline_hours: number;
  cancellation_policy: string;
  reason?: string;
}

export default function PatientAppointmentsPage() {
  const router = useRouter();
  const { user, isAuthenticated, isLoading: authLoading } = useAuth();
  const [appointments, setAppointments] = useState<AppointmentItem[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [activeTab, setActiveTab] = useState<"upcoming" | "completed" | "cancelled" | "all">("upcoming");
  const [searchQuery, setSearchQuery] = useState("");

  // Cancellation Modal State
  const [cancellingApt, setCancellingApt] = useState<AppointmentItem | null>(null);
  const [cancelReason, setCancelReason] = useState("");
  const [policyAccepted, setPolicyAccepted] = useState(false);
  const [policyData, setPolicyData] = useState<PolicyState | null>(null);
  const [isCheckingPolicy, setIsCheckingPolicy] = useState(false);
  const [isSubmittingCancel, setIsSubmittingCancel] = useState(false);
  const [cancelError, setCancelError] = useState<string | null>(null);

  // Shared Medical Reports Modal State
  const [managingSharesApt, setManagingSharesApt] = useState<AppointmentItem | null>(null);
  const [sharedReports, setSharedReports] = useState<SharedAppointmentDocument[]>([]);
  const [loadingShares, setLoadingShares] = useState(false);
  const [sharesError, setSharesError] = useState<string | null>(null);
  const [showAddSharePanel, setShowAddSharePanel] = useState(false);
  const [additionalDocIds, setAdditionalDocIds] = useState<string[]>([]);
  const [additionalConsentChecked, setAdditionalConsentChecked] = useState(false);
  const [additionalNotes, setAdditionalNotes] = useState("");
  const [isSavingShares, setIsSavingShares] = useState(false);
  const [revokingDocId, setRevokingDocId] = useState<string | null>(null);
  const [previewSharedDoc, setPreviewSharedDoc] = useState<SharedAppointmentDocument | null>(null);

  const loadAppointmentShares = async (aptId: string) => {
    setLoadingShares(true);
    setSharesError(null);
    try {
      const token = typeof window !== "undefined" ? localStorage.getItem("mediverse_session_token") || "" : "";
      const res = await fetch(`/api/appointments/${encodeURIComponent(aptId)}/shared-documents`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
        credentials: "include",
        cache: "no-store"
      });
      const json = await res.json().catch(() => ({}));
      if (res.ok) {
        const list = Array.isArray(json.shared_documents) ? json.shared_documents : [];
        setSharedReports(list);
        const activeCount = list.filter((d: SharedAppointmentDocument) => d.share_status === "active").length;
        setAppointments((prev) =>
          prev.map((a) => (a.id === aptId ? { ...a, shared_documents_count: activeCount } : a))
        );
      } else {
        setSharesError(json?.error || json?.detail || "Unable to load shared medical reports.");
      }
    } catch (e: any) {
      setSharesError(e?.message || "Network error loading shared medical reports.");
    } finally {
      setLoadingShares(false);
    }
  };

  const openManageSharesModal = async (apt: AppointmentItem) => {
    setManagingSharesApt(apt);
    setShowAddSharePanel(false);
    setAdditionalDocIds([]);
    setAdditionalConsentChecked(false);
    setAdditionalNotes("");
    setSharedReports([]);
    await loadAppointmentShares(apt.id);
  };

  const handleShareAdditionalReports = async () => {
    if (!managingSharesApt || additionalDocIds.length === 0) return;
    if (!additionalConsentChecked) {
      setSharesError("Please confirm the consent checkbox to authorize sharing these medical reports.");
      return;
    }
    setIsSavingShares(true);
    setSharesError(null);
    try {
      const token = typeof window !== "undefined" ? localStorage.getItem("mediverse_session_token") || "" : "";
      const res = await fetch(
        `/api/appointments/${encodeURIComponent(managingSharesApt.id)}/shared-documents`,
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            ...(token ? { Authorization: `Bearer ${token}` } : {})
          },
          credentials: "include",
          body: JSON.stringify({
            document_ids: additionalDocIds,
            consent_given: true,
            consent_text: DEFAULT_SHARE_CONSENT_TEXT,
            notes: additionalNotes.trim() || undefined
          })
        }
      );
      const json = await res.json().catch(() => ({}));
      if (res.ok) {
        const list = Array.isArray(json.shared_documents) ? json.shared_documents : [];
        setSharedReports(list);
        setShowAddSharePanel(false);
        setAdditionalDocIds([]);
        setAdditionalConsentChecked(false);
        setAdditionalNotes("");
        const activeCount = list.filter((d: SharedAppointmentDocument) => d.share_status === "active").length;
        setAppointments((prev) =>
          prev.map((a) =>
            a.id === managingSharesApt.id ? { ...a, shared_documents_count: activeCount } : a
          )
        );
      } else {
        setSharesError(json?.error || json?.detail || "Unable to share selected reports.");
      }
    } catch (e: any) {
      setSharesError(e?.message || "Network error sharing medical reports.");
    } finally {
      setIsSavingShares(false);
    }
  };

  const handleRevokeShare = async (docId: string) => {
    if (!managingSharesApt) return;
    setRevokingDocId(docId);
    setSharesError(null);
    try {
      const token = typeof window !== "undefined" ? localStorage.getItem("mediverse_session_token") || "" : "";
      const res = await fetch(
        `/api/appointments/${encodeURIComponent(managingSharesApt.id)}/shared-documents/${encodeURIComponent(docId)}`,
        {
          method: "DELETE",
          headers: token ? { Authorization: `Bearer ${token}` } : {},
          credentials: "include"
        }
      );
      if (res.ok) {
        await loadAppointmentShares(managingSharesApt.id);
      } else {
        const json = await res.json().catch(() => ({}));
        setSharesError(json?.error || json?.detail || "Unable to revoke report access.");
      }
    } catch (e: any) {
      setSharesError(e?.message || "Network error revoking report access.");
    } finally {
      setRevokingDocId(null);
    }
  };

  const fetchAppointments = async () => {
    setIsLoading(true);
    try {
      const token = typeof window !== "undefined" ? localStorage.getItem("mediverse_session_token") || "" : "";
      const headers: Record<string, string> = {};
      if (token) headers["Authorization"] = `Bearer ${token}`;

      const res = await fetch("/api/appointments?role=patient&status=all", {
        headers,
        credentials: "include",
        cache: "no-store"
      });
      if (res.ok) {
        const data = await res.json();
        if (Array.isArray(data)) {
          setAppointments(data);
        }
      }
    } catch (err) {
      console.error("Failed to load patient appointments:", err);
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    if (authLoading) return;
    if (!isAuthenticated || !user) {
      setAppointments([]);
      router.replace("/login?role=patient&redirect=/patient/appointments");
      return;
    }
    setAppointments([]);
    fetchAppointments();
  }, [authLoading, isAuthenticated, user?.id, router]);

  const openCancelModal = async (apt: AppointmentItem) => {
    setCancellingApt(apt);
    setCancelReason("");
    setPolicyAccepted(false);
    setCancelError(null);
    setIsCheckingPolicy(true);

    try {
      const res = await fetch(`/api/appointments/${apt.id}`);
      if (res.ok) {
        const data = await res.json();
        setPolicyData(data);
      } else {
        setPolicyData({
          eligible: true,
          hours_remaining: 48,
          deadline_hours: 24,
          cancellation_policy: "Free cancellation permitted up to 24 hours before consultation. Non-refundable policy applies."
        });
      }
    } catch (err) {
      setPolicyData({
        eligible: true,
        hours_remaining: 48,
        deadline_hours: 24,
        cancellation_policy: "Free cancellation permitted up to 24 hours before consultation. Non-refundable policy applies."
      });
    } finally {
      setIsCheckingPolicy(false);
    }
  };

  const handleConfirmCancel = async () => {
    if (!cancellingApt) return;
    if (!cancelReason.trim()) {
      setCancelError("Please provide a reason for cancellation.");
      return;
    }
    if (policyData?.eligible && !policyAccepted) {
      setCancelError("Please acknowledge and accept the 24-hour non-refundable policy.");
      return;
    }

    setIsSubmittingCancel(true);
    setCancelError(null);

    try {
      const res = await fetch(`/api/appointments/${cancellingApt.id}`, {
        method: "DELETE",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          reason: cancelReason.trim(),
          cancelled_by: "patient"
        })
      });

      const data = await res.json();
      if (res.ok && data.success) {
        setCancellingApt(null);
        fetchAppointments();
      } else {
        setCancelError(data.error || "Unable to cancel appointment.");
      }
    } catch (err: any) {
      setCancelError(err.message || "Network error. Please try again.");
    } finally {
      setIsSubmittingCancel(false);
    }
  };

  // Filtered lists
  const filteredAppointments = appointments.filter((apt) => {
    const status = apt.status?.toLowerCase();
    const docName = (apt.doctorName || apt.doctor_name || "").toLowerCase();
    const spec = (apt.doctorSpecialty || apt.doctor_specialty || "").toLowerCase();
    const matchesSearch = docName.includes(searchQuery.toLowerCase()) || spec.includes(searchQuery.toLowerCase());

    if (!matchesSearch) return false;

    if (activeTab === "upcoming") {
      return isUpcomingConsultation(apt);
    }
    if (activeTab === "completed") {
      return isPastOrCompletedConsultation(apt);
    }
    if (activeTab === "cancelled") {
      return status === "cancelled";
    }
    return true;
  });

  const upcomingCount = appointments.filter((a) => isUpcomingConsultation(a)).length;
  const completedCount = appointments.filter((a) => isPastOrCompletedConsultation(a)).length;
  const cancelledCount = appointments.filter((a) => a.status === "cancelled").length;

  return (
    <div className="min-h-screen bg-[#EDF5FA] py-10 lg:py-14 text-left font-serif">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 space-y-8">
        {/* Navigation & Header */}
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 bg-white p-4 sm:p-6 lg:p-8 rounded-2xl sm:rounded-[32px] border border-[#D5E4EF] shadow-subtle">
          <div className="space-y-1.5">
            <div className="flex items-center gap-2">
              <Link href="/patient/dashboard" className="text-xs font-semibold text-[#258FE5] hover:underline flex items-center gap-1">
                <ArrowLeft className="w-3.5 h-3.5" /> Back to Sanctuary Dashboard
              </Link>
            </div>
            <h1 className="text-2xl sm:text-3xl font-serif font-bold text-[#163B63]">
              My Clinical Consultations
            </h1>
            <p className="text-xs sm:text-sm text-[#526A82]">
              Review upcoming visits, enter encrypted video rooms, check appointment policies, or request cancellations.
            </p>
          </div>

          <div className="flex items-center gap-3">
            <Button variant="ghost" size="sm" onClick={fetchAppointments} leftIcon={<RefreshCw className="w-4 h-4" />}>
              Refresh
            </Button>
            <Link href="/doctors">
              <Button variant="primary" size="md">
                Book New Consultation
              </Button>
            </Link>
          </div>
        </div>

        {/* Tab Filters & Search */}
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div className="flex gap-2 overflow-x-auto pb-2 scrollbar-none">
            {[
              { id: "upcoming", label: `Upcoming (${upcomingCount})` },
              { id: "completed", label: `Completed (${completedCount})` },
              { id: "cancelled", label: `Cancelled (${cancelledCount})` },
              { id: "all", label: `All Consultations (${appointments.length})` }
            ].map((tab) => (
              <button
                key={tab.id}
                type="button"
                onClick={() => setActiveTab(tab.id as any)}
                className={`px-4 py-2.5 rounded-2xl text-xs font-semibold shrink-0 transition-all ${activeTab === tab.id
                  ? "bg-[#258FE5] text-white shadow-xs"
                  : "bg-white text-[#526A82] border border-[#D5E4EF] hover:border-[#D5E4EF] hover:text-[#163B63]"
                  }`}
              >
                {tab.label}
              </button>
            ))}
          </div>

          <div className="relative w-full sm:w-72">
            <input
              type="text"
              placeholder="Search by doctor or specialty..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="w-full pl-9 pr-4 py-2.5 rounded-2xl border border-[#D5E4EF] bg-white text-xs focus:outline-none focus:border-[#258FE5]"
            />
            <Search className="w-4 h-4 text-[#94A3B8] absolute left-3 top-3" />
          </div>
        </div>

        {/* Appointments List */}
        {isLoading ? (
          <div className="bg-white p-16 rounded-[32px] border border-[#D5E4EF] text-center space-y-3">
            <RefreshCw className="w-8 h-8 text-[#258FE5] animate-spin mx-auto" />
            <p className="text-sm font-semibold text-[#163B63]">Loading appointment schedule...</p>
          </div>
        ) : filteredAppointments.length === 0 ? (
          <div className="bg-white p-16 rounded-[32px] border border-[#D5E4EF] text-center space-y-4">
            <div className="w-16 h-16 rounded-full bg-[#EAF5FC] text-[#258FE5] flex items-center justify-center mx-auto">
              <Calendar className="w-8 h-8 stroke-[1.5]" />
            </div>
            <div>
              <h3 className="text-lg font-serif font-bold text-[#163B63]">
                No {activeTab} consultations found
              </h3>
              <p className="text-xs text-[#526A82] max-w-sm mx-auto mt-1">
                {activeTab === "upcoming"
                  ? "You do not have any pending or upcoming doctor appointments."
                  : `No appointments matching '${activeTab}' criteria.`}
              </p>
            </div>
            <Link href="/doctors">
              <Button variant="primary" size="md">
                Find a Verified Doctor
              </Button>
            </Link>
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
            {filteredAppointments.map((apt) => {
              const docName = apt.doctorName || apt.doctor_name || "Consulting Physician";
              const spec = apt.doctorSpecialty || apt.doctor_specialty || "Specialist";
              const isUpcoming = apt.status === "upcoming" || apt.status === "confirmed";
              const isCancelled = apt.status === "cancelled";
              const isCompleted = apt.status === "completed";

              return (
                <div
                  key={apt.id}
                  className="bg-white p-6 rounded-[28px] border border-[#D5E4EF] hover:border-[#D5E4EF] transition-all space-y-4 shadow-subtle flex flex-col justify-between"
                >
                  <div className="space-y-4">
                    {/* Top row: Doctor info & Status badge */}
                    <div className="flex items-start justify-between gap-3">
                      <div className="flex items-center gap-3">
                        <div className="w-12 h-12 rounded-2xl bg-[#EAF5FC] text-[#258FE5] font-bold flex items-center justify-center shrink-0 border border-[#20B8AD]/30">
                          {docName.replace("Dr. ", "").substring(0, 2).toUpperCase()}
                        </div>
                        <div>
                          <h3 className="font-bold text-[#163B63] text-base">{docName}</h3>
                          <p className="text-xs text-[#258FE5] font-semibold">{spec}</p>
                          {apt.appointment_reference && (
                            <span className="text-[10px] text-[#94A3B8] font-mono">
                              Ref: {apt.appointment_reference}
                            </span>
                          )}
                        </div>
                      </div>

                      <span
                        className={`text-[11px] capitalize px-2.5 py-1 rounded-full font-semibold border ${isCancelled
                          ? "bg-rose-50 text-rose-700 border-rose-200"
                          : isCompleted
                            ? "bg-[#EAF5FC] text-[#163B63] border-[#D5E4EF]"
                            : "bg-[#EAF5FC] text-[#163B63] border-[#D5E4EF]"
                          }`}
                      >
                        {apt.status}
                      </span>
                    </div>

                    {/* Schedule info block */}
                    <div className="p-4 rounded-2xl bg-[#F5F9FC] border border-[#D5E4EF] space-y-2 text-xs">
                      <div className="flex items-center gap-2 text-[#163B63]">
                        <Calendar className="w-4 h-4 text-[#258FE5] shrink-0" />
                        <span className="font-semibold">{formatDate(apt.date)}</span>
                        <span className="text-[#526A82]">•</span>
                        <Clock className="w-4 h-4 text-[#258FE5] shrink-0" />
                        <span className="font-semibold">{apt.time}</span>
                      </div>

                      <div className="flex items-center justify-between text-[#526A82] pt-1 border-t border-[#D5E4EF]">
                        <span className="flex items-center gap-1.5">
                          {apt.type === "online" ? (
                            <>
                              <Video className="w-3.5 h-3.5 text-[#258FE5]" /> Ultra-HD Video Telehealth
                            </>
                          ) : (
                            <>
                              <Building2 className="w-3.5 h-3.5 text-[#163B63]" /> In-Person Clinic Visit
                            </>
                          )}
                        </span>
                        <div className="text-right">
                          <span className="font-semibold text-[#163B63]">
                            {formatINR(apt.total_amount ?? apt.fee ?? 0)}
                            <span className="ml-1.5 text-[10px] px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200 uppercase">
                              {apt.payment_status || "paid"}
                            </span>
                          </span>
                          {apt.consultation_amount !== undefined && (
                            <div className="text-[10px] text-[#526A82]">
                              Consultation: {formatINR(apt.consultation_amount)}
                              {apt.platform_fee ? ` + Fee: ${formatINR(apt.platform_fee)}` : ""}
                            </div>
                          )}
                        </div>
                      </div>
                    </div>

                    {/* Symptoms preview */}
                    {apt.symptoms && (
                      <div className="text-xs text-[#526A82] bg-slate-50 p-3 rounded-xl border border-slate-100">
                        <strong className="text-[#163B63]">Chief Concern:</strong> {apt.symptoms}
                      </div>
                    )}

                    {/* Shared medical reports indicator */}
                    {!isCancelled && (
                      <div className="flex items-center justify-between px-3 py-2 rounded-xl bg-[#F8FBFE] border border-[#D5E4EF] text-[11px]">
                        <span className="flex items-center gap-1.5 font-medium text-[#163B63]">
                          <ShieldCheck className="w-3.5 h-3.5 text-[#20B8AD]" />
                          {(apt.shared_documents_count || 0) > 0
                            ? `${apt.shared_documents_count} Medical Report${apt.shared_documents_count === 1 ? "" : "s"} Shared`
                            : "No medical reports shared yet"}
                        </span>
                        <button
                          type="button"
                          onClick={() => openManageSharesModal(apt)}
                          className="font-semibold text-[#258FE5] hover:underline"
                        >
                          Manage Reports
                        </button>
                      </div>
                    )}

                    {/* Cancellation reason if cancelled */}
                    {isCancelled && apt.cancellation_reason && (
                      <div className="text-xs text-rose-700 bg-rose-50 p-3 rounded-xl border border-rose-200">
                        <strong>Reason:</strong> {apt.cancellation_reason}
                      </div>
                    )}
                  </div>

                  {/* Actions footer */}
                  <div className="pt-2 border-t border-[#F1F5F9] flex flex-wrap items-center justify-between gap-3">
                    {isUpcoming ? (
                      <>
                        <Button
                          variant="ghost"
                          size="sm"
                          className="text-rose-600 hover:bg-rose-50 hover:text-rose-700 text-xs"
                          onClick={() => openCancelModal(apt)}
                        >
                          Cancel Appointment
                        </Button>

                        {apt.type === "online" && apt.meeting_room_id ? (
                          <Link href={`/consultation/${apt.meeting_room_id}?role=patient`}>
                            <Button variant="primary" size="sm" leftIcon={<Video className="w-3.5 h-3.5" />}>
                              Join Video Call
                            </Button>
                          </Link>
                        ) : (
                          <span className="text-xs text-[#526A82]">Confirmed Visit</span>
                        )}
                      </>
                    ) : isCompleted ? (
                      <div className="flex items-center justify-between w-full">
                        <span className="text-xs text-[#163B63] font-semibold flex items-center gap-1">
                          <CheckCircle2 className="w-3.5 h-3.5" /> Consultation Concluded
                        </span>
                        <div className="flex items-center gap-2">
                          <Button variant="outline" size="sm" onClick={() => openManageSharesModal(apt)}>
                            Shared Reports ({apt.shared_documents_count || 0})
                          </Button>
                          <Link href="/patient/medical-records">
                            <Button variant="outline" size="sm">
                              View Records
                            </Button>
                          </Link>
                        </div>
                      </div>
                    ) : (
                      <span className="text-xs text-rose-600 font-medium">Slot Released</span>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}

        {/* CANCELLATION MODAL */}
        <Modal
          isOpen={!!cancellingApt}
          onClose={() => setCancellingApt(null)}
          title="Cancel Consultation Appointment"
          size="md"
        >
          {cancellingApt && (
            <div className="space-y-5 text-left text-xs">
              {/* Error banner */}
              {cancelError && (
                <div className="p-3.5 rounded-2xl bg-red-50 border border-red-200 text-red-800 flex items-center gap-2">
                  <AlertCircle className="w-4 h-4 text-red-600 shrink-0" />
                  <span>{cancelError}</span>
                </div>
              )}

              {/* Consultation summary card */}
              <div className="p-4 rounded-2xl bg-[#F5F9FC] border border-[#D5E4EF] space-y-2">
                <div className="flex justify-between">
                  <span className="text-[#526A82]">Physician:</span>
                  <span className="font-semibold text-[#163B63]">
                    {cancellingApt.doctorName || cancellingApt.doctor_name}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-[#526A82]">Scheduled Date & Time:</span>
                  <span className="font-semibold text-[#163B63]">
                    {formatDate(cancellingApt.date)} at {cancellingApt.time}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-[#526A82]">Consultation Fee:</span>
                  <span className="font-semibold text-[#163B63]">
                    {formatINR(cancellingApt.fee || 1500)}
                  </span>
                </div>
              </div>

              {/* Policy verification state */}
              {isCheckingPolicy ? (
                <div className="p-4 text-center text-[#526A82] space-y-1">
                  <RefreshCw className="w-5 h-5 text-[#258FE5] animate-spin mx-auto" />
                  <p>Verifying cancellation deadline with Healvia clinic policy...</p>
                </div>
              ) : policyData?.eligible ? (
                /* Eligible for cancellation (>= 24 hours prior) */
                <div className="space-y-4">
                  <div className="p-3.5 rounded-2xl bg-[#EAF5FC] border border-[#D5E4EF] text-[#163B63] space-y-1">
                    <div className="flex items-center gap-2 font-bold text-[#163B63]">
                      <CheckCircle2 className="w-4 h-4 text-[#163B63]" />
                      <span>Eligible for Cancellation ({policyData.hours_remaining} hrs until consultation)</span>
                    </div>
                    <p className="text-[11px] leading-relaxed text-[#163B63]">
                      Your consultation is more than 24 hours away. You are within the allowable cancellation period.
                    </p>
                  </div>

                  <div className="p-3.5 rounded-2xl bg-amber-50 border border-amber-200 text-amber-900 space-y-1">
                    <div className="flex items-center gap-2 font-bold text-amber-800">
                      <ShieldAlert className="w-4 h-4 text-amber-700" />
                      <span>Non-Refundable Policy Notice</span>
                    </div>
                    <p className="text-[11px] leading-relaxed text-amber-800">
                      In accordance with clinic appointment regulations, patient-initiated cancellations do not receive a monetary refund. The physician&apos;s reserved clinical slot will be released back to the community.
                    </p>
                  </div>

                  <div className="space-y-1.5">
                    <label className="font-semibold text-[#163B63] block">Reason for Cancellation *</label>
                    <textarea
                      rows={3}
                      value={cancelReason}
                      onChange={(e) => setCancelReason(e.target.value)}
                      placeholder="e.g. Schedule conflict, symptoms resolved, consulting another specialist..."
                      className="w-full p-3 rounded-xl border border-[#D5E4EF] bg-white text-xs focus:outline-none focus:border-[#258FE5]"
                    />
                  </div>

                  <label className="flex items-start gap-2.5 p-3 rounded-xl border border-[#D5E4EF] bg-white cursor-pointer">
                    <input
                      type="checkbox"
                      checked={policyAccepted}
                      onChange={(e) => setPolicyAccepted(e.target.checked)}
                      className="mt-0.5 rounded border-[#CBD5E1] text-[#258FE5] focus:ring-[#258FE5]"
                    />
                    <span className="text-[11px] text-[#475569]">
                      I understand that this cancellation is subject to the <strong>24-hour non-refundable policy</strong> and confirm release of my reserved slot.
                    </span>
                  </label>
                </div>
              ) : (
                /* Locked (< 24 hours prior) */
                <div className="p-4 rounded-2xl bg-rose-50 border border-rose-200 text-rose-900 space-y-3">
                  <div className="flex items-center gap-2 font-bold text-rose-800">
                    <XCircle className="w-5 h-5 text-rose-600 shrink-0" />
                    <span>Cancellation Deadline Passed ({policyData?.hours_remaining ?? 0} hrs remaining)</span>
                  </div>
                  <p className="text-[11px] leading-relaxed text-rose-700">
                    Online cancellation is strictly restricted within <strong>24 hours</strong> of the consultation to prevent doctor schedule disruption.
                  </p>
                  <p className="text-[11px] leading-relaxed text-rose-700">
                    If you have an urgent medical emergency or need immediate assistance, please contact the Healvia Patient Concierge team directly:
                  </p>
                  <div className="p-2.5 bg-white rounded-xl border border-rose-200 text-[#163B63] font-semibold flex items-center justify-between">
                    <span className="flex items-center gap-1.5">
                      <Phone className="w-3.5 h-3.5 text-[#258FE5]" /> +91 800-456-7890
                    </span>
                    <span className="text-[10px] text-[#526A82]">24x7 Emergency Concierge</span>
                  </div>
                </div>
              )}

              {/* Action buttons */}
              <div className="flex items-center justify-end gap-3 pt-3 border-t border-[#D5E4EF]">
                <Button variant="ghost" size="md" onClick={() => setCancellingApt(null)}>
                  Close
                </Button>
                {policyData?.eligible && (
                  <Button
                    variant="primary"
                    size="md"
                    className="bg-rose-600 hover:bg-rose-700 text-white"
                    disabled={isSubmittingCancel || !policyAccepted || !cancelReason.trim()}
                    onClick={handleConfirmCancel}
                  >
                    {isSubmittingCancel ? "Cancelling..." : "Confirm Cancellation"}
                  </Button>
                )}
              </div>
            </div>
          )}
        </Modal>

        {/* REPORTS SHARED WITH DOCTOR MANAGEMENT MODAL */}
        <Modal
          isOpen={Boolean(managingSharesApt)}
          onClose={() => setManagingSharesApt(null)}
          title="Reports Shared With Doctor"
          description={
            managingSharesApt
              ? `${managingSharesApt.doctorName || managingSharesApt.doctor_name} • ${
                  managingSharesApt.appointment_reference || managingSharesApt.id
                } (${formatDate(managingSharesApt.date)} at ${managingSharesApt.time})`
              : ""
          }
          size="lg"
          className="bg-white"
        >
          {managingSharesApt && (
            <div className="space-y-4 pt-2 text-left text-xs">
              {sharesError && (
                <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-800 flex items-center gap-2">
                  <AlertCircle className="w-4 h-4 shrink-0 text-rose-600" />
                  <span>{sharesError}</span>
                </div>
              )}

              <div className="flex items-center justify-between">
                <div className="text-[#526A82]">
                  Reports explicitly authorized for{" "}
                  <strong className="text-[#163B63]">
                    {managingSharesApt.doctorName || managingSharesApt.doctor_name}
                  </strong>{" "}
                  on this consultation only.
                </div>
                <Button
                  variant={showAddSharePanel ? "outline" : "primary"}
                  size="sm"
                  leftIcon={<Plus className="w-3.5 h-3.5" />}
                  onClick={() => {
                    setShowAddSharePanel((prev) => !prev);
                    setSharesError(null);
                  }}
                >
                  {showAddSharePanel ? "Close Selector" : "Share Additional Reports"}
                </Button>
              </div>

              {showAddSharePanel && (
                <div className="space-y-3 p-3.5 rounded-2xl bg-[#F5F9FC] border border-[#D5E4EF]">
                  <ShareReportsSelector
                    doctorName={managingSharesApt.doctorName || managingSharesApt.doctor_name}
                    selectedIds={additionalDocIds}
                    onChangeSelectedIds={setAdditionalDocIds}
                    consentChecked={additionalConsentChecked}
                    onChangeConsentChecked={setAdditionalConsentChecked}
                    shareNotes={additionalNotes}
                    onChangeShareNotes={setAdditionalNotes}
                    alreadySharedIds={sharedReports
                      .filter((r) => r.share_status !== "revoked")
                      .map((r) => r.document_id)}
                    compact={true}
                  />
                  {additionalDocIds.length > 0 && (
                    <div className="flex justify-end">
                      <Button
                        variant="primary"
                        size="sm"
                        disabled={!additionalConsentChecked || isSavingShares}
                        onClick={handleShareAdditionalReports}
                      >
                        {isSavingShares
                          ? "Sharing..."
                          : `Share ${additionalDocIds.length} Selected Report${additionalDocIds.length === 1 ? "" : "s"}`}
                      </Button>
                    </div>
                  )}
                </div>
              )}

              {loadingShares ? (
                <div className="py-8 text-center text-[#526A82] space-y-2">
                  <RefreshCw className="w-5 h-5 animate-spin text-[#258FE5] mx-auto" />
                  <p>Loading shared medical reports...</p>
                </div>
              ) : sharedReports.length === 0 ? (
                <div className="p-6 rounded-2xl bg-[#F5F9FC] border border-dashed border-[#D5E4EF] text-center space-y-2">
                  <FileText className="w-7 h-7 text-[#258FE5] mx-auto" />
                  <p className="font-semibold text-[#163B63]">No reports shared for this appointment yet</p>
                  <p className="text-[#526A82]">
                    Click &ldquo;Share Additional Reports&rdquo; above to authorize your doctor to review specific lab reports or scans.
                  </p>
                </div>
              ) : (
                <div className="space-y-2.5 max-h-80 overflow-y-auto pr-1">
                  {sharedReports.map((doc) => {
                    const isRevoked = doc.share_status === "revoked";
                    const isPending = doc.share_status === "pending_confirmation";

                    return (
                      <div
                        key={doc.share_id || doc.document_id}
                        className={`p-3.5 rounded-2xl border flex flex-col sm:flex-row sm:items-center justify-between gap-3 ${
                          isRevoked
                            ? "bg-slate-50 border-slate-200 opacity-75"
                            : "bg-white border-[#D5E4EF]"
                        }`}
                      >
                        <div className="space-y-1 min-w-0">
                          <div className="flex flex-wrap items-center gap-2">
                            <FileText className="w-4 h-4 text-[#258FE5] shrink-0" />
                            <span className="font-semibold text-[#163B63] truncate">
                              {doc.title || doc.original_filename}
                            </span>
                            <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-slate-100 text-[#526A82]">
                              {doc.file_type}
                            </span>
                            <span
                              className={`text-[10px] font-bold px-2 py-0.5 rounded-full ${
                                isRevoked
                                  ? "bg-rose-100 text-rose-700"
                                  : isPending
                                    ? "bg-amber-100 text-amber-800"
                                    : "bg-emerald-100 text-emerald-800"
                              }`}
                            >
                              {isRevoked ? "Revoked" : isPending ? "Pending Confirmation" : "Shared"}
                            </span>
                          </div>
                          <div className="text-[11px] text-[#526A82] flex flex-wrap items-center gap-2">
                            <span>{doc.document_category}</span>
                            <span>•</span>
                            <span>Doctor: {doc.doctor_name}</span>
                            {doc.shared_at && (
                              <>
                                <span>•</span>
                                <span>Shared: {formatDate(doc.shared_at)}</span>
                              </>
                            )}
                          </div>
                          {doc.patient_description && (
                            <p className="text-[11px] text-[#475569] italic">
                              Note: {doc.patient_description}
                            </p>
                          )}
                        </div>

                        <div className="flex items-center gap-1.5 shrink-0">
                          <Button
                            variant="outline"
                            size="sm"
                            leftIcon={<Eye className="w-3 h-3" />}
                            onClick={() => setPreviewSharedDoc(doc)}
                            className="h-8 text-[11px]"
                          >
                            Preview
                          </Button>
                          <a href={doc.download_url} download={doc.original_filename || "report"}>
                            <Button
                              variant="outline"
                              size="sm"
                              leftIcon={<Download className="w-3 h-3" />}
                              className="h-8 text-[11px]"
                            >
                              Save
                            </Button>
                          </a>
                          {!isRevoked && (
                            <Button
                              variant="ghost"
                              size="sm"
                              disabled={revokingDocId === doc.document_id}
                              leftIcon={<Trash2 className="w-3 h-3" />}
                              onClick={() => handleRevokeShare(doc.document_id)}
                              className="h-8 text-[11px] text-rose-600 hover:bg-rose-50 hover:text-rose-700"
                            >
                              {revokingDocId === doc.document_id ? "Revoking..." : "Revoke Access"}
                            </Button>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}

              <div className="flex justify-end pt-2 border-t border-[#D5E4EF]">
                <Button variant="outline" size="sm" onClick={() => setManagingSharesApt(null)}>
                  Done
                </Button>
              </div>
            </div>
          )}
        </Modal>

        <ClinicalReportPreviewModal
          doc={previewSharedDoc}
          onClose={() => setPreviewSharedDoc(null)}
        />
      </div>
    </div>
  );
}
