import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/pythonBridge";
import { requireAuth } from "@/lib/server-auth";
import { sendAppointmentConfirmationEmails } from "@/lib/emailService";
import { getBackendApiUrl } from "@/lib/backendUrl";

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

    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 8000);
    const apiRes = await fetch(`${backendUrl}/appointments?${params.toString()}`, {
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
    console.warn("[Appointments] FastAPI unreachable, falling back to local dbBridge:", netErr.message);
  }

  // 2. Direct persistence via database bridge fallback (Local dev)
  let apts: any[] = [];
  if (effectiveRole === "doctor" && effectiveDoctorId) {
    apts = callDbBridge("doctor_appointments", [effectiveDoctorId, status]) || [];
  } else {
    apts = callDbBridge("patient_appointments", [effectivePatientId, status]) || [];
  }

  return NextResponse.json(apts, { status: 200 });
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

    // 1. Try FastAPI backend over HTTP (Production on Vercel)
    try {
      const docId = bookingPayload.doctor_id || "doc-sankeerthana";
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 8000);
      const apiRes = await fetch(`${backendUrl}/doctors/${docId}/book`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: request.headers.get("authorization") || ""
        },
        body: JSON.stringify(bookingPayload),
        signal: controller.signal
      });
      clearTimeout(timeoutId);

      if (apiRes.ok) {
        const data = await apiRes.json();
        if (data.appointment) {
          try {
            await sendAppointmentConfirmationEmails(data.appointment);
          } catch (e) {
            console.error("Non-fatal: Email dispatch failed after confirmed booking:", e);
          }
        }
        return NextResponse.json(data, { status: 201 });
      } else {
        const errJson = await apiRes.json().catch(() => ({}));
        return NextResponse.json(
          { error: errJson.detail || "Unable to reserve appointment slot." },
          { status: apiRes.status }
        );
      }
    } catch (netErr: any) {
      console.warn("[BookAppointment] FastAPI unreachable, falling back to local dbBridge:", netErr.message);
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
