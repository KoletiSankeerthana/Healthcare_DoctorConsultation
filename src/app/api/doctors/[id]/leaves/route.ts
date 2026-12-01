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
  const { searchParams } = new URL(request.url);
  const status = searchParams.get("status") || "all";
  const backendUrl = getBackendApiUrl();

  try {
    const apiRes = await fetchBackendWithRetry(
      `${backendUrl}/doctors/${encodeURIComponent(id)}/leaves?status=${encodeURIComponent(status)}`,
      { timeoutMs: 12000 }
    );
    if (apiRes.ok) {
      const data = await apiRes.json();
      return NextResponse.json(data, { status: 200, headers: NO_STORE_HEADERS });
    }
    if (isRemoteBackendUrl(backendUrl)) {
      const errBody = await apiRes.json().catch(() => ({ error: "Failed to load leaves" }));
      return NextResponse.json(errBody, { status: apiRes.status, headers: NO_STORE_HEADERS });
    }
  } catch (err: any) {
    console.warn("[DoctorLeaves GET] FastAPI unreachable, falling back locally:", err.message);
    if (isRemoteBackendUrl(backendUrl)) {
      return NextResponse.json(
        { error: "Doctor leaves service temporarily unreachable." },
        { status: 503, headers: NO_STORE_HEADERS }
      );
    }
  }

  const data = callDbBridge("doctor_leaves", [id, status]);
  return NextResponse.json(data || [], { status: 200, headers: NO_STORE_HEADERS });
}

export async function POST(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> }
) {
  const { user, error } = await requireAuth(request, ["doctor", "admin"]);
  if (error) return error;

  const { id } = await params;
  if (user.role === "doctor" && user.doctor_id !== id) {
    return NextResponse.json(
      { error: "Forbidden: You can only manage leaves for your own doctor profile.", code: "UNAUTHORIZED_DOCTOR" },
      { status: 403 }
    );
  }

  try {
    const body = await request.json();
    const backendUrl = getBackendApiUrl();
    const authHeader = getBackendAuthorizationHeader(request, user);

    try {
      const endpoint =
        body.action === "cancel"
          ? `${backendUrl}/doctors/${encodeURIComponent(id)}/leaves/cancel`
          : `${backendUrl}/doctors/${encodeURIComponent(id)}/leaves`;
      const apiRes = await fetchBackendWithRetry(endpoint, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(authHeader ? { Authorization: authHeader } : {})
        },
        body: JSON.stringify({ doctor_id: id, ...body }),
        timeoutMs: 15000
      });
      const data = await apiRes.json().catch(() => ({}));
      if (apiRes.ok) {
        return NextResponse.json(data, { status: body.action === "cancel" ? 200 : 201, headers: NO_STORE_HEADERS });
      }
      if (isRemoteBackendUrl(backendUrl) || [400, 401, 403, 404, 409].includes(apiRes.status)) {
        return NextResponse.json(
          { error: data.detail || data.error || "Failed to save doctor leave." },
          { status: apiRes.status, headers: NO_STORE_HEADERS }
        );
      }
    } catch (netErr: any) {
      console.warn("[DoctorLeaves POST] FastAPI unreachable, falling back locally:", netErr.message);
      if (isRemoteBackendUrl(backendUrl)) {
        return NextResponse.json(
          { error: "Doctor leaves service temporarily unreachable." },
          { status: 503, headers: NO_STORE_HEADERS }
        );
      }
    }

    if (body.action === "cancel") {
      const data = callDbBridge("cancel_leave", [id, body.leave_id]);
      return NextResponse.json(data || { success: true }, { status: 200, headers: NO_STORE_HEADERS });
    }

    const data = callDbBridge("add_leave", [], { doctor_id: id, ...body });
    return NextResponse.json(data || { success: true }, { status: 201, headers: NO_STORE_HEADERS });
  } catch (err: any) {
    return NextResponse.json({ error: err.message || "Failed to update leaves" }, { status: 500 });
  }
}
