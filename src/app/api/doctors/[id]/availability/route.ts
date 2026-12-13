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
  { params }: { params: Promise<{ id: string }> | { id: string } }
) {
  const resolved = await params;
  const id = resolved.id;
  const { searchParams } = new URL(request.url);
  const targetDate = searchParams.get("date") || new Date().toISOString().split("T")[0];
  const mode = searchParams.get("mode") || "all";
  const holdId = searchParams.get("hold_id") || "";
  const patientId = searchParams.get("patient_id") || "";

  const backendUrl = getBackendApiUrl();

  // 1. Try FastAPI backend over HTTP (Production on Vercel)
  try {
    const query = new URLSearchParams({ date: targetDate, mode });
    if (holdId) query.set("hold_id", holdId);
    if (patientId) query.set("patient_id", patientId);
    const apiRes = await fetchBackendWithRetry(
      `${backendUrl}/doctors/${encodeURIComponent(id)}/availability?${query.toString()}`,
      { timeoutMs: 12000 }
    );

    if (apiRes.ok) {
      const data = await apiRes.json();
      return NextResponse.json(data, { status: 200, headers: NO_STORE_HEADERS });
    }
    if (isRemoteBackendUrl(backendUrl)) {
      const errBody = await apiRes.json().catch(() => ({ error: "Failed to fetch slots" }));
      return NextResponse.json(errBody, { status: apiRes.status, headers: NO_STORE_HEADERS });
    }
  } catch (netErr: any) {
    console.warn("[DoctorAvailability] FastAPI unreachable, falling back to local dbBridge:", netErr.message);
    if (isRemoteBackendUrl(backendUrl)) {
      return NextResponse.json(
        {
          doctor_id: id,
          date: targetDate,
          available: false,
          reason: "Availability service temporarily unreachable. Please retry.",
          total_available_slots: 0,
          slots: [],
          grouped_slots: { morning: [], afternoon: [], evening: [] }
        },
        { status: 503, headers: NO_STORE_HEADERS }
      );
    }
  }

  // 2. Dynamic slot generation from doctor's real saved schedule in database fallback (Local dev)
  const dynamicData = callDbBridge("get_slots", [id, targetDate, mode, holdId, patientId]);

  if (dynamicData) {
    return NextResponse.json(dynamicData, { status: 200, headers: NO_STORE_HEADERS });
  }

  // Graceful fallback with clear reason if doctor record is not initialized
  return NextResponse.json(
    {
      doctor_id: id,
      date: targetDate,
      available: false,
      reason: "No available consultation slots found for this date.",
      total_available_slots: 0,
      slots: [],
      grouped_slots: { morning: [], afternoon: [], evening: [] }
    },
    { status: 200, headers: NO_STORE_HEADERS }
  );
}

export async function POST(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> | { id: string } }
) {
  const { user, error } = await requireAuth(request, ["doctor", "admin"]);
  if (error) return error;

  const resolved = await params;
  const id = resolved.id;

  // Enforce doctor ownership or administrative access
  if (user.role === "doctor" && user.doctor_id !== id) {
    return NextResponse.json(
      { error: "Forbidden: You are not authorized to modify availability for this practitioner.", code: "UNAUTHORIZED_DOCTOR" },
      { status: 403 }
    );
  }

  try {
    const body = await request.json();
    const action = body.action || "save_schedule";
    const backendUrl = getBackendApiUrl();
    const authHeader = getBackendAuthorizationHeader(request, user);

    // 1. Try FastAPI backend over HTTP
    try {
      let targetPath = `/doctors/${encodeURIComponent(id)}/schedule`;
      if (action === "add_leave") targetPath = `/doctors/${encodeURIComponent(id)}/leaves`;
      else if (action === "cancel_leave") targetPath = `/doctors/${encodeURIComponent(id)}/leaves/cancel`;
      else if (action === "save_settings") targetPath = `/doctors/${encodeURIComponent(id)}/settings`;
      else if (action === "add_override" || action === "remove_override") targetPath = `/doctors/${encodeURIComponent(id)}/overrides`;
      else if (action === "apply_weekday_schedule") targetPath = `/doctors/${encodeURIComponent(id)}/weekday-schedule`;

      const apiRes = await fetchBackendWithRetry(`${backendUrl}${targetPath}`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(authHeader ? { Authorization: authHeader } : {})
        },
        body: JSON.stringify({ doctor_id: id, ...body }),
        timeoutMs: 15000
      });

      if (apiRes.ok) {
        const data = await apiRes.json();
        return NextResponse.json(data, { status: 200, headers: NO_STORE_HEADERS });
      }
      if (isRemoteBackendUrl(backendUrl)) {
        const errBody = await apiRes.json().catch(() => ({ error: "Failed to update availability" }));
        return NextResponse.json(errBody, { status: apiRes.status, headers: NO_STORE_HEADERS });
      }
    } catch (netErr: any) {
      console.warn("[DoctorAvailabilityUpdate] FastAPI unreachable, falling back to local dbBridge:", netErr.message);
      if (isRemoteBackendUrl(backendUrl)) {
        return NextResponse.json(
          { error: "Availability service temporarily unreachable. Please try again." },
          { status: 503, headers: NO_STORE_HEADERS }
        );
      }
    }

    let result: any = null;

    if (action === "add_override") {
      result = callDbBridge("add_override", [], { doctor_id: id, ...body });
    } else if (action === "remove_override") {
      result = callDbBridge("remove_override", [id, body.override_id]);
    } else if (action === "add_leave") {
      result = callDbBridge("add_leave", [id], { doctor_id: id, ...body });
    } else if (action === "cancel_leave") {
      result = callDbBridge("cancel_leave", [id, body.leave_id]);
    } else if (action === "save_settings") {
      result = callDbBridge("save_schedule_settings", [id], { doctor_id: id, ...body });
    } else {
      // Default: save weekly schedule
      result = callDbBridge("save_schedule", [], { doctor_id: id, ...body });
    }

    if (!result || result.error) {
      return NextResponse.json(
        { error: result?.error || "Failed to update practitioner schedule in database." },
        { status: 400 }
      );
    }

    return NextResponse.json(result, { status: 200 });
  } catch (err: any) {
    return NextResponse.json({ error: err.message || "Failed to process availability update." }, { status: 500 });
  }
}
