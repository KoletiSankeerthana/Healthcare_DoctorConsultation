import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/pythonBridge";
import { getBackendApiUrl } from "@/lib/backendUrl";

// Post a signal (offer, answer, candidate)
export async function POST(
  request: NextRequest,
  { params }: { params: Promise<{ roomId: string }> }
) {
  const { roomId } = await params;
  try {
    const body = await request.json();
    const payload = {
      room_id: roomId,
      sender_role: body.sender_role,
      target_role: body.target_role || (body.sender_role === "doctor" ? "patient" : "doctor"),
      signal_type: body.signal_type, // "offer", "answer", "ice-candidate", "status", "leave"
      signal_data: body.signal_data
    };

    const backendUrl = getBackendApiUrl();
    try {
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 8000);
      const apiRes = await fetch(`${backendUrl}/consultations/${roomId}/signal`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: request.headers.get("authorization") || ""
        },
        body: JSON.stringify(payload),
        signal: controller.signal
      });
      clearTimeout(timeoutId);

      if (apiRes.ok) {
        const data = await apiRes.json();
        return NextResponse.json(data, { status: 200 });
      }
    } catch (netErr: any) {
      console.warn("[Consultations Signal POST] Backend HTTP error, falling back to dbBridge:", netErr.message);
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
  const { roomId } = await params;
  const { searchParams } = new URL(request.url);
  const targetRole = searchParams.get("role") || "patient";
  const backendUrl = getBackendApiUrl();

  try {
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 8000);
    const apiRes = await fetch(`${backendUrl}/consultations/${roomId}/signal?role=${targetRole}`, {
      headers: {
        Authorization: request.headers.get("authorization") || ""
      },
      signal: controller.signal
    });
    clearTimeout(timeoutId);

    if (apiRes.ok) {
      const data = await apiRes.json();
      return NextResponse.json(data, { status: 200 });
    }
  } catch (netErr: any) {
    console.warn("[Consultations Signal GET] Backend HTTP error, falling back to dbBridge:", netErr.message);
  }

  const signals = callDbBridge("get_signals", [roomId, targetRole]) || [];
  return NextResponse.json(signals, { status: 200 });
}
