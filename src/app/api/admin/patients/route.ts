import { NextRequest, NextResponse } from "next/server";
import { requireAuth } from "@/lib/server-auth";
import { getBackendApiUrl } from "@/lib/backendUrl";
import { callDbBridge } from "@/lib/dbBridge";

export async function GET(request: NextRequest) {
  const { user, error } = await requireAuth(request, ["admin"]);
  if (error) return error;

  const { searchParams } = new URL(request.url);
  const search = searchParams.get("search") || "";
  const statusFilter = searchParams.get("status_filter") || "all";
  const backendUrl = getBackendApiUrl();

  // 1. Try FastAPI backend over HTTP
  try {
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 8000);
    const queryString = searchParams.toString();
    const apiRes = await fetch(`${backendUrl}/patient/admin/all-patients?${queryString}`, {
      headers: {
        Authorization: request.headers.get("authorization") || `Bearer ${user.session_token || ""}`,
      },
      signal: controller.signal
    });
    clearTimeout(timeoutId);

    if (apiRes.ok) {
      const data = await apiRes.json();
      return NextResponse.json(data);
    }
  } catch (netErr: any) {
    console.warn("[AdminPatientsAPI] FastAPI call failed, falling back to dbBridge:", netErr.message);
  }

  // 2. High-reliability fallback to local database via dbBridge
  try {
    const payload = { search, status_filter: statusFilter };
    const bridgeRes = callDbBridge<{ success: boolean; total: number; patients: any[] }>(
      "admin_list_patients",
      [],
      payload
    );

    if (bridgeRes && bridgeRes.success) {
      return NextResponse.json(bridgeRes);
    }
  } catch (bridgeErr: any) {
    console.error("[AdminPatientsAPI] dbBridge fallback error:", bridgeErr);
  }

  return NextResponse.json({ success: true, total: 0, patients: [] });
}

export async function PATCH(request: NextRequest) {
  const { user, error } = await requireAuth(request, ["admin"]);
  if (error) return error;

  try {
    const body = await request.json();
    const patientId = body.patient_id || body.id || body.user_id;
    if (!patientId) {
      return NextResponse.json({ error: "Missing patient_id" }, { status: 400 });
    }

    const backendUrl = getBackendApiUrl();

    // 1. Try FastAPI backend
    try {
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 8000);
      const apiRes = await fetch(`${backendUrl}/patient/admin/${encodeURIComponent(patientId)}/status`, {
        method: "PATCH",
        headers: {
          "Content-Type": "application/json",
          Authorization: request.headers.get("authorization") || `Bearer ${user.session_token || ""}`,
        },
        body: JSON.stringify(body),
        signal: controller.signal
      });
      clearTimeout(timeoutId);

      if (apiRes.ok) {
        const data = await apiRes.json();
        return NextResponse.json(data);
      }
    } catch (netErr: any) {
      console.warn("[AdminPatientsAPI PATCH] FastAPI failed, using dbBridge:", netErr.message);
    }

    // 2. Local fallback
    const res = callDbBridge<{ success: boolean; error?: string }>(
      "admin_toggle_patient_status",
      [patientId],
      body
    );

    if (res && res.success) {
      return NextResponse.json(res);
    }

    return NextResponse.json({ error: res?.error || "Failed to update patient status" }, { status: 400 });
  } catch (err: any) {
    return NextResponse.json({ error: err.message || "Internal server error" }, { status: 500 });
  }
}
