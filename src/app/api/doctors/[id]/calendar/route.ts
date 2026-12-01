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

function checkDoctorOwnership(user: any, doctorId: string): NextResponse | null {
  if (user.role === "doctor" && (!user.doctor_id || user.doctor_id !== doctorId)) {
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
  const authHeader = getBackendAuthorizationHeader(request, user);

  try {
    const qs = new URLSearchParams();
    if (startDate) qs.set("start_date", startDate);
    if (endDate) qs.set("end_date", endDate);

    const apiRes = await fetchBackendWithRetry(
      `${backendUrl}/doctors/${encodeURIComponent(id)}/calendar?${qs.toString()}`,
      {
        headers: authHeader ? { Authorization: authHeader } : {},
        timeoutMs: 12000
      }
    );

    if (apiRes.ok) {
      const data = await apiRes.json();
      return NextResponse.json(data, { status: 200, headers: NO_STORE_HEADERS });
    }
    if (isRemoteBackendUrl(backendUrl)) {
      const errData = await apiRes.json().catch(() => ({}));
      const detail = typeof errData.detail === "object"
        ? errData.detail
        : { error: errData.detail || errData.error || "Failed to load calendar data." };
      return NextResponse.json(detail, { status: apiRes.status, headers: NO_STORE_HEADERS });
    }
  } catch (err: any) {
    console.warn("[DoctorCalendar GET] FastAPI unreachable, falling back to dbBridge:", err.message);
    if (isRemoteBackendUrl(backendUrl)) {
      return NextResponse.json(
        { error: "Calendar service temporarily unreachable. Please retry." },
        { status: 503, headers: NO_STORE_HEADERS }
      );
    }
  }

  const data = callDbBridge("doctor_calendar", [id, startDate, endDate]);
  if (!data) {
    return NextResponse.json({ error: "Failed to load calendar data." }, { status: 500, headers: NO_STORE_HEADERS });
  }
  return NextResponse.json(data, { status: 200, headers: NO_STORE_HEADERS });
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
    const authHeader = getBackendAuthorizationHeader(request, user);
    const isBlock = action === "block";
    const isWeekdaySchedule = action === "weekday_schedule";

    try {
      const endpoint = isBlock
        ? `${backendUrl}/doctors/${encodeURIComponent(id)}/block-date`
        : isWeekdaySchedule
        ? `${backendUrl}/doctors/${encodeURIComponent(id)}/weekday-schedule`
        : `${backendUrl}/doctors/${encodeURIComponent(id)}/date-availability`;

      const apiRes = await fetchBackendWithRetry(endpoint, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(authHeader ? { Authorization: authHeader } : {})
        },
        body: JSON.stringify({ doctor_id: id, ...body }),
        timeoutMs: 15000
      });

      const data = await apiRes.json().catch(() => ({}));
      if (apiRes.ok) {
        return NextResponse.json(data, { status: 201, headers: NO_STORE_HEADERS });
      }
      if (isRemoteBackendUrl(backendUrl) || [400, 401, 403, 404, 409].includes(apiRes.status)) {
        const detail = typeof data.detail === "object" ? data.detail : { error: data.detail || data.error || "Failed to save availability." };
        return NextResponse.json(detail, { status: apiRes.status, headers: NO_STORE_HEADERS });
      }
    } catch (err: any) {
      console.warn("[DoctorCalendar POST] FastAPI unreachable, falling back to dbBridge:", err.message);
      if (isRemoteBackendUrl(backendUrl)) {
        return NextResponse.json(
          { error: "Calendar service temporarily unreachable. Please retry." },
          { status: 503, headers: NO_STORE_HEADERS }
        );
      }
    }

    const res = callDbBridge(isBlock ? "block_date" : "create_date_availability", [id], { doctor_id: id, ...body });
    if (!res || !res.success) {
      const status = res?.conflict ? 409 : 400;
      return NextResponse.json(res || { error: "Failed to save availability." }, { status, headers: NO_STORE_HEADERS });
    }
    return NextResponse.json(res, { status: 201, headers: NO_STORE_HEADERS });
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
    const authHeader = getBackendAuthorizationHeader(request, user);
    try {
      const apiRes = await fetchBackendWithRetry(
        `${backendUrl}/doctors/${encodeURIComponent(id)}/date-availability/${encodeURIComponent(availabilityId)}`,
        {
          method: "PUT",
          headers: {
            "Content-Type": "application/json",
            ...(authHeader ? { Authorization: authHeader } : {})
          },
          body: JSON.stringify(body),
          timeoutMs: 15000
        }
      );

      const data = await apiRes.json().catch(() => ({}));
      if (apiRes.ok) {
        return NextResponse.json(data, { status: 200, headers: NO_STORE_HEADERS });
      }
      if (isRemoteBackendUrl(backendUrl) || [400, 401, 403, 404, 409].includes(apiRes.status)) {
        const detail = typeof data.detail === "object" ? data.detail : { error: data.detail || data.error || "Failed to update availability." };
        return NextResponse.json(detail, { status: apiRes.status, headers: NO_STORE_HEADERS });
      }
    } catch (err: any) {
      console.warn("[DoctorCalendar PUT] FastAPI unreachable, falling back to dbBridge:", err.message);
      if (isRemoteBackendUrl(backendUrl)) {
        return NextResponse.json(
          { error: "Calendar service temporarily unreachable. Please retry." },
          { status: 503, headers: NO_STORE_HEADERS }
        );
      }
    }

    const res = callDbBridge("update_date_availability", [id, availabilityId], { doctor_id: id, availability_id: availabilityId, ...body });
    if (!res || !res.success) {
      const status = res?.conflict ? 409 : (res?.not_found ? 404 : 400);
      return NextResponse.json(res || { error: "Failed to update availability." }, { status, headers: NO_STORE_HEADERS });
    }
    return NextResponse.json(res, { status: 200, headers: NO_STORE_HEADERS });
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
  const authHeader = getBackendAuthorizationHeader(request, user);
  try {
    const endpoint = isBlock
      ? `${backendUrl}/doctors/${encodeURIComponent(id)}/block-date/${encodeURIComponent(targetId)}`
      : `${backendUrl}/doctors/${encodeURIComponent(id)}/date-availability/${encodeURIComponent(targetId)}`;

    const apiRes = await fetchBackendWithRetry(endpoint, {
      method: "DELETE",
      headers: authHeader ? { Authorization: authHeader } : {},
      timeoutMs: 15000
    });

    const data = await apiRes.json().catch(() => ({}));
    if (apiRes.ok) {
      return NextResponse.json(data, { status: 200, headers: NO_STORE_HEADERS });
    }
    if (isRemoteBackendUrl(backendUrl) || [400, 401, 403, 404, 409].includes(apiRes.status)) {
      const detail = typeof data.detail === "object" ? data.detail : { error: data.detail || data.error || "Failed to delete." };
      return NextResponse.json(detail, { status: apiRes.status, headers: NO_STORE_HEADERS });
    }
  } catch (err: any) {
    console.warn("[DoctorCalendar DELETE] FastAPI unreachable, falling back to dbBridge:", err.message);
    if (isRemoteBackendUrl(backendUrl)) {
      return NextResponse.json(
        { error: "Calendar service temporarily unreachable. Please retry." },
        { status: 503, headers: NO_STORE_HEADERS }
      );
    }
  }

  const res = callDbBridge(isBlock ? "unblock_date" : "delete_date_availability", [id, targetId]);
  if (!res || !res.success) {
    const status = res?.conflict ? 409 : (res?.not_found ? 404 : 400);
    return NextResponse.json(res || { error: "Failed to delete." }, { status, headers: NO_STORE_HEADERS });
  }
  return NextResponse.json(res, { status: 200, headers: NO_STORE_HEADERS });
}
