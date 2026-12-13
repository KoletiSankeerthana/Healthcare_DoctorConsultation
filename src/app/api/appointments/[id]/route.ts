import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/dbBridge";
import {
  backendErrorResponse,
  fetchBackendWithRetry,
  forwardJsonResponse,
  getBackendApiUrl,
  isLocalPythonBridgeAllowed
} from "@/lib/backendUrl";
import { getBackendAuthorizationHeader, requireAuth } from "@/lib/server-auth";

export const dynamic = "force-dynamic";

function checkLocalAppointmentOwnership(user: any, appointmentId: string): boolean {
  const role = (user.role || "").toLowerCase();
  if (role === "admin") return true;
  if (role === "doctor") {
    const docId = user.doctor_id;
    if (!docId) return false;
    const apts = callDbBridge<any[]>("doctor_appointments", [docId, "all"]) || [];
    return apts.some((a) => a.id === appointmentId || a.appointment_reference === appointmentId);
  }
  const patId = user.patient_id || user.id;
  const apts = callDbBridge<any[]>("patient_appointments", [patId, "all"]) || [];
  return apts.some((a) => a.id === appointmentId || a.appointment_reference === appointmentId);
}

// GET - Cancellation Policy and Eligibility
export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> | { id: string } }
) {
  const { user, error } = await requireAuth(request);
  if (error) return error;

  const resolved = await params;
  const id = resolved.id;
  const backendUrl = getBackendApiUrl();
  const authHeader = getBackendAuthorizationHeader(request, user);

  try {
    const res = await fetchBackendWithRetry(`${backendUrl}/appointments/${encodeURIComponent(id)}/cancellation-policy`, {
      headers: authHeader ? { Authorization: authHeader } : {},
      timeoutMs: 12000
    });
    if (res.ok || !isLocalPythonBridgeAllowed(backendUrl) || res.status < 500) {
      return await forwardJsonResponse(res, "Unable to fetch appointment policy.");
    }
  } catch (e: unknown) {
    if (!isLocalPythonBridgeAllowed(backendUrl)) {
      return backendErrorResponse(e, "Appointment service");
    }
  }

  if (!checkLocalAppointmentOwnership(user, id)) {
    return NextResponse.json({ error: "Forbidden: You do not own this appointment." }, { status: 403 });
  }
  const res = callDbBridge("check_cancellation_policy", [id]);
  if (res) return NextResponse.json(res, { status: 200 });
  return NextResponse.json({ error: "Appointment not found." }, { status: 404 });
}

// Reschedule
export async function PATCH(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> | { id: string } }
) {
  const { user, error } = await requireAuth(request);
  if (error) return error;

  const resolved = await params;
  const id = resolved.id;
  let body: any;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON request body." }, { status: 400 });
  }

  const backendUrl = getBackendApiUrl();
  const authHeader = getBackendAuthorizationHeader(request, user);

  try {
    const apiRes = await fetchBackendWithRetry(`${backendUrl}/appointments/${encodeURIComponent(id)}`, {
      method: "PATCH",
      headers: {
        "Content-Type": "application/json",
        ...(authHeader ? { Authorization: authHeader } : {})
      },
      body: JSON.stringify(body),
      timeoutMs: 15000
    });
    if (apiRes.ok || !isLocalPythonBridgeAllowed(backendUrl) || apiRes.status < 500) {
      return await forwardJsonResponse(apiRes, "Failed to reschedule appointment");
    }
  } catch (e: unknown) {
    if (!isLocalPythonBridgeAllowed(backendUrl)) {
      return backendErrorResponse(e, "Reschedule service");
    }
  }

  if (!checkLocalAppointmentOwnership(user, id)) {
    return NextResponse.json({ error: "Forbidden: You do not own this appointment." }, { status: 403 });
  }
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
  const { user, error } = await requireAuth(request);
  if (error) return error;

  const resolved = await params;
  const id = resolved.id;
  let reason = "Patient request";
  const callerRole = (user.role || "patient").toLowerCase();
  let cancelled_by = callerRole;

  try {
    const body = await request.json();
    if (body.reason) reason = body.reason;
    if (body.cancelled_by && callerRole === "admin") cancelled_by = body.cancelled_by;
  } catch {}

  const backendUrl = getBackendApiUrl();
  const authHeader = getBackendAuthorizationHeader(request, user);

  // Try FastAPI backend first
  try {
    const res = await fetchBackendWithRetry(`${backendUrl}/appointments/${encodeURIComponent(id)}/cancel`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(authHeader ? { Authorization: authHeader } : {})
      },
      body: JSON.stringify({ reason, cancelled_by }),
      timeoutMs: 15000
    });
    if (res.ok || !isLocalPythonBridgeAllowed(backendUrl) || res.status < 500) {
      return await forwardJsonResponse(res, "Cancellation failed.");
    }
  } catch (e: unknown) {
    if (!isLocalPythonBridgeAllowed(backendUrl)) {
      return backendErrorResponse(e, "Cancellation service");
    }
  }

  if (!checkLocalAppointmentOwnership(user, id)) {
    return NextResponse.json({ error: "Forbidden: You do not own this appointment." }, { status: 403 });
  }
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
