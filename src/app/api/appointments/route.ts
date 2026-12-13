import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/pythonBridge";
import { getBackendAuthorizationHeader, requireAuth } from "@/lib/server-auth";
import { sendAppointmentConfirmationEmails } from "@/lib/emailService";
import {
  fetchBackendWithRetry,
  getBackendApiUrl,
  isRemoteBackendUrl
} from "@/lib/backendUrl";

export const dynamic = "force-dynamic";

const NO_STORE_HEADERS = {
  "Cache-Control": "no-store, no-cache, must-revalidate"
};

export async function GET(request: NextRequest) {
  const { user, error } = await requireAuth(request);
  if (error) return error;

  const { searchParams } = new URL(request.url);
  const status = searchParams.get("status") || "all";

  // Strict role isolation: patient only accesses their own records
  let effectiveRole = user.role;
  let effectivePatientId = user.patient_id || user.id;
  let effectiveDoctorId = user.doctor_id;

  if (user.role === "admin") {
    effectiveRole = searchParams.get("role") || "patient";
    effectivePatientId = searchParams.get("patient_id") || effectivePatientId;
    effectiveDoctorId = searchParams.get("doctor_id") || effectiveDoctorId;
  }

  const backendUrl = getBackendApiUrl();
  const authHeader = getBackendAuthorizationHeader(request, user);

  // 1. Try FastAPI backend over HTTP (Production on Vercel)
  try {
    const params = new URLSearchParams();
    params.set("role", effectiveRole);
    params.set("status", status);
    if (effectiveRole === "doctor" && effectiveDoctorId) {
      params.set("doctor_id", effectiveDoctorId);
    } else {
      params.set("patient_id", effectivePatientId);
    }

    const apiRes = await fetchBackendWithRetry(`${backendUrl}/appointments?${params.toString()}`, {
      headers: authHeader ? { Authorization: authHeader } : {},
      timeoutMs: 12000
    });

    if (apiRes.ok) {
      const data = await apiRes.json();
      return NextResponse.json(data, { status: 200, headers: NO_STORE_HEADERS });
    }
    if (isRemoteBackendUrl(backendUrl)) {
      const errBody = await apiRes.json().catch(() => ({ error: "Failed to load appointments" }));
      return NextResponse.json(errBody, { status: apiRes.status, headers: NO_STORE_HEADERS });
    }
  } catch (netErr: any) {
    console.warn("[Appointments] FastAPI unreachable, falling back to local dbBridge:", netErr.message);
    if (isRemoteBackendUrl(backendUrl)) {
      return NextResponse.json(
        { error: "Appointments service temporarily unreachable" },
        { status: 503, headers: NO_STORE_HEADERS }
      );
    }
  }

  // 2. Direct persistence via database bridge fallback (Local dev)
  let apts: any[] = [];
  if (effectiveRole === "doctor" && effectiveDoctorId) {
    apts = callDbBridge("doctor_appointments", [effectiveDoctorId, status]) || [];
  } else {
    apts = callDbBridge("patient_appointments", [effectivePatientId, status]) || [];
  }

  return NextResponse.json(apts, { status: 200, headers: NO_STORE_HEADERS });
}

export async function POST(request: NextRequest) {
  const { user, error } = await requireAuth(request, ["patient", "admin"]);
  if (error) return error;

  try {
    const body = await request.json();

    // Enforce authenticated ownership & parameters
    const bookingPayload = {
      ...body,
      patient_id: user.patient_id || user.id,
      patient_name: body.patient_name || user.full_name,
      patient_email: body.patient_email || user.email,
      patient_phone: body.patient_phone || user.phone || "+91 98765 43210"
    };

    const backendUrl = getBackendApiUrl();
    const authHeader = getBackendAuthorizationHeader(request, user);

    // 1. Try FastAPI backend over HTTP (Production on Vercel)
    try {
      const docId = bookingPayload.doctor_id || "doc-sankeerthana";
      const apiRes = await fetchBackendWithRetry(`${backendUrl}/doctors/${encodeURIComponent(docId)}/book`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(authHeader ? { Authorization: authHeader } : {})
        },
        body: JSON.stringify(bookingPayload),
        timeoutMs: 15000
      });

      if (apiRes.ok) {
        const data = await apiRes.json();
        const patOk = Boolean(data?.email_dispatch?.patient?.success || data?.email_dispatch?.patient?.status === "duplicate");
        const docOk = Boolean(data?.email_dispatch?.doctor?.success || data?.email_dispatch?.doctor?.status === "duplicate");
        if (data.appointment && (!patOk || !docOk)) {
          try {
            await sendAppointmentConfirmationEmails(data.appointment);
          } catch (e) {
            console.error("Non-fatal: Email dispatch failed after confirmed booking:", e);
          }
        }
        return NextResponse.json(data, { status: 201, headers: NO_STORE_HEADERS });
      } else {
        const errJson = await apiRes.json().catch(() => ({}));
        return NextResponse.json(
          { error: errJson.detail || errJson.error || "Unable to reserve appointment slot." },
          { status: apiRes.status, headers: NO_STORE_HEADERS }
        );
      }
    } catch (netErr: any) {
      console.warn("[BookAppointment] FastAPI unreachable, falling back to local dbBridge:", netErr.message);
      if (isRemoteBackendUrl(backendUrl)) {
        return NextResponse.json(
          { error: "Booking service temporarily unreachable. Please try again." },
          { status: 503, headers: NO_STORE_HEADERS }
        );
      }
    }

    // 2. Atomic reservation & automatic confirmation in SQLite database fallback (Local dev)
    const res = callDbBridge("book_appointment", [], bookingPayload);
    if (!res || !res.success) {
      return NextResponse.json(
        { error: res?.error || "Unable to reserve appointment slot. Slot may be taken or doctor unavailable." },
        { status: 400 }
      );
    }

    // Trigger Gmail confirmation & notification; failure will not undo booking
    if (res.appointment) {
      try {
        await sendAppointmentConfirmationEmails(res.appointment);
      } catch (e) {
        console.error("Non-fatal: Email dispatch failed after confirmed booking:", e);
      }
    }

    return NextResponse.json(res, { status: 201 });
  } catch (err: any) {
    return NextResponse.json({ error: err.message || "Failed to book appointment" }, { status: 500 });
  }
}
