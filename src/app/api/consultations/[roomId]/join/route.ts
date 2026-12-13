import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/pythonBridge";
import { getBackendAuthorizationHeader, requireAuth } from "@/lib/server-auth";
import { getBackendApiUrl, isRemoteBackendUrl } from "@/lib/backendUrl";

export async function POST(
  request: NextRequest,
  { params }: { params: Promise<{ roomId: string }> }
) {
  const { user: authUser, error } = await requireAuth(request);
  if (error) return error;

  const { roomId } = await params;
  try {
    const body = await request.json().catch(() => ({}));
    const authRole = (authUser.role || "patient").toLowerCase();
    const userRole = authRole === "admin" && body.user_role ? body.user_role : authRole;

    const userId =
      (authRole === "admin" && body.user_id ? body.user_id : null) ||
      (userRole === "doctor" ? authUser.doctor_id || authUser.id : authUser.patient_id || authUser.id);
    const userName = authUser.full_name || body.user_name || (userRole === "doctor" ? "Doctor" : "Patient");

    const payload = {
      room_id: roomId,
      user_id: userId,
      user_name: userName,
      user_role: userRole
    };

    const backendUrl = getBackendApiUrl();
    const authHeader = getBackendAuthorizationHeader(request, authUser);

    // 1. Try FastAPI backend over HTTP
    try {
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 8000);
      const apiRes = await fetch(`${backendUrl}/consultations/${encodeURIComponent(roomId)}/join`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(authHeader ? { Authorization: authHeader } : {})
        },
        body: JSON.stringify(payload),
        signal: controller.signal
      });
      clearTimeout(timeoutId);

      if (apiRes.ok) {
        const data = await apiRes.json();
        return NextResponse.json(data, { status: 200 });
      }
      const errJson = await apiRes.json().catch(() => ({}));
      if (isRemoteBackendUrl(backendUrl) || apiRes.status >= 400) {
        return NextResponse.json(
          { error: errJson.detail || errJson.error || "Unable to join consultation room." },
          { status: apiRes.status }
        );
      }
    } catch (netErr: any) {
      console.warn("[JoinConsultation] FastAPI unreachable, falling back to local dbBridge:", netErr.message);
      if (isRemoteBackendUrl(backendUrl)) {
        return NextResponse.json({ error: "Consultation service unreachable." }, { status: 503 });
      }
    }

    // 2. Local fallback (strictly checks ownership via join_consultation service)
    const res = callDbBridge("join_consultation", [], payload);
    if (!res || !res.success) {
      return NextResponse.json(
        { error: res?.error || "Unable to join consultation room. Please verify your appointment time and credentials." },
        { status: 403 }
      );
    }
    return NextResponse.json(res, { status: 200 });
  } catch (err: any) {
    return NextResponse.json({ error: err.message || "Failed to join consultation room." }, { status: 500 });
  }
}
