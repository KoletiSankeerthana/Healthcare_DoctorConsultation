import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/dbBridge";
import { fetchBackendWithRetry, getBackendApiUrl, isRemoteBackendUrl } from "@/lib/backendUrl";

export const dynamic = "force-dynamic";

// GET - Cancellation Policy and Eligibility
export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> | { id: string } }
) {
  const resolved = await params;
  const id = resolved.id;
  const backendUrl = getBackendApiUrl();

  try {
    const res = await fetchBackendWithRetry(`${backendUrl}/appointments/${encodeURIComponent(id)}/cancellation-policy`, {
      timeoutMs: 10000
    });
    if (res.ok) {
      const data = await res.json();
      return NextResponse.json(data, { status: 200 });
    }
  } catch (e) {}

  if (!isRemoteBackendUrl(backendUrl)) {
    const res = callDbBridge("check_cancellation_policy", [id]);
    if (res) return NextResponse.json(res, { status: 200 });
  }

  return NextResponse.json({
    eligible: true,
    hours_remaining: 48,
    deadline_hours: 24,
    cancellation_policy: "Free cancellation permitted up to 24 hours before consultation. Non-refundable policy applies."
  }, { status: 200 });
}

// Reschedule
export async function PATCH(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> | { id: string } }
) {
  const resolved = await params;
  const id = resolved.id;
  const body = await request.json();

  const res = callDbBridge("reschedule_appointment", [], { appointment_id: id, ...body });
  if (!res || !res.success) {
    return NextResponse.json({ error: res?.error || "Failed to reschedule appointment" }, { status: 400 });
  }
  return NextResponse.json(res, { status: 200 });
}

// Cancel
export async function DELETE(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> | { id: string } }
) {
  const resolved = await params;
  const id = resolved.id;
  let reason = "Patient request";
  let cancelled_by = "patient";

  try {
    const body = await request.json();
    if (body.reason) reason = body.reason;
    if (body.cancelled_by) cancelled_by = body.cancelled_by;
  } catch (e) {}

  const backendUrl = getBackendApiUrl();

  // Try FastAPI backend first
  try {
    const res = await fetchBackendWithRetry(`${backendUrl}/appointments/${encodeURIComponent(id)}/cancel`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ reason, cancelled_by }),
      timeoutMs: 15000
    });
    if (res.ok) {
      const data = await res.json();
      return NextResponse.json(data, { status: 200 });
    } else {
      const errData = await res.json().catch(() => ({}));
      if (isRemoteBackendUrl(backendUrl) || res.status >= 400) {
        return NextResponse.json({ error: errData.detail || "Cancellation failed." }, { status: res.status });
      }
    }
  } catch (e: any) {
    if (isRemoteBackendUrl(backendUrl)) {
      return NextResponse.json({ error: e?.message || "Cancellation service temporarily unreachable." }, { status: 503 });
    }
  }

  // Fallback to db_bridge
  const res = callDbBridge("cancel_appointment", [], { appointment_id: id, reason, cancelled_by });
  if (!res || !res.success) {
    return NextResponse.json({ error: res?.error || "Failed to cancel appointment" }, { status: 400 });
  }
  return NextResponse.json(res, { status: 200 });
}

export async function POST(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> | { id: string } }
) {
  return DELETE(request, { params });
}
