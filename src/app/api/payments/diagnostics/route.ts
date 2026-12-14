import { NextRequest, NextResponse } from "next/server";
import { getPaymentMode } from "@/lib/paymentConfig";
import { fetchBackendWithRetry, getBackendApiUrl, isRemoteBackendUrl } from "@/lib/backendUrl";
import { getCashfreeServerConfig } from "@/lib/cashfreeServer";
import { getBackendAuthorizationHeader, requireAuth } from "@/lib/server-auth";

export const dynamic = "force-dynamic";

export async function GET(request: NextRequest) {
  const { user, error } = await requireAuth(request, ["admin"]);
  if (error) return error;

  const mode = getPaymentMode();
  const vercelCfg = getCashfreeServerConfig();
  const hasExplicitLocalConfig = Boolean(
    vercelCfg.appIdConfigured ||
      vercelCfg.secretConfigured ||
      process.env.CASHFREE_ENV ||
      process.env.CASHFREE_MODE
  );

  let backendDiag: any = null;
  const backendUrl = getBackendApiUrl();
  const authHeader = getBackendAuthorizationHeader(request, user);
  const delegatedToRemoteBackend = isRemoteBackendUrl(backendUrl) && !hasExplicitLocalConfig;

  try {
    const res = await fetchBackendWithRetry(`${backendUrl}/payments/diagnostics`, {
      cache: "no-store",
      headers: authHeader ? { Authorization: authHeader } : {},
      timeoutMs: 10000
    });
    if (res.ok) {
      backendDiag = await res.json();
    } else {
      backendDiag = { error: `Backend diagnostics returned HTTP ${res.status}` };
    }
  } catch (e: any) {
    backendDiag = { error: "Failed to query backend diagnostics: " + e.message };
  }

  const effectiveEnv = backendDiag?.cashfree_env || vercelCfg.environment;
  const backendEnv = String(backendDiag?.cashfree_env || "").toUpperCase();
  const environmentsMatch = delegatedToRemoteBackend
    ? Boolean(backendEnv && backendDiag?.config_valid)
    : Boolean(
        backendEnv &&
          vercelCfg.environment === backendEnv &&
          vercelCfg.environment !== "UNCONFIGURED" &&
          vercelCfg.environment !== "INVALID"
      );

  const issues: string[] = [];
  if (backendDiag?.error) issues.push(`backend_diagnostics: ${backendDiag.error}`);
  if (backendDiag?.config_error) issues.push(`backend_config: ${backendDiag.config_error}`);
  if (!delegatedToRemoteBackend) {
    if (vercelCfg.error) issues.push(`frontend_server_config: ${vercelCfg.error}`);
    if (backendEnv && vercelCfg.environment !== backendEnv) {
      issues.push(`environment_mismatch: backend=${backendEnv} vs frontend=${vercelCfg.environment}`);
    }
  }

  return NextResponse.json({
    status: issues.length === 0 && backendDiag?.config_valid && (delegatedToRemoteBackend || vercelCfg.valid) ? "healthy" : "attention_required",
    payment_provider: "cashfree",
    payment_mode: mode,
    effective_cashfree_env: effectiveEnv,
    frontend_checkout_mode:
      effectiveEnv === "PRODUCTION" || effectiveEnv === "SANDBOX"
        ? effectiveEnv.toLowerCase()
        : "unconfigured",
    parity: {
      environments_match: environmentsMatch,
      delegated_to_backend: delegatedToRemoteBackend,
      backend_ready: Boolean(backendDiag?.config_valid),
      vercel_server_ready: delegatedToRemoteBackend ? Boolean(backendDiag?.config_valid) : vercelCfg.valid,
      webhook_configured: Boolean(backendDiag?.webhook_configured),
      issues
    },
    vercel_environment: {
      environment: vercelCfg.environment,
      is_production: vercelCfg.isProduction,
      config_valid: vercelCfg.valid,
      config_error: vercelCfg.error || null,
      base_url: vercelCfg.baseUrl,
      app_id_configured: vercelCfg.appIdConfigured,
      app_id_type: vercelCfg.appIdType,
      secret_configured: vercelCfg.secretConfigured,
      secret_type: vercelCfg.secretType,
      webhook_configured: vercelCfg.webhookConfigured
    },
    backend_environment: backendDiag,
    deployment_version: "2026.12.01-phase3-strict"
  });
}
