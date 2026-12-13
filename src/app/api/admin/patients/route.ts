import { NextRequest, NextResponse } from "next/server";
import { getBackendAuthorizationHeader, requireAuth } from "@/lib/server-auth";
import {
  backendErrorResponse,
  fetchBackendWithRetry,
  forwardJsonResponse,
  getBackendApiUrl,
  isLocalPythonBridgeAllowed
} from "@/lib/backendUrl";
import { callDbBridge } from "@/lib/dbBridge";

export const dynamic = "force-dynamic";

export async function GET(request: NextRequest) {
  const { user, error } = await requireAuth(request, ["admin"]);
  if (error) return error;

  const { searchParams } = new URL(request.url);
  const search = searchParams.get("search") || "";
  const statusFilter = searchParams.get("status_filter") || "all";
  const backendUrl = getBackendApiUrl();
  const authHeader = getBackendAuthorizationHeader(request, user);

  try {
    const queryString = searchParams.toString();
    const apiRes = await fetchBackendWithRetry(`${backendUrl}/patient/admin/all-patients?${queryString}`, {
      headers: authHeader ? { Authorization: authHeader } : {},
      timeoutMs: 12000
    });
    if (apiRes.ok || !isLocalPythonBridgeAllowed(backendUrl) || apiRes.status < 500) {
      return await forwardJsonResponse(apiRes, "Failed to load patients.");
    }
  } catch (netErr: unknown) {
    if (!isLocalPythonBridgeAllowed(backendUrl)) {
      return backendErrorResponse(netErr, "Admin patients service");
    }
  }

  const bridgeRes = callDbBridge<{ success: boolean; total: number; patients: any[] }>(
    "admin_list_patients",
    [],
    { search, status_filter: statusFilter }
  );
  if (bridgeRes && bridgeRes.success) {
    return NextResponse.json(bridgeRes);
  }
  return NextResponse.json({ error: "Unable to load admin patients." }, { status: 503 });
}

export async function PATCH(request: NextRequest) {
  const { user, error } = await requireAuth(request, ["admin"]);
  if (error) return error;

  let body: any;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON request body." }, { status: 400 });
  }

  const patientId = body.patient_id || body.id || body.user_id;
  if (!patientId) {
    return NextResponse.json({ error: "Missing patient_id" }, { status: 400 });
  }

  const backendUrl = getBackendApiUrl();
  const authHeader = getBackendAuthorizationHeader(request, user);

  try {
    const apiRes = await fetchBackendWithRetry(
      `${backendUrl}/patient/admin/patient/${encodeURIComponent(patientId)}/status`,
      {
        method: "PATCH",
        headers: {
          "Content-Type": "application/json",
          ...(authHeader ? { Authorization: authHeader } : {})
        },
        body: JSON.stringify(body),
        timeoutMs: 12000
      }
    );
    if (apiRes.ok || !isLocalPythonBridgeAllowed(backendUrl) || apiRes.status < 500) {
      return await forwardJsonResponse(apiRes, "Failed to update patient status.");
    }
  } catch (netErr: unknown) {
    if (!isLocalPythonBridgeAllowed(backendUrl)) {
      return backendErrorResponse(netErr, "Admin patients service");
    }
  }

  const res = callDbBridge<{ success: boolean; error?: string }>(
    "admin_toggle_patient_status",
    [patientId],
    body
  );
  if (res && res.success) {
    return NextResponse.json(res);
  }
  return NextResponse.json({ error: res?.error || "Failed to update patient status" }, { status: 400 });
}
