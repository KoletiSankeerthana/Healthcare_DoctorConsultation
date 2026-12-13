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

export async function POST(request: NextRequest) {
  const { user, error } = await requireAuth(request);
  if (error) return error;

  let body: any;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON request body." }, { status: 400 });
  }

  const description = body.description || body.health_concern || "";
  if (!description.trim()) {
    return NextResponse.json(
      { error: "Description is required to suggest symptoms." },
      { status: 400 }
    );
  }

  const payload = {
    description: description.trim(),
    patient_context: body.patient_context || null
  };

  const backendUrl = getBackendApiUrl();
  const authHeader = getBackendAuthorizationHeader(request, user);

  try {
    const apiRes = await fetchBackendWithRetry(`${backendUrl}/symptom-assessments/suggest-symptoms`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(authHeader ? { Authorization: authHeader } : {})
      },
      body: JSON.stringify(payload),
      timeoutMs: 12000
    });
    if (apiRes.ok || !isLocalPythonBridgeAllowed(backendUrl) || apiRes.status < 500) {
      return await forwardJsonResponse(apiRes, "Failed to generate symptom suggestions.");
    }
  } catch (netErr: unknown) {
    if (!isLocalPythonBridgeAllowed(backendUrl)) {
      return backendErrorResponse(netErr, "Symptom suggestion service");
    }
  }

  const res = callDbBridge("suggest_symptoms", [], payload);
  if (!res || res.error) {
    return NextResponse.json(
      { error: res?.error || "Failed to generate symptom suggestions." },
      { status: 500 }
    );
  }
  return NextResponse.json(res);
}
