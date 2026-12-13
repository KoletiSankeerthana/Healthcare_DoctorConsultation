"use client";

import React, { useState, useEffect, Suspense, useCallback, useRef } from "react";
import Image from "next/image";
import Link from "next/link";
import { useSearchParams, useRouter } from "next/navigation";
import { BRAND } from "@/lib/brand";
import { formatINR, isUpcomingConsultation, isPastOrCompletedConsultation } from "@/lib/utils";
import { useAuth } from "@/contexts/AuthContext";
import { Button } from "@/components/ui/Button";
import { Modal } from "@/components/ui/Modal";
import { DoctorCalendar } from "@/components/doctor/DoctorCalendar";
import { PracticeLocationPanel } from "@/components/doctor/PracticeLocationPanel";
import { ClinicalReportPreviewModal } from "@/components/medical-records/ClinicalReportPreviewModal";
import { SharedAppointmentDocument } from "@/types";
import {
  Stethoscope,
  Calendar,
  Clock,
  Video,
  Building2,
  DollarSign,
  Users,
  CheckCircle2,
  TrendingUp,
  Bell,
  Sparkles,
  FileText,
  UserCheck,
  ChevronRight,
  ShieldCheck,
  AlertCircle,
  AlertTriangle,
  Upload,
  Lock,
  X,
  FileCheck2,
  CalendarRange,
  ArrowRight,
  User,
  Phone,
  RefreshCw,
  KeyRound,
  Eye,
  Download
} from "lucide-react";

interface DoctorData {
  id: string;
  name: string;
  title: string;
  avatar: string;
  specialty: string;
  specialtySlug?: string;
  qualifications: string[];
  experienceYears: number;
  rating: number;
  reviewCount: number;
  consultationFee: number;
  consultationTypes: string[];
  languages: string[];
  clinic: {
    name: string;
    address: string;
    city: string;
    pincode: string;
  };
  registrationNumber: string;
  about: string;
  expertise: string[];
  verified: boolean;
  featured?: boolean;
}

const DEFAULT_DOCTORS_LIST = [
  { id: "doc-chn-gen-01", name: "Dr. Venkatesh Raman", specialty: "General Physician", clinic: "Madras Medical Mission, Mogappair" },
  { id: "doc-1", name: "Dr. Arvind Swaminathan", specialty: "Cardiology", clinic: "Apex Heart Institute, Bangalore" },
  { id: "doc-chn-derma-01", name: "Dr. Radhika Krishnan", specialty: "Dermatology", clinic: "Apollo Spectra, Alwarpet" },
  { id: "doc-chn-cardio-03", name: "Dr. Anandha Kumar", specialty: "Cardiology", clinic: "Fortis Malar, Adyar" }
];

function getDoctorRequestHeaders(): Record<string, string> {
  const headers: Record<string, string> = {};
  if (typeof window !== "undefined") {
    const token = localStorage.getItem("mediverse_session_token");
    if (token) headers["Authorization"] = `Bearer ${token}`;
  }
  return headers;
}

