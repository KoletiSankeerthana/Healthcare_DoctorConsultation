import { NextResponse } from "next/server";
import { getPaymentMode } from "@/lib/paymentConfig";
import { getBackendApiUrl } from "@/lib/backendUrl";
import { isCashfreeProduction, getCashfreeBaseUrl } from "@/lib/cashfreeServer";

export const dynamic = "force-dynamic";

export async function GET() {
  const mode = getPaymentMode();
  const nextAppId = (process.env.CASHFREE_APP_ID || "").trim();
  const nextSec = (process.env.CASHFREE_SECRET_KEY || "").trim();
  const nextIsProd = isCashfreeProduction();

  let backendDiag: any = null;
  const backendUrl = getBackendApiUrl();

  try {
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 4000);
    const res = await fetch(`${backendUrl}/payments/diagnostics`, {
      signal: controller.signal
    });
    clearTimeout(timeoutId);
    if (res.ok) {
      backendDiag = await res.json();
    }
  } catch (e: any) {
    backendDiag = { error: "Failed to query backend diagnostics: " + e.message };
  }

  const effectiveEnv = backendDiag?.cashfree_env || (nextIsProd ? "PRODUCTION" : "SANDBOX");

  return NextResponse.json({
    status: "ok",
    payment_provider: "cashfree",
    payment_mode: mode,
    effective_cashfree_env: effectiveEnv,
    frontend_checkout_mode: effectiveEnv.toLowerCase(),
    vercel_environment: {
      is_production: nextIsProd,
      base_url: getCashfreeBaseUrl(),
      app_id_configured: bool(nextAppId),
      app_id_type: nextAppId && !nextAppId.toUpperCase().startsWith("TEST") ? "production" : (nextAppId ? "sandbox" : "default_fallback"),
      app_id_prefix: nextAppId ? nextAppId.slice(0, 6) + "..." : "[DEFAULT_FALLBACK]",
      secret_configured: bool(nextSec),
      secret_type: nextSec.startsWith("cfsk_ma_prod_") || nextSec.startsWith("fsk_ma_prod_") ? "production" : "sandbox_or_default"
    },
    backend_environment: backendDiag,
    deployment_version: "2026.11.29-prod-v2"
  });
}

function bool(val: any): boolean {
  return Boolean(val);
}
