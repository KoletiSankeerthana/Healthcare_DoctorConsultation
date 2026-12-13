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
  const specsStr = searchParams.get("specialties") || searchParams.get("specialty") || "";
  const radiusStr = searchParams.get("radius_km") || searchParams.get("radius") || "5.0";
  const consultType = searchParams.get("consultation_type") || "all";
  const search = searchParams.get("search") || "";
  const sortBy = searchParams.get("sort_by") || "relevance";
  const minExp = searchParams.get("min_exp");
  const maxFee = searchParams.get("max_fee");
  const minRating = searchParams.get("min_rating");
  const page = searchParams.get("page") || "1";
  const limit = searchParams.get("limit") || "20";
  const allowBeyond = searchParams.get("allow_beyond_max_radius") || "false";

  const authUser = await getAuthenticatedUserAsync(request);
  const authHeader = authUser ? getBackendAuthorizationHeader(request, authUser) : "";
  const backendUrl = getBackendApiUrl();

  try {
    const qs = new URLSearchParams({
      radius_km: radiusStr,
      consultation_type: consultType,
      search,
      sort_by: sortBy,
      page,
      limit,
      allow_beyond_max_radius: allowBeyond
    });
    if (latStr !== null) qs.set("latitude", latStr);
    if (lngStr !== null) qs.set("longitude", lngStr);
    if (specsStr) qs.set("specialties", specsStr);
    if (minExp) qs.set("min_exp", minExp);
    if (maxFee) qs.set("max_fee", maxFee);
    if (minRating) qs.set("min_rating", minRating);

    const apiRes = await fetchBackendWithRetry(`${backendUrl}/doctors/nearby?${qs.toString()}`, {
      headers: authHeader ? { Authorization: authHeader } : {},
      timeoutMs: 14000
    });
    if (apiRes.ok) {
      return await forwardJsonResponse(apiRes, "Nearby doctor discovery service error.");
    }
    if (!(apiRes.status === 404 || apiRes.status >= 500) || !isLocalPythonBridgeAllowed(backendUrl)) {
      return await forwardJsonResponse(
        apiRes,
        apiRes.status === 404
          ? "Nearby doctor discovery endpoint is unavailable on the backend server (HTTP 404). Please restart/redeploy the FastAPI backend."
          : "Failed to find nearby doctors."
      );
    }
  } catch (err: unknown) {
    if (!isLocalPythonBridgeAllowed(backendUrl)) {
      return backendErrorResponse(err, "Nearby doctors service");
    }
  }

  if (latStr === null || lngStr === null) {
    return NextResponse.json(
      { error: "Latitude and longitude are required to discover nearby doctors." },
      { status: 400 }
    );
  }

  const specialties = specsStr ? specsStr.split(",").map((s) => s.trim()).filter(Boolean) : [];
  const res = callDbBridge("find_nearby_doctors", [], {
    latitude: parseFloat(latStr),
    longitude: parseFloat(lngStr),
    specialties,
    radius_km: parseFloat(radiusStr),
    consultation_type: consultType,
    search,
    sort_by: sortBy,
    page: parseInt(page, 10) || 1,
    limit: parseInt(limit, 10) || 20,
    allow_beyond_max_radius: allowBeyond === "true"
  });
  if (!res || res.error) {
    return NextResponse.json(
      { error: res?.error || "Failed to find nearby doctors." },
      { status: 400 }
    );
  }
  return NextResponse.json(res);
}

export async function POST(request: NextRequest) {
  let body: any;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON request body." }, { status: 400 });
  }

  const rawLat = body.latitude ?? body.lat;
  const rawLng = body.longitude ?? body.lng;
  const specialties = body.specialties || (body.specialty ? [body.specialty] : []);
  const radius_km = body.radius_km ?? 5.0;

  const payload = {
    latitude: rawLat !== undefined && rawLat !== null ? parseFloat(rawLat) : null,
    longitude: rawLng !== undefined && rawLng !== null ? parseFloat(rawLng) : null,
    specialties,
    consultation_type: body.consultation_type || "all",
    search: body.search || "",
    radius_km: parseFloat(radius_km),
    sort_by: body.sort_by || "relevance",
    min_exp: body.min_exp !== undefined && body.min_exp !== null ? Number(body.min_exp) : undefined,
    max_fee: body.max_fee !== undefined && body.max_fee !== null ? Number(body.max_fee) : undefined,
    min_rating: body.min_rating !== undefined && body.min_rating !== null ? Number(body.min_rating) : undefined,
    page: body.page || 1,
    limit: body.limit || 20,
    allow_beyond_max_radius: Boolean(body.allow_beyond_max_radius)
  };

  const authUser = await getAuthenticatedUserAsync(request);
  const authHeader = authUser ? getBackendAuthorizationHeader(request, authUser) : "";
  const backendUrl = getBackendApiUrl();

  try {
    const apiRes = await fetchBackendWithRetry(`${backendUrl}/doctors/nearby`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(authHeader ? { Authorization: authHeader } : {})
      },
      body: JSON.stringify(payload),
      timeoutMs: 14000
    });
    if (apiRes.ok) {
      return await forwardJsonResponse(apiRes, "Nearby doctor discovery service error.");
    }
    if (!(apiRes.status === 404 || apiRes.status >= 500) || !isLocalPythonBridgeAllowed(backendUrl)) {
      return await forwardJsonResponse(
        apiRes,
        apiRes.status === 404
          ? "Nearby doctor discovery endpoint is unavailable on the backend server (HTTP 404). Please restart/redeploy the FastAPI backend."
          : "Failed to find nearby doctors."
      );
    }
  } catch (err: unknown) {
    if (!isLocalPythonBridgeAllowed(backendUrl)) {
      return backendErrorResponse(err, "Nearby doctors service");
    }
  }

  if (payload.latitude === null || payload.longitude === null || Number.isNaN(payload.latitude) || Number.isNaN(payload.longitude)) {
    return NextResponse.json(
      { error: "Valid latitude and longitude are required for nearby discovery." },
      { status: 400 }
    );
  }

  const res = callDbBridge("find_nearby_doctors", [], payload);
  if (!res || res.error) {
    return NextResponse.json(
      { error: res?.error || "Failed to find nearby doctors." },
      { status: 400 }
    );
  }
  return NextResponse.json(res);
}
