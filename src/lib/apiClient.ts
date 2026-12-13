/**
 * Centralized API Client for Healvia Healthcare Platform
 * Connects frontend components to FastAPI backend services with standardized error handling.
 */

const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_URL ||
  (typeof window !== "undefined" ? window.location.origin : "http://127.0.0.1:8000");

export interface ApiResponse<T = any> {
  data: T | null;
  error: string | null;
  status: number;
  ok: boolean;
}

export class ApiConnectionError extends Error {
  constructor(message: string = "Unable to connect to the healthcare service. Please check your connection and try again.") {
    super(message);
    this.name = "ApiConnectionError";
  }
}

/**
 * Standardized fetch wrapper with timeout and connection error handling
 */
export async function apiClient<T = any>(
  endpoint: string,
  options: RequestInit & { timeoutMs?: number; retries?: number } = {}
): Promise<ApiResponse<T>> {
  const { timeoutMs = 15000, retries, ...fetchOptions } = options;
  const method = (fetchOptions.method || "GET").toUpperCase();
  // Safe bounded retry ONLY for idempotent GETs or explicit caller opt-in on transient gateway issues
  const maxAttempts = retries ?? (method === "GET" ? 2 : 1);

  const url = endpoint.startsWith("http")
    ? endpoint
    : `${API_BASE_URL.replace(/\/$/, "")}/${endpoint.replace(/^\//, "")}`;

  for (let attempt = 1; attempt <= maxAttempts; attempt++) {
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), timeoutMs);

    try {
      const res = await fetch(url, {
        ...fetchOptions,
        cache: fetchOptions.cache ?? "no-store",
        signal: controller.signal,
        headers: {
          "Content-Type": "application/json",
          Accept: "application/json",
          ...(fetchOptions.headers || {})
        }
      });

      clearTimeout(timeoutId);

      const text = await res.text();
      let data: any = null;
      let parseFailed = false;
      if (text) {
        try {
          data = JSON.parse(text);
        } catch {
          parseFailed = true;
        }
      }

      if (attempt < maxAttempts && [502, 503, 504].includes(res.status)) {
        await new Promise((r) => setTimeout(r, 900 * attempt));
        continue;
      }

      if (!res.ok) {
        const errorMessage =
          (data && (data.error || data.detail || data.message)) ||
          (res.status === 504
            ? "Gateway timeout waiting for backend response."
            : res.status === 503 || res.status === 502
            ? "Healthcare service is warming up or temporarily unavailable."
            : `Request failed with status ${res.status}`);
        return {
          data: null,
          error: typeof errorMessage === "string" ? errorMessage : JSON.stringify(errorMessage),
          status: res.status,
          ok: false
        };
      }

      if (parseFailed) {
        return {
          data: null,
          error: "Received an invalid response from the healthcare service.",
          status: 502,
          ok: false
        };
      }

      return {
        data: data as T,
        error: null,
        status: res.status,
        ok: true
      };
    } catch (err: any) {
      clearTimeout(timeoutId);
      const isTimeout = err?.name === "AbortError" || err?.name === "TimeoutError";
      if (attempt < maxAttempts) {
        await new Promise((r) => setTimeout(r, 900 * attempt));
        continue;
      }
      if (isTimeout) {
        return {
          data: null,
          error: "Connection timed out. The healthcare service is taking longer than expected to respond.",
          status: 504,
          ok: false
        };
      }
      return {
        data: null,
        error: "Unable to connect to the healthcare service. Please check your connection and try again.",
        status: 503,
        ok: false
      };
    }
  }

  return {
    data: null,
    error: "Healthcare service request failed.",
    status: 503,
    ok: false
  };
}

export const api = {
  get: <T = any>(url: string, opts?: RequestInit) => apiClient<T>(url, { ...opts, method: "GET" }),
  post: <T = any>(url: string, body?: any, opts?: RequestInit) =>
    apiClient<T>(url, {
      ...opts,
      method: "POST",
      body: body !== undefined ? (typeof body === "string" ? body : JSON.stringify(body)) : undefined
    }),
  put: <T = any>(url: string, body?: any, opts?: RequestInit) =>
    apiClient<T>(url, {
      ...opts,
      method: "PUT",
      body: body !== undefined ? (typeof body === "string" ? body : JSON.stringify(body)) : undefined
    }),
  delete: <T = any>(url: string, opts?: RequestInit) => apiClient<T>(url, { ...opts, method: "DELETE" })
};

export default api;