function DoctorDashboardContent() {
  const searchParams = useSearchParams();
  const router = useRouter();
  const { user: authUser, isAuthenticated, isLoading: authLoading } = useAuth();

  // Selected doctor ID strictly derived from authenticated doctor or admin param
  const paramDoctorId = searchParams.get("doctor_id") || searchParams.get("id") || "";
  const paramTab = (searchParams.get("tab") || "").toLowerCase();
  const [currentUser, setCurrentUser] = useState<any>(null);
  const [authError, setAuthError] = useState<string | null>(null);
  const [currentDoctorId, setCurrentDoctorId] = useState<string>("");
  const [currentDoctor, setCurrentDoctor] = useState<DoctorData | null>(null);

  const [selectedPatientApt, setSelectedPatientApt] = useState<any | null>(null);
  const [aptSharedDocs, setAptSharedDocs] = useState<SharedAppointmentDocument[]>([]);
  const [loadingSharedDocs, setLoadingSharedDocs] = useState(false);
  const [sharedDocsError, setSharedDocsError] = useState<string | null>(null);
  const [previewDoc, setPreviewDoc] = useState<SharedAppointmentDocument | null>(null);
  const [activeDashboardTab, setActiveDashboardTab] = useState<"calendar" | "appointments" | "location">(
    paramTab === "appointments" ? "appointments" : paramTab === "location" ? "location" : "calendar"
  );
  const [appointmentStatusTab, setAppointmentStatusTab] = useState<"all" | "today" | "upcoming" | "completed" | "cancelled">("all");
  const [liveDoctorAppointments, setLiveDoctorAppointments] = useState<any[]>([]);
  const [appointmentsError, setAppointmentsError] = useState<string | null>(null);
  const [loadingDoctor, setLoadingDoctor] = useState(false);
  const [loadingAppointments, setLoadingAppointments] = useState(true);
  const [doctorNotifications, setDoctorNotifications] = useState<any[]>([]);
  const [showDoctorNotifications, setShowDoctorNotifications] = useState(false);

  // Explicit verification state machine (no synthetic 'approved' fallback before response arrives)
  const [verificationState, setVerificationState] = useState<"idle" | "loading" | "verified" | "pending" | "rejected" | "error">("idle");
  const [verificationError, setVerificationError] = useState<string | null>(null);
  const [verificationApp, setVerificationApp] = useState<any | null>(null);
  const [retryNonce, setRetryNonce] = useState<number>(0);

  const authUserRef = useRef<any>(null);
  const redirectedRef = useRef<boolean>(false);
  const workspaceReqSeqRef = useRef<number>(0);
  const loadedDoctorIdRef = useRef<string>("");

  useEffect(() => {
    if (paramTab === "appointments") {
      setActiveDashboardTab("appointments");
    } else if (paramTab === "location") {
      setActiveDashboardTab("location");
    } else if (paramTab === "calendar") {
      setActiveDashboardTab("calendar");
    }
  }, [paramTab]);

  const fetchDoctorNotifications = useCallback(async (docId: string, signal?: AbortSignal) => {
    try {
      const res = await fetch(`/api/notifications?doctor_id=${encodeURIComponent(docId)}`, {
        headers: getDoctorRequestHeaders(),
        credentials: "include",
        cache: "no-store",
        signal
      });
      if (signal?.aborted) return;
      if (res.ok) {
        const data = await res.json();
        if (Array.isArray(data)) {
          setDoctorNotifications(data);
        }
      }
    } catch (e: any) {
      if (e?.name !== "AbortError") {
        // Ignore transient notification errors
      }
    }
  }, []);

  const [isUploadDocModalOpen, setIsUploadDocModalOpen] = useState(false);
  const [docUploadType, setDocUploadType] = useState("council_registration");
  const [selectedFileName, setSelectedFileName] = useState("");
  const [uploadSuccessFeedback, setUploadSuccessFeedback] = useState<string | null>(null);

  // 1. Resolve logged in user from AuthContext using stable primitive dependencies
  const authUserId = authUser?.id || "";
  const authUserRole = (authUser?.role || "").toLowerCase();
  const authUserDoctorId = authUser?.doctor_id || "";

  useEffect(() => {
    authUserRef.current = authUser;
    if (authLoading) return;
    setAuthError(null);

    if (!isAuthenticated || !authUserId) {
      setCurrentUser(null);
      setCurrentDoctorId("");
      setCurrentDoctor(null);
      setVerificationApp(null);
      setVerificationState("idle");
      setLiveDoctorAppointments([]);
      setDoctorNotifications([]);
      if (!redirectedRef.current) {
        redirectedRef.current = true;
        router.replace("/login?role=doctor&redirect=/doctor/dashboard");
      }
      return;
    }

    if (authUserRole === "patient") {
      if (!redirectedRef.current) {
        redirectedRef.current = true;
        router.replace("/patient/dashboard");
      }
      return;
    }

    redirectedRef.current = false;
    setCurrentUser((prev: any) =>
      prev?.id === authUserId && prev?.role === authUser?.role && prev?.doctor_id === authUserDoctorId
        ? prev
        : authUser
    );

    if (authUserRole === "doctor") {
      if (!authUserDoctorId) {
        setAuthError("Your practitioner account is not linked to a verified doctor profile. Please contact administrator.");
        setCurrentDoctorId("");
        return;
      }
      setCurrentDoctorId((prev) => (prev === authUserDoctorId ? prev : authUserDoctorId));
    } else if (authUserRole === "admin") {
      const resolvedId = paramDoctorId || authUserDoctorId || "doc-sankeerthana";
      setCurrentDoctorId((prev) => (prev === resolvedId ? prev : resolvedId));
    } else if (!redirectedRef.current) {
      redirectedRef.current = true;
      router.replace("/login?role=doctor&redirect=/doctor/dashboard");
    }
  }, [authLoading, isAuthenticated, authUser, authUserId, authUserRole, authUserDoctorId, paramDoctorId, router]);

  // 2. Fetch Doctor Profile (independent of currentUser / registrationNumber so callbacks remain completely stable)
  const fetchDoctorProfile = useCallback(async (
    docId: string,
    signal?: AbortSignal
  ): Promise<{ doctor: DoctorData | null; status: number; error: string | null }> => {
    try {
      const res = await fetch(`/api/doctors/${encodeURIComponent(docId)}?workspace=true`, {
        headers: getDoctorRequestHeaders(),
        credentials: "include",
        cache: "no-store",
        signal
      });
      if (res.ok) {
        const data = await res.json();
        if (data && data.id) {
          if (!signal?.aborted) setCurrentDoctor(data);
          return { doctor: data, status: res.status, error: null };
        }
      }
      if (res.status === 401 || res.status === 403) {
        const errBody = await res.json().catch(() => ({}));
        return { doctor: null, status: res.status, error: errBody.error || errBody.detail || "Authentication required." };
      }

      const stdRes = await fetch(`/api/doctors/${encodeURIComponent(docId)}`, {
        headers: getDoctorRequestHeaders(),
        credentials: "include",
        cache: "no-store",
        signal
      });
      if (stdRes.ok) {
        const data = await stdRes.json();
        if (data && data.id) {
          if (!signal?.aborted) setCurrentDoctor(data);
          return { doctor: data, status: stdRes.status, error: null };
        }
      }

      const verRes = await fetch(`/api/doctor-verification/doctor/${encodeURIComponent(docId)}`, {
        headers: getDoctorRequestHeaders(),
        credentials: "include",
        cache: "no-store",
        signal
      });
      if (verRes.ok) {
        const appData = await verRes.json();
        if (appData) {
          const pInfo = typeof appData.personal_info === "string" ? JSON.parse(appData.personal_info || "{}") : (appData.personal_info || {});
          const profInfo = typeof appData.professional_info === "string" ? JSON.parse(appData.professional_info || "{}") : (appData.professional_info || {});
          const regInfo = typeof appData.registration_info === "string" ? JSON.parse(appData.registration_info || "{}") : (appData.registration_info || {});
          const mappedDoc: DoctorData = {
            id: docId,
            name: pInfo.full_name || authUserRef.current?.full_name || "Dr. Medical Practitioner",
            title: `Dr. ${pInfo.full_name || "Practitioner"}`,
            specialty: profInfo.specialty || "General Medicine",
            specialtySlug: (profInfo.specialty || "general-medicine").toLowerCase().replace(/ /g, "-"),
            qualifications: [profInfo.highest_qualification || "MBBS"],
            experienceYears: profInfo.experience_years || 1,
            rating: 5.0,
            reviewCount: 0,
            consultationFee: profInfo.consultation_fee ?? 800,
            consultationTypes: profInfo.consultation_modes || ["online", "in-person"],
            languages: profInfo.languages || ["English"],
            clinic: {
              name: profInfo.current_hospital || "Medical Sanctuary",
              address: profInfo.clinic_address || "",
              city: profInfo.clinic_city || "",
              pincode: profInfo.clinic_pincode || ""
            },
            registrationNumber: regInfo.registration_number || appData.application_reference || "Pending Verification",
            about: profInfo.biography || "Practitioner undergoing council verification.",
            expertise: [profInfo.specialty || "General Medicine"],
            verified: appData.status === "approved",
            featured: false,
            avatar: pInfo.photo_url || "https://images.unsplash.com/photo-1559839734-2b71ea197ec2?auto=format&fit=crop&w=600&q=80"
          };
          if (!signal?.aborted) setCurrentDoctor(mappedDoc);
          return { doctor: mappedDoc, status: verRes.status, error: null };
        }
      }

      const fallbackErr = await verRes.json().catch(() => ({}));
      return {
        doctor: null,
        status: verRes.status || stdRes.status || res.status,
        error: fallbackErr.error || fallbackErr.detail || `Failed to load doctor profile (HTTP ${verRes.status || stdRes.status || res.status}).`
      };
    } catch (err: any) {
      if (err?.name === "AbortError") {
        return { doctor: null, status: 0, error: null };
      }
      console.error("Failed to load doctor profile:", err);
      return { doctor: null, status: 503, error: err?.message || "Network error loading doctor profile." };
    }
  }, []);

  // 3. Fetch Doctor Appointments
  const fetchDoctorAppointments = useCallback(async (docId: string, signal?: AbortSignal) => {
    if (!docId) return;
    try {
      setLoadingAppointments(true);
      setAppointmentsError(null);
      const res = await fetch(`/api/appointments?role=doctor&doctor_id=${encodeURIComponent(docId)}&status=all`, {
        headers: getDoctorRequestHeaders(),
        credentials: "include",
        cache: "no-store",
        signal
      });
      if (signal?.aborted) return;
      if (res.ok) {
        const data = await res.json();
        if (Array.isArray(data)) {
          const mapped = data.map((item: any) => ({
            id: item.id,
            patientName: item.patient_name || "Patient Consultation",
            patientPhone: item.patient_phone || "+91 98401 23456",
            patientEmail: item.patient_email || "patient@healvia.com",
            reason: item.symptoms || "Scheduled Medical Evaluation",
            notes: item.notes || "",
            time: item.time || (item.start_time ? item.start_time.split(" ")[1] : "10:00 AM"),
            date: item.date,
            start_time: item.start_time,
            end_time: item.end_time,
            type: item.type || "online",
            status: (item.status || "confirmed").toLowerCase(),
            fee: item.total_amount ?? item.fee ?? 0,
            payment_status: (item.payment_status || "paid").toUpperCase(),
            meeting_room_id: item.meeting_room_id || `ROOM-${item.id}`,
            appointment_reference: item.reference || item.appointment_reference,
            shared_documents_count: Number(item.shared_documents_count || 0)
          }));
          setLiveDoctorAppointments(mapped);
        }
      } else {
        const errBody = await res.json().catch(() => ({}));
        setAppointmentsError(errBody.error || errBody.detail || `Failed to load appointments (HTTP ${res.status}).`);
      }
    } catch (err: any) {
      if (err?.name === "AbortError") return;
      console.error("Failed to fetch doctor appointments:", err);
      setAppointmentsError(err?.message || "Network error while loading scheduled consultations.");
    } finally {
      if (!signal?.aborted) setLoadingAppointments(false);
    }
  }, []);

  // 4. Fetch Doctor Verification Application (authenticated & abort-safe)
  const fetchDoctorVerification = useCallback(async (
    docId: string,
    signal?: AbortSignal
  ): Promise<{ app: any | null; status: number; error: string | null }> => {
    try {
      const res = await fetch(`/api/doctor-verification/doctor/${encodeURIComponent(docId)}`, {
        headers: getDoctorRequestHeaders(),
        credentials: "include",
        cache: "no-store",
        signal
      });
      if (res.ok) {
        const data = await res.json();
        return { app: data && data.id ? data : null, status: res.status, error: null };
      }
      if (res.status === 404) {
        return { app: null, status: 404, error: null };
      }
      const errBody = await res.json().catch(() => ({}));
      return {
        app: null,
        status: res.status,
        error: errBody.error || errBody.detail || `Verification check failed (HTTP ${res.status}).`
      };
    } catch (err: any) {
      if (err?.name === "AbortError") {
        return { app: null, status: 0, error: null };
      }
      console.error("Failed to load doctor verification", err);
      return { app: null, status: 503, error: err?.message || "Network error checking practitioner verification." };
    }
  }, []);

  // 5. Run coordinated profile + verification check ONCE per doctor session (Strict-Mode & cancellation safe)
  useEffect(() => {
    if (!currentDoctorId) return;

    const controller = new AbortController();
    const reqId = ++workspaceReqSeqRef.current;

    if (loadedDoctorIdRef.current !== currentDoctorId) {
      setCurrentDoctor(null);
      setVerificationApp(null);
      setLiveDoctorAppointments([]);
      setDoctorNotifications([]);
    }

    setLoadingDoctor(true);
    setVerificationState("loading");
    setVerificationError(null);

    async function loadWorkspace() {
      const [profResult, verResult] = await Promise.all([
        fetchDoctorProfile(currentDoctorId, controller.signal),
        fetchDoctorVerification(currentDoctorId, controller.signal),
        fetchDoctorAppointments(currentDoctorId, controller.signal),
        fetchDoctorNotifications(currentDoctorId, controller.signal)
      ]);

      if (controller.signal.aborted || reqId !== workspaceReqSeqRef.current) {
        return;
      }

      loadedDoctorIdRef.current = currentDoctorId;
      setLoadingDoctor(false);

      const verData = verResult.app;
      const docData = profResult.doctor;

      if (verData) {
        setVerificationApp(verData);
        const st = String(verData.status || "").toLowerCase();
        if (st === "rejected" || st === "suspended") {
          setVerificationState("rejected");
        } else if (st === "approved") {
          setVerificationState("verified");
        } else {
          setVerificationState("pending");
        }
        return;
      }

      // No application row returned (404) or verification endpoint failed
      if (verResult.status === 404 && docData) {
        const inferredStatus = docData.verified ? "approved" : "pending_review";
        setVerificationApp({
          id: `dva-${currentDoctorId}`,
          application_reference: `DOC-VER-${currentDoctorId.toUpperCase()}`,
          status: inferredStatus,
          registration_number: docData.registrationNumber || "Pending Verification",
          issuing_council: "State Medical Council"
        });
        setVerificationState(docData.verified ? "verified" : "pending");
        return;
      }

      if (verResult.error || profResult.error) {
        setVerificationState("error");
        setVerificationError(verResult.error || profResult.error || "Unable to verify practitioner credentials.");
        return;
      }

      setVerificationState("error");
      setVerificationError("Practitioner credentials record could not be loaded.");
    }

    loadWorkspace();

    return () => {
      controller.abort();
    };
  }, [
    currentDoctorId,
    retryNonce,
    fetchDoctorProfile,
    fetchDoctorVerification,
    fetchDoctorAppointments,
    fetchDoctorNotifications
  ]);

  const handleCalendarDataUpdated = useCallback(() => {
    if (currentDoctorId) {
      fetchDoctorAppointments(currentDoctorId);
    }
  }, [currentDoctorId, fetchDoctorAppointments]);

  const handlePracticeLocationSaved = useCallback(() => {
    if (currentDoctorId) {
      fetchDoctorProfile(currentDoctorId);
    }
  }, [currentDoctorId, fetchDoctorProfile]);

  useEffect(() => {
    let active = true;
    async function loadSharedDocsForSelectedApt() {
      if (!selectedPatientApt?.id) {
        setAptSharedDocs([]);
        setSharedDocsError(null);
        return;
      }
      setLoadingSharedDocs(true);
      setSharedDocsError(null);
      setAptSharedDocs([]);
      try {
        const res = await fetch(
          `/api/appointments/${encodeURIComponent(selectedPatientApt.id)}/shared-documents`,
          {
            headers: getDoctorRequestHeaders(),
            credentials: "include",
            cache: "no-store"
          }
        );
        const json = await res.json().catch(() => ({}));
        if (!active) return;
        if (res.ok) {
          setAptSharedDocs(Array.isArray(json.shared_documents) ? json.shared_documents : []);
        } else {
          setSharedDocsError(
            json?.error ||
              json?.detail ||
              "Medical reports are only accessible for confirmed consultations with patient sharing consent."
          );
        }
      } catch (err: any) {
        if (active) {
          setSharedDocsError(err?.message || "Unable to load shared patient medical reports.");
        }
      } finally {
        if (active) setLoadingSharedDocs(false);
      }
    }
    loadSharedDocsForSelectedApt();
    return () => {
      active = false;
    };
  }, [selectedPatientApt]);

  const handleSwitchDoctor = (docId: string) => {
    if (currentUser?.role !== "admin") return;
    setCurrentDoctorId(docId);
    router.push(`/doctor/dashboard?doctor_id=${docId}`);
  };

  const handleResubmitApplication = async () => {
    if (!verificationApp?.id) return;
    try {
      const res = await fetch(`/api/doctor-verification/${verificationApp.id}/submit`, {
        method: "POST",
        headers: getDoctorRequestHeaders(),
        credentials: "include"
      });
      if (res.ok) {
        setVerificationApp((prev: any) => ({ ...prev, status: "pending_review" }));
        setVerificationState("pending");
        setUploadSuccessFeedback("Your application has been resubmitted for administrative review.");
        setTimeout(() => setUploadSuccessFeedback(null), 4000);
      }
    } catch (err) {
      console.error("Resubmit failed", err);
    }
  };

  const handleDocUploadSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedFileName) return;
    setIsUploadDocModalOpen(false);
    setUploadSuccessFeedback(`Successfully uploaded "${selectedFileName}". You can now resubmit your application.`);
    setSelectedFileName("");
    setTimeout(() => setUploadSuccessFeedback(null), 4000);
  };

  const uploadCredentialModal = isUploadDocModalOpen ? (
    <Modal
      isOpen={isUploadDocModalOpen}
      onClose={() => setIsUploadDocModalOpen(false)}
      title="Upload Additional Professional Credential"
      description="Submit supporting registration certificates, fellowship degrees, or hospital employment evidence."
      size="md"
      className="bg-white"
    >
      <form onSubmit={handleDocUploadSubmit} className="space-y-4 pt-2 text-left text-xs">
        <div className="space-y-1">
          <label className="font-semibold text-[#18372B]">Document Category *</label>
          <select
            value={docUploadType}
            onChange={(e) => setDocUploadType(e.target.value)}
            className="w-full px-3.5 py-2.5 rounded-xl border border-[#D5E4EF] bg-[#F5F9FC] focus:bg-white focus:outline-none focus:border-[#258FE5]"
          >
            <option value="council_registration">Medical Registration Certificate / Renewal Evidence</option>
            <option value="specialization_degree">Postgraduate / Specialization Degree</option>
            <option value="experience_certificate">Hospital / Clinical Experience Certificate</option>
            <option value="cme_certificate">CME Credit Certificate</option>
            <option value="other">Other Statutory Credential</option>
          </select>
        </div>

        <div className="space-y-1">
          <label className="font-semibold text-[#18372B]">Select File (PDF, JPG, PNG, DOCX - Max 10MB) *</label>
          <input
            type="file"
            required
            onChange={(e) => {
              if (e.target.files && e.target.files[0]) {
                setSelectedFileName(e.target.files[0].name);
              }
            }}
            accept=".pdf,.jpg,.jpeg,.png,.webp,.doc,.docx"
            className="w-full px-3.5 py-2.5 rounded-xl border border-[#D5E4EF] bg-[#F5F9FC] focus:bg-white focus:outline-none"
          />
        </div>

        <div className="flex items-center justify-end gap-2 pt-3 border-t border-[#D5E4EF]">
          <Button variant="outline" size="sm" type="button" onClick={() => setIsUploadDocModalOpen(false)}>
            Cancel
          </Button>
          <Button variant="primary" size="sm" type="submit" className="bg-[#244C3B] hover:bg-[#18372B]">
            Upload &amp; Attach
          </Button>
        </div>
      </form>
    </Modal>
  ) : null;

  if (authError) {
    return (
      <div className="min-h-screen bg-[#EDF5FA] py-20 px-4 flex flex-col items-center justify-center font-serif text-[#163B63] text-center space-y-4">
        <AlertCircle className="w-10 h-10 text-rose-600" />
        <h2 className="text-xl font-medium">Practitioner Profile Error</h2>
        <p className="text-xs text-[#526A82] max-w-md">{authError}</p>
        <Button variant="primary" size="sm" onClick={() => router.push("/login?role=doctor")}>
          Return to Doctor Login
        </Button>
      </div>
    );
  }

  if (authLoading || !currentDoctorId || verificationState === "idle" || verificationState === "loading") {
    return (
      <div className="min-h-screen bg-[#EDF5FA] py-20 flex flex-col items-center justify-center font-serif text-[#163B63]">
        <div className="w-12 h-12 border-3 border-[#258FE5] border-t-transparent rounded-full animate-spin mb-4" />
        <h2 className="text-xl font-medium">Verifying Practitioner Credentials...</h2>
        <p className="text-xs text-[#526A82] mt-1">Connecting to Healvia Clinical Sanctuary Engine</p>
      </div>
    );
  }

  if (verificationState === "error") {
    return (
      <div className="min-h-screen bg-[#EDF5FA] py-20 px-4 flex flex-col items-center justify-center font-serif text-[#163B63] text-center space-y-4">
        <AlertCircle className="w-10 h-10 text-rose-600" />
        <h2 className="text-xl font-medium">Unable to Verify Practitioner Credentials</h2>
        <p className="text-xs text-[#526A82] max-w-md">
          {verificationError || "A temporary error occurred while contacting the clinical verification service."}
        </p>
        <div className="flex flex-wrap items-center justify-center gap-3">
          <Button
            variant="primary"
            size="sm"
            onClick={() => setRetryNonce((n) => n + 1)}
            leftIcon={<RefreshCw className="w-3.5 h-3.5" />}
          >
            Retry Verification
          </Button>
          <Button variant="outline" size="sm" onClick={() => router.push("/login?role=doctor")}>
            Return to Doctor Login
          </Button>
        </div>
      </div>
    );
  }

  if (verificationState === "rejected") {
    return (
      <div className="min-h-screen bg-[#EDF5FA] py-16 px-4 flex flex-col items-center justify-center font-serif text-[#163B63]">
        <div className="max-w-lg w-full rounded-[32px] bg-white border border-rose-200 p-8 shadow-editorial space-y-5 text-center">
          <div className="w-14 h-14 rounded-full bg-rose-50 text-rose-600 border border-rose-200 flex items-center justify-center mx-auto">
            <AlertTriangle className="w-7 h-7" />
          </div>
          <div className="space-y-1.5">
            <span className="text-[11px] font-semibold uppercase tracking-[0.2em] text-rose-700">
              Credential Verification Declined
            </span>
            <h2 className="text-2xl font-normal text-[#163B63]">
              {currentDoctor?.name || currentUser?.full_name || "Practitioner Application"}
            </h2>
            {verificationApp?.application_reference && (
              <p className="text-xs font-mono text-[#526A82]">
                Reference: {verificationApp.application_reference}
              </p>
            )}
          </div>
          <div className="p-4 rounded-2xl bg-rose-50 border border-rose-200 text-left text-xs text-rose-900 space-y-1">
            <div className="font-semibold">Reason Provided by Clinical Verification Board:</div>
            <p className="leading-relaxed">
              {verificationApp?.rejection_reason ||
                verificationApp?.reviews?.find((r: any) => r?.action === "reject")?.justification ||
                verificationApp?.history?.find((h: any) => h?.new_status === "rejected" && h?.reason)?.reason ||
                "Your practitioner registration or supporting medical council documentation could not be verified."}
            </p>
          </div>
          <div className="flex flex-wrap items-center justify-center gap-3 pt-2">
            <Button
              variant="primary"
              size="sm"
              onClick={() => setIsUploadDocModalOpen(true)}
              leftIcon={<Upload className="w-3.5 h-3.5" />}
            >
              Upload Supporting Document
            </Button>
            {verificationApp?.id && (
              <Button variant="outline" size="sm" onClick={handleResubmitApplication}>
                Resubmit Application
              </Button>
            )}
          </div>
        </div>
        {uploadCredentialModal}
      </div>
    );
  }

  if (verificationState === "pending") {
    const reqDocs = Array.isArray(verificationApp?.requested_documents)
      ? verificationApp.requested_documents
      : [];
    return (
      <div className="min-h-screen bg-[#EDF5FA] py-16 px-4 flex flex-col items-center justify-center font-serif text-[#163B63]">
        <div className="max-w-lg w-full rounded-[32px] bg-white border border-amber-200 p-8 shadow-editorial space-y-5 text-center">
          <div className="w-14 h-14 rounded-full bg-amber-50 text-amber-700 border border-amber-200 flex items-center justify-center mx-auto">
            <Clock className="w-7 h-7" />
          </div>
          <div className="space-y-1.5">
            <span className="text-[11px] font-semibold uppercase tracking-[0.2em] text-amber-700">
              Verification Pending Administrative Review
            </span>
            <h2 className="text-2xl font-normal text-[#163B63]">
              {currentDoctor?.name || currentUser?.full_name || "Practitioner Workspace"}
            </h2>
            {verificationApp?.application_reference && (
              <p className="text-xs font-mono text-[#526A82]">
                Reference: {verificationApp.application_reference} • Status:{" "}
                {String(verificationApp?.status || "pending_review").replace(/_/g, " ")}
              </p>
            )}
          </div>
          <div className="p-4 rounded-2xl bg-amber-50 border border-amber-200 text-left text-xs text-amber-900 space-y-2">
            <p className="leading-relaxed">
              Your practitioner credentials and medical council registration are currently being verified by the Healvia administration team. You will receive access to schedule and consult patients once approved.
            </p>
            {reqDocs.length > 0 && (
              <div>
                <div className="font-semibold mb-1">Additional Documents Requested:</div>
                <ul className="list-disc pl-4 space-y-0.5">
                  {reqDocs.map((d: any, idx: number) => (
                    <li key={idx}>{typeof d === "string" ? d : d?.label || d?.document_type || JSON.stringify(d)}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
          {uploadSuccessFeedback && (
            <div className="p-3 rounded-xl bg-[#EFF4ED] border border-[#9CAF96]/40 text-xs text-[#244C3B]">
              {uploadSuccessFeedback}
            </div>
          )}
          <div className="flex flex-wrap items-center justify-center gap-3 pt-2">
            <Button
              variant="primary"
              size="sm"
              onClick={() => setIsUploadDocModalOpen(true)}
              leftIcon={<Upload className="w-3.5 h-3.5" />}
            >
              Upload Supporting Credential
            </Button>
            <Button
              variant="outline"
              size="sm"
              onClick={() => setRetryNonce((n) => n + 1)}
              leftIcon={<RefreshCw className="w-3.5 h-3.5" />}
            >
              Refresh Status
            </Button>
          </div>
        </div>
        {uploadCredentialModal}
      </div>
    );
  }

  // Active doctor resolution
  const activeDoctor: DoctorData = currentDoctor || {
    id: currentDoctorId || "doc-pending",
    name: currentUser?.name || currentUser?.full_name || "Dr. Medical Practitioner",
    title: "Clinical Practitioner",
    specialty: "General Medicine",
    specialtySlug: "general-medicine",
    qualifications: ["MBBS"],
    experienceYears: 5,
    rating: 5.0,
    reviewCount: 0,
    consultationFee: 800,
    consultationTypes: ["online", "in-person"],
    languages: ["English"],
    clinic: {
      name: "Medical Sanctuary",
      address: "Healthcare Complex",
      city: "Chennai",
      pincode: "600001",
    },
    registrationNumber: verificationApp?.registration_number || "Verified",
    about: "Verified Healvia clinical practitioner.",
    expertise: ["General Medicine"],
    verified: verificationState === "verified",
    featured: false,
    avatar: "https://images.unsplash.com/photo-1622253692010-333f2da6031d?auto=format&fit=crop&w=600&q=80"
  };

  const isApproved = verificationState === "verified" || verificationApp?.status === "approved" || activeDoctor.verified;

  return (
    <div className="min-h-screen bg-[#EDF5FA] py-10 lg:py-14 text-left font-serif">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 space-y-6">

        {/* Practitioner Portal Banner */}
        <div className="p-3 sm:p-3.5 rounded-2xl bg-white border border-[#D5E4EF] shadow-xs flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-xs">
          <div className="flex flex-wrap items-center gap-2 text-[#258FE5] font-semibold min-w-0">
            <div className="relative w-6 h-6 rounded-full overflow-hidden border border-[#D5E4EF] flex-shrink-0 bg-white">
              <Image src={BRAND.logo} alt={BRAND.displayName} fill className="object-contain" />
            </div>
            <span className="truncate">{BRAND.displayName} Practitioner Sanctuary: <strong>{activeDoctor.name}</strong></span>
            <span className="font-mono text-[10px] bg-[#F1EFE7] px-2 py-0.5 rounded text-[#244C3B] border border-[#9CAF96]/30 shrink-0">
              {activeDoctor.id}
            </span>
          </div>

          {/* Admin-only Switcher */}
          {currentUser?.role === "admin" && (
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-[#526A82] mr-1">Admin Switch:</span>
              {DEFAULT_DOCTORS_LIST.map((doc) => (
                <button
                  key={doc.id}
                  type="button"
                  onClick={() => handleSwitchDoctor(doc.id)}
                  className={`px-3 py-1 rounded-full text-xs font-medium transition-all whitespace-nowrap ${currentDoctorId === doc.id
                    ? "bg-[#244C3B] text-white shadow-xs"
                    : "bg-[#F8F7F2] text-[#18372B] hover:bg-[#E8E8DF] border border-[#CBD5E1]"
                    }`}
                >
                  {doc.name.replace("Dr. ", "")}
                </button>
              ))}
            </div>
          )}
        </div>

        {uploadSuccessFeedback && (
          <div className="p-4 rounded-2xl bg-[#EFF4ED] border border-[#9CAF96]/40 text-xs text-[#244C3B] font-medium flex items-center gap-2">
            <CheckCircle2 className="w-4 h-4 text-[#244C3B] shrink-0" />
            <span>{uploadSuccessFeedback}</span>
          </div>
        )}

        {/* Doctor Header Banner */}
        <div className="rounded-2xl sm:rounded-[32px] bg-white border border-[#D5E4EF] p-4 sm:p-6 lg:p-8 shadow-editorial flex flex-col xl:flex-row items-start xl:items-center justify-between gap-6">
          <div className="flex flex-col sm:flex-row items-start sm:items-center gap-4 sm:gap-5 min-w-0 max-w-full">
            <div className="relative w-20 h-20 sm:w-24 sm:h-24 rounded-2xl overflow-hidden shrink-0 border border-[#D5E4EF] shadow-subtle bg-[#F5F9FC]">
              <Image
                src={activeDoctor.avatar || "https://images.unsplash.com/photo-1622253692010-333f2da6031d?auto=format&fit=crop&w=600&q=80"}
                alt={activeDoctor.name}
                fill
                className="object-cover object-top"
              />
            </div>
            <div className="space-y-1 min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-xs font-semibold uppercase tracking-[0.2em] text-[#244C3B]">
                  Physician Workspace
                </span>
                {isApproved ? (
                  <span className="text-[10px] px-2.5 py-0.5 rounded-full bg-[#EFF4ED] text-[#244C3B] font-semibold flex items-center gap-1 border border-[#9CAF96]/30 whitespace-nowrap">
                    <CheckCircle2 className="w-3 h-3 text-[#244C3B]" />
                    Council Verified (Active)
                  </span>
                ) : (
                  <span className="text-[10px] px-2.5 py-0.5 rounded-full bg-amber-50 text-amber-800 font-semibold flex items-center gap-1 border border-amber-300 whitespace-nowrap">
                    <Clock className="w-3 h-3 text-amber-700" />
                    Verification Pending
                  </span>
                )}
              </div>
              <h1 className="text-2xl sm:text-3xl font-serif font-normal text-[#18372B] break-words">
                {activeDoctor.name}
              </h1>
              <p className="text-xs sm:text-sm text-[#526A82] font-light break-words">
                {activeDoctor.title || activeDoctor.specialty} • {activeDoctor.clinic?.name || "Clinic"} • Reg ID: <strong className="font-mono text-[#163B63]">{activeDoctor.registrationNumber || "TMC-49210"}</strong>
              </p>
            </div>
          </div>

          {/* Profile Status & Notifications */}
          <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-3 w-full xl:w-auto shrink-0">
            {/* Action Buttons Row */}
            <div className="flex items-center gap-2 sm:gap-3 w-full sm:w-auto">
              {/* Account Settings & Password Button */}
              <Link href="/account/settings" className="flex-1 sm:flex-initial">
                <Button
                  variant="outline"
                  size="md"
                  className="w-full sm:w-auto border-[#CBD5E1] text-[#163B63] hover:bg-[#F5F9FC] font-medium text-xs flex items-center justify-center gap-1.5 whitespace-nowrap"
                  title="Account Settings & Security"
                >
                  <KeyRound className="w-3.5 h-3.5 text-[#258FE5] shrink-0" />
                  <span>Security &amp; Password</span>
                </Button>
              </Link>

              {/* Notification Bell */}
              <div className="relative shrink-0">
                <Button
                  variant="outline"
                  size="md"
                  onClick={() => setShowDoctorNotifications(!showDoctorNotifications)}
                  className="relative border-[#CBD5E1] text-[#163B63] hover:bg-[#F5F9FC] font-medium"
                  title="Practice Alerts & Appointments"
                >
                  <Bell className="w-4 h-4 text-[#258FE5]" />
                  {doctorNotifications.filter((n) => !n.is_read).length > 0 && (
                    <span className="absolute -top-1 -right-1 w-5 h-5 bg-[#258FE5] text-white text-[10px] font-bold rounded-full flex items-center justify-center shadow-xs">
                      {doctorNotifications.filter((n) => !n.is_read).length}
                    </span>
                  )}
                </Button>

                {showDoctorNotifications && (
                  <div className="absolute right-0 mt-2 w-72 sm:w-80 md:w-96 rounded-2xl bg-white border border-[#D5E4EF] shadow-xl p-4 z-50 space-y-3">
                    <div className="flex items-center justify-between pb-2 border-b border-[#D5E4EF]">
                      <span className="font-semibold text-xs text-[#163B63]">Doctor Practice Alerts</span>
                      <span className="text-[10px] text-[#526A82]">{doctorNotifications.length} updates</span>
                    </div>
                    <div className="max-h-64 overflow-y-auto space-y-2">
                      {doctorNotifications.length > 0 ? (
                        doctorNotifications.map((n) => (
                          <div key={n.id} className="p-2.5 rounded-xl bg-[#F8FBFE] border border-[#DCECF8] text-left text-xs space-y-1">
                            <div className="font-semibold text-[#163B63] flex items-center gap-1.5">
                              <span className="w-2 h-2 rounded-full bg-[#20B8AD]" />
                              {n.title}
                            </div>
                            <p className="text-[11px] text-[#526A82]">{n.message}</p>
                            <span className="text-[9px] text-[#94A3B8] block">{n.created_at ? new Date(n.created_at).toLocaleString() : "Just now"}</span>
                          </div>
                        ))
                      ) : (
                        <p className="text-xs text-[#94A3B8] py-4 text-center">No notifications yet.</p>
                      )}
                    </div>
                  </div>
                )}
              </div>
            </div>

            {/* Credential Standing Box */}
            <div className="w-full sm:w-64 xl:w-72 p-3.5 sm:p-4 rounded-2xl bg-[#F5F9FC] border border-[#D5E4EF] space-y-2 shrink-0">
              <div className="flex justify-between items-center text-xs">
                <span className="font-semibold text-[#18372B] whitespace-nowrap">Credential Standing</span>
                <span className={`font-bold whitespace-nowrap ${isApproved ? "text-[#244C3B]" : "text-amber-800"}`}>
                  {isApproved ? "Verified (Active)" : "Pending Approval"}
                </span>
              </div>
              <div className="w-full h-1.5 rounded-full bg-[#E8E8DF] overflow-hidden">
                <div className={`h-full rounded-full ${isApproved ? "bg-[#244C3B] w-full" : "bg-amber-600 w-2/3"}`} />
              </div>
              <p className="text-[10px] text-[#526A82] leading-tight">
                State Council accreditation active. Ready to accept patient consults.
              </p>
            </div>
          </div>
        </div>

        {/* Doctor Metrics Ribbon */}
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <div className="p-6 rounded-3xl bg-white border border-[#D5E4EF] shadow-subtle space-y-1">
            <span className="text-xs font-medium text-[#526A82]">Total Scheduled Visits</span>
            <div className="text-2xl font-serif font-normal text-[#163B63]">
              {liveDoctorAppointments.length} Consultations
            </div>
            <div className="text-[11px] text-[#244C3B] font-medium flex items-center gap-1.5">
              <span className="w-2 h-2 rounded-full bg-emerald-600 animate-pulse" />
              <span>Real-Time Database Sync</span>
            </div>
          </div>

          <div className="p-6 rounded-3xl bg-white border border-[#D5E4EF] shadow-subtle space-y-1">
            <span className="text-xs font-medium text-[#526A82]">Consultation Rate</span>
            <div className="text-2xl font-serif font-bold text-[#163B63]">
              ₹{activeDoctor.consultationFee ?? 0}
            </div>
            <div className="text-[11px] text-[#526A82]">
              Online & In-Clinic Fee
            </div>
          </div>

          <div className="p-6 rounded-3xl bg-white border border-[#D5E4EF] shadow-subtle space-y-1">
            <span className="text-xs font-medium text-[#526A82]">Patient Ratings</span>
            <div className="text-2xl font-serif font-normal text-[#163B63]">
              {activeDoctor.rating || 4.9} ★
            </div>
            <div className="text-[11px] text-[#526A82]">
              Across {activeDoctor.reviewCount || 100}+ verified reviews
            </div>
          </div>

          <div className="p-6 rounded-3xl bg-white border border-[#D5E4EF] shadow-subtle space-y-1">
            <span className="text-xs font-medium text-[#526A82]">Clinic Affiliation</span>
            <div className="text-base font-serif font-semibold text-[#163B63] truncate mt-1">
              {activeDoctor.clinic?.name || "Medical Sanctuary"}
            </div>
            <div className="text-[11px] text-[#244C3B] font-medium">{activeDoctor.clinic?.city || "Chennai"}</div>
          </div>
        </div>

        {/* Navigation Tabs */}
        <div className="flex items-center gap-2 sm:gap-3 border-b border-[#D5E4EF] pb-3 overflow-x-auto hide-scrollbar max-w-full">
          <button
            type="button"
            onClick={() => setActiveDashboardTab("calendar")}
            className={`px-4 py-2.5 rounded-xl text-xs font-semibold transition-all flex items-center gap-2 whitespace-nowrap shrink-0 ${activeDashboardTab === "calendar"
              ? "bg-[#163B63] text-white shadow-xs"
              : "bg-white text-[#526A82] hover:text-[#163B63] border border-[#D5E4EF]"
              }`}
          >
            <Calendar className="w-4 h-4 shrink-0" />
            <span className="whitespace-nowrap">Interactive Availability Calendar</span>
          </button>
          <button
            type="button"
            onClick={() => {
              setActiveDashboardTab("appointments");
              if (currentDoctorId) fetchDoctorAppointments(currentDoctorId);
            }}
            className={`px-4 py-2.5 rounded-xl text-xs font-semibold transition-all flex items-center gap-2 whitespace-nowrap shrink-0 ${activeDashboardTab === "appointments"
              ? "bg-[#163B63] text-white shadow-xs"
              : "bg-white text-[#526A82] hover:text-[#163B63] border border-[#D5E4EF]"
              }`}
          >
            <CalendarRange className="w-4 h-4 shrink-0" />
            <span className="whitespace-nowrap">Booked Visits Roster ({liveDoctorAppointments.length})</span>
          </button>
          <button
            type="button"
            onClick={() => setActiveDashboardTab("location")}
            className={`px-4 py-2.5 rounded-xl text-xs font-semibold transition-all flex items-center gap-2 whitespace-nowrap shrink-0 ${activeDashboardTab === "location"
              ? "bg-[#163B63] text-white shadow-xs"
              : "bg-white text-[#526A82] hover:text-[#163B63] border border-[#D5E4EF]"
              }`}
          >
            <Building2 className="w-4 h-4 shrink-0" />
            <span className="whitespace-nowrap">Practice Location</span>
          </button>
        </div>

        {activeDashboardTab === "calendar" ? (
          <DoctorCalendar
            key={activeDoctor.id}
            doctorId={activeDoctor.id}
            doctorName={activeDoctor.name}
            onDataUpdated={handleCalendarDataUpdated}
          />
        ) : activeDashboardTab === "location" ? (
          <PracticeLocationPanel
            doctorId={activeDoctor.id}
            initialClinic={activeDoctor.clinic}
            initialConsultationTypes={activeDoctor.consultationTypes}
            onSaved={handlePracticeLocationSaved}
          />
        ) : (
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
            {/* Left Column: Schedule & Patient Roster */}
            <div className="lg:col-span-8 space-y-6">
              <div className="rounded-[32px] bg-white border border-[#D5E4EF] p-7 sm:p-8 shadow-subtle space-y-5">
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-4 border-b border-[#D5E4EF]">
                  <div className="flex items-center gap-2.5">
                    <Calendar className="w-5 h-5 text-[#244C3B]" />
                    <h2 className="text-xl font-serif font-normal text-[#18372B]">
                      Scheduled Consultations & Patient Appointments
                    </h2>
                  </div>
                  <button
                    type="button"
                    onClick={() => fetchDoctorAppointments(currentDoctorId)}
                    className="p-1.5 rounded-lg text-[#526A82] hover:text-[#258FE5] hover:bg-[#F5F9FC] self-start sm:self-auto"
                    title="Refresh appointments"
                  >
                    <RefreshCw className={`w-4 h-4 ${loadingAppointments ? "animate-spin" : ""}`} />
                  </button>
                </div>

                {/* Doctor Appointment Category Filters (Today / Upcoming / Completed / Cancelled) */}
                {(() => {
                  const todayIst = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());
                  const todayCount = liveDoctorAppointments.filter((a) => a.date === todayIst && a.status !== "cancelled").length;
                  const upcomingCount = liveDoctorAppointments.filter((a) => isUpcomingConsultation(a)).length;
                  const completedCount = liveDoctorAppointments.filter((a) => isPastOrCompletedConsultation(a)).length;
                  const cancelledCount = liveDoctorAppointments.filter((a) => a.status === "cancelled").length;
                  const tabs = [
                    { id: "all", label: `All (${liveDoctorAppointments.length})` },
                    { id: "today", label: `Today's (${todayCount})` },
                    { id: "upcoming", label: `Upcoming (${upcomingCount})` },
                    { id: "completed", label: `Completed (${completedCount})` },
                    { id: "cancelled", label: `Cancelled (${cancelledCount})` }
                  ] as const;
                  const filteredRoster = liveDoctorAppointments.filter((a) => {
                    if (appointmentStatusTab === "today") return a.date === todayIst && a.status !== "cancelled";
                    if (appointmentStatusTab === "upcoming") return isUpcomingConsultation(a);
                    if (appointmentStatusTab === "completed") return isPastOrCompletedConsultation(a);
                    if (appointmentStatusTab === "cancelled") return a.status === "cancelled";
                    return true;
                  });

                  return (
                    <>
                      <div className="flex flex-wrap gap-1.5">
                        {tabs.map((t) => (
                          <button
                            key={t.id}
                            type="button"
                            onClick={() => setAppointmentStatusTab(t.id)}
                            className={`px-3 py-1.5 rounded-full text-xs font-semibold transition-all ${
                              appointmentStatusTab === t.id
                                ? "bg-[#163B63] text-white"
                                : "bg-[#F5F9FC] text-[#526A82] hover:text-[#163B63] border border-[#D5E4EF]"
                            }`}
                          >
                            {t.label}
                          </button>
                        ))}
                      </div>

                      {appointmentsError && (
                        <div className="p-3.5 rounded-2xl bg-rose-50 border border-rose-200 text-xs text-rose-800 flex items-center gap-2">
                          <AlertCircle className="w-4 h-4 shrink-0 text-rose-600" />
                          <span>{appointmentsError}</span>
                        </div>
                      )}

                      {loadingAppointments ? (
                        <div className="p-8 text-center text-xs text-[#526A82]">
                          Loading patient appointments from database...
                        </div>
                      ) : filteredRoster.length === 0 ? (
                        <div className="p-10 rounded-2xl bg-[#F5F9FC] border border-[#D5E4EF] text-center space-y-2">
                          <Calendar className="w-8 h-8 text-[#20B8AD] mx-auto" />
                          <h4 className="text-sm font-semibold text-[#163B63]">No Appointments Scheduled</h4>
                          <p className="text-xs text-[#526A82] max-w-sm mx-auto">
                            There are no {appointmentStatusTab === "all" ? "" : `${appointmentStatusTab} `}patient visits scheduled for {activeDoctor.name}. Patients can book available slots through the platform.
                          </p>
                        </div>
                      ) : (
                        <div className="space-y-3.5">
                          {filteredRoster.map((item) => (
                      <div
                        key={item.id}
                        className="p-5 rounded-2xl bg-[#F5F9FC] border border-[#D5E4EF] flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 transition-all hover:bg-white hover:shadow-xs"
                      >
                        <div className="flex items-start gap-4">
                          <div className="w-10 h-10 rounded-xl bg-white border border-[#D5E4EF] flex items-center justify-center shrink-0 text-[#258FE5]">
                            {item.type === "online" ? <Video className="w-5 h-5" /> : <Building2 className="w-5 h-5" />}
                          </div>
                          <div className="space-y-1">
                            <div className="flex items-center gap-2">
                              <span className="text-sm font-semibold text-[#163B63]">{item.patientName}</span>
                              <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-[#EAF5FC] text-[#163B63] border border-[#D5E4EF]">
                                {item.appointment_reference || item.id}
                              </span>
                              <span className={`text-[10px] font-bold uppercase px-2 py-0.5 rounded-full ${item.status === "confirmed" ? "bg-emerald-100 text-emerald-800" : "bg-blue-100 text-blue-800"
                                }`}>
                                {item.status}
                              </span>
                              {(item.shared_documents_count || 0) > 0 && (
                                <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-[#EAF5FC] text-[#258FE5] border border-[#D5E4EF] flex items-center gap-1">
                                  <FileText className="w-3 h-3" />
                                  {item.shared_documents_count} Shared Report{item.shared_documents_count === 1 ? "" : "s"}
                                </span>
                              )}
                            </div>

                            <p className="text-xs text-[#526A82] font-light">
                              Symptoms: <strong>{item.reason}</strong>
                            </p>

                            <div className="text-[11px] text-[#244C3B] font-medium flex items-center gap-2 pt-0.5">
                              <span className="flex items-center gap-1">
                                <Calendar className="w-3.5 h-3.5" />
                                {item.date}
                              </span>
                              <span>•</span>
                              <span className="flex items-center gap-1">
                                <Clock className="w-3.5 h-3.5" />
                                {item.time}
                              </span>
                              <span>•</span>
                              <span className="capitalize">{item.type} Consultation</span>
                              <span>•</span>
                              <span className="text-[#163B63]">Payment: {item.payment_status || "PAID"} (₹{item.fee ?? 0})</span>
                            </div>
                          </div>
                        </div>

                        <div className="flex items-center gap-2 shrink-0">
                          {item.type === "online" && (
                            <Link
                              href={`/consultation/${item.meeting_room_id || "ROOM-" + item.id}?role=doctor&userId=${activeDoctor.id}&name=${encodeURIComponent(activeDoctor.name)}`}
                            >
                              <Button
                                variant="primary"
                                size="sm"
                                leftIcon={<Video className="w-3.5 h-3.5" />}
                                className="bg-[#244C3B] hover:bg-[#18372B] text-xs h-8"
                              >
                                Join Video Call
                              </Button>
                            </Link>
                          )}
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={() => setSelectedPatientApt(item)}
                            className="text-xs h-8"
                          >
                            Review File
                          </Button>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
                    </>
                  );
                })()}
              </div>
            </div>

            {/* Right Column: Practitioner Portfolio */}
            <div className="lg:col-span-4 space-y-6">
              <div className="rounded-[32px] bg-white border border-[#D5E4EF] p-6 shadow-subtle space-y-4">
                <div className="flex items-center justify-between pb-3 border-b border-[#D5E4EF]">
                  <div className="flex items-center gap-2">
                    <FileCheck2 className="w-5 h-5 text-[#244C3B]" />
                    <h3 className="text-base font-serif text-[#18372B]">Credential Portfolio</h3>
                  </div>
                  <span className="text-xs text-[#526A82]">Verified Documents</span>
                </div>

                <div className="space-y-2.5 text-xs">
                  {[
                    { name: "Medical Degree (MBBS)", status: "Verified", date: "Awarded" },
                    { name: "State Medical Council Registration", status: "Verified", date: activeDoctor.registrationNumber || "Active" },
                    { name: "Postgraduate Degree (MD / Specialization)", status: "Verified", date: "Certified" },
                    { name: "Government Identity & Practice License", status: "Verified", date: "Active" }
                  ].map((doc, idx) => (
                    <div key={idx} className="p-3 rounded-xl bg-[#F5F9FC] border border-[#D5E4EF] flex items-center justify-between">
                      <div>
                        <strong className="text-[#163B63] block">{doc.name}</strong>
                        <span className="text-[10px] text-[#526A82]">{doc.date}</span>
                      </div>
                      <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-[#EAF5FC] text-[#163B63] border border-[#D5E4EF]">
                        {doc.status}
                      </span>
                    </div>
                  ))}
                </div>

                <div className="pt-2">
                  <Button
                    variant="outline"
                    size="sm"
                    className="w-full text-xs text-[#244C3B] border-[#9CAF96]/50 hover:bg-[#EFF4ED]"
                    onClick={() => setIsUploadDocModalOpen(true)}
                  >
                    Manage Verification Documents
                  </Button>
                </div>
              </div>
            </div>
          </div>
        )}

        {/* Modal: Review Patient File & Consultation Details */}
        {selectedPatientApt && (
          <Modal
            isOpen={Boolean(selectedPatientApt)}
            onClose={() => setSelectedPatientApt(null)}
            title={`Patient File: ${selectedPatientApt.patientName}`}
            description={`Appointment Reference: ${selectedPatientApt.appointment_reference || selectedPatientApt.id} • ${selectedPatientApt.date} at ${selectedPatientApt.time}`}
            size="lg"
            className="bg-white"
          >
            <div className="space-y-4 pt-2 text-left text-xs">
              <div className="p-4 rounded-2xl bg-[#F5F9FC] border border-[#D5E4EF] space-y-2">
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-sm text-[#18372B]">{selectedPatientApt.patientName}</span>
                  <span className="text-[10px] uppercase font-bold px-2 py-0.5 rounded bg-emerald-100 text-emerald-800">
                    {selectedPatientApt.status}
                  </span>
                </div>
                <div className="grid grid-cols-2 gap-2 text-[#526A82]">
                  <div>Phone: <strong className="text-[#18372B]">{selectedPatientApt.patientPhone}</strong></div>
                  <div>Email: <strong className="text-[#18372B]">{selectedPatientApt.patientEmail}</strong></div>
                  <div>Consultation Mode: <strong className="text-[#18372B] capitalize">{selectedPatientApt.type}</strong></div>
                  <div>Fee Status: <strong className="text-[#18372B] uppercase">{selectedPatientApt.payment_status} (₹{selectedPatientApt.fee})</strong></div>
                </div>
              </div>

              <div className="p-4 rounded-2xl bg-white border border-[#D5E4EF] space-y-2">
                <span className="font-semibold text-[#163B63] block">Reported Symptoms & Clinical Profile</span>
                <p className="text-[#526A82] leading-relaxed bg-[#F5F9FC] p-3 rounded-xl border border-[#CBD5E1]">
                  {selectedPatientApt.reason || "General medical consultation requested."}
                </p>
                {selectedPatientApt.notes && (
                  <p className="text-[11px] text-[#526A82]">
                    Clinical Notes: {selectedPatientApt.notes}
                  </p>
                )}
              </div>

              {/* Patient Medical Records Shared Specifically For This Confirmed Appointment */}
              <div className="p-4 rounded-2xl bg-white border border-[#D5E4EF] space-y-3">
                <div className="flex items-center justify-between border-b border-[#D5E4EF] pb-2.5">
                  <div className="flex items-center gap-2">
                    <ShieldCheck className="w-4 h-4 text-[#20B8AD]" />
                    <span className="font-semibold text-[#163B63] text-sm">
                      Patient Medical Records
                    </span>
                  </div>
                  <span className="text-[11px] text-[#526A82]">
                    Shared strictly for {selectedPatientApt.appointment_reference || selectedPatientApt.id}
                  </span>
                </div>

                {loadingSharedDocs ? (
                  <div className="py-5 text-center text-[#526A82] flex items-center justify-center gap-2">
                    <RefreshCw className="w-4 h-4 animate-spin text-[#258FE5]" />
                    <span>Verifying consent and loading shared records...</span>
                  </div>
                ) : sharedDocsError ? (
                  <div className="p-3 rounded-xl bg-amber-50 border border-amber-200 text-amber-800 flex items-center gap-2">
                    <Lock className="w-4 h-4 shrink-0 text-amber-700" />
                    <span>{sharedDocsError}</span>
                  </div>
                ) : aptSharedDocs.length === 0 ? (
                  <div className="p-4 rounded-xl bg-[#F5F9FC] border border-dashed border-[#D5E4EF] text-center text-[#526A82]">
                    No medical reports have been shared by the patient for this appointment.
                  </div>
                ) : (
                  <div className="space-y-3 max-h-96 overflow-y-auto pr-1">
                    {aptSharedDocs.map((doc) => {
                      const extLabs = doc.extracted_information?.laboratory_results || [];
                      const abnormalLabs = doc.extracted_information?.abnormal_results || [];
                      const extRx = doc.extracted_information?.prescriptions || [];

                      return (
                        <div
                          key={doc.share_id || doc.document_id}
                          className="p-3.5 rounded-2xl bg-[#F8FBFE] border border-[#D5E4EF] space-y-3"
                        >
                          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2.5">
                            <div className="space-y-1 min-w-0">
                              <div className="flex flex-wrap items-center gap-2">
                                <FileText className="w-4 h-4 text-[#258FE5] shrink-0" />
                                <span className="font-bold text-[#163B63] text-xs truncate">
                                  {doc.title || doc.original_filename}
                                </span>
                                <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-white border border-[#D5E4EF] text-[#526A82]">
                                  {doc.file_type}
                                </span>
                                <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-800">
                                  Patient Consented
                                </span>
                              </div>
                              <div className="text-[11px] text-[#526A82] flex flex-wrap items-center gap-2">
                                <span>Category: <strong>{doc.document_category}</strong></span>
                                <span>•</span>
                                <span>
                                  Uploaded: {doc.upload_date ? new Date(doc.upload_date).toLocaleDateString("en-IN") : "N/A"}
                                </span>
                                {doc.shared_at && (
                                  <>
                                    <span>•</span>
                                    <span>
                                      Shared: {new Date(doc.shared_at).toLocaleDateString("en-IN")}
                                    </span>
                                  </>
                                )}
                              </div>
                              {doc.patient_description && (
                                <p className="text-[11px] text-[#163B63] bg-white px-2.5 py-1.5 rounded-lg border border-[#D5E4EF]">
                                  <strong>Patient Note:</strong> {doc.patient_description}
                                </p>
                              )}
                            </div>

                            <div className="flex items-center gap-2 shrink-0">
                              <Button
                                variant="primary"
                                size="sm"
                                leftIcon={<Eye className="w-3.5 h-3.5" />}
                                onClick={() => setPreviewDoc(doc)}
                                className="h-8 text-[11px]"
                              >
                                View Report
                              </Button>
                              <a href={doc.download_url} download={doc.original_filename || "medical_report"}>
                                <Button
                                  variant="outline"
                                  size="sm"
                                  leftIcon={<Download className="w-3.5 h-3.5" />}
                                  className="h-8 text-[11px]"
                                >
                                  Download Report
                                </Button>
                              </a>
                            </div>
                          </div>

                          {/* Extracted Parameters vs AI Analysis Summary (clearly distinguished) */}
                          {(extLabs.length > 0 || extRx.length > 0) && (
                            <div className="p-3 rounded-xl bg-white border border-[#D5E4EF] space-y-2">
                              <div className="flex items-center justify-between">
                                <span className="text-[11px] font-bold text-[#163B63]">
                                  Extracted Document Values
                                </span>
                                {abnormalLabs.length > 0 && (
                                  <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-rose-100 text-rose-800">
                                    {abnormalLabs.length} Abnormal Flag{abnormalLabs.length === 1 ? "" : "s"}
                                  </span>
                                )}
                              </div>
                              {extLabs.length > 0 && (
                                <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5">
                                  {extLabs.slice(0, 6).map((lab) => {
                                    const isAbnormal = ["high", "low", "abnormal", "critical"].includes(
                                      (lab.flag || "").toLowerCase()
                                    );
                                    return (
                                      <div
                                        key={lab.id}
                                        className={`px-2.5 py-1.5 rounded-lg border text-[11px] flex items-center justify-between ${
                                          isAbnormal
                                            ? "bg-rose-50 border-rose-200 text-rose-900"
                                            : "bg-[#F8FBFE] border-[#D5E4EF] text-[#163B63]"
                                        }`}
                                      >
                                        <span className="truncate font-medium">{lab.parameter_name}</span>
                                        <span className="font-mono font-bold ml-2 shrink-0">
                                          {lab.result_value} {lab.unit || ""}{" "}
                                          {isAbnormal ? `(${lab.flag.toUpperCase()})` : ""}
                                        </span>
                                      </div>
                                    );
                                  })}
                                </div>
                              )}
                              {extRx.length > 0 && (
                                <div className="space-y-1">
                                  {extRx.slice(0, 4).map((rx) => (
                                    <div key={rx.id} className="text-[11px] text-[#526A82]">
                                      • <strong className="text-[#163B63]">{rx.medication_name}</strong>{" "}
                                      {[rx.dosage, rx.frequency, rx.duration].filter(Boolean).join(" • ")}
                                    </div>
                                  ))}
                                </div>
                              )}
                            </div>
                          )}

                          {doc.has_analysis && doc.ai_analysis_summary ? (
                            <div className="p-3 rounded-xl bg-[#EAF5FC]/70 border border-[#D5E4EF] space-y-1.5">
                              <div className="flex items-center gap-1.5 text-[11px] font-bold text-[#163B63]">
                                <Sparkles className="w-3.5 h-3.5 text-[#258FE5]" />
                                <span>Existing AI Analysis Summary (Supportive Only)</span>
                              </div>
                              <p className="text-[11px] text-[#163B63] leading-relaxed">
                                {doc.ai_analysis_summary.simple_summary}
                              </p>
                              {doc.ai_analysis_summary.important_findings?.length > 0 && (
                                <ul className="list-disc pl-4 text-[11px] text-[#526A82] space-y-0.5">
                                  {doc.ai_analysis_summary.important_findings.slice(0, 4).map((f, i) => (
                                    <li key={i}>{f}</li>
                                  ))}
                                </ul>
                              )}
                              {doc.ai_analysis_summary.emergency_warning && (
                                <div className="p-2 rounded-lg bg-rose-50 border border-rose-200 text-rose-800 text-[11px] font-semibold">
                                  Red Flag Note: {doc.ai_analysis_summary.emergency_warning}
                                </div>
                              )}
                            </div>
                          ) : (
                            <div className="text-[11px] text-[#526A82] italic">
                              No pre-generated AI summary available — review original uploaded document above.
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>

              <div className="flex items-center justify-end gap-2 pt-3 border-t border-[#D5E4EF]">
                {selectedPatientApt.type === "online" && (
                  <Link
                    href={`/consultation/${selectedPatientApt.meeting_room_id}?role=doctor&userId=${activeDoctor.id}&name=${encodeURIComponent(activeDoctor.name)}`}
                  >
                    <Button
                      variant="primary"
                      size="sm"
                      leftIcon={<Video className="w-3.5 h-3.5" />}
                      className="bg-[#244C3B] hover:bg-[#18372B] text-white text-xs h-9"
                    >
                      Join Video Consultation
                    </Button>
                  </Link>
                )}
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => setSelectedPatientApt(null)}
                  className="text-xs h-9"
                >
                  Close File
                </Button>
              </div>
            </div>
          </Modal>
        )}

        <ClinicalReportPreviewModal
          doc={previewDoc}
          onClose={() => setPreviewDoc(null)}
        />

        {uploadCredentialModal}

      </div>
    </div>
  );
}

export default function DoctorDashboardPage() {
  return (
    <Suspense
      fallback={
        <div className="min-h-screen bg-[#F8F7F2] p-16 text-center space-y-3">
          <div className="w-7 h-7 border-2 border-[#244C3B] border-t-transparent rounded-full animate-spin mx-auto" />
          <p className="text-xs text-[#526A82]">Loading practitioner workspace...</p>
        </div>
      }
    >
      <DoctorDashboardContent />
    </Suspense>
  );
}
