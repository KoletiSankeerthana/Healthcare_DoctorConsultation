import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/pythonBridge";
import { getBackendApiUrl } from "@/lib/backendUrl";

export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ roomId: string }> }
) {
  const { roomId } = await params;
  const backendUrl = getBackendApiUrl();

  try {
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 8000);
    const apiRes = await fetch(`${backendUrl}/consultations/${roomId}/messages`, {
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
    console.warn("[Consultations Messages GET] Backend HTTP error, falling back to dbBridge:", netErr.message);
  }

  const messages = callDbBridge("get_messages", [roomId]) || [];
  return NextResponse.json(messages, { status: 200 });
}

export async function POST(
  request: NextRequest,
  { params }: { params: Promise<{ roomId: string }> }
) {
  const { roomId } = await params;
  try {
    const body = await request.json();
    const payload = {
      room_id: roomId,
      sender_id: body.sender_id || "user",
      sender_name: body.sender_name || "User",
      sender_role: body.sender_role || "patient",
      message: body.message
    };
    const backendUrl = getBackendApiUrl();

    try {
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 8000);
      const apiRes = await fetch(`${backendUrl}/consultations/${roomId}/messages`, {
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
        return NextResponse.json(data, { status: 201 });
      }
    } catch (netErr: any) {
      console.warn("[Consultations Messages POST] Backend HTTP error, falling back to dbBridge:", netErr.message);
    }

    const res = callDbBridge("send_message", [], payload);
    return NextResponse.json(res || { success: true }, { status: 201 });
  } catch (err: any) {
    return NextResponse.json({ error: err.message }, { status: 500 });
  }
}
