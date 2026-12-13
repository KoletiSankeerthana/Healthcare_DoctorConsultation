import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/pythonBridge";
import { getBackendApiUrl, isRemoteBackendUrl } from "@/lib/backendUrl";
import { getBackendAuthorizationHeader, requireAuth } from "@/lib/server-auth";

export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ roomId: string }> }
) {
  const { user, error } = await requireAuth(request);
  if (error) return error;

  const { roomId } = await params;
  const backendUrl = getBackendApiUrl();
  const authHeader = getBackendAuthorizationHeader(request, user);

  try {
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 8000);
    const apiRes = await fetch(`${backendUrl}/consultations/${encodeURIComponent(roomId)}/messages`, {
      headers: authHeader ? { Authorization: authHeader } : {},
      signal: controller.signal
    });
    clearTimeout(timeoutId);

    if (apiRes.ok) {
      const data = await apiRes.json();
      return NextResponse.json(data, { status: 200 });
    }
    if (isRemoteBackendUrl(backendUrl) || apiRes.status >= 400) {
      const errData = await apiRes.json().catch(() => ({}));
      return NextResponse.json({ error: errData.detail || errData.error || "Forbidden" }, { status: apiRes.status });
    }
  } catch (netErr: any) {
    console.warn("[Consultations Messages GET] Backend HTTP error, falling back to dbBridge:", netErr.message);
    if (isRemoteBackendUrl(backendUrl)) {
      return NextResponse.json({ error: "Consultation service unreachable." }, { status: 503 });
    }
  }

  const messages = callDbBridge("get_messages", [roomId]) || [];
  return NextResponse.json(messages, { status: 200 });
}

export async function POST(
  request: NextRequest,
  { params }: { params: Promise<{ roomId: string }> }
) {
  const { user, error } = await requireAuth(request);
  if (error) return error;

  const { roomId } = await params;
  try {
    const body = await request.json();
    const authRole = (user.role || "patient").toLowerCase();
    const effRole = authRole === "admin" && body.sender_role ? body.sender_role : authRole;
    const effId = effRole === "doctor" ? user.doctor_id || user.id : user.patient_id || user.id;
    const payload = {
      room_id: roomId,
      sender_id: effId,
      sender_name: user.full_name || body.sender_name || effRole,
      sender_role: effRole,
      message: body.message
    };
    const backendUrl = getBackendApiUrl();
    const authHeader = getBackendAuthorizationHeader(request, user);

    try {
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 8000);
      const apiRes = await fetch(`${backendUrl}/consultations/${encodeURIComponent(roomId)}/messages`, {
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
        return NextResponse.json(data, { status: 201 });
      }
      if (isRemoteBackendUrl(backendUrl) || apiRes.status >= 400) {
        const errData = await apiRes.json().catch(() => ({}));
        return NextResponse.json({ error: errData.detail || errData.error || "Forbidden" }, { status: apiRes.status });
      }
    } catch (netErr: any) {
      console.warn("[Consultations Messages POST] Backend HTTP error, falling back to dbBridge:", netErr.message);
      if (isRemoteBackendUrl(backendUrl)) {
        return NextResponse.json({ error: "Consultation service unreachable." }, { status: 503 });
      }
    }

    const res = callDbBridge("send_message", [], payload);
    return NextResponse.json(res || { success: true }, { status: 201 });
  } catch (err: any) {
    return NextResponse.json({ error: err.message }, { status: 500 });
  }
}
