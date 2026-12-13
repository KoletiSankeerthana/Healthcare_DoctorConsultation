import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/dbBridge";
import { getBackendAuthorizationHeader, requireAuth } from "@/lib/server-auth";
import { sendAppointmentConfirmationEmails, sendPaymentReceiptEmail } from "@/lib/emailService";
import {
  extractErrorMessage,
  fetchBackendWithRetry,
  getBackendApiUrl,
  isForeignLocalServerResponse,
  isLocalPythonBridgeAllowed,
  isRemoteBackendUrl
} from "@/lib/backendUrl";

export const dynamic = "force-dynamic";

const NO_STORE_HEADERS = {
  "Cache-Control": "no-store, no-cache, must-revalidate"
};

async function dispatchFallbackSeparatedEmails(data: any, user: any) {
  const backendEmails = data?.email_results || {};
  if (data?.payment && !backendEmails?.payment_receipt_patient?.success) {
    const p = data.payment;
    const o = data.order || {};
    const apt = data.appointment || {};
    const meta = o.metadata || o.metadata_json || {};
    const bp = meta.booking_payload || {};
    const patEmail = apt.patient_email || bp.patient_email || user?.email;
    const patName = apt.patient_name || bp.patient_name || user?.full_name || "Patient";
    if (patEmail) {
      await sendPaymentReceiptEmail({
        paymentId: p.id,
        orderId: o.id || p.order_id || p.cf_order_id,
        orderReference: o.order_reference || p.cf_order_id || p.id,
        cfOrderId: p.cf_order_id,
        cfPaymentId: p.cf_payment_id,
        amount: Number(p.amount || o.total_amount || 0),
        consultationAmount: Number(o.subtotal ?? meta.consultation_amount ?? p.amount ?? 0),
        platformFee: Number(o.platform_fee ?? meta.platform_fee ?? 10),
        currency: p.currency || "INR",
        paymentDate: p.payment_completion_time || p.updated_at || p.created_at,
        patientName: patName,
        patientEmail: patEmail,
        doctorName: apt.doctor_name || meta.doctor_name || "Consulting Doctor",
        appointmentReference: apt.appointment_reference || apt.reference || o.order_reference,
        appointmentId: apt.id
      }).catch((err) => {
        console.warn("[Payment API] Fallback payment receipt dispatch warning:", err?.message || err);
      });
    }
  }
  if (data?.appointment && !data?.reconciliation_required) {
    const patRes = backendEmails?.appointment_confirmation?.patient;
    const docRes = backendEmails?.appointment_confirmation?.doctor;
    const patDone = Boolean(patRes?.success || patRes?.status === "duplicate");
    const docDone = Boolean(docRes?.success || docRes?.status === "duplicate");
    if (!patDone || !docDone) {
      await sendAppointmentConfirmationEmails(data.appointment).catch((err) => {
        console.warn("[Payment API] Fallback appointment confirmation dispatch warning:", err?.message || err);
      });
    }
  }
}

export async function POST(request: NextRequest) {
  try {
    const { user, error } = await requireAuth(request);
    if (error) return error;
    const body = await request.json();

    const activeOrderId = body.cf_order_id || body.order_id || body.razorpay_order_id;
    if (!activeOrderId) {
      return NextResponse.json(
        { error: "Missing required Cashfree order identifier." },
        { status: 400 }
      );
    }

    const payload = {
      ...body,
      cf_order_id: activeOrderId,
      user_id: user.id
    };

    const backendUrl = getBackendApiUrl();
    const authHeader = getBackendAuthorizationHeader(request, user);

    // 1. Authoritative server-side FastAPI verification + DB persistence + email dispatch
    try {
      const fastApiRes = await fetchBackendWithRetry(`${backendUrl}/payments/verify`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(authHeader ? { Authorization: authHeader } : {})
        },
        body: JSON.stringify(payload),
        timeoutMs: 25000
      });

      const rawVerifyText = await fastApiRes.text().catch(() => "");
      let data: any = {};
      try {
        data = rawVerifyText ? JSON.parse(rawVerifyText) : {};
      } catch {
        data = {};
      }
      if (fastApiRes.ok && data.success) {
        await dispatchFallbackSeparatedEmails(data, user);
        return NextResponse.json(data, { status: 200, headers: NO_STORE_HEADERS });
      }
      const allowLocalFallback =
        isLocalPythonBridgeAllowed(backendUrl) &&
        isForeignLocalServerResponse(fastApiRes.status, data, rawVerifyText);
      if (!allowLocalFallback && (isRemoteBackendUrl(backendUrl) || [400, 401, 403, 404, 409, 422].includes(fastApiRes.status))) {
        return NextResponse.json(
          { success: false, error: extractErrorMessage(data, "Payment verification failed on gateway.") },
          { status: fastApiRes.status || 400, headers: NO_STORE_HEADERS }
        );
      }
    } catch (e: any) {
      console.warn("[Payment API] FastAPI verify call failed:", e.message);
      if (isRemoteBackendUrl(backendUrl)) {
        return NextResponse.json(
          {
            success: false,
            error: "Verification request timed out. If your payment succeeded, please check Bookings or refresh status safely (your transaction is protected via Cashfree webhook reconciliation)."
          },
          { status: 503, headers: NO_STORE_HEADERS }
        );
      }
    }

    // 2. Local SQLite Python DB bridge (local dev only)
    const result = callDbBridge("payment_verify", [user.id], payload);
    if (result && result.success) {
      await dispatchFallbackSeparatedEmails(result, user);
      return NextResponse.json(result, { status: 200, headers: NO_STORE_HEADERS });
    }

    return NextResponse.json(
      {
        success: false,
        error: result?.error || "Payment has not yet been verified by Cashfree."
      },
      { status: 400, headers: NO_STORE_HEADERS }
    );
  } catch (err: any) {
    console.error("[Payment API] /api/payments/verify error:", err);
    return NextResponse.json(
      { error: err.message || "Internal server error during payment verification." },
      { status: 500 }
    );
  }
}
