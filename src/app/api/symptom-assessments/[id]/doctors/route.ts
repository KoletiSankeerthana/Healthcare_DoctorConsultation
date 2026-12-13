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

export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> }
) {
  const { user, error } = await requireAuth(request, ["patient", "admin"]);
  if (error) return error;

  const { id } = await params;
  const patientId = user.patient_id || user.id;
  const city = request.nextUrl.searchParams.get("city") || "";
  const backendUrl = getBackendApiUrl();
  const authHeader = getBackendAuthorizationHeader(request, user);

  try {
    const qs = new URLSearchParams({ patient_id: patientId });
    if (city) qs.set("city", city);
    const apiRes = await fetchBackendWithRetry(
      `${backendUrl}/symptom-assessments/${encodeURIComponent(id)}/doctors?${qs.toString()}`,
      {
        headers: authHeader ? { Authorization: authHeader } : {},
        timeoutMs: 12000
      }
    );
    if (apiRes.ok || !isLocalPythonBridgeAllowed(backendUrl) || apiRes.status < 500) {
      return await forwardJsonResponse(apiRes, "Failed to fetch recommended doctors.");
    }
  } catch (err: unknown) {
    if (!isLocalPythonBridgeAllowed(backendUrl)) {
      return backendErrorResponse(err, "Doctor recommendation service");
    }
  }

  const result = callDbBridge<any[]>("assessment_doctors", [id, patientId, city]);
  return NextResponse.json(Array.isArray(result) ? result : []);
}
