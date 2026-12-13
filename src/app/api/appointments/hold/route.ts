import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/dbBridge";
import { getBackendAuthorizationHeader, requireAuth } from "@/lib/server-auth";
import {
  extractErrorMessage,
  fetchBackendWithRetry,
  getBackendApiUrl,
  isForeignLocalServerResponse,
  isLocalPythonBridgeAllowed,
  isRemoteBackendUrl
} from "@/lib/backendUrl";

export const dynamic = "force-dynamic";

const NO_STORE_HEADERS = {
  "Cache-Control": "no-store, no-cache, must-revalidate"
};

export async function POST(request: NextRequest) {
  try {
    const { user: authUser, error } = await requireAuth(request, ["patient", "admin"]);
    if (error) return error;

    const body = await request.json();
    const doctorId = body.doctor_id;
    const patientId = authUser.role === "admin" && body.patient_id ? body.patient_id : (authUser.patient_id || authUser.id);

    if (!doctorId) {
      return NextResponse.json({ success: false, error: "doctor_id is required." }, { status: 400 });
    }

    const backendUrl = getBackendApiUrl();
    const authHeader = getBackendAuthorizationHeader(request, authUser);

    // 1. Try FastAPI backend over HTTP
    try {
      const endpoint = `${backendUrl}/doctors/${encodeURIComponent(doctorId)}/hold-slot`;

      const apiRes = await fetchBackendWithRetry(endpoint, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(authHeader ? { Authorization: authHeader } : {})
        },
        body: JSON.stringify({
          doctor_id: doctorId,
          date: body.date,
          start_time: body.start_time,
          end_time: body.end_time,
          patient_id: patientId,
          hold_seconds: body.hold_seconds || 300
        }),
        timeoutMs: 12000
      });

      if (apiRes.ok) {
        const data = await apiRes.json();
        return NextResponse.json(data, { status: 200, headers: NO_STORE_HEADERS });
      }
      const rawHoldText = await apiRes.text().catch(() => "");
      let errData: any = {};
      try {
        errData = rawHoldText ? JSON.parse(rawHoldText) : {};
      } catch {
        errData = {};
      }
      const allowLocalFallback =
        isLocalPythonBridgeAllowed(backendUrl) &&
        isForeignLocalServerResponse(apiRes.status, errData, rawHoldText);
      if (!allowLocalFallback && (apiRes.status === 409 || isRemoteBackendUrl(backendUrl))) {
        return NextResponse.json(
          {
            success: false,
            error: extractErrorMessage(errData, "This slot is currently held or unavailable. Please choose another slot.")
          },
          { status: apiRes.status, headers: NO_STORE_HEADERS }
        );
      }
    } catch (e: any) {
      console.warn("[Hold API] FastAPI hold call failed or timed out:", e.message);
      if (isRemoteBackendUrl(backendUrl)) {
        return NextResponse.json(
          {
            success: false,
            error: "Slot reservation service temporarily unreachable. Please retry."
          },
          { status: 503, headers: NO_STORE_HEADERS }
        );
      }
    }

    // 2. Local Python DB bridge fallback (Local dev environment only)
    const res = callDbBridge("hold_slot", [], { ...body, patient_id: patientId });
    if (res && res.success) {
      return NextResponse.json(res, { status: 200, headers: NO_STORE_HEADERS });
    }
    return NextResponse.json(
      { error: res?.error || "This slot is currently held or unavailable. Please choose another slot." },
      { status: 409, headers: NO_STORE_HEADERS }
    );
  } catch (err: any) {
    console.error("[Hold API] Error handling hold request:", err);
    return NextResponse.json({ error: err.message }, { status: 500 });
  }
}

export async function DELETE(request: NextRequest) {
  const { user, error } = await requireAuth(request);
  if (error) return error;

  const { searchParams } = new URL(request.url);
  const holdId = searchParams.get("hold_id");
  if (!holdId) return NextResponse.json({ success: false }, { status: 400 });

  const backendUrl = getBackendApiUrl();
  const authHeader = getBackendAuthorizationHeader(request, user);
  try {
    const apiRes = await fetchBackendWithRetry(`${backendUrl}/appointments/hold?hold_id=${encodeURIComponent(holdId)}`, {
      method: "DELETE",
      headers: authHeader ? { Authorization: authHeader } : {},
      timeoutMs: 8000
    });
    if (apiRes.ok) {
      return NextResponse.json(await apiRes.json(), { status: 200, headers: NO_STORE_HEADERS });
    }
    if (isRemoteBackendUrl(backendUrl) || apiRes.status >= 400) {
      const errData = await apiRes.json().catch(() => ({}));
      return NextResponse.json(errData, { status: apiRes.status, headers: NO_STORE_HEADERS });
    }
  } catch (e) {}

  try {
    callDbBridge("release_hold", [holdId]);
  } catch (e) {}

  return NextResponse.json({ success: true }, { status: 200, headers: NO_STORE_HEADERS });
}
