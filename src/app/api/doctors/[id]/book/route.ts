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

export async function POST(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> }
) {
  const { user, error } = await requireAuth(request, ["patient", "admin"]);
  if (error) return error;

  const { id } = await params;

  if (!id) {
    return NextResponse.json({ error: "Doctor ID is required" }, { status: 400 });
  }

  try {
    const body = await request.json();
    const payload = {
      doctor_id: id,
      patient_name: body.patient_name || body.patientName || user.full_name,
      patient_email: body.patient_email || body.patientEmail || user.email,
      patient_phone: body.patient_phone || user.phone || "+91 98765 43210",
      date: body.date || new Date().toISOString().split("T")[0],
      time: body.time || "10:00 AM",
      start_time: body.start_time,
      end_time: body.end_time,
      type: body.type || "online",
      symptoms: body.symptoms || "General medical consultation",
      notes: body.notes || "",
      patient_id: user.patient_id || user.id,
      hold_id: body.hold_id
    };

    const backendUrl = getBackendApiUrl();
    const authHeader = getBackendAuthorizationHeader(request, user);

    // 1. Authoritative FastAPI backend booking
    try {
      const apiRes = await fetchBackendWithRetry(`${backendUrl}/doctors/${encodeURIComponent(id)}/book`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(authHeader ? { Authorization: authHeader } : {})
        },
        body: JSON.stringify(payload),
        timeoutMs: 15000
      });

      const data = await apiRes.json().catch(() => ({}));
      if (apiRes.ok) {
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
      }
      if (isRemoteBackendUrl(backendUrl) || [400, 401, 403, 404, 409].includes(apiRes.status)) {
        return NextResponse.json(
          { error: data.detail || data.error || "Unable to reserve appointment slot." },
          { status: apiRes.status, headers: NO_STORE_HEADERS }
        );
      }
    } catch (netErr: any) {
      console.warn("[BookDoctor] FastAPI unreachable, falling back locally:", netErr.message);
      if (isRemoteBackendUrl(backendUrl)) {
        return NextResponse.json(
          { error: "Booking service temporarily unreachable. Please try again." },
          { status: 503, headers: NO_STORE_HEADERS }
        );
      }
    }

    const res = callDbBridge("book_appointment", [], payload);

    if (!res || !res.success) {
      return NextResponse.json(
        { error: res?.error || "Unable to reserve appointment slot. Slot may be taken or doctor unavailable." },
        { status: 400, headers: NO_STORE_HEADERS }
      );
    }

    if (res.appointment) {
      try {
        await sendAppointmentConfirmationEmails(res.appointment);
      } catch (e) {
        console.error("Non-fatal: Email dispatch failed after confirmed booking:", e);
      }
    }

    return NextResponse.json(res, { status: 201, headers: NO_STORE_HEADERS });
  } catch (err: any) {
    return NextResponse.json(
      { error: err.message || "Failed to process appointment booking" },
      { status: 500 }
    );
  }
}
