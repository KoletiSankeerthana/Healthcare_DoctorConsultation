import { NextRequest, NextResponse } from "next/server";
import { getBackendAuthorizationHeader, requireAuth } from "@/lib/server-auth";
import { callDbBridge } from "@/lib/dbBridge";
import {
  backendErrorResponse,
  fetchBackendWithRetry,
  forwardJsonResponse,
  getBackendApiUrl,
  isLocalPythonBridgeAllowed
} from "@/lib/backendUrl";

export const dynamic = "force-dynamic";

export async function POST(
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
      `${backendUrl}/symptom-assessments/${encodeURIComponent(id)}/complete?patient_id=${encodeURIComponent(patientId)}`,
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(authHeader ? { Authorization: authHeader } : {})
        },
        timeoutMs: 15000
      }
    );
    if (apiRes.ok || !isLocalPythonBridgeAllowed(backendUrl) || apiRes.status < 500) {
      return await forwardJsonResponse(apiRes, "Failed to complete symptom assessment.");
    }
  } catch (err: unknown) {
    if (!isLocalPythonBridgeAllowed(backendUrl)) {
      return backendErrorResponse(err, "Symptom assessment service");
    }
  }

  const result = callDbBridge("complete_assessment", [id, patientId], {
    assessment_id: id,
    patient_id: patientId
  });

  if (!result || result.error) {
    return NextResponse.json(
      { error: result?.error || "Failed to complete symptom assessment." },
      { status: 400 }
    );
  }

  return NextResponse.json(result);
}
