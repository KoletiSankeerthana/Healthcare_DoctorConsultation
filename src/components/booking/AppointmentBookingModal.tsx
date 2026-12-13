"use client";

import React, { useState, useEffect, useRef, useCallback } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Doctor } from "@/types";
import { formatINR } from "@/lib/utils";
import { Button } from "@/components/ui/Button";
import { Modal } from "@/components/ui/Modal";
import { openCashfreeCheckout } from "@/lib/cashfree";
import { useAuth } from "@/contexts/AuthContext";
import {
  ShareReportsSelector,
  DEFAULT_SHARE_CONSENT_TEXT
} from "@/components/medical-records/ShareReportsSelector";
import {
  Calendar as CalendarIcon,
  Clock,
  Video,
  Building2,
  CheckCircle2,
  CreditCard,
  Lock,
  Loader2,
  AlertCircle,
  FileText,
  User,
  Phone,
  Mail,
  ChevronRight,
  ShieldCheck,
  Check,
  CalendarCheck,
  RefreshCw,
  Sparkles
} from "lucide-react";

interface SlotItem {
  start_time: string;
  end_time: string;
  start_time_12h: string;
  end_time_12h: string;
  display_time: string;
  duration_minutes: number;
  available: boolean;
  consultation_modes: string[];
  fee: number;
}

interface AppointmentBookingModalProps {
  doctor: Doctor;
  isOpen: boolean;
  onClose: () => void;
  onBookingSuccess?: (appointment: any) => void;
}

