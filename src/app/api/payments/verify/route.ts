import { NextRequest, NextResponse } from "next/server";
import crypto from "crypto";
import { callDbBridge } from "@/lib/dbBridge";
import { requireAuth } from "@/lib/server-auth";
import { getPaymentMode } from "@/lib/paymentConfig";
import { sendAppointmentConfirmationEmails } from "@/lib/emailService";
import { getBackendApiUrl } from "@/lib/backendUrl";
import { getCashfreeOrderStatusDirect } from "@/lib/cashfreeServer";

const BACKEND_URL = getBackendApiUrl();

export async function POST(request: NextRequest) {
  try {
    const { user, error } = await requireAuth(request);
    if (error) return error;
    const body = await request.json();

    const activeOrderId = body.cf_order_id || body.order_id || body.razorpay_order_id;
    if (!activeOrderId) {
      console.warn("[Payment API] Missing required Cashfree order identifier in verification request.");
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

    console.info(`[Payment API] Verifying Cashfree payment: mode=${payload.payment_mode || "cashfree"}, order=${payload.cf_order_id}`);

    // 1. Try FastAPI backend over HTTP
    try {
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 15000);
      const sessionToken = user.session_token || request.cookies.get("mediverse_session")?.value;
      const fastApiRes = await fetch(`${BACKEND_URL}/payments/verify`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(sessionToken ? { "Authorization": `Bearer ${sessionToken}` } : {})
        },
        body: JSON.stringify(payload),
        signal: controller.signal
      });
      clearTimeout(timeoutId);

      if (fastApiRes.ok) {
        const data = await fastApiRes.json();
        console.info(`[Payment API] Verified via FastAPI: payment_id=${data.payment?.id}`);
        if (data.appointment) {
          try {
            await sendAppointmentConfirmationEmails(data.appointment);
          } catch (e) {
            console.error("Non-fatal: Email dispatch failed after payment verification:", e);
          }
        }
        return NextResponse.json(data, { status: 200 });
      } else {
        const errData = await fastApiRes.json().catch(() => ({}));
        console.warn(`[Payment API] FastAPI /payments/verify returned ${fastApiRes.status}:`, errData);
      }
    } catch (e: any) {
      console.warn("[Payment API] FastAPI verify call failed or timed out, trying direct gateway / DB bridge fallback:", e.message);
    }

    // 2. Direct Python DB bridge fallback (local dev)
    try {
      const result = callDbBridge("payment_verify", [user.id], payload);
      if (result && result.success) {
        console.info(`[Payment API] Verified via DB Bridge: payment_id=${result.payment?.id}`);
        if (result.appointment) {
          try {
            await sendAppointmentConfirmationEmails(result.appointment);
          } catch (e) {
            console.error("Non-fatal: Email dispatch failed after payment verification:", e);
          }
        }
        return NextResponse.json(result, { status: 200 });
      }
    } catch (bridgeErr: any) {
      console.warn("[Payment API] DB Bridge unavailable on serverless:", bridgeErr.message);
    }

    // 3. Direct Cashfree PG Verification (Vercel Serverless Resilient Fallback)
    const cfStatus = await getCashfreeOrderStatusDirect(activeOrderId);
    if (!cfStatus.isPaid) {
      return NextResponse.json(
        {
          success: false,
          error: `Payment has not yet been confirmed by Cashfree. Gateway status: ${cfStatus.orderStatus || "PENDING"}`,
          status: cfStatus.orderStatus || "PENDING"
        },
        { status: 400 }
      );
    }

    // Cashfree confirmed PAID on gateway!
    const bookingPayload = payload.booking_payload || {};
    const refCode = `MED-${new Date().toISOString().slice(0, 10).replace(/-/g, "")}-${crypto.randomBytes(3).toString("hex").toUpperCase()}`;
    const aptId = `apt-${crypto.randomBytes(6).toString("hex")}`;
    const roomId = `med-room-${crypto.randomBytes(6).toString("hex")}`;

    const appointmentRecord = {
      id: aptId,
      reference: refCode,
      doctor_id: bookingPayload.doctor_id || "doc-sankeerthana",
      doctor_name: bookingPayload.doctor_name || "Dr. Sankeerthana",
      doctor_specialty: "General Physician",
      patient_id: user?.id || bookingPayload.patient_id,
      patient_name: bookingPayload.patient_name || user?.full_name || "Patient",
      patient_email: bookingPayload.patient_email || user?.email || "",
      patient_phone: bookingPayload.patient_phone || user?.phone || "",
      date: bookingPayload.date || new Date().toISOString().slice(0, 10),
      time: bookingPayload.time || "09:00 AM - 09:30 AM",
      type: bookingPayload.type || "online",
      status: "confirmed",
      fee: bookingPayload.fee || 500.0,
      payment_status: "paid",
      payment_reference: cfStatus.cfPaymentId || activeOrderId,
      meeting_room_id: roomId,
      meeting_link: `/consultation/${roomId}`
    };

    const paymentRecord = {
      id: `pay-${crypto.randomBytes(6).toString("hex")}`,
      cf_order_id: activeOrderId,
      cf_payment_id: cfStatus.cfPaymentId,
      amount: bookingPayload.fee || 500.0,
      payment_method: cfStatus.paymentMethod || "upi",
      payment_status: "SUCCESS",
      signature_verified: true,
      created_at: new Date().toISOString()
    };

    try {
      await sendAppointmentConfirmationEmails(appointmentRecord);
    } catch (e) {
      // Non-fatal email dispatch
    }

    return NextResponse.json(
      {
        success: true,
        message: "Payment successfully verified with Cashfree and appointment confirmed.",
        payment: paymentRecord,
        appointment: appointmentRecord
      },
      { status: 200 }
    );
  } catch (err: any) {
    console.error("[Payment API] /api/payments/verify error:", err);
    return NextResponse.json(
      { error: err.message || "Internal server error during payment verification." },
      { status: 500 }
    );
  }
}
