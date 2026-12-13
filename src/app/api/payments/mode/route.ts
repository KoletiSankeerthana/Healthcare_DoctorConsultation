import { NextResponse } from "next/server";
import { getPaymentMode } from "@/lib/paymentConfig";
import { getBackendApiUrl } from "@/lib/backendUrl";
import { getCashfreeServerConfig } from "@/lib/cashfreeServer";

export const dynamic = "force-dynamic";

export async function GET() {
  const localMode = getPaymentMode();
  const localCfg = getCashfreeServerConfig();
  const backendUrl = getBackendApiUrl();

  try {
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 3500);
    const res = await fetch(`${backendUrl}/payments/mode`, {
      cache: "no-store",
      signal: controller.signal
    });
    clearTimeout(timeoutId);
    if (res.ok) {
      const data = await res.json();
      const backendEnv = String(data?.cashfree_env || "").toLowerCase();
      return NextResponse.json({
        payment_mode: data?.payment_mode || localMode,
        is_mock: Boolean(data?.is_mock),
        cashfree_env: backendEnv || "unconfigured",
        configured: Boolean(data?.configured),
        environment_mismatch:
          localCfg.environment !== "UNCONFIGURED" &&
          backendEnv !== "unconfigured" &&
          localCfg.environment.toLowerCase() !== backendEnv,
        ...(data?.error ? { error: data.error } : {})
      });
    }
  } catch {
    // Backend unavailable; report local server config without silent sandbox downgrade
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
