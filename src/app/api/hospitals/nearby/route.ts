import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/dbBridge";
import { getAuthenticatedUserAsync, getBackendAuthorizationHeader } from "@/lib/server-auth";
import {
  backendErrorResponse,
  fetchBackendWithRetry,
  forwardJsonResponse,
  getBackendApiUrl,
  isLocalPythonBridgeAllowed
} from "@/lib/backendUrl";

export const dynamic = "force-dynamic";

export async function GET(request: NextRequest) {
  const { searchParams } = request.nextUrl;
  const latStr = searchParams.get("lat") ?? searchParams.get("latitude");
  const lngStr = searchParams.get("lng") ?? searchParams.get("longitude");
  const radiusStr = searchParams.get("radius_km") || "10";
  const includeExternal = searchParams.get("include_external") ?? "true";
  const limit = searchParams.get("limit") || "15";

  const authUser = await getAuthenticatedUserAsync(request);
  const authHeader = authUser ? getBackendAuthorizationHeader(request, authUser) : "";
  const backendUrl = getBackendApiUrl();

  const qs = new URLSearchParams({
    radius_km: radiusStr,
    include_external: includeExternal,
    limit
  });
  if (latStr !== null) qs.set("latitude", latStr);
  if (lngStr !== null) qs.set("longitude", lngStr);

  try {
    const apiRes = await fetchBackendWithRetry(`${backendUrl}/doctors/hospitals/nearby?${qs.toString()}`, {
      headers: authHeader ? { Authorization: authHeader } : {},
      timeoutMs: 16000
    });
    if (apiRes.ok) {
      return await forwardJsonResponse(apiRes, "Failed to discover nearby hospitals.");
    }
    if (!(apiRes.status === 404 || apiRes.status >= 500) || !isLocalPythonBridgeAllowed(backendUrl)) {
      return await forwardJsonResponse(
        apiRes,
        apiRes.status === 404
          ? "Nearby hospitals endpoint is unavailable on the backend server (HTTP 404)."
          : "Failed to discover nearby hospitals."
      );
    }
  } catch (err: unknown) {
    if (!isLocalPythonBridgeAllowed(backendUrl)) {
      return backendErrorResponse(err, "Nearby hospitals discovery service");
    }
  }

  if (latStr === null || lngStr === null) {
    return NextResponse.json(
      { error: "Latitude and longitude are required to discover nearby hospitals." },
      { status: 400 }
    );
  }
  const localRes = callDbBridge("discover_hospitals", [], {
    latitude: parseFloat(latStr),
    longitude: parseFloat(lngStr),
    radius_km: parseFloat(radiusStr),
    include_external: includeExternal !== "false",
    limit: parseInt(limit, 10) || 15
  });
  if (!localRes) {
    return NextResponse.json(
      { error: "Nearby hospitals discovery service is temporarily unavailable.", error_code: "BACKEND_UNAVAILABLE" },
      { status: 503 }
    );
  }
  return NextResponse.json(localRes, { status: 200 });
}
