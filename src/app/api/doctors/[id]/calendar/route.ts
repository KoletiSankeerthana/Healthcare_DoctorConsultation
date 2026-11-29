import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/pythonBridge";
import { requireAuth } from "@/lib/server-auth";
import { getBackendApiUrl } from "@/lib/backendUrl";

function getAuthHeader(request: NextRequest, user: any): string {
  const header = request.headers.get("authorization");
  if (header) return header;
  const token = user?.session_token || request.cookies.get("mediverse_session")?.value;
  return token ? `Bearer ${token}` : "";
}

function checkDoctorOwnership(user: any, doctorId: string): NextResponse | null {
  if (user.role === "doctor" && user.doctor_id && user.doctor_id !== doctorId) {
    return NextResponse.json(
      { error: "Forbidden: You can only manage your own calendar.", code: "UNAUTHORIZED_DOCTOR" },
      { status: 403 }
    );
  }
  return null;
}

export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> | { id: string } }
) {
  const { user, error } = await requireAuth(request, ["doctor", "admin"]);
  if (error) return error;

  const { id } = await params;
  const forbidden = checkDoctorOwnership(user, id);
  if (forbidden) return forbidden;

  const { searchParams } = new URL(request.url);
  const startDate = searchParams.get("start_date") || "";
  const endDate = searchParams.get("end_date") || "";
  const backendUrl = getBackendApiUrl();

  try {
    const qs = new URLSearchParams();
    if (startDate) qs.set("start_date", startDate);
    if (endDate) qs.set("end_date", endDate);

    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 8000);
    const apiRes = await fetch(
      `${backendUrl}/doctors/${encodeURIComponent(id)}/calendar?${qs.toString()}`,
      {
        headers: { Authorization: getAuthHeader(request, user) },
        signal: controller.signal,
        cache: "no-store"
      }
    );
    clearTimeout(timeoutId);

    if (apiRes.ok) {
      const data = await apiRes.json();
      return NextResponse.json(data, { status: 200 });
    }
  } catch (err: any) {
    console.warn("[DoctorCalendar GET] FastAPI unreachable, falling back to dbBridge:", err.message);
  }

  const data = callDbBridge("doctor_calendar", [id, startDate, endDate]);
  if (!data) {
    return NextResponse.json({ error: "Failed to load calendar data." }, { status: 500 });
  }
  return NextResponse.json(data, { status: 200 });
}

export async function POST(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> | { id: string } }
) {
  const { user, error } = await requireAuth(request, ["doctor", "admin"]);
  if (error) return error;

  const { id } = await params;
  const forbidden = checkDoctorOwnership(user, id);
  if (forbidden) return forbidden;

  try {
    const body = await request.json();
    const action = body.action || "create";
    const backendUrl = getBackendApiUrl();
    const isBlock = action === "block";

    try {
      const endpoint = isBlock
        ? `${backendUrl}/doctors/${encodeURIComponent(id)}/block-date`
        : `${backendUrl}/doctors/${encodeURIComponent(id)}/date-availability`;

      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 8000);
      const apiRes = await fetch(endpoint, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: getAuthHeader(request, user)
        },
        body: JSON.stringify({ doctor_id: id, ...body }),
        signal: controller.signal
      });
      clearTimeout(timeoutId);

      const data = await apiRes.json().catch(() => ({}));
      if (apiRes.ok) {
        return NextResponse.json(data, { status: 201 });
      }
      if (apiRes.status === 400 || apiRes.status === 409) {
        const detail = typeof data.detail === "object" ? data.detail : { error: data.detail || data.error };
        return NextResponse.json(detail, { status: apiRes.status });
      }
    } catch (err: any) {
      console.warn("[DoctorCalendar POST] FastAPI unreachable, falling back to dbBridge:", err.message);
    }

    const res = callDbBridge(isBlock ? "block_date" : "create_date_availability", [id], { doctor_id: id, ...body });
    if (!res || !res.success) {
      const status = res?.conflict ? 409 : 400;
      return NextResponse.json(res || { error: "Failed to save availability." }, { status });
    }
    return NextResponse.json(res, { status: 201 });
  } catch (err: any) {
    return NextResponse.json({ error: err.message || "Invalid request." }, { status: 500 });
  }
}

