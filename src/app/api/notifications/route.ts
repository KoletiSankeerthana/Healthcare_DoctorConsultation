import { NextRequest, NextResponse } from "next/server";
import { getBackendAuthorizationHeader, requireAuth } from "@/lib/server-auth";
import { callDbBridge } from "@/lib/pythonBridge";
import { fetchBackendWithRetry, getBackendApiUrl, isRemoteBackendUrl } from "@/lib/backendUrl";

export const dynamic = "force-dynamic";

const NO_STORE_HEADERS = {
  "Cache-Control": "no-store, no-cache, must-revalidate"
};

export async function GET(request: NextRequest) {
  const { user, error } = await requireAuth(request);
  if (error) return error;

  const { searchParams } = new URL(request.url);
  const role = user.role;
  const backendUrl = getBackendApiUrl();
  const authHeader = getBackendAuthorizationHeader(request, user);

  const docId = searchParams.get("doctor_id") || user.doctor_id || user.id;
  const patId = searchParams.get("patient_id") || user.patient_id || user.id;

  // 1. Try FastAPI backend over HTTP
  try {
    const params = new URLSearchParams();
    params.set("role", role);
    if (role === "doctor") {
      params.set("doctor_id", docId);
    } else {
      params.set("patient_id", patId);
    }

    const apiRes = await fetchBackendWithRetry(`${backendUrl}/notifications?${params.toString()}`, {
      headers: authHeader ? { Authorization: authHeader } : {},
      timeoutMs: 12000
    });

    if (apiRes.ok) {
      const data = await apiRes.json();
      return NextResponse.json(data, { status: 200, headers: NO_STORE_HEADERS });
    }
    if (isRemoteBackendUrl(backendUrl)) {
      return NextResponse.json([], { status: 200, headers: NO_STORE_HEADERS });
    }
  } catch (netErr: any) {
    console.warn("[Notifications] FastAPI unreachable, falling back to local dbBridge:", netErr.message);
    if (isRemoteBackendUrl(backendUrl)) {
      return NextResponse.json([], { status: 200, headers: NO_STORE_HEADERS });
    }
  }

  // 2. Local fallback
  let notifications: any[] = [];
  if (role === "doctor") {
    notifications = callDbBridge("doctor_notifications", [docId]) || [];
  } else {
    notifications = callDbBridge("patient_notifications", [patId]) || [];
  }

  return NextResponse.json(notifications, { status: 200 });
}

export async function POST(request: NextRequest) {
  const { user, error } = await requireAuth(request);
  if (error) return error;

  try {
    const body = await request.json();
    const notifId = body.notification_id || body.id;
    if (!notifId) {
      return NextResponse.json({ error: "Notification ID is required" }, { status: 400 });
    }

    const backendUrl = getBackendApiUrl();
    const authHeader = getBackendAuthorizationHeader(request, user);

    // 1. Try FastAPI backend over HTTP
    try {
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 8000);
      const apiRes = await fetch(`${backendUrl}/notifications/read`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(authHeader ? { Authorization: authHeader } : {})
        },
        body: JSON.stringify({ notification_id: notifId, role: user.role }),
        signal: controller.signal
      });
      clearTimeout(timeoutId);

      if (apiRes.ok) {
        const data = await apiRes.json();
        return NextResponse.json(data, { status: 200 });
      }
    } catch (netErr: any) {
      console.warn("[MarkNotification] FastAPI unreachable, falling back to local dbBridge:", netErr.message);
    }

    // 2. Local fallback
    const res = callDbBridge("mark_notification_read", [notifId, user.role]);
    return NextResponse.json({ success: !!res?.success }, { status: 200 });
  } catch (err: any) {
    return NextResponse.json({ error: err.message }, { status: 500 });
  }
}
