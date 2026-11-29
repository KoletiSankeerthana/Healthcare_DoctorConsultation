import { NextResponse } from "next/server";
import { getPaymentMode } from "@/lib/paymentConfig";
import { getBackendApiUrl } from "@/lib/backendUrl";
import { isCashfreeProduction } from "@/lib/cashfreeServer";

export const dynamic = "force-dynamic";

export async function GET() {
  const mode = getPaymentMode();
  let env = isCashfreeProduction() ? "production" : "sandbox";

  try {
    const backendUrl = getBackendApiUrl();
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 2000);
    const res = await fetch(`${backendUrl}/payments/diagnostics`, {
      signal: controller.signal
    });
    clearTimeout(timeoutId);
    if (res.ok) {
      const data = await res.json();
      if (data?.cashfree_env) {
        env = data.cashfree_env.toLowerCase();
      }
    }
  } catch (e) {
    // Fallback to local auto-detection
  }

  return NextResponse.json({
    payment_mode: mode,
    is_mock: mode === "mock",
    cashfree_env: env
  });
}
