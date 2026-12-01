import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/pythonBridge";
import { getBackendAuthorizationHeader, requireAuth } from "@/lib/server-auth";
import {
  fetchBackendWithRetry,
  getBackendApiUrl,
  isRemoteBackendUrl
} from "@/lib/backendUrl";

export const dynamic = "force-dynamic";

const NO_STORE_HEADERS = {
  "Cache-Control": "no-store, no-cache, must-revalidate"
};

export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> }
) {
  const { id } = await params;
  const backendUrl = getBackendApiUrl();

  try {
    const apiRes = await fetchBackendWithRetry(
      `${backendUrl}/doctors/${encodeURIComponent(id)}/settings`,
      { timeoutMs: 12000 }
    );
    if (apiRes.ok) {
      const data = await apiRes.json();
      return NextResponse.json(data, { status: 200, headers: NO_STORE_HEADERS });
    }
    if (isRemoteBackendUrl(backendUrl)) {
      const errBody = await apiRes.json().catch(() => ({ error: "Settings not found" }));
      return NextResponse.json(errBody, { status: apiRes.status, headers: NO_STORE_HEADERS });
    }
  } catch (err: any) {
    console.warn("[DoctorSettings GET] FastAPI unreachable, falling back locally:", err.message);
    if (isRemoteBackendUrl(backendUrl)) {
      return NextResponse.json(
        { error: "Settings service temporarily unreachable" },
        { status: 503, headers: NO_STORE_HEADERS }
      );
    }
  }

  const data = callDbBridge("schedule_settings", [id]);
  if (!data) {
    return NextResponse.json({ error: "Settings not found" }, { status: 404, headers: NO_STORE_HEADERS });
  }
  return NextResponse.json(data, { status: 200, headers: NO_STORE_HEADERS });
}

export async function POST(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> }
) {
  const { user, error } = await requireAuth(request, ["doctor", "admin"]);
  if (error) return error;

  const { id } = await params;
  if (user.role === "doctor" && user.doctor_id && user.doctor_id !== id) {
    return NextResponse.json(
      { error: "Forbidden: You are not authorized to update this doctor's settings.", code: "UNAUTHORIZED_DOCTOR" },
      { status: 403 }
    );
  }

  try {
    const body = await request.json();
    const backendUrl = getBackendApiUrl();
    const authHeader = getBackendAuthorizationHeader(request, user);

    try {
      const apiRes = await fetchBackendWithRetry(
        `${backendUrl}/doctors/${encodeURIComponent(id)}/settings`,
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            ...(authHeader ? { Authorization: authHeader } : {})
          },
          body: JSON.stringify({ doctor_id: id, ...body }),
          timeoutMs: 15000
        }
      );
      if (apiRes.ok) {
        const data = await apiRes.json();
        return NextResponse.json(data, { status: 200, headers: NO_STORE_HEADERS });
      }
      if (isRemoteBackendUrl(backendUrl)) {
        const errBody = await apiRes.json().catch(() => ({ error: "Failed to save settings" }));
        return NextResponse.json(errBody, { status: apiRes.status, headers: NO_STORE_HEADERS });
      }
    } catch (netErr: any) {
      console.warn("[DoctorSettings POST] FastAPI unreachable, falling back locally:", netErr.message);
      if (isRemoteBackendUrl(backendUrl)) {
        return NextResponse.json(
          { error: "Settings service temporarily unreachable" },
          { status: 503, headers: NO_STORE_HEADERS }
        );
      }
    }

    const data = callDbBridge("save_schedule_settings", [], { doctor_id: id, ...body });
    return NextResponse.json(data || { success: true }, { status: 200, headers: NO_STORE_HEADERS });
  } catch (err: any) {
    return NextResponse.json({ error: err.message || "Failed to update settings" }, { status: 500 });
  }
}
