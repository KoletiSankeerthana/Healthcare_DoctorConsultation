import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/dbBridge";
import { getBackendAuthorizationHeader, requireAuth } from "@/lib/server-auth";
import {
  backendErrorResponse,
  fetchBackendWithRetry,
  forwardJsonResponse,
  getBackendApiUrl,
  isLocalPythonBridgeAllowed
} from "@/lib/backendUrl";

export const dynamic = "force-dynamic";

export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> }
) {
  const { user, error } = await requireAuth(request);
  if (error) return error;

  const { id } = await params;
  const patientId = user.patient_id || user.id;
  const backendUrl = getBackendApiUrl();
  const authHeader = getBackendAuthorizationHeader(request, user);

  try {
    const apiRes = await fetchBackendWithRetry(
      `${backendUrl}/symptom-assessments/${encodeURIComponent(id)}?patient_id=${encodeURIComponent(patientId)}`,
      {
        headers: authHeader ? { Authorization: authHeader } : {},
        timeoutMs: 12000
      }
    );
    if (apiRes.ok || !isLocalPythonBridgeAllowed(backendUrl) || apiRes.status < 500) {
      return await forwardJsonResponse(apiRes, "Assessment not found or unauthorized access.");
    }
  } catch (netErr: unknown) {
    if (!isLocalPythonBridgeAllowed(backendUrl)) {
      return backendErrorResponse(netErr, "Symptom assessment service");
    }
  }

  const result = callDbBridge("get_assessment", [id, patientId]);
  if (!result || result.error) {
    return NextResponse.json(
      { error: "Assessment not found or unauthorized access." },
      { status: 404 }
    );
  }
  return NextResponse.json(result);
}

export async function DELETE(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> }
) {
  const { user, error } = await requireAuth(request, ["patient", "admin"]);
  if (error) return error;

  const { id } = await params;
  const patientId = user.patient_id || user.id;
  const backendUrl = getBackendApiUrl();
  const authHeader = getBackendAuthorizationHeader(request, user);

  try {
    const apiRes = await fetchBackendWithRetry(
      `${backendUrl}/symptom-assessments/${encodeURIComponent(id)}?patient_id=${encodeURIComponent(patientId)}`,
      {
        method: "DELETE",
        headers: authHeader ? { Authorization: authHeader } : {},
        timeoutMs: 12000
      }
    );
    if (apiRes.ok || !isLocalPythonBridgeAllowed(backendUrl) || apiRes.status < 500) {
      return await forwardJsonResponse(apiRes, "Failed to delete assessment.");
    }
  } catch (netErr: unknown) {
    if (!isLocalPythonBridgeAllowed(backendUrl)) {
      return backendErrorResponse(netErr, "Symptom assessment service");
    }
  }

  const result = callDbBridge("delete_assessment", [id, patientId]);
  if (!result || result.error) {
    return NextResponse.json(
      { error: result?.error || "Failed to delete assessment." },
      { status: 400 }
    );
  }
  return NextResponse.json(result);
}