export const AppointmentBookingModal: React.FC<AppointmentBookingModalProps> = ({
  doctor,
  isOpen,
  onClose,
  onBookingSuccess
}) => {
  const router = useRouter();
  const { user } = useAuth();

  // Step 1: Mode -> Step 2: Date & Slot -> Step 3: Patient Details -> Step 4: Summary & Payment -> Step 5: Confirmed
  const [step, setStep] = useState<"mode" | "slot" | "details" | "payment" | "confirmed">("mode");

  const [consultType, setConsultType] = useState<"online" | "in-person">(
    doctor.consultationTypes.includes("online") ? "online" : "in-person"
  );

  // Date selection (defaults to today in local calendar)
  const [selectedDate, setSelectedDate] = useState<string>(() => {
    const now = new Date();
    try {
      const istFormatter = new Intl.DateTimeFormat("en-US", {
        timeZone: "Asia/Kolkata",
        hour: "numeric",
        hour12: false
      });
      const hour = parseInt(istFormatter.format(now), 10);
      // If past 8 PM (20:00), today's slots are over; auto-select tomorrow for instant availability
      if (hour >= 20) {
        const tomorrow = new Date(now.getTime() + 24 * 60 * 60 * 1000);
        return tomorrow.toISOString().split("T")[0];
      }
    } catch (e) {}
    return now.toISOString().split("T")[0];
  });

  // Dynamic slot engine state - 3 distinct operational states: LOADING | AVAILABLE | NO_AVAILABILITY | ERROR
  const [availabilityState, setAvailabilityState] = useState<"LOADING" | "AVAILABLE" | "NO_AVAILABILITY" | "ERROR">("LOADING");
  const [availabilityErrorMessage, setAvailabilityErrorMessage] = useState<string | null>(null);
  const [availableSlots, setAvailableSlots] = useState<SlotItem[]>([]);
  const [selectedSlot, setSelectedSlot] = useState<SlotItem | null>(null);
  const [slotHoldId, setSlotHoldId] = useState<string | null>(null);
  const [configuredDates, setConfiguredDates] = useState<{ date: string; available_slots_count: number }[]>([]);
  const [loadingDates, setLoadingDates] = useState<boolean>(false);
  const activeRequestIdRef = useRef<number>(0);

  // Patient Info (initialized strictly from authenticated user session)
  const [patientName, setPatientName] = useState(user?.full_name || "");
  const [patientEmail, setPatientEmail] = useState(user?.email || "");
  const [patientPhone, setPatientPhone] = useState(user?.phone || "");
  const [symptoms, setSymptoms] = useState("");
  const [notes, setNotes] = useState("");

  // Sync patient info if user auth finishes loading after modal mounted
  useEffect(() => {
    if (user) {
      if (user.full_name) setPatientName(user.full_name);
      if (user.email) setPatientEmail(user.email);
      if (user.phone) setPatientPhone(user.phone);
    }
  }, [user]);

  // Payment method
  const [paymentMethod, setPaymentMethod] = useState<"all" | "upi" | "cc" | "dc" | "nb">("all");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [bookingError, setBookingError] = useState<string | null>(null);
  const [confirmedApt, setConfirmedApt] = useState<any>(null);
  const [confirmedPayment, setConfirmedPayment] = useState<any | null>(null);
  const [paymentMode, setPaymentMode] = useState<"mock" | "cashfree">("cashfree");
  const [cashfreeEnv, setCashfreeEnv] = useState<"production" | "sandbox" | null>(null);
  const [mockOrderPending, setMockOrderPending] = useState<{
    orderData: any;
    bookingPayload: any;
    headers: Record<string, string>;
  } | null>(null);
  const [sharedDocIds, setSharedDocIds] = useState<string[]>([]);
  const [shareConsentChecked, setShareConsentChecked] = useState<boolean>(false);
  const [shareNotes, setShareNotes] = useState<string>("");
  const [postBookingShareSaving, setPostBookingShareSaving] = useState<boolean>(false);
  const [postBookingSharedCount, setPostBookingSharedCount] = useState<number>(0);

  // Load active payment mode from server configuration
  useEffect(() => {
    fetch("/api/payments/mode", { cache: "no-store" })
      .then((res) => res.json())
      .then((data) => {
        if (data?.payment_mode) setPaymentMode(data.payment_mode);
        if (data?.cashfree_env === "production" || data?.cashfree_env === "sandbox") {
          setCashfreeEnv(data.cashfree_env);
        }
        if (data?.environment_mismatch) {
          setBookingError(
            "Cashfree environment mismatch between frontend and backend services. Please restart the backend server to match .env."
          );
        }
      })
      .catch(() => {});
  }, []);

  // Load available slots dynamically with race condition protection & explicit state transitions
  const fetchSlots = useCallback(async (targetDate: string, mode: string) => {
    const currentRequestId = ++activeRequestIdRef.current;
    setAvailabilityState("LOADING");
    setAvailabilityErrorMessage(null);
    setBookingError(null);

    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 15000);

    try {
      const res = await fetch(
        `/api/doctors/${encodeURIComponent(doctor.id)}/availability?date=${encodeURIComponent(targetDate)}&mode=${encodeURIComponent(mode)}`,
        { signal: controller.signal, cache: "no-store" }
      );
      clearTimeout(timeoutId);

      // Ignore stale response if user selected another date in the meantime
      if (currentRequestId !== activeRequestIdRef.current) return;

      if (res.ok) {
        const data = await res.json();
        const slots: SlotItem[] = data.slots || [];
        if (slots.length > 0) {
          setAvailableSlots(slots);
          setSelectedSlot(slots[0]);
          setAvailabilityState("AVAILABLE");
        } else {
          setAvailableSlots([]);
          setSelectedSlot(null);
          setAvailabilityState("NO_AVAILABILITY");
          if (data.reason) {
            setAvailabilityErrorMessage(data.reason);
          }
        }
      } else if (res.status >= 500) {
        const errData = await res.json().catch(() => ({}));
        setAvailableSlots([]);
        setSelectedSlot(null);
        setAvailabilityErrorMessage(errData.reason || errData.error || `Availability service returned HTTP ${res.status}. Please retry.`);
        setAvailabilityState("ERROR");
      } else {
        setAvailableSlots([]);
        setSelectedSlot(null);
        setAvailabilityState("NO_AVAILABILITY");
      }
    } catch (err: any) {
      clearTimeout(timeoutId);
      if (currentRequestId !== activeRequestIdRef.current) return;

      setAvailableSlots([]);
      setSelectedSlot(null);
      setAvailabilityErrorMessage(
        err?.name === "AbortError"
          ? "Server took too long to respond while checking slots. Please click Retry."
          : err?.message || "Network delay checking doctor availability. Please click Retry."
      );
      setAvailabilityState("ERROR");
    }
  }, [doctor.id]);

  useEffect(() => {
    if (!isOpen || !doctor?.id) return;
    let cancelled = false;
    setLoadingDates(true);
    fetch(`/api/doctors/${doctor.id}/available-dates?mode=${consultType}`, { cache: "no-store" })
      .then((res) => (res.ok ? res.json() : { available_dates: [] }))
      .then((data) => {
        if (cancelled) return;
        const list: { date: string; available_slots_count: number }[] = data?.available_dates || [];
        setConfiguredDates(list);
        if (list.length > 0 && !list.some((d) => d.date === selectedDate)) {
          setSelectedDate(list[0].date);
        }
      })
      .catch(() => {
        if (!cancelled) setConfiguredDates([]);
      })
      .finally(() => {
        if (!cancelled) setLoadingDates(false);
      });
    return () => {
      cancelled = true;
    };
  }, [isOpen, doctor?.id, consultType]);

  useEffect(() => {
    if (!isOpen || !doctor?.id || !selectedDate) return;
    fetchSlots(selectedDate, consultType);
  }, [isOpen, doctor?.id, selectedDate, consultType, fetchSlots]);

  const retryFetchSlots = () => {
    fetchSlots(selectedDate, consultType);
  };

  // Pricing calculations (demo doctor authoritatively fixed at ₹1 consultation fee)
  const isDemoDoctor = Boolean(doctor?.is_demo || doctor?.isDemo || doctor?.id === "doc-sankeerthana");
  const doctorFee = isDemoDoctor ? 1 : Number(doctor?.consultationFee ?? 500);
  const platformFee = 10;
  const totalPayable = doctorFee + platformFee;

  const handleSelectSlot = async (slot: SlotItem) => {
    setSelectedSlot(slot);
    setBookingError(null);

    const activePatientId = user?.patient_id || user?.id;
    if (!activePatientId) return;

    // Try acquiring a 5-minute temporary slot hold for authenticated patient
    try {
      const token = typeof window !== "undefined"
        ? (localStorage.getItem("mediverse_session_token") || (user as any)?.session_token || "")
        : "";
      const headers: Record<string, string> = { "Content-Type": "application/json" };
      if (token) headers["Authorization"] = `Bearer ${token}`;

      const res = await fetch("/api/appointments/hold", {
        method: "POST",
        headers,
        credentials: "include",
        body: JSON.stringify({
          doctor_id: doctor.id,
          date: selectedDate,
          start_time: slot.start_time,
          end_time: slot.end_time,
          patient_id: activePatientId,
          hold_seconds: 300
        })
      });
      const data = await res.json();
      if (res.ok && data.success) {
        setSlotHoldId(data.hold_id);
      } else if (res.status === 409) {
        const errMsg = typeof data?.error === "string" ? data.error : (data?.error?.message || data?.message);
        setBookingError(errMsg || "This slot was just held by another patient. Please pick another available time.");
        setSelectedSlot(null);
      }
    } catch (err) {
      // Continue gracefully even if hold service is busy
    }
  };

  const handleConfirmAndPay = async () => {
    let currentUser = user;
    if (!currentUser && typeof window !== "undefined") {
      try {
        const cached = localStorage.getItem("mediverse_auth_user");
        if (cached) {
          currentUser = JSON.parse(cached);
        }
      } catch (e) {}
    }

    if (!currentUser) {
      setBookingError("Authentication required. Please sign in to book your appointment.");
      window.location.href = `/login?redirect=${encodeURIComponent(`/doctors?autoBookDoctor=${doctor.id}`)}`;
      return;
    }

    if (!selectedSlot) {
      setBookingError("Please select an available consultation slot.");
      return;
    }

    setIsSubmitting(true);
    setBookingError(null);

    const activePatientId = currentUser.patient_id || currentUser.id;
    const activePatientName = patientName.trim() || currentUser.full_name || "Patient";
    const activePatientEmail = patientEmail.trim() || currentUser.email;
    const activePatientPhone = patientPhone.trim() || currentUser.phone || "+91 98765 43210";

    const bookingPayload = {
      doctor_id: doctor.id,
      date: selectedDate,
      time: selectedSlot.display_time,
      start_time: selectedSlot.start_time,
      end_time: selectedSlot.end_time,
      type: consultType,
      patient_id: activePatientId,
      patient_name: activePatientName,
      patient_email: activePatientEmail,
      patient_phone: activePatientPhone,
      symptoms: symptoms.trim() || "General clinical consultation",
      notes: notes.trim(),
      hold_id: slotHoldId,
      shared_document_ids: shareConsentChecked && sharedDocIds.length > 0 ? sharedDocIds : [],
      share_consent_given: Boolean(shareConsentChecked && sharedDocIds.length > 0),
      share_consent_text: DEFAULT_SHARE_CONSENT_TEXT,
      share_notes: shareNotes.trim() || undefined
    };

    try {
      // 0. Refresh availability immediately before creating payment order to prevent double booking
      // Pass caller's hold_id and patient_id so the patient's own temporary hold does not block payment.
      const availParams = new URLSearchParams({
        date: selectedDate,
        mode: consultType
      });
      if (slotHoldId) availParams.set("hold_id", slotHoldId);
      if (activePatientId) availParams.set("patient_id", activePatientId);
      const freshRes = await fetch(
        `/api/doctors/${doctor.id}/availability?${availParams.toString()}`,
        { cache: "no-store" }
      );
      if (freshRes.ok) {
        const freshData = await freshRes.json();
        const freshSlots: SlotItem[] = freshData.slots || [];
        const stillAvailable = freshSlots.some((s) => s.start_time === selectedSlot.start_time);
        if (!stillAvailable) {
          setAvailableSlots(freshSlots);
          setSelectedSlot(freshSlots[0] || null);
          setAvailabilityState(freshSlots.length > 0 ? "AVAILABLE" : "NO_AVAILABILITY");
          throw new Error("This slot was just booked or is no longer available. Please select another slot.");
        }
      }

      // 1. Create Order on backend with verified pricing & Cashfree payment session
      const token = typeof window !== "undefined"
        ? (localStorage.getItem("mediverse_session_token") || (currentUser as any)?.session_token || "")
        : "";
      const headers: Record<string, string> = { "Content-Type": "application/json" };
      if (token) {
        headers["Authorization"] = `Bearer ${token}`;
      }

      const orderRes = await fetch("/api/payments/create-order", {
        method: "POST",
        headers,
        credentials: "include",
        body: JSON.stringify({
          service_type: "doctor_consultation",
          doctor_id: doctor.id,
          amount: doctorFee,
          payment_method: paymentMethod,
          patient_name: bookingPayload.patient_name,
          patient_email: bookingPayload.patient_email,
          patient_phone: bookingPayload.patient_phone,
          metadata: {
            doctor_name: doctor.name,
            doctor_fee: doctorFee,
            platform_fee: platformFee,
            payment_method: paymentMethod,
            booking_payload: bookingPayload
          }
        })
      });

      const orderData = await orderRes.json();
      if (!orderRes.ok || !orderData.success) {
        const rawErr = orderData?.error ?? orderData?.detail ?? orderData?.message;
        const msg =
          typeof rawErr === "string"
            ? rawErr
            : rawErr && typeof rawErr === "object" && typeof rawErr.message === "string"
            ? rawErr.message
            : "Failed to initialize Cashfree payment order on gateway.";
        throw new Error(msg);
      }

      if (!orderData.payment_session_id) {
        throw new Error("Payment gateway did not return an active payment_session_id. Please try again.");
      }

      // If local development mock mode is active, use simulated confirmation UI before server /verify
      if (orderData.payment_mode === "mock" || orderData.is_mock) {
        setMockOrderPending({ orderData, bookingPayload, headers });
        setIsSubmitting(false);
        return;
      }

      // 2. Open official Cashfree Checkout using backend-verified environment matching /api/payments/mode.
      // Default to "_self" so Cashfree renders full-page without iframe clipping or 3DS/bank popup blocking.
      const checkoutResult = await openCashfreeCheckout({
        paymentSessionId: orderData.payment_session_id,
        environment: (() => {
          if (orderData.cashfree_environment === "production" || orderData.cashfree_environment === "sandbox") {
            if (cashfreeEnv && orderData.cashfree_environment !== cashfreeEnv) {
              throw new Error(
                `Cashfree gateway environment mismatch: UI expects '${cashfreeEnv}' while order was created in '${orderData.cashfree_environment}'.`
              );
            }
            return orderData.cashfree_environment;
          }
          throw new Error("Cashfree payment environment is not validly configured on the server.");
        })(),
        redirectTarget: "_self",
        onFailure: (err) => {
          setIsSubmitting(false);
          const reason = err?.message || "Payment checkout was cancelled or declined.";
          setBookingError(reason);
        }
      });

      if (checkoutResult.status === "REDIRECTING") {
        // Browser is navigating to Cashfree hosted checkout; return_url (/payment/success) verifies & confirms after payment.
        return;
      }

      if (checkoutResult.success) {
        // 3. Cryptographic server-side verification with Cashfree APIs
        try {
          const verifyRes = await fetch("/api/payments/verify", {
            method: "POST",
            headers,
            credentials: "include",
            body: JSON.stringify({
              order_id: orderData.order_id,
              cf_order_id: orderData.cf_order_id,
              payment_session_id: orderData.payment_session_id,
              payment_method: paymentMethod,
              booking_payload: bookingPayload
            })
          });

          const verifyData = await verifyRes.json();
          if (verifyRes.ok && verifyData.success) {
            setConfirmedApt(verifyData.appointment);
            setConfirmedPayment(verifyData.payment);
            setPostBookingSharedCount(
              verifyData.appointment?.shared_documents_count ??
                (shareConsentChecked ? sharedDocIds.length : 0)
            );
            setStep("confirmed");
            if (onBookingSuccess) onBookingSuccess(verifyData.appointment);
          } else {
            const rawVerifyErr = verifyData?.error ?? verifyData?.detail ?? verifyData?.message;
            const verifyMsg =
              typeof rawVerifyErr === "string"
                ? rawVerifyErr
                : rawVerifyErr && typeof rawVerifyErr === "object" && typeof rawVerifyErr.message === "string"
                ? rawVerifyErr.message
                : "Payment has not yet been confirmed by Cashfree. If you completed payment, please wait a moment and refresh.";
            setBookingError(verifyMsg);
          }
        } catch (e: any) {
          setBookingError("Error verifying payment with gateway: " + e.message);
        } finally {
          setIsSubmitting(false);
        }
      } else {
        setIsSubmitting(false);
        if (checkoutResult.status === "CANCELLED") {
          setBookingError("Payment checkout was closed without completing payment. Your slot remains temporarily held. Click 'Proceed to Payment' to try again.");
        } else if (checkoutResult.error) {
          setBookingError(checkoutResult.error);
        }
      }
    } catch (err: any) {
      console.error("[BookingModal] Payment initiation error:", err);
      setBookingError(err.message || "Failed to connect to Cashfree payment gateway. Please try again.");
      setIsSubmitting(false);
    }
  };

  const resetAndClose = () => {
    if (slotHoldId) {
      fetch(`/api/appointments/hold?hold_id=${slotHoldId}`, { method: "DELETE" }).catch(() => {});
    }
    setMockOrderPending(null);
    setStep("mode");
    setBookingError(null);
    setSharedDocIds([]);
    setShareConsentChecked(false);
    setShareNotes("");
    setPostBookingSharedCount(0);
    onClose();
  };

  return (
    <Modal
      isOpen={isOpen}
      onClose={resetAndClose}
      title={step === "confirmed" ? "Appointment Confirmed" : `Book Consultation with ${doctor.name}`}
      size="lg"
    >
      <div className="space-y-6 text-left">
        {/* Error notification banner */}
        {bookingError && (
          <div className="p-3.5 rounded-2xl bg-red-50 border border-red-200 text-red-800 text-xs flex items-center gap-2.5">
            <AlertCircle className="w-4 h-4 shrink-0 text-red-600" />
            <span>{bookingError}</span>
          </div>
        )}

        {/* STEP 1: CONSULTATION MODE */}
        {step === "mode" && (
          <div className="space-y-6">
            <div>
              <h4 className="text-sm font-semibold text-[#163B63] font-serif">1. Select Consultation Format</h4>
              <p className="text-xs text-[#526A82] font-serif">Choose how you would like to consult with {doctor.name}.</p>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              {doctor.consultationTypes.includes("online") && (
                <button
                  type="button"
                  onClick={() => setConsultType("online")}
                  className={`p-5 rounded-3xl border text-left transition-all space-y-2 ${
                    consultType === "online"
                      ? "border-[#258FE5] bg-[#EAF5FC] ring-2 ring-[#258FE5]"
                      : "border-[#D5E4EF] bg-white hover:border-[#D5E4EF]"
                  }`}
                >
                  <div className="w-10 h-10 rounded-2xl bg-[#258FE5] text-white flex items-center justify-center shadow-xs">
                    <Video className="w-5 h-5" />
                  </div>
                  <div>
                    <h5 className="font-semibold text-sm text-[#163B63]">Real-Time Video Consultation</h5>
                    <p className="text-xs text-[#526A82] font-light">
                      Encrypted peer-to-peer WebRTC consultation with screen sharing & digital prescription.
                    </p>
                  </div>
                  <div className="pt-2 text-xs font-bold text-[#258FE5]">
                    {formatINR(doctor.consultationFee)}
                  </div>
                </button>
              )}

              {doctor.consultationTypes.includes("in-person") && (
                <button
                  type="button"
                  onClick={() => setConsultType("in-person")}
                  className={`p-5 rounded-3xl border text-left transition-all space-y-2 ${
                    consultType === "in-person"
                      ? "border-[#258FE5] bg-[#EAF5FC] ring-2 ring-[#258FE5]"
                      : "border-[#D5E4EF] bg-white hover:border-[#D5E4EF]"
                  }`}
                >
                  <div className="w-10 h-10 rounded-2xl bg-[#163B63] text-white flex items-center justify-center shadow-xs">
                    <Building2 className="w-5 h-5" />
                  </div>
                  <div>
                    <h5 className="font-semibold text-sm text-[#163B63]">In-Person Clinic Visit</h5>
                    <p className="text-xs text-[#526A82] font-light">
                      Visit {doctor.clinic?.name || "Clinic"} in {doctor.clinic?.city || "Bangalore"}.
                    </p>
                  </div>
                  <div className="pt-2 text-xs font-bold text-[#163B63]">
                    {formatINR(doctor.consultationFee)}
                  </div>
                </button>
              )}
            </div>

            <div className="flex justify-end pt-2">
              <Button
                variant="primary"
                size="md"
                onClick={() => setStep("slot")}
                rightIcon={<ChevronRight className="w-4 h-4" />}
              >
                Proceed to Select Date & Time
              </Button>
            </div>
          </div>
        )}

        {/* STEP 2: DATE & DYNAMIC SLOT SELECTION */}
        {step === "slot" && (
          <div className="space-y-6">
            {/* Date Carousel & Interactive Calendar Date Picker */}
            <div>
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 mb-2">
                <h4 className="text-sm font-semibold text-[#163B63]">2. Choose Consultation Date</h4>
                <div className="flex items-center gap-2">
                  <span className="text-[11px] text-[#526A82]">Select date:</span>
                  <input
                    type="date"
                    value={selectedDate}
                    min={new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date())}
                    onChange={(e) => {
                      setSelectedDate(e.target.value);
                      setSelectedSlot(null);
                      setBookingError(null);
                    }}
                    className="text-xs px-2.5 py-1 rounded-xl border border-[#D5E4EF] text-[#163B63] bg-white focus:outline-none focus:ring-1 focus:ring-[#258FE5]"
                  />
                  <span className="text-[10px] text-[#64748B] hidden sm:inline">(IST)</span>
                </div>
              </div>
              <div className="flex gap-2 overflow-x-auto pb-2 scrollbar-none">
                {loadingDates ? (
                  <div className="text-xs text-[#526A82] flex items-center gap-2 py-2">
                    <Loader2 className="w-3.5 h-3.5 animate-spin text-[#258FE5]" />
                    Loading doctor&apos;s configured dates...
                  </div>
                ) : configuredDates.length === 0 ? (
                  <div className="w-full p-3 rounded-2xl border border-dashed border-[#D5E4EF] bg-[#F8FBFA] text-xs text-[#526A82]">
                    {doctor.name} has not configured any upcoming availability dates yet. You can still check a specific date using the date picker above.
                  </div>
                ) : (
                  configuredDates.map((item) => {
                    const dObj = new Date(item.date + "T00:00:00");
                    const label = dObj.toLocaleDateString("en-US", {
                      weekday: "short",
                      day: "numeric",
                      month: "short"
                    });
                    return (
                      <button
                        key={item.date}
                        type="button"
                        onClick={() => {
                          setSelectedDate(item.date);
                          setSelectedSlot(null);
                          setBookingError(null);
                        }}
                        className={`px-4 py-2.5 rounded-2xl border text-xs text-center shrink-0 transition-all ${
                          selectedDate === item.date
                            ? "border-[#258FE5] bg-[#258FE5] text-white font-semibold shadow-xs"
                            : "border-[#D5E4EF] bg-white text-[#163B63] hover:border-[#258FE5]/60"
                        }`}
                      >
                        <div>{label}</div>
                        <span
                          className={`text-[10px] block ${
                            selectedDate === item.date ? "text-white/90" : "text-emerald-600 font-medium"
                          }`}
                        >
                          {item.available_slots_count} slot{item.available_slots_count === 1 ? "" : "s"}
                        </span>
                      </button>
                    );
                  })
                )}
              </div>
            </div>

            {/* Dynamic Available Slots */}
            <div>
              <div className="flex items-center justify-between mb-2">
                <h4 className="text-sm font-semibold text-[#163B63]">Available Appointment Slots</h4>
                {availabilityState === "LOADING" ? (
                  <span className="text-xs text-[#258FE5] flex items-center gap-1.5">
                    <Loader2 className="w-3.5 h-3.5 animate-spin" /> Calculating availability...
                  </span>
                ) : availabilityState === "AVAILABLE" ? (
                  <span className="text-xs text-[#526A82]">
                    {availableSlots.length} available slots
                  </span>
                ) : availabilityState === "NO_AVAILABILITY" ? (
                  <span className="text-xs text-[#94A3B8]">0 available slots</span>
                ) : (
                  <span className="text-xs text-rose-600 font-medium">Check failed</span>
                )}
              </div>

              {/* 1. LOADING STATE */}
              {availabilityState === "LOADING" ? (
                <div className="p-10 rounded-2xl border border-dashed border-[#D5E4EF] text-center space-y-2">
                  <Loader2 className="w-6 h-6 text-[#258FE5] animate-spin mx-auto" />
                  <p className="text-xs text-[#526A82]">Checking doctor schedule, break periods & booked visits...</p>
                </div>
              ) : availabilityState === "AVAILABLE" ? (
                /* 2. AVAILABLE STATE */
                <div className="space-y-3 max-h-64 overflow-y-auto p-1">
                  {/* Morning */}
                  {availableSlots.some((s) => s.start_time < "12:00") && (
                    <div className="space-y-1.5">
                      <span className="text-[10px] font-semibold text-[#526A82] uppercase tracking-wider block">
                        Morning Slots ({availableSlots.filter((s) => s.start_time < "12:00").length})
                      </span>
                      <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 gap-2">
                        {availableSlots.filter((s) => s.start_time < "12:00").map((s, idx) => {
                          const isSelected = selectedSlot?.start_time === s.start_time;
                          return (
                            <button
                              key={`morn-${s.start_time}-${idx}`}
                              type="button"
                              onClick={() => handleSelectSlot(s)}
                              className={`p-2.5 rounded-2xl border text-xs text-center transition-all ${
                                isSelected
                                  ? "border-[#258FE5] bg-[#EAF5FC] text-[#163B63] font-bold ring-2 ring-[#258FE5]"
                                  : "border-[#D5E4EF] bg-white text-[#0F172A] hover:border-[#D5E4EF]"
                              }`}
                            >
                              <Clock className={`w-3 h-3 mx-auto mb-1 ${isSelected ? "text-[#258FE5]" : "text-[#526A82]"}`} />
                              <div className="font-semibold">{s.start_time_12h}</div>
                              <span className="text-[9px] text-[#526A82] block font-normal">{s.duration_minutes} mins</span>
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  )}

                  {/* Afternoon */}
                  {availableSlots.some((s) => s.start_time >= "12:00" && s.start_time < "17:00") && (
                    <div className="space-y-1.5">
                      <span className="text-[10px] font-semibold text-[#526A82] uppercase tracking-wider block">
                        Afternoon Slots ({availableSlots.filter((s) => s.start_time >= "12:00" && s.start_time < "17:00").length})
                      </span>
                      <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 gap-2">
                        {availableSlots.filter((s) => s.start_time >= "12:00" && s.start_time < "17:00").map((s, idx) => {
                          const isSelected = selectedSlot?.start_time === s.start_time;
                          return (
                            <button
                              key={`aft-${s.start_time}-${idx}`}
                              type="button"
                              onClick={() => handleSelectSlot(s)}
                              className={`p-2.5 rounded-2xl border text-xs text-center transition-all ${
                                isSelected
                                  ? "border-[#258FE5] bg-[#EAF5FC] text-[#163B63] font-bold ring-2 ring-[#258FE5]"
                                  : "border-[#D5E4EF] bg-white text-[#0F172A] hover:border-[#D5E4EF]"
                              }`}
                            >
                              <Clock className={`w-3 h-3 mx-auto mb-1 ${isSelected ? "text-[#258FE5]" : "text-[#526A82]"}`} />
                              <div className="font-semibold">{s.start_time_12h}</div>
                              <span className="text-[9px] text-[#526A82] block font-normal">{s.duration_minutes} mins</span>
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  )}

                  {/* Evening */}
                  {availableSlots.some((s) => s.start_time >= "17:00") && (
                    <div className="space-y-1.5">
                      <span className="text-[10px] font-semibold text-[#526A82] uppercase tracking-wider block">
                        Evening Slots ({availableSlots.filter((s) => s.start_time >= "17:00").length})
                      </span>
                      <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 gap-2">
                        {availableSlots.filter((s) => s.start_time >= "17:00").map((s, idx) => {
                          const isSelected = selectedSlot?.start_time === s.start_time;
                          return (
                            <button
                              key={`eve-${s.start_time}-${idx}`}
                              type="button"
                              onClick={() => handleSelectSlot(s)}
                              className={`p-2.5 rounded-2xl border text-xs text-center transition-all ${
                                isSelected
                                  ? "border-[#258FE5] bg-[#EAF5FC] text-[#163B63] font-bold ring-2 ring-[#258FE5]"
                                  : "border-[#D5E4EF] bg-white text-[#0F172A] hover:border-[#D5E4EF]"
                              }`}
                            >
                              <Clock className={`w-3 h-3 mx-auto mb-1 ${isSelected ? "text-[#258FE5]" : "text-[#526A82]"}`} />
                              <div className="font-semibold">{s.start_time_12h}</div>
                              <span className="text-[9px] text-[#526A82] block font-normal">{s.duration_minutes} mins</span>
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  )}
                </div>
              ) : availabilityState === "NO_AVAILABILITY" ? (
                /* 3. NO AVAILABILITY STATE */
                <div className="p-8 rounded-2xl bg-[#F5F9FC] border border-[#D5E4EF] text-center space-y-3">
                  <CalendarIcon className="w-8 h-8 text-[#258FE5] mx-auto opacity-70" />
                  <div>
                    <p className="text-xs font-semibold text-[#163B63]">
                      {availabilityErrorMessage || "No appointments are available on this date. Please choose another date."}
                    </p>
                    <p className="text-[11px] text-[#526A82] max-w-sm mx-auto mt-1">
                      {availabilityErrorMessage
                        ? "Please select another upcoming date from the configured calendar dates above to find open consultation slots."
                        : "The doctor has no available consultation hours on this date. Please select one of the doctor's configured dates above."}
                    </p>
                  </div>
                  {configuredDates.length > 0 && configuredDates[0].date !== selectedDate && (
                    <div className="pt-1">
                      <Button
                        type="button"
                        variant="primary"
                        size="sm"
                        onClick={() => {
                          setSelectedDate(configuredDates[0].date);
                        }}
                        className="text-xs mx-auto"
                        rightIcon={<ChevronRight className="w-3.5 h-3.5" />}
                      >
                        Select Next Available Date ({configuredDates[0].date})
                      </Button>
                    </div>
                  )}
                </div>
              ) : (
                /* 4. ERROR STATE (WITH RETRY BUTTON) */
                <div className="p-8 rounded-2xl bg-rose-50 border border-rose-200 text-center space-y-3">
                  <AlertCircle className="w-8 h-8 text-rose-600 mx-auto" />
                  <div>
                    <p className="text-xs font-semibold text-rose-900">
                      We couldn&apos;t retrieve appointment availability. Please try again.
                    </p>
                    <p className="text-[11px] text-rose-700 max-w-sm mx-auto mt-1">
                      {availabilityErrorMessage || "A network or server delay occurred while querying the doctor schedule."}
                    </p>
                  </div>
                  <div className="pt-1">
                    <Button
                      type="button"
                      variant="primary"
                      size="sm"
                      className="bg-rose-600 hover:bg-rose-700 text-white text-xs mx-auto"
                      onClick={retryFetchSlots}
                      leftIcon={<RefreshCw className="w-3.5 h-3.5" />}
                    >
                      Retry Availability Check
                    </Button>
                  </div>
                </div>
              )}
            </div>

            <div className="flex flex-col-reverse sm:flex-row items-stretch sm:items-center justify-between gap-2.5 pt-2">
              <Button variant="ghost" size="md" onClick={() => setStep("mode")} className="w-full sm:w-auto">
                Back
              </Button>
              <Button
                variant="primary"
                size="md"
                disabled={!selectedSlot || availabilityState !== "AVAILABLE"}
                onClick={() => setStep("details")}
                rightIcon={<ChevronRight className="w-4 h-4 shrink-0" />}
                className="w-full sm:w-auto text-xs sm:text-sm whitespace-nowrap"
              >
                {selectedSlot ? `Continue with ${selectedSlot.start_time_12h}` : "Select a Time Slot to Continue"}
              </Button>
            </div>
          </div>
        )}

        {/* STEP 3: PATIENT CLINICAL DETAILS */}
        {step === "details" && (
          <div className="space-y-5">
            <div>
              <h4 className="text-sm font-semibold text-[#163B63]">3. Patient Information & Medical Concern</h4>
              <p className="text-xs text-[#526A82]">Provide your consultation reason so {doctor.name} can review prior to joining.</p>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 text-xs">
              <div className="space-y-1">
                <label className="font-semibold text-[#163B63]">Patient Full Name *</label>
                <div className="relative">
                  <input
                    type="text"
                    value={patientName}
                    onChange={(e) => setPatientName(e.target.value)}
                    className="w-full pl-9 pr-3 py-2.5 rounded-xl border border-[#D5E4EF] bg-white focus:outline-none focus:border-[#258FE5]"
                  />
                  <User className="w-4 h-4 text-[#526A82] absolute left-3 top-3" />
                </div>
              </div>

              <div className="space-y-1">
                <label className="font-semibold text-[#163B63]">Mobile Number *</label>
                <div className="relative">
                  <input
                    type="tel"
                    value={patientPhone}
                    onChange={(e) => setPatientPhone(e.target.value)}
                    className="w-full pl-9 pr-3 py-2.5 rounded-xl border border-[#D5E4EF] bg-white focus:outline-none focus:border-[#258FE5]"
                  />
                  <Phone className="w-4 h-4 text-[#526A82] absolute left-3 top-3" />
                </div>
              </div>

              <div className="space-y-1 sm:col-span-2">
                <label className="font-semibold text-[#163B63]">Email Address *</label>
                <div className="relative">
                  <input
                    type="email"
                    value={patientEmail}
                    onChange={(e) => setPatientEmail(e.target.value)}
                    className="w-full pl-9 pr-3 py-2.5 rounded-xl border border-[#D5E4EF] bg-white focus:outline-none focus:border-[#258FE5]"
                  />
                  <Mail className="w-4 h-4 text-[#526A82] absolute left-3 top-3" />
                </div>
              </div>

              <div className="space-y-1 sm:col-span-2">
                <label className="font-semibold text-[#163B63]">Primary Symptoms or Health Concern *</label>
                <textarea
                  rows={2}
                  value={symptoms}
                  onChange={(e) => setSymptoms(e.target.value)}
                  placeholder="e.g. Experiencing mild chest tightness, routine blood pressure check, reviewing recent lab report..."
                  className="w-full p-3 rounded-xl border border-[#D5E4EF] bg-white focus:outline-none focus:border-[#258FE5]"
                />
              </div>

              <div className="sm:col-span-2 pt-1">
                <ShareReportsSelector
                  doctorName={doctor.name}
                  selectedIds={sharedDocIds}
                  onChangeSelectedIds={(ids) => {
                    setSharedDocIds(ids);
                    if (bookingError) setBookingError(null);
                  }}
                  consentChecked={shareConsentChecked}
                  onChangeConsentChecked={(checked) => {
                    setShareConsentChecked(checked);
                    if (bookingError) setBookingError(null);
                  }}
                  shareNotes={shareNotes}
                  onChangeShareNotes={setShareNotes}
                  showContinueWithoutSharing={true}
                  onContinueWithoutSharing={() => {
                    setBookingError(null);
                    setStep("payment");
                  }}
                  compact={true}
                />
              </div>
            </div>

            <div className="flex items-center justify-between pt-2">
              <Button variant="ghost" size="md" onClick={() => setStep("slot")}>
                Back
              </Button>
              <Button
                variant="primary"
                size="md"
                onClick={() => {
                  if (sharedDocIds.length > 0 && !shareConsentChecked) {
                    setBookingError(
                      "Please check the consent box to authorize sharing selected reports, or click 'Continue without sharing'."
                    );
                    return;
                  }
                  setBookingError(null);
                  setStep("payment");
                }}
                rightIcon={<ChevronRight className="w-4 h-4" />}
              >
                Proceed to Payment Summary
              </Button>
            </div>
          </div>
        )}

        {/* STEP 4: SUMMARY & PAYMENT */}
        {step === "payment" && (
          <div className="space-y-5 text-xs">
            {/* Breakdown card */}
            <div className="p-4 rounded-2xl bg-[#F5F9FC] border border-[#D5E4EF] space-y-2">
              <div className="flex justify-between">
                <span className="text-[#526A82]">Physician:</span>
                <span className="font-semibold text-[#163B63]">{doctor.name} ({doctor.specialty})</span>
              </div>
              <div className="flex justify-between">
                <span className="text-[#526A82]">Consultation Mode:</span>
                <span className="font-semibold text-[#258FE5]">
                  {consultType === "online" ? "Ultra-HD Video Telehealth" : "Clinic In-Person Visit"}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-[#526A82]">Date & Slot:</span>
                <span className="font-semibold text-[#163B63]">{selectedDate} • {selectedSlot?.display_time}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-[#526A82]">Patient:</span>
                <span className="text-[#163B63]">{patientName} ({patientPhone})</span>
              </div>
              <div className="flex justify-between">
                <span className="text-[#526A82]">Medical Reports to Share:</span>
                <span className="font-semibold text-[#163B63]">
                  {sharedDocIds.length > 0 && shareConsentChecked
                    ? `${sharedDocIds.length} report${sharedDocIds.length === 1 ? "" : "s"} (shared upon confirmation)`
                    : "None selected (can share later)"}
                </span>
              </div>
              <div className="flex justify-between pt-2 border-t border-[#D5E4EF] text-xs">
                <span className="text-[#526A82]">Doctor Consultation Fee:</span>
                <span className="font-semibold text-[#163B63]">{formatINR(doctorFee)}</span>
              </div>
              <div className="flex justify-between text-xs">
                <span className="text-[#526A82]">Healvia Platform Fee:</span>
                <span className="font-semibold text-[#163B63]">{formatINR(platformFee)}</span>
              </div>
              <div className="flex justify-between pt-1 border-t border-[#D5E4EF] text-sm">
                <span className="font-semibold text-[#163B63]">Final Payable Amount:</span>
                <span className="font-serif font-bold text-base text-[#163B63]">{formatINR(totalPayable)}</span>
              </div>
            </div>

            {/* Payment Method Selector */}
            <div className="space-y-2">
              <label className="font-semibold text-[#163B63] block">Select Payment Method (Cashfree Checkout)</label>
              {[
                { id: "all", label: "All Cashfree Methods (UPI, Cards, Net Banking)", desc: "Choose or switch between any payment option on Cashfree Checkout" },
                { id: "upi", label: "UPI (UPI ID, QR Code, GPay, PhonePe, Paytm)", desc: "Opens Cashfree UPI & dynamic QR payment interface" },
                { id: "cc", label: "Credit Card (Visa, Mastercard, RuPay, Amex)", desc: "Opens Cashfree Credit Card form (number, expiry, CVV, name & OTP)" },
                { id: "dc", label: "Debit Card (Visa, Mastercard, RuPay)", desc: "Opens Cashfree Debit Card form & bank OTP authentication" },
                { id: "nb", label: "Net Banking (SBI, HDFC, ICICI, Axis & All Banks)", desc: "Opens Cashfree Bank Selection & bank portal redirect" }
              ].map((pm) => (
                <button
                  key={pm.id}
                  type="button"
                  onClick={() => setPaymentMethod(pm.id as any)}
                  className={`w-full p-3 rounded-2xl border text-left flex items-start justify-between transition-all ${
                    paymentMethod === pm.id
                      ? "border-[#258FE5] bg-[#EAF5FC] ring-1 ring-[#258FE5]"
                      : "border-[#D5E4EF] bg-white hover:border-[#D5E4EF]"
                  }`}
                >
                  <div>
                    <div className="font-bold text-[#163B63]">{pm.label}</div>
                    <div className="text-[11px] text-[#526A82]">{pm.desc}</div>
                  </div>
                  <span className={`w-4 h-4 rounded-full border mt-0.5 flex items-center justify-center ${
                    paymentMethod === pm.id ? "border-[#258FE5] bg-[#258FE5]" : "border-[#D5E4EF]"
                  }`}>
                    {paymentMethod === pm.id && <span className="w-1.5 h-1.5 rounded-full bg-white" />}
                  </span>
                </button>
              ))}
            </div>

            {isDemoDoctor && paymentMode !== "mock" && (
              <div className="p-3.5 rounded-2xl bg-[#F4FBF9] border border-[#20B8AD]/40 text-[#0F766E] text-xs flex items-start gap-2.5">
                <Sparkles className="w-4 h-4 text-[#0F766E] shrink-0 mt-0.5" />
                <div>
                  <div className="font-semibold">Demo Doctor Real-Payment Disclosure</div>
                  <div className="text-[11px] text-[#115E59] mt-0.5 leading-relaxed">
                    Dr. Sankeerthana (Demo) charges a <strong>₹1</strong> consultation fee
                    {platformFee > 0 ? ` (+ ${formatINR(platformFee)} platform convenience fee = ${formatINR(totalPayable)} total)` : ""}.
                    Live Cashfree verification is enabled and will process a real transaction.
                  </div>
                </div>
              </div>
            )}

            {mockOrderPending && (
              <div className="p-4 rounded-2xl bg-amber-50 border border-amber-200 space-y-3 text-xs">
                <div className="font-semibold text-amber-900">
                  Local Test Payment Mode Active — Reference: {mockOrderPending.orderData.order_id}
                </div>
                <p className="text-[11px] text-amber-800">
                  Confirm simulated payment of <strong>{formatINR(mockOrderPending.orderData.amount ?? totalPayable)}</strong> to verify and confirm this booking.
                </p>
                <div className="flex items-center gap-2">
                  <Button
                    type="button"
                    size="sm"
                    variant="primary"
                    disabled={isSubmitting}
                    onClick={async () => {
                      const pending = mockOrderPending;
                      setIsSubmitting(true);
                      setBookingError(null);
                      try {
                        const verifyRes = await fetch("/api/payments/verify", {
                          method: "POST",
                          headers: pending.headers,
                          credentials: "include",
                          body: JSON.stringify({
                            order_id: pending.orderData.order_id,
                            cf_order_id: pending.orderData.cf_order_id,
                            payment_session_id: pending.orderData.payment_session_id,
                            payment_method: "mock",
                            payment_mode: "mock",
                            booking_payload: pending.bookingPayload
                          })
                        });
                        const verifyData = await verifyRes.json();
                        if (verifyRes.ok && verifyData.success) {
                          setMockOrderPending(null);
                          setConfirmedApt(verifyData.appointment);
                          setConfirmedPayment(verifyData.payment);
                          setPostBookingSharedCount(
                            verifyData.appointment?.shared_documents_count ??
                              (shareConsentChecked ? sharedDocIds.length : 0)
                          );
                          setStep("confirmed");
                          if (onBookingSuccess) onBookingSuccess(verifyData.appointment);
                        } else {
                          setBookingError(verifyData.error || "Unable to verify simulated payment.");
                        }
                      } catch (e: any) {
                        setBookingError(e?.message || "Failed to verify simulated payment.");
                      } finally {
                        setIsSubmitting(false);
                      }
                    }}
                  >
                    {isSubmitting ? "Confirming..." : `Confirm Test Payment (${formatINR(mockOrderPending.orderData.amount ?? totalPayable)})`}
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    disabled={isSubmitting}
                    onClick={() => setMockOrderPending(null)}
                  >
                    Cancel
                  </Button>
                </div>
              </div>
            )}

            <div className="p-3.5 rounded-2xl bg-[#EAF5FC] border border-[#D5E4EF] text-[#163B63] text-xs flex items-center gap-2.5">
              <ShieldCheck className="w-4 h-4 text-[#258FE5] shrink-0" />
              <div>
                <div className="font-semibold text-[#163B63]">
                  {paymentMode === "mock" ? "Healvia Local Mock Payment Mode" : "Official Cashfree Telemedicine Gateway"}
                </div>
                <div className="text-[11px] text-[#526A82]">
                  Supports UPI Apps, Dynamic UPI QR Code, Credit/Debit Cards & Net Banking.
                </div>
              </div>
            </div>

            <div className="flex items-center justify-between pt-2">
              <Button variant="ghost" size="md" onClick={() => setStep("details")} disabled={isSubmitting}>
                Back
              </Button>
              <Button
                variant="primary"
                size="md"
                disabled={isSubmitting || Boolean(mockOrderPending)}
                onClick={handleConfirmAndPay}
                leftIcon={isSubmitting ? <Loader2 className="w-4 h-4 animate-spin" /> : undefined}
                rightIcon={!isSubmitting ? <CreditCard className="w-4 h-4" /> : undefined}
                className="bg-[#258FE5] hover:bg-[#163B63] text-white"
              >
                {isSubmitting
                  ? "Preparing Checkout..."
                  : paymentMode === "mock"
                    ? `Pay ${formatINR(totalPayable)} (Test Mode)`
                    : `Pay ${formatINR(totalPayable)} with Cashfree`}
              </Button>
            </div>
          </div>
        )}

        {/* STEP 5: BOOKING CONFIRMATION & VIDEO ROOM ACCESS */}
        {step === "confirmed" && confirmedApt && (
          <div className="py-6 text-center space-y-5 animate-fade-in">
            <div className="w-16 h-16 rounded-full bg-[#EAF5FC] text-[#258FE5] border border-[#20B8AD]/40 flex items-center justify-center mx-auto shadow-xs">
              <Check className="w-8 h-8 stroke-[2.5]" />
            </div>

            <div>
              <span className="text-[11px] font-semibold uppercase tracking-widest px-3 py-1 rounded-full bg-[#EAF5FC] text-[#163B63] border border-[#D5E4EF]">
                Confirmed & Reserved
              </span>
              <h3 className="text-2xl font-serif text-[#163B63] mt-2">
                Consultation Successfully Booked
              </h3>
              <p className="text-xs text-[#526A82] max-w-sm mx-auto mt-1 font-light">
                Appointment Reference: <strong className="font-mono text-[#163B63]">{confirmedApt.reference}</strong>
              </p>
            </div>

            <div className="p-4 rounded-2xl bg-[#F5F9FC] border border-[#D5E4EF] text-xs text-left space-y-1.5 max-w-md mx-auto">
              <div><strong className="text-[#163B63]">Physician:</strong> {confirmedApt.doctor_name} ({confirmedApt.doctor_specialty})</div>
              <div><strong className="text-[#163B63]">Date & Slot:</strong> {confirmedApt.date} at {confirmedApt.time}</div>
              <div><strong className="text-[#163B63]">Consultation Mode:</strong> {confirmedApt.type === "online" ? "Encrypted Video Consultation (WebRTC)" : "In-Person Clinic Visit"}</div>
              <div>
                <strong className="text-[#163B63]">Consultation Fee:</strong>{" "}
                {formatINR(confirmedApt.consultation_amount ?? doctorFee)}
                {" "}(+ {formatINR(confirmedApt.platform_fee ?? platformFee)} Platform Fee)
              </div>
              <div>
                <strong className="text-[#163B63]">Total Paid:</strong> {formatINR(confirmedApt.total_amount ?? confirmedApt.fee)} ({confirmedApt.payment_reference})
                {confirmedApt.payment_reference?.startsWith("TEST-PAY-") && (
                  <span className="ml-2 inline-flex items-center px-2 py-0.5 rounded text-[10px] font-semibold bg-purple-50 text-purple-700 border border-purple-200">
                    Dummy Payment (Test Mode)
                  </span>
                )}
              </div>
              <div className="pt-2 border-t border-[#D5E4EF] text-[11px] text-[#258FE5] flex items-center gap-1.5">
                <Mail className="w-3.5 h-3.5 shrink-0" />
                <span>Confirmation emails sent via Gmail API to you and {confirmedApt.doctor_name}</span>
              </div>
              {postBookingSharedCount > 0 ? (
                <div className="pt-2 border-t border-[#D5E4EF] text-[11px] text-emerald-700 font-semibold flex items-center gap-1.5">
                  <ShieldCheck className="w-3.5 h-3.5 shrink-0 text-[#20B8AD]" />
                  <span>
                    {postBookingSharedCount} medical report{postBookingSharedCount === 1 ? "" : "s"} shared with {confirmedApt.doctor_name} for this consultation.
                  </span>
                </div>
              ) : null}
            </div>

            {postBookingSharedCount === 0 && confirmedApt.id && (
              <div className="max-w-md mx-auto text-left space-y-2">
                <ShareReportsSelector
                  doctorName={confirmedApt.doctor_name}
                  selectedIds={sharedDocIds}
                  onChangeSelectedIds={setSharedDocIds}
                  consentChecked={shareConsentChecked}
                  onChangeConsentChecked={setShareConsentChecked}
                  shareNotes={shareNotes}
                  onChangeShareNotes={setShareNotes}
                  compact={true}
                />
                {sharedDocIds.length > 0 && (
                  <Button
                    variant="primary"
                    size="sm"
                    disabled={!shareConsentChecked || postBookingShareSaving}
                    onClick={async () => {
                      if (!shareConsentChecked) return;
                      setPostBookingShareSaving(true);
                      try {
                        const token =
                          typeof window !== "undefined"
                            ? localStorage.getItem("mediverse_session_token") || ""
                            : "";
                        const res = await fetch(
                          `/api/appointments/${encodeURIComponent(confirmedApt.id)}/shared-documents`,
                          {
                            method: "POST",
                            headers: {
                              "Content-Type": "application/json",
                              ...(token ? { Authorization: `Bearer ${token}` } : {})
                            },
                            credentials: "include",
                            body: JSON.stringify({
                              document_ids: sharedDocIds,
                              consent_given: true,
                              consent_text: DEFAULT_SHARE_CONSENT_TEXT,
                              notes: shareNotes.trim() || undefined
                            })
                          }
                        );
                        if (res.ok) {
                          setPostBookingSharedCount(sharedDocIds.length);
                        } else {
                          const err = await res.json().catch(() => ({}));
                          setBookingError(err?.error || err?.detail || "Unable to share reports.");
                        }
                      } finally {
                        setPostBookingShareSaving(false);
                      }
                    }}
                    className="w-full"
                  >
                    {postBookingShareSaving
                      ? "Sharing Selected Reports..."
                      : `Share ${sharedDocIds.length} Selected Report${sharedDocIds.length === 1 ? "" : "s"} With ${confirmedApt.doctor_name}`}
                  </Button>
                )}
              </div>
            )}

            {/* Direct Join Action for Online Video Appointments */}
            {confirmedApt.type === "online" && confirmedApt.meeting_room_id && (
              <div className="p-4 rounded-2xl bg-[#EAF5FC] border border-[#D5E4EF] max-w-md mx-auto space-y-2">
                <div className="flex items-center justify-center gap-2 text-[#163B63] font-semibold text-xs">
                  <Video className="w-4 h-4 text-[#258FE5]" />
                  <span>Real-Time Consultation Room Ready</span>
                </div>
                <p className="text-[11px] text-[#163B63] leading-relaxed font-light">
                  Both you and {doctor.name} can enter the consultation using your authenticated dashboards.
                </p>
                <Link href={`/consultation/${confirmedApt.meeting_room_id}?role=patient`}>
                  <Button variant="primary" size="md" className="w-full mt-2" leftIcon={<Video className="w-4 h-4" />}>
                    Enter Video Consultation Room
                  </Button>
                </Link>
              </div>
            )}

            <div className="pt-2 flex justify-center gap-3">
              <Link href="/patient/dashboard">
                <Button variant="outline" size="md">
                  View in My Appointments
                </Button>
              </Link>
              <Button variant="ghost" size="md" onClick={resetAndClose}>
                Close
              </Button>
            </div>
          </div>
        )}
      </div>
    </Modal>
  );
};
