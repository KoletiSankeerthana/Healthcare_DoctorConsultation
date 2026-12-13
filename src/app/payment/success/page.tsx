"use client";

import React, { useEffect, useState, Suspense } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { BRAND } from "@/lib/brand";
import { formatINR } from "@/lib/utils";
import {
  ShareReportsSelector,
  DEFAULT_SHARE_CONSENT_TEXT
} from "@/components/medical-records/ShareReportsSelector";
import {
  CheckCircle2,
  Calendar,
  Clock,
  Video,
  FileText,
  ShieldCheck,
  ArrowRight,
  Download,
  Copy,
  Check,
  Building2,
  Loader2
} from "lucide-react";

function PaymentSuccessContent() {
  const searchParams = useSearchParams();
  const paymentId = searchParams.get("payment_id") || searchParams.get("id") || "";
  const orderId = searchParams.get("order_id") || "";
  const initialRef = searchParams.get("reference") || "";
  const aptId = searchParams.get("apt_id") || "";

  const [paymentData, setPaymentData] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [reconciling, setReconciling] = useState(false);
  const [verifyError, setVerifyError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [sharedDocIds, setSharedDocIds] = useState<string[]>([]);
  const [shareConsentChecked, setShareConsentChecked] = useState(false);
  const [shareNotes, setShareNotes] = useState("");
  const [alreadySharedCount, setAlreadySharedCount] = useState<number>(0);
  const [sharingPostPay, setSharingPostPay] = useState(false);
  const [sharePostError, setSharePostError] = useState<string | null>(null);

  const loadAndVerifyStatus = async () => {
    const targetId = paymentId || orderId;
    if (!targetId) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setVerifyError(null);
    try {
      const res = await fetch(`/api/payments/${encodeURIComponent(targetId)}/status`, {
        credentials: "include",
        cache: "no-store"
      });
      if (res.ok) {
        const data = await res.json();
        // Never assume return_url alone means paid: if CREATED/PENDING or SUCCESS without booking, trigger server verification
        if (
          data?.status === "CREATED" ||
          data?.status === "PENDING" ||
          (data?.status === "SUCCESS" && !data?.appointment && !data?.reconciliation_required)
        ) {
          const vRes = await fetch("/api/payments/verify", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            credentials: "include",
            cache: "no-store",
            body: JSON.stringify({
              order_id: data?.order?.id || orderId,
              cf_order_id: data?.payment?.cf_order_id || orderId
            })
          });
          if (vRes.ok) {
            const vData = await vRes.json();
            if (vData?.payment) {
              setPaymentData({
                ...vData,
                status: vData.payment?.payment_status || vData.status
              });
              return;
            }
          }
        }
        setPaymentData(data);
      } else {
        const err = await res.json().catch(() => ({}));
        setVerifyError(err?.error || "Unable to verify payment status with server.");
      }
    } catch (err: any) {
      setVerifyError(err?.message || "Network error verifying transaction status.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAndVerifyStatus();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [paymentId, orderId]);

  const handleManualReconcile = async () => {
    const targetId = p?.cf_order_id || o?.cf_order_id || orderId || paymentId;
    if (!targetId) return;
    setReconciling(true);
    setVerifyError(null);
    try {
      const res = await fetch("/api/payments/reconcile", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({ payment_or_order_id: targetId })
      });
      const data = await res.json();
      if (res.ok && data.payment) {
        setPaymentData({
          ...data,
          status: data.payment?.payment_status || data.status
        });
      } else {
        setVerifyError(data?.error || data?.reconciliation_error || "Reconciliation still requires manual review.");
      }
    } catch (err: any) {
      setVerifyError(err?.message || "Reconciliation attempt failed.");
    } finally {
      setReconciling(false);
    }
  };

  const p = paymentData?.payment;
  const o = paymentData?.order;
  const apt = paymentData?.appointment;

  const gatewayStatus = (p?.payment_status || paymentData?.status || "PENDING").toUpperCase();
  const isVerifiedPaid = gatewayStatus === "SUCCESS" || gatewayStatus === "TEST_SUCCESS";
  const needsReconciliation = Boolean(
    paymentData?.reconciliation_required ||
      p?.reconciliation_status === "REQUIRES_MANUAL_RESOLUTION" ||
      o?.order_status === "REQUIRES_RECONCILIATION"
  );

  const orderRef = o?.order_reference || initialRef || p?.cf_order_id || orderId || "Pending Reference";
  const txnId = p?.cf_payment_id || p?.razorpay_payment_id || p?.id || "Awaiting Cashfree Confirmation";
  const amountPaid = p?.amount ?? o?.total_amount ?? 0;
  const consultationAmt = o?.subtotal ?? apt?.consultation_amount;
  const platformFeeAmt = o?.platform_fee ?? apt?.platform_fee;
  const paymentDate = (p?.payment_completion_time || p?.created_at)
    ? new Date(p?.payment_completion_time || p?.created_at).toLocaleString("en-IN", {
        day: "numeric",
        month: "short",
        year: "numeric",
        hour: "2-digit",
        minute: "2-digit"
      })
    : "Pending";

  const copyToClipboard = (text: string) => {
    navigator.clipboard.writeText(text);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  return (
    <div className="min-h-screen bg-[#F5F9FC] py-12 px-4 sm:px-6 lg:px-8">
      <div className="max-w-xl mx-auto space-y-6">
        {/* Brand Header */}
        <div className="text-center">
          <Link href="/" className="inline-flex items-center gap-2.5">
            <div className="w-10 h-10 rounded-full bg-[#163B63] flex items-center justify-center text-[#DCE6EF]">
              <span className="font-serif text-xl italic font-normal">H</span>
            </div>
            <span className="text-2xl font-serif text-[#163B63]">{BRAND.name}</span>
          </Link>
        </div>

        {/* Status Card (Verified Server-Side — Redirect Alone Is Never Proof of Payment) */}
        <div className="rounded-3xl bg-white border border-[#DCE6EF] p-8 shadow-editorial space-y-6 text-center">
          {loading ? (
            <div className="py-10 space-y-3">
              <Loader2 className="w-10 h-10 animate-spin text-[#258FE5] mx-auto" />
              <h1 className="text-xl font-serif text-[#163B63]">Verifying Payment with Cashfree...</h1>
              <p className="text-xs text-[#64748B]">Confirming transaction status and reserving your clinical slot.</p>
            </div>
          ) : (
            <>
              <div className={`w-16 h-16 rounded-full border flex items-center justify-center mx-auto shadow-xs ${
                isVerifiedPaid && !needsReconciliation
                  ? "bg-[#EAF5FC] border-[#DCE6EF] text-[#20B8AD]"
                  : "bg-amber-50 border-amber-200 text-amber-600"
              }`}>
                <CheckCircle2 className="w-9 h-9" />
              </div>

              <div>
                <div className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-[#EAF5FC] text-[#163B63] text-xs font-semibold mb-2">
                  <ShieldCheck className="w-3.5 h-3.5" />
                  {isVerifiedPaid && !needsReconciliation
                    ? "Verified with Cashfree & Confirmed"
                    : needsReconciliation
                    ? "Payment Received – Booking Reconciliation Required"
                    : `Gateway Status: ${gatewayStatus}`}
                </div>
                <h1 className="text-2xl font-serif text-[#163B63]">
                  {isVerifiedPaid && !needsReconciliation
                    ? "Payment Successful!"
                    : needsReconciliation
                    ? "Payment Verified – Action Required"
                    : gatewayStatus === "FAILED"
                    ? "Payment Not Completed"
                    : "Verifying Payment Status"}
                </h1>
                <p className="text-xs text-[#64748B] mt-1">
                  {verifyError
                    ? verifyError
                    : isVerifiedPaid && !needsReconciliation
                    ? "Your consultation payment and appointment booking are confirmed in the database."
                    : needsReconciliation
                    ? (p?.reconciliation_reason || "Your payment succeeded, but the slot was unavailable during delayed capture. Safe reconciliation or refund is required.")
                    : "We are awaiting final confirmation from Cashfree."}
                </p>
              </div>

              {/* Amount Paid Highlight */}
              <div className="p-4 rounded-2xl bg-[#EAF5FC]/60 border border-[#DCE6EF] text-center space-y-0.5">
                <span className="text-[11px] uppercase tracking-wider text-[#163B63] font-medium">
                  {isVerifiedPaid ? "Total Amount Paid" : "Order Amount"}
                </span>
                <div className="text-3xl font-serif font-bold text-[#163B63]">
                  {formatINR(amountPaid)}
                </div>
                <p className="text-[10px] text-[#258FE5]">
                  {consultationAmt !== undefined && platformFeeAmt !== undefined
                    ? `Consultation: ${formatINR(consultationAmt)} + Platform Fee: ${formatINR(platformFeeAmt)} • `
                    : ""}
                  Method: {p?.payment_method?.toUpperCase() || "UPI"}
                </p>
              </div>

              {!isVerifiedPaid && (
                <button
                  type="button"
                  onClick={loadAndVerifyStatus}
                  className="w-full py-2.5 rounded-xl bg-[#258FE5] text-white text-xs font-semibold hover:bg-[#163B63]"
                >
                  Re-check Cashfree Verification Status
                </button>
              )}

              {isVerifiedPaid && needsReconciliation && (
                <button
                  type="button"
                  disabled={reconciling}
                  onClick={handleManualReconcile}
                  className="w-full py-2.5 rounded-xl bg-amber-600 text-white text-xs font-semibold hover:bg-amber-700 disabled:opacity-60"
                >
                  {reconciling ? "Reconciling Booking..." : "Retry Booking Reconciliation"}
                </button>
              )}

          {/* Transaction Metadata Grid */}
          <div className="text-left divide-y divide-[#F1F5F9] text-xs">
            <div className="py-2.5 flex justify-between items-center">
              <span className="text-[#64748B]">Transaction ID:</span>
              <div className="flex items-center gap-1.5">
                <span className="font-mono font-medium text-[#163B63]">{txnId}</span>
                <button
                  type="button"
                  onClick={() => copyToClipboard(txnId)}
                  className="text-[#64748B] hover:text-[#163B63]"
                  title="Copy Transaction ID"
                >
                  {copied ? <Check className="w-3.5 h-3.5 text-[#20B8AD]" /> : <Copy className="w-3.5 h-3.5" />}
                </button>
              </div>
            </div>

            <div className="py-2.5 flex justify-between items-center">
              <span className="text-[#64748B]">Booking / Order Reference:</span>
              <span className="font-mono font-medium text-[#163B63]">{orderRef}</span>
            </div>

            <div className="py-2.5 flex justify-between items-center">
              <span className="text-[#64748B]">Payment Timestamp:</span>
              <span className="text-[#163B63] font-medium">{paymentDate}</span>
            </div>

            <div className="py-2.5 flex justify-between items-center">
              <span className="text-[#64748B]">Gateway Status:</span>
              <span className="font-bold text-[#20B8AD] uppercase text-[11px] tracking-wider">
                {gatewayStatus}
              </span>
            </div>

            {apt && (
              <div className="py-2.5 flex justify-between items-center">
                <span className="text-[#64748B]">Doctor Consultation:</span>
                <span className="text-[#163B63] font-semibold">{apt.doctor_name} ({apt.date} • {apt.time})</span>
              </div>
            )}
            {apt && (apt.shared_documents_count > 0 || alreadySharedCount > 0) && (
              <div className="py-2.5 flex justify-between items-center">
                <span className="text-[#64748B]">Shared Medical Reports:</span>
                <span className="text-[#20B8AD] font-semibold">
                  {Math.max(apt.shared_documents_count || 0, alreadySharedCount)} report(s) shared with {apt.doctor_name}
                </span>
              </div>
            )}
          </div>

          {/* Optional post-confirmation medical report sharing */}
          {apt?.id && (apt.shared_documents_count || 0) === 0 && alreadySharedCount === 0 && (
            <div className="text-left space-y-2.5 pt-1">
              <ShareReportsSelector
                doctorName={apt.doctor_name}
                selectedIds={sharedDocIds}
                onChangeSelectedIds={(ids) => {
                  setSharedDocIds(ids);
                  setSharePostError(null);
                }}
                consentChecked={shareConsentChecked}
                onChangeConsentChecked={setShareConsentChecked}
                shareNotes={shareNotes}
                onChangeShareNotes={setShareNotes}
                compact={true}
              />
              {sharePostError && (
                <p className="text-[11px] text-rose-600">{sharePostError}</p>
              )}
              {sharedDocIds.length > 0 && (
                <button
                  type="button"
                  disabled={!shareConsentChecked || sharingPostPay}
                  onClick={async () => {
                    if (!shareConsentChecked) {
                      setSharePostError("Please confirm the sharing authorization checkbox first.");
                      return;
                    }
                    setSharingPostPay(true);
                    setSharePostError(null);
                    try {
                      const token =
                        typeof window !== "undefined"
                          ? localStorage.getItem("mediverse_session_token") || ""
                          : "";
                      const res = await fetch(
                        `/api/appointments/${encodeURIComponent(apt.id)}/shared-documents`,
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
                      const json = await res.json().catch(() => ({}));
                      if (res.ok) {
                        setAlreadySharedCount(sharedDocIds.length);
                      } else {
                        setSharePostError(json?.error || json?.detail || "Unable to share selected reports.");
                      }
                    } catch (e: any) {
                      setSharePostError(e?.message || "Network error while sharing reports.");
                    } finally {
                      setSharingPostPay(false);
                    }
                  }}
                  className="w-full py-2.5 rounded-2xl bg-[#20B8AD] hover:bg-[#19998f] disabled:opacity-50 text-white font-semibold text-xs transition-all"
                >
                  {sharingPostPay
                    ? "Sharing Reports..."
                    : `Share ${sharedDocIds.length} Selected Report${sharedDocIds.length === 1 ? "" : "s"} With ${apt.doctor_name}`}
                </button>
              )}
            </div>
          )}

          {/* Action CTAs */}
          <div className="space-y-2.5 pt-2">
            {apt?.meeting_link ? (
              <Link
                href={apt.meeting_link}
                className="w-full py-3.5 rounded-2xl bg-[#258FE5] hover:bg-[#163B63] text-white font-semibold text-xs transition-all flex items-center justify-center gap-2 shadow-editorial"
              >
                <Video className="w-4 h-4" />
                Join Video Consultation Room
              </Link>
            ) : null}

            <Link
              href="/patient/appointments"
              className="w-full py-3 rounded-2xl bg-[#163B63] hover:bg-[#163B63] text-white font-medium text-xs transition-all flex items-center justify-center gap-2"
            >
              <Calendar className="w-4 h-4" />
              View My Bookings & Schedule
            </Link>

            <Link
              href="/patient/payments"
              className="w-full py-2.5 rounded-2xl border border-[#CBD5E1] text-[#475569] hover:bg-[#F5F9FC] font-medium text-xs transition-all flex items-center justify-center gap-1.5"
            >
              <FileText className="w-3.5 h-3.5 text-[#64748B]" />
              View Payment History & Invoices
            </Link>
          </div>
            </>
          )}
        </div>

        {/* Back link */}
        <div className="text-center">
          <Link
            href="/ai-assistant"
            className="text-xs text-[#64748B] hover:text-[#163B63] transition-colors"
          >
            ← Return to Healthcare Home
          </Link>
        </div>
      </div>
    </div>
  );
}

export default function PaymentSuccessPage() {
  return (
    <Suspense
      fallback={
        <div className="min-h-screen flex items-center justify-center bg-[#F5F9FC]">
          <Loader2 className="w-8 h-8 animate-spin text-[#258FE5]" />
        </div>
      }
    >
      <PaymentSuccessContent />
    </Suspense>
  );
}