export async function PUT(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> | { id: string } }
) {
  const { user, error } = await requireAuth(request, ["doctor", "admin"]);
  if (error) return error;

  const { id } = await params;
  const forbidden = checkDoctorOwnership(user, id);
  if (forbidden) return forbidden;

  try {
    const body = await request.json();
    const availabilityId = body.availability_id || body.id;
    if (!availabilityId) {
      return NextResponse.json({ error: "availability_id is required." }, { status: 400 });
    }

    const backendUrl = getBackendApiUrl();
    try {
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 8000);
      const apiRes = await fetch(
        `${backendUrl}/doctors/${encodeURIComponent(id)}/date-availability/${encodeURIComponent(availabilityId)}`,
        {
          method: "PUT",
          headers: {
            "Content-Type": "application/json",
            Authorization: getAuthHeader(request, user)
          },
          body: JSON.stringify(body),
          signal: controller.signal
        }
      );
      clearTimeout(timeoutId);

      const data = await apiRes.json().catch(() => ({}));
      if (apiRes.ok) {
        return NextResponse.json(data, { status: 200 });
      }
      if (apiRes.status === 400 || apiRes.status === 404 || apiRes.status === 409) {
        const detail = typeof data.detail === "object" ? data.detail : { error: data.detail || data.error };
        return NextResponse.json(detail, { status: apiRes.status });
      }
    } catch (err: any) {
      console.warn("[DoctorCalendar PUT] FastAPI unreachable, falling back to dbBridge:", err.message);
    }

    const res = callDbBridge("update_date_availability", [id, availabilityId], { doctor_id: id, availability_id: availabilityId, ...body });
    if (!res || !res.success) {
      const status = res?.conflict ? 409 : (res?.not_found ? 404 : 400);
      return NextResponse.json(res || { error: "Failed to update availability." }, { status });
    }
    return NextResponse.json(res, { status: 200 });
  } catch (err: any) {
    return NextResponse.json({ error: err.message || "Invalid request." }, { status: 500 });
  }
}

export async function DELETE(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> | { id: string } }
) {
  const { user, error } = await requireAuth(request, ["doctor", "admin"]);
  if (error) return error;

  const { id } = await params;
  const forbidden = checkDoctorOwnership(user, id);
  if (forbidden) return forbidden;

  const { searchParams } = new URL(request.url);
  const availabilityId = searchParams.get("availability_id");
  const overrideId = searchParams.get("override_id");
  const targetId = availabilityId || overrideId;
  const isBlock = Boolean(overrideId);

  if (!targetId) {
    return NextResponse.json({ error: "availability_id or override_id is required." }, { status: 400 });
  }

  const backendUrl = getBackendApiUrl();
  try {
    const endpoint = isBlock
      ? `${backendUrl}/doctors/${encodeURIComponent(id)}/block-date/${encodeURIComponent(targetId)}`
      : `${backendUrl}/doctors/${encodeURIComponent(id)}/date-availability/${encodeURIComponent(targetId)}`;

    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 8000);
    const apiRes = await fetch(endpoint, {
      method: "DELETE",
      headers: { Authorization: getAuthHeader(request, user) },
      signal: controller.signal
    });
    clearTimeout(timeoutId);

    const data = await apiRes.json().catch(() => ({}));
    if (apiRes.ok) {
      return NextResponse.json(data, { status: 200 });
    }
    if (apiRes.status === 400 || apiRes.status === 404 || apiRes.status === 409) {
      const detail = typeof data.detail === "object" ? data.detail : { error: data.detail || data.error };
      return NextResponse.json(detail, { status: apiRes.status });
    }
  } catch (err: any) {
    console.warn("[DoctorCalendar DELETE] FastAPI unreachable, falling back to dbBridge:", err.message);
  }

  const res = callDbBridge(isBlock ? "unblock_date" : "delete_date_availability", [id, targetId]);
  if (!res || !res.success) {
    const status = res?.conflict ? 409 : (res?.not_found ? 404 : 400);
    return NextResponse.json(res || { error: "Failed to delete." }, { status });
  }
  return NextResponse.json(res, { status: 200 });
}
