import { NextResponse } from "next/server";

/**
 * Authoritative Backend API URL resolver for Healvia Healthcare Platform.
 * Resolves the FastAPI backend API v1 URL across all environments (Vercel, Render, Localhost).
 */
export function getBackendApiUrl(): string {
  let url = (process.env.BACKEND_API_URL || "").trim();

  if (!url) {
    if (process.env.NODE_ENV === "production") {
      return "https://healthcare-doctorconsultation.onrender.com/api/v1";
    }
    return "http://127.0.0.1:8000/api/v1";
  }

  // Strip trailing slashes
  url = url.replace(/\/+$/, "");

  // If user entered bare domain without /api/v1, append /api/v1
  if (!url.endsWith("/api/v1")) {
    if (url.endsWith("/api")) {
      url = `${url}/v1`;
    } else {
      url = `${url}/api/v1`;
    }
  }

  return url;
}

export function isRemoteBackendUrl(url: string = getBackendApiUrl()): boolean {
  return !url.includes("127.0.0.1") && !url.includes("localhost");
}

/**
 * Returns true strictly on localhost developer environments (not on Vercel serverless
 * and not when targeting a remote backend such as Render).
 */
export function isLocalPythonBridgeAllowed(url: string = getBackendApiUrl()): boolean {
  if (
    process.env.VERCEL === "1" ||
    Boolean(process.env.VERCEL) ||
    Boolean(process.env.VERCEL_ENV) ||
    process.env.ENVIRONMENT === "production"
  ) {
    return false;
  }
  return !isRemoteBackendUrl(url);
}

export function extractErrorMessage(payload: unknown, fallback: string): string {
  if (!payload) return fallback;
  if (typeof payload === "string") {
    const trimmed = payload.trim();
    return trimmed || fallback;
  }
  if (Array.isArray(payload)) {
    const parts = payload
      .map((item) => extractErrorMessage(item, ""))
      .filter(Boolean);
    return parts.length > 0 ? parts.join("; ") : fallback;
  }
  if (typeof payload === "object") {
    const obj = payload as Record<string, unknown>;
    const candidate = obj.detail ?? obj.error ?? obj.message ?? obj.msg;
    if (candidate !== undefined && candidate !== payload) {
      return extractErrorMessage(candidate, fallback);
    }
  }
  return fallback;
}

export function isForeignLocalServerResponse(status: number, parsed: any, rawText: string = ""): boolean {
  const code = String(parsed?.code || parsed?.error?.code || "").toUpperCase();
  if (status === 401 && code === "TOKEN_INVALID") {
    return true;
  }
  if (status === 422 && (code === "VALIDATION_ERROR" || rawText.includes("Extra inputs are not permitted"))) {
    return true;
  }
  if (status === 404 && (code === "NOT_FOUND" || parsed?.detail === "Not Found")) {
    return true;
  }
  return false;
}

export async function readBackendErrorDetail(res: Response, fallback: string): Promise<string> {
  try {
    const raw = await res.text();
    if (!raw) return fallback;
    try {
      const parsed = JSON.parse(raw);
      return extractErrorMessage(parsed, fallback);
    } catch {
      return fallback;
    }
  } catch {
    return fallback;
  }
}

export function backendErrorResponse(err: unknown, serviceLabel: string = "Backend service"): NextResponse {
  const msg = err instanceof Error ? err.message : String(err || "");
  const name = err instanceof Error ? err.name : "";
  const isTimeout = name === "AbortError" || name === "TimeoutError" || /abort|timed out|timeout/i.test(msg);
  if (isTimeout) {
    return NextResponse.json(
      { error: `${serviceLabel} timed out while responding. Please retry shortly.`, error_code: "BACKEND_TIMEOUT" },
      { status: 504 }
    );
  }
  return NextResponse.json(
    { error: `${serviceLabel} is temporarily unavailable.`, error_code: "BACKEND_UNAVAILABLE" },
    { status: 503 }
  );
}

export async function forwardJsonResponse(
  res: Response,
  fallbackError: string = "Upstream backend request failed."
): Promise<NextResponse> {
  const raw = await res.text();
  if (!res.ok) {
    let errMsg = fallbackError;
    let errCode: string | undefined;
    if (raw) {
      try {
        const errJson = JSON.parse(raw);
        errMsg = extractErrorMessage(errJson, fallbackError);
        errCode = errJson?.error_code || (typeof errJson?.error === "object" ? errJson?.error?.code : undefined);
      } catch {
        errMsg = fallbackError;
      }
    }
    if (res.status === 404 && /^not found$/i.test(String(errMsg || "").trim())) {
      errMsg = fallbackError;
      errCode = errCode || "BACKEND_ENDPOINT_NOT_FOUND";
    }
    return NextResponse.json({ error: errMsg, ...(errCode ? { error_code: errCode } : {}) }, { status: res.status });
  }

  if (!raw) {
    return NextResponse.json({ success: true }, { status: res.status });
  }
  try {
    const parsed = JSON.parse(raw);
    return NextResponse.json(parsed, { status: res.status });
  } catch {
    return NextResponse.json(
      { error: "Received an invalid response from backend service." },
      { status: 502 }
    );
  }
}

export async function fetchBackendWithRetry(
  url: string,
  init: RequestInit & { timeoutMs?: number; maxAttempts?: number; retryDelayMs?: number } = {}
): Promise<Response> {
  const { timeoutMs = 15000, maxAttempts: customAttempts, retryDelayMs = 1000, ...fetchInit } = init;
  const maxAttempts = customAttempts ?? (isRemoteBackendUrl(url) ? 2 : 1);
  let lastError: unknown;

  for (let attempt = 1; attempt <= maxAttempts; attempt++) {
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), timeoutMs);
    try {
      const response = await fetch(url, {
        ...fetchInit,
        cache: "no-store",
        signal: controller.signal
      });
      clearTimeout(timeoutId);
      if (attempt < maxAttempts && [502, 503, 504].includes(response.status)) {
        await new Promise((r) => setTimeout(r, retryDelayMs * attempt));
        continue;
      }
      return response;
    } catch (err) {
      clearTimeout(timeoutId);
      lastError = err;
      if (attempt < maxAttempts) {
        await new Promise((r) => setTimeout(r, retryDelayMs * attempt));
        continue;
      }
    }
  }

  throw lastError instanceof Error ? lastError : new Error("Backend request failed");
}
