import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/dbBridge";
import { requireAuth } from "@/lib/server-auth";
import { getPaymentMode } from "@/lib/paymentConfig";
import { getBackendApiUrl } from "@/lib/backendUrl";

const BACKEND_URL = getBackendApiUrl();

export async function POST(request: NextRequest) {
  try {
    const { user, error } = requireAuth(request);
    if (error) return error;
    const body = await request.json();
    const paymentMode = getPaymentMode();

    const payload = {
      ...body,
      user_id: user.id,
      payment_mode: paymentMode,
      patient_name: body.patient_name || user.full_name,
      patient_email: body.patient_email || user.email,
      patient_phone: body.patient_phone || user.phone
    };

    console.info(`[Payment API] Creating Cashfree order for user=${user.id}, doctor_id=${payload.doctor_id}, mode=${paymentMode}`);

    // 1. Try FastAPI backend over HTTP
    try {
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 8000);
      const fastApiRes = await fetch(`${BACKEND_URL}/payments/create-order`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
        signal: controller.signal
      });
      clearTimeout(timeoutId);

      if (fastApiRes.ok) {
        const data = await fastApiRes.json();
        console.info(`[Payment API] Order created via FastAPI: order_id=${data.order_id}, cf_order=${data.cf_order_id}`);
        return NextResponse.json(data, { status: 201 });
      } else {
        const errData = await fastApiRes.json().catch(() => ({}));
        console.warn(`[Payment API] FastAPI /payments/create-order returned ${fastApiRes.status}:`, errData);
      }
    } catch (e: any) {
      console.warn("[Payment API] FastAPI call timed out or unreachable, trying DB bridge fallback:", e.message);
    }

    // 2. Direct Python DB bridge fallback
    const result = callDbBridge("payment_create_order", [user.id], payload);

    if (!result || !result.success) {
      console.warn(`[Payment API] Order creation failed via DB Bridge: ${result?.error}`);
      return NextResponse.json(
        { error: result?.error || "Unable to initialize Cashfree payment order on gateway." },
        { status: 400 }
      );
    }

    console.info(`[Payment API] Order created via DB Bridge: order_id=${result.order_id}, cf_order=${result.cf_order_id}`);
    return NextResponse.json(result, { status: 201 });
  } catch (err: any) {
    console.error("[Payment API] /api/payments/create-order error:", err);
    return NextResponse.json(
      { error: err.message || "Internal server error creating payment order." },
      { status: 500 }
    );
  }
}
