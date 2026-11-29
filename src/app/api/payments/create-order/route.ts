import { NextRequest, NextResponse } from "next/server";
import crypto from "crypto";
import { callDbBridge } from "@/lib/dbBridge";
import { requireAuth } from "@/lib/server-auth";
import { getPaymentMode } from "@/lib/paymentConfig";
import { getBackendApiUrl } from "@/lib/backendUrl";
import { createCashfreeOrderDirect, isCashfreeProduction } from "@/lib/cashfreeServer";

const BACKEND_URL = getBackendApiUrl();

export async function POST(request: NextRequest) {
  try {
    const { user, error } = await requireAuth(request);
    if (error) return error;
    const body = await request.json();
    const paymentMode = getPaymentMode();

    const payload = {
      ...body,
      user_id: user.id,
      payment_mode: paymentMode,
      patient_name: body.patient_name || user.full_name || "Patient",
      patient_email: body.patient_email || user.email || "patient@healvia.org",
      patient_phone: body.patient_phone || user.phone || "9876543210"
    };

    console.info(`[Payment API] Creating Cashfree order for user=${user.id}, doctor_id=${payload.doctor_id}, mode=${paymentMode}`);

    // 1. Try FastAPI backend over HTTP
    try {
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 12000);
      const sessionToken = user.session_token || request.cookies.get("mediverse_session")?.value;
      const fastApiRes = await fetch(`${BACKEND_URL}/payments/create-order`, {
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
        console.info(`[Payment API] Order created via FastAPI: order_id=${data.order_id}, cf_order=${data.cf_order_id}`);
        return NextResponse.json(data, { status: 201 });
      } else {
        const errData = await fastApiRes.json().catch(() => ({}));
        console.warn(`[Payment API] FastAPI /payments/create-order returned ${fastApiRes.status}:`, errData);
      }
    } catch (e: any) {
      console.warn("[Payment API] FastAPI call timed out or unreachable, trying direct gateway / DB bridge fallback:", e.message);
    }

    // 2. Direct Python DB bridge fallback (local dev)
    try {
      const result = callDbBridge("payment_create_order", [user.id], payload);
      if (result && result.success && result.payment_session_id) {
        console.info(`[Payment API] Order created via DB Bridge: order_id=${result.order_id}, cf_order=${result.cf_order_id}`);
        return NextResponse.json(result, { status: 201 });
      }
    } catch (bridgeErr: any) {
      console.warn("[Payment API] DB Bridge unavailable on serverless:", bridgeErr.message);
    }

    // 3. Direct Server-Side Cashfree Gateway Call (Vercel Serverless Resilient Fallback)
    const cfOrderId = `cf_ord_${crypto.randomBytes(8).toString("hex")}`;
    const orderId = `ord-${crypto.randomBytes(6).toString("hex")}`;
    const todayStr = new Date().toISOString().slice(0, 10).replace(/-/g, "");
    const orderRef = `ORD-${todayStr}-${crypto.randomBytes(3).toString("hex").toUpperCase()}`;

    // Pricing calculation
    const rawFee = typeof payload.amount === "number" && payload.amount > 0 ? payload.amount : 500.0;
    const totalAmount = Math.max(round2(rawFee), 1.0);

    const directResult = await createCashfreeOrderDirect({
      orderId: cfOrderId,
      amount: totalAmount,
      currency: "INR",
      customerId: user.id || "cust_pat_101",
      customerName: payload.patient_name,
      customerEmail: payload.patient_email,
      customerPhone: payload.patient_phone,
      orderNote: `Healvia Consultation ${orderRef}`
    });

    if (directResult.success && directResult.paymentSessionId) {
      console.info(`[Payment API] Order created directly with Cashfree PG: cf_order=${cfOrderId}, session=${directResult.paymentSessionId.slice(0, 20)}...`);
      const cashfreeEnv = isCashfreeProduction() ? "production" : "sandbox";

      return NextResponse.json(
        {
          success: true,
          payment_mode: "cashfree",
          is_mock: false,
          order_id: orderId,
          order_reference: orderRef,
          cf_order_id: cfOrderId,
          payment_session_id: directResult.paymentSessionId,
          amount: totalAmount,
          currency: "INR",
          cashfree_environment: cashfreeEnv,
          message: "Cashfree payment order initialized.",
          customer_details: {
            customer_id: user.id,
            customer_name: payload.patient_name,
            customer_email: payload.patient_email,
            customer_phone: payload.patient_phone
          }
        },
        { status: 201 }
      );
    }

    return NextResponse.json(
      { error: directResult.error || "Unable to initialize Cashfree payment order on gateway." },
      { status: 400 }
    );
  } catch (err: any) {
    console.error("[Payment API] /api/payments/create-order error:", err);
    return NextResponse.json(
      { error: err.message || "Internal server error creating payment order." },
      { status: 500 }
    );
  }
}

function round2(num: number): number {
  return Math.round(num * 100) / 100;
}
