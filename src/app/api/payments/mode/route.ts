import { NextResponse } from "next/server";
import { getPaymentMode } from "@/lib/paymentConfig";
import { fetchBackendWithRetry, getBackendApiUrl, isRemoteBackendUrl } from "@/lib/backendUrl";
import { getCashfreeServerConfig } from "@/lib/cashfreeServer";

export const dynamic = "force-dynamic";

export async function GET() {
  const localMode = getPaymentMode();
  const localCfg = getCashfreeServerConfig();
  const backendUrl = getBackendApiUrl();
  const hasExplicitLocalConfig = Boolean(
    localCfg.appIdConfigured ||
      localCfg.secretConfigured ||
      process.env.CASHFREE_ENV ||
      process.env.CASHFREE_MODE
  );

  try {
    const res = await fetchBackendWithRetry(`${backendUrl}/payments/mode`, {
      cache: "no-store",
      timeoutMs: 12000
    });
    if (res.ok) {
      const data = await res.json();
      const backendEnv = String(data?.cashfree_env || "").toLowerCase();
      // Only flag environment_mismatch when Next.js itself explicitly configures conflicting Cashfree env/keys.
      // Deployed Vercel delegates Cashfree operations to Render and typically holds no gateway secrets locally.
      const envMismatch = Boolean(
        hasExplicitLocalConfig &&
          localCfg.environment !== "UNCONFIGURED" &&
          localCfg.environment !== "INVALID" &&
          backendEnv &&
          backendEnv !== "unconfigured" &&
          localCfg.environment.toLowerCase() !== backendEnv
      );
      return NextResponse.json({
        payment_mode: data?.payment_mode || localMode,
        is_mock: Boolean(data?.is_mock),
        cashfree_env: backendEnv || "unconfigured",
        configured: Boolean(data?.configured),
        environment_mismatch: envMismatch,
        ...(data?.error ? { error: data.error } : {})
      });
    }
  } catch {
    // Backend unavailable; avoid false production/mismatch error when Vercel delegates to Render
  }

  if (isRemoteBackendUrl(backendUrl) && !hasExplicitLocalConfig) {
    return NextResponse.json({
      payment_mode: localMode,
      is_mock: localMode === "mock",
      cashfree_env: "unconfigured",
      configured: false,
      environment_mismatch: false,
      backend_waking: true
    });
  }

  const fallbackEnv =
    localCfg.environment === "PRODUCTION" || localCfg.environment === "SANDBOX"
      ? localCfg.environment.toLowerCase()
      : "unconfigured";

  return NextResponse.json({
    payment_mode: localMode,
    is_mock: localMode === "mock",
    cashfree_env: fallbackEnv,
    configured: localCfg.valid,
    environment_mismatch: false,
    ...(localCfg.error ? { error: localCfg.error } : {})
  });
}
