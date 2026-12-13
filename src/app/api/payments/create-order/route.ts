import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/dbBridge";
import { getBackendAuthorizationHeader, requireAuth } from "@/lib/server-auth";
import { getPaymentMode } from "@/lib/paymentConfig";
import { getCashfreeServerConfig } from "@/lib/cashfreeServer";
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

function validateBackendEnvironmentParity(orderData: any, backendUrl: string): string | null {
  if (!orderData || orderData.payment_mode === "mock" || orderData.is_mock) {
    return null;
  }
  const localCfg = getCashfreeServerConfig();
  const hasExplicitLocalConfig = Boolean(
    localCfg.appIdConfigured ||
      localCfg.secretConfigured ||
      process.env.CASHFREE_ENV ||
      process.env.CASHFREE_MODE
  );
  // When Vercel delegates Cashfree order creation to the Render backend and holds no local gateway keys,
  // trust the backend's authoritative cashfree_environment rather than blocking checkout.
  if (isRemoteBackendUrl(backendUrl) && !hasExplicitLocalConfig) {
    return null;
  }
  if (!localCfg.valid) {
    return localCfg.error || "Cashfree gateway configuration is invalid on the frontend server.";
  }
  const expectedEnv = localCfg.environment.toLowerCase();
  const returnedEnv = String(orderData.cashfree_environment || "").toLowerCase();
  if (returnedEnv !== expectedEnv) {
    return (
      `Cashfree environment mismatch detected: Next.js is configured for '${expectedEnv}' ` +
      `while the backend service returned '${returnedEnv || "unknown"}'. Restart the backend server so it reloads .env.`
    );
  }
  return null;
}

export async function POST(request: NextRequest) {
  try {
    const { user, error } = await requireAuth(request);
    if (error) return error;
    const body = await request.json();
    const paymentMode = getPaymentMode();
    const backendUrl = getBackendApiUrl();
    const authHeader = getBackendAuthorizationHeader(request, user);

    const payload = {
      ...body,
      user_id: user.id,
      payment_mode: paymentMode,
      patient_name: body.patient_name || user.full_name || "Patient",
      patient_email: body.patient_email || user.email || "patient@healvia.org",
      patient_phone: body.patient_phone || user.phone || "9876543210"
    };

    console.info(`[Payment API] Creating Cashfree order for user=${user.id}, doctor_id=${payload.doctor_id}, mode=${paymentMode}`);

    // 1. Authoritative FastAPI backend order creation
    try {
      const fastApiRes = await fetchBackendWithRetry(`${backendUrl}/payments/create-order`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(authHeader ? { Authorization: authHeader } : {})
        },
        body: JSON.stringify(payload),
        timeoutMs: 22000
      });

      if (fastApiRes.ok) {
        const data = await fastApiRes.json();
        const parityError = validateBackendEnvironmentParity(data, backendUrl);
        if (parityError) {
          console.error("[Payment API]", parityError);
          return NextResponse.json({ success: false, error: parityError }, { status: 500, headers: NO_STORE_HEADERS });
        }
        console.info(
          `[Payment API] Order created via FastAPI: order_id=${data.order_id}, cf_order=${data.cf_order_id}, env=${data.cashfree_environment}, session_created=${Boolean(data.payment_session_id)}`
        );
        return NextResponse.json(data, { status: 201, headers: NO_STORE_HEADERS });
      } else {
        const rawErrText = await fastApiRes.text().catch(() => "");
        let errData: any = {};
        try {
          errData = rawErrText ? JSON.parse(rawErrText) : {};
        } catch {
          errData = {};
        }
        console.warn(`[Payment API] FastAPI /payments/create-order returned ${fastApiRes.status}:`, errData);
        const allowLocalFallback =
          isLocalPythonBridgeAllowed(backendUrl) &&
          isForeignLocalServerResponse(fastApiRes.status, errData, rawErrText);
        if (!allowLocalFallback && (isRemoteBackendUrl(backendUrl) || [400, 401, 403, 404, 409, 422].includes(fastApiRes.status))) {
          return NextResponse.json(
            { success: false, error: extractErrorMessage(errData, "Unable to create payment order.") },
            { status: fastApiRes.status, headers: NO_STORE_HEADERS }
          );
        }
      }
    } catch (e: any) {
      console.warn("[Payment API] FastAPI call failed:", e.message);
      if (isRemoteBackendUrl(backendUrl)) {
        return NextResponse.json(
          {
            success: false,
            error: "Payment server is temporarily waking up or unreachable. Please retry in a few seconds before paying."
          },
          { status: 503, headers: NO_STORE_HEADERS }
        );
      }
    }

    // 2. Direct Python DB bridge fallback (local dev only)
    try {
      const result = callDbBridge("payment_create_order", [user.id], payload);
      if (result && result.success && result.payment_session_id) {
        const parityError = validateBackendEnvironmentParity(result, backendUrl);
        if (parityError) {
          console.error("[Payment API]", parityError);
          return NextResponse.json({ success: false, error: parityError }, { status: 500, headers: NO_STORE_HEADERS });
        }
        console.info(
          `[Payment API] Order created via DB Bridge: order_id=${result.order_id}, cf_order=${result.cf_order_id}, env=${result.cashfree_environment}, session_created=true`
        );
        return NextResponse.json(result, { status: 201, headers: NO_STORE_HEADERS });
      }
      if (result && result.error) {
        return NextResponse.json(
          { success: false, error: result.error },
          { status: 400, headers: NO_STORE_HEADERS }
        );
      }
    } catch (bridgeErr: any) {
      console.warn("[Payment API] DB Bridge unavailable on serverless:", bridgeErr.message);
    }

    return NextResponse.json(
      {
        success: false,
        error: "Unable to create persisted payment order: backend payment service is unreachable."
      },
      { status: 503, headers: NO_STORE_HEADERS }
    );
  } catch (err: any) {
    console.error("[Payment API] /api/payments/create-order error:", err);
    return NextResponse.json(
      { error: err.message || "Internal server error creating payment order." },
      { status: 500 }
    );
  }
}
