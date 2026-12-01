import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/dbBridge";
import { getBackendAuthorizationHeader, requireAuth } from "@/lib/server-auth";
import { fetchBackendWithRetry, getBackendApiUrl, isRemoteBackendUrl } from "@/lib/backendUrl";

export const dynamic = "force-dynamic";

const NO_STORE_HEADERS = {
  "Cache-Control": "no-store, no-cache, must-revalidate"
};

export async function GET(request: NextRequest) {
  const { user, error } = await requireAuth(request);
  if (error) return error;

  try {
    const patientId = user.patient_id || user.id;
    const backendUrl = getBackendApiUrl();
    const authHeader = getBackendAuthorizationHeader(request, user);

    // 1. Try FastAPI backend over HTTP
    try {
      const apiRes = await fetchBackendWithRetry(`${backendUrl}/patient/profile?patient_id=${encodeURIComponent(patientId)}`, {
        headers: authHeader ? { Authorization: authHeader } : {},
        timeoutMs: 12000
      });

      if (apiRes.ok) {
        const data = await apiRes.json();
        return NextResponse.json(data, { status: 200, headers: NO_STORE_HEADERS });
      }
      if (isRemoteBackendUrl(backendUrl)) {
        const errBody = await apiRes.json().catch(() => ({ error: "Failed to load patient profile." }));
        return NextResponse.json(errBody, { status: apiRes.status, headers: NO_STORE_HEADERS });
      }
    } catch (netErr: any) {
      console.warn("[PatientProfile] FastAPI unreachable, falling back to local dbBridge:", netErr.message);
      if (isRemoteBackendUrl(backendUrl)) {
        return NextResponse.json(
          { error: "Patient profile service temporarily unreachable." },
          { status: 503, headers: NO_STORE_HEADERS }
        );
      }
    }

    // 2. Local fallback
    const profile = callDbBridge("get_patient_profile", [patientId]);
    if (!profile || profile.error) {
      return NextResponse.json(
        { error: profile?.error || "Failed to load patient profile." },
        { status: 404, headers: NO_STORE_HEADERS }
      );
    }
    return NextResponse.json(profile, { status: 200, headers: NO_STORE_HEADERS });
  } catch (err: any) {
    return NextResponse.json(
      { error: err.message || "Internal server error fetching patient profile." },
      { status: 500 }
    );
  }
}

export async function PUT(request: NextRequest) {
  const { user, error } = await requireAuth(request);
  if (error) return error;

  try {
    const patientId = user.patient_id || user.id;
    const body = await request.json();
    const backendUrl = getBackendApiUrl();
    const authHeader = getBackendAuthorizationHeader(request, user);

    // 1. Try FastAPI backend over HTTP
    try {
      const apiRes = await fetchBackendWithRetry(`${backendUrl}/patient/profile`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(authHeader ? { Authorization: authHeader } : {})
        },
        body: JSON.stringify({ patient_id: patientId, ...body }),
        timeoutMs: 15000
      });

      if (apiRes.ok) {
        const data = await apiRes.json();
        return NextResponse.json(data, { status: 200, headers: NO_STORE_HEADERS });
      }
      if (isRemoteBackendUrl(backendUrl)) {
        const errBody = await apiRes.json().catch(() => ({ error: "Failed to save patient profile." }));
        return NextResponse.json(errBody, { status: apiRes.status, headers: NO_STORE_HEADERS });
      }
    } catch (netErr: any) {
      console.warn("[SavePatientProfile] FastAPI unreachable, falling back to local dbBridge:", netErr.message);
      if (isRemoteBackendUrl(backendUrl)) {
        return NextResponse.json(
          { error: "Patient profile service temporarily unreachable." },
          { status: 503, headers: NO_STORE_HEADERS }
        );
      }
    }

    // 2. Local fallback
    const res = callDbBridge("save_patient_profile", [patientId], body);
    if (!res || res.error) {
      return NextResponse.json(
        { error: res?.error || "Failed to save patient profile." },
        { status: 400, headers: NO_STORE_HEADERS }
      );
    }
    return NextResponse.json(res, { status: 200, headers: NO_STORE_HEADERS });
  } catch (err: any) {
    return NextResponse.json(
      { error: err.message || "Internal server error saving patient profile." },
      { status: 500 }
    );
  }
}

export async function POST(request: NextRequest) {
  return PUT(request);
}
