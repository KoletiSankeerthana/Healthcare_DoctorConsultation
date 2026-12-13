import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/pythonBridge";
import { getBackendApiUrl, isRemoteBackendUrl } from "@/lib/backendUrl";
import { getBackendAuthorizationHeader, requireAuth } from "@/lib/server-auth";

export async function POST(
  request: NextRequest,
  { params }: { params: Promise<{ roomId: string }> }
) {
  const { user, error } = await requireAuth(request);
  if (error) return error;

  const { roomId } = await params;
  try {
    const body = await request.json().catch(() => ({}));
    const backendUrl = getBackendApiUrl();
    const authHeader = getBackendAuthorizationHeader(request, user);

    try {
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 8000);
      const apiRes = await fetch(`${backendUrl}/consultations/${encodeURIComponent(roomId)}/end`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(authHeader ? { Authorization: authHeader } : {})
        },
        body: JSON.stringify({ room_id: roomId, ...body, user_id: user.id }),
        signal: controller.signal
      });
      clearTimeout(timeoutId);

      if (apiRes.ok) {
        const data = await apiRes.json();
        return NextResponse.json(data, { status: 200 });
      }
      if (isRemoteBackendUrl(backendUrl) || apiRes.status >= 400) {
        const errData = await apiRes.json().catch(() => ({}));
        return NextResponse.json({ error: errData.detail || errData.error || "Unable to end consultation." }, { status: apiRes.status });
      }
    } catch (netErr: any) {
      console.warn("[Consultations End] Backend HTTP error, falling back to dbBridge:", netErr.message);
      if (isRemoteBackendUrl(backendUrl)) {
        return NextResponse.json({ error: "Consultation service unreachable." }, { status: 503 });
      }
    }

    const res = callDbBridge("end_consultation", [], { room_id: roomId, ...body, user_id: user.id });
    return NextResponse.json(res || { success: true }, { status: 200 });
  } catch (err: any) {
    return NextResponse.json({ error: err.message }, { status: 500 });
  }
}
