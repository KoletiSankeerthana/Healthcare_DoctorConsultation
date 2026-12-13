import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/dbBridge";
import {
  backendErrorResponse,
  fetchBackendWithRetry,
  forwardJsonResponse,
  getBackendApiUrl,
  isLocalPythonBridgeAllowed
} from "@/lib/backendUrl";

export const dynamic = "force-dynamic";

const NO_STORE_HEADERS = {
  "Cache-Control": "no-store, no-cache, must-revalidate"
};

export async function GET(request: NextRequest) {
  const backendUrl = getBackendApiUrl();
  const q = request.nextUrl.searchParams.get("q") || "";
  const city = request.nextUrl.searchParams.get("city") || "";
  const limit = Number(request.nextUrl.searchParams.get("limit") || "8");
  const qs = request.nextUrl.searchParams.toString();

  try {
    const apiRes = await fetchBackendWithRetry(`${backendUrl}/location/geocode${qs ? `?${qs}` : ""}`, {
      timeoutMs: 12000
    });
    if (apiRes.ok) {
      return await forwardJsonResponse(apiRes, "Location autocomplete failed.");
    }
    if (!(apiRes.status === 404 || apiRes.status >= 500) || !isLocalPythonBridgeAllowed(backendUrl)) {
      return await forwardJsonResponse(
        apiRes,
        apiRes.status === 404
          ? "Location geocoding endpoint is unavailable on the backend server (HTTP 404)."
          : "Location autocomplete failed."
      );
    }
  } catch (err: unknown) {
    if (!isLocalPythonBridgeAllowed(backendUrl)) {
      return backendErrorResponse(err, "Geocoding autocomplete service");
    }
  }

  const localRes = callDbBridge("geocode_autocomplete", [], { q, city, limit });
  if (!localRes) {
    return NextResponse.json(
      { error: "Geocoding autocomplete service is temporarily unavailable.", error_code: "BACKEND_UNAVAILABLE" },
      { status: 503, headers: NO_STORE_HEADERS }
    );
  }
  return NextResponse.json(localRes, { status: 200, headers: NO_STORE_HEADERS });
}

export async function POST(request: NextRequest) {
  let body: any;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON request body." }, { status: 400, headers: NO_STORE_HEADERS });
  }

  const backendUrl = getBackendApiUrl();
  try {
    const apiRes = await fetchBackendWithRetry(`${backendUrl}/location/geocode`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      timeoutMs: 12000
    });
    if (apiRes.ok) {
      return await forwardJsonResponse(apiRes, "Failed to geocode address.");
    }
    if (!(apiRes.status === 404 || apiRes.status >= 500) || !isLocalPythonBridgeAllowed(backendUrl)) {
      return await forwardJsonResponse(
        apiRes,
        apiRes.status === 404
          ? "Location geocoding endpoint is unavailable on the backend server (HTTP 404)."
          : "Failed to geocode address."
      );
    }
  } catch (err: unknown) {
    if (!isLocalPythonBridgeAllowed(backendUrl)) {
      return backendErrorResponse(err, "Geocoding service");
    }
  }

  const localRes = callDbBridge("geocode_post", [], body);
  if (!localRes) {
    return NextResponse.json(
      { error: "Geocoding service is temporarily unavailable.", error_code: "BACKEND_UNAVAILABLE" },
      { status: 503, headers: NO_STORE_HEADERS }
    );
  }
  if (!localRes.success) {
    return NextResponse.json(
      { error: localRes.error || "Could not resolve location coordinates.", error_code: localRes.error_code || "REVERSE_GEOCODING_FAILED" },
      { status: 422, headers: NO_STORE_HEADERS }
    );
  }
  return NextResponse.json(localRes, { status: 200, headers: NO_STORE_HEADERS });
}
