import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/pythonBridge";
import { getBackendApiUrl, isRemoteBackendUrl } from "@/lib/backendUrl";
import { getBackendAuthorizationHeader, requireAuth } from "@/lib/server-auth";

// Post a signal (offer, answer, candidate)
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
    const senderRole = authRole === "admin" && body.sender_role ? body.sender_role : authRole;
    const payload = {
      room_id: roomId,
      sender_role: senderRole,
      target_role: body.target_role || (senderRole === "doctor" ? "patient" : "doctor"),
      signal_type: body.signal_type,
      signal_data: body.signal_data
    };

    const backendUrl = getBackendApiUrl();
    const authHeader = getBackendAuthorizationHeader(request, user);
    try {
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 8000);
      const apiRes = await fetch(`${backendUrl}/consultations/${encodeURIComponent(roomId)}/signal`, {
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
      if (isRemoteBackendUrl(backendUrl) || apiRes.status >= 400) {
        const errData = await apiRes.json().catch(() => ({}));
        return NextResponse.json({ error: errData.detail || errData.error || "Forbidden" }, { status: apiRes.status });
      }
    } catch (netErr: any) {
      console.warn("[Consultations Signal POST] Backend HTTP error, falling back to dbBridge:", netErr.message);
      if (isRemoteBackendUrl(backendUrl)) {
        return NextResponse.json({ error: "Consultation signaling service unreachable." }, { status: 503 });
      }
    }

    const res = callDbBridge("send_signal", [], payload);
    return NextResponse.json(res || { success: true }, { status: 200 });
  } catch (err: any) {
    return NextResponse.json({ error: err.message }, { status: 500 });
  }
}

// Poll pending signals
export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ roomId: string }> }
) {
  const { user, error } = await requireAuth(request);
  if (error) return error;

  const { roomId } = await params;
  const { searchParams } = new URL(request.url);
  const authRole = (user.role || "patient").toLowerCase();
  const targetRole = authRole === "admin" ? (searchParams.get("role") || "patient") : authRole;
  const backendUrl = getBackendApiUrl();
  const authHeader = getBackendAuthorizationHeader(request, user);

  try {
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 8000);
    const apiRes = await fetch(
      `${backendUrl}/consultations/${encodeURIComponent(roomId)}/signal?target_role=${encodeURIComponent(targetRole)}`,
      {
        headers: authHeader ? { Authorization: authHeader } : {},
        signal: controller.signal
      }
    );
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
    console.warn("[Consultations Signal GET] Backend HTTP error, falling back to dbBridge:", netErr.message);
    if (isRemoteBackendUrl(backendUrl)) {
      return NextResponse.json({ error: "Consultation signaling service unreachable." }, { status: 503 });
    }
  }

  const signals = callDbBridge("get_signals", [roomId, targetRole]) || [];
  return NextResponse.json(signals, { status: 200 });
}
