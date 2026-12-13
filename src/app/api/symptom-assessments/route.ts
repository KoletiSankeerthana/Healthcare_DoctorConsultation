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
  const { user, error } = await requireAuth(request, ["patient", "admin"]);
  if (error) return error;

  let body: any;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON request body." }, { status: 400 });
  }

  const patientId = user.patient_id || user.id;
  const description = body.description || body.symptom_description || "";
  if (!description.trim()) {
    return NextResponse.json(
      { error: "Please provide a description of your health concern." },
      { status: 400 }
    );
  }

  const payload = {
    patient_id: patientId,
    primary_concern: body.primary_concern || description.trim().slice(0, 100),
    description: description.trim(),
    selected_symptoms: body.selected_symptoms || [],
    duration: body.duration || body.symptom_duration || "Recently noticed",
    severity: body.severity || "Moderate",
    progression: body.progression || "unchanged",
    started_at: body.started_at,
    patient_context: body.patient_context,
    include_medical_documents: Boolean(body.include_medical_documents)
  };

  const backendUrl = getBackendApiUrl();
  const authHeader = getBackendAuthorizationHeader(request, user);

  try {
    const apiRes = await fetchBackendWithRetry(`${backendUrl}/symptom-assessments`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(authHeader ? { Authorization: authHeader } : {})
      },
      body: JSON.stringify(payload),
      timeoutMs: 20000
    });
    if (apiRes.ok || !isLocalPythonBridgeAllowed(backendUrl) || apiRes.status < 500) {
      return await forwardJsonResponse(apiRes, "Failed to initiate symptom assessment.");
    }
  } catch (netErr: unknown) {
    if (!isLocalPythonBridgeAllowed(backendUrl)) {
      return backendErrorResponse(netErr, "Symptom assessment service");
    }
  }

  const result = callDbBridge("create_assessment", [], payload);
  if (!result || result.error) {
    return NextResponse.json(
      { error: result?.error || "Failed to process symptom assessment." },
      { status: 400 }
    );
  }
  return NextResponse.json(result);
}

export async function GET(request: NextRequest) {
  const { user, error } = await requireAuth(request);
  if (error) return error;

  const patientId = user.patient_id || user.id;
  const backendUrl = getBackendApiUrl();
  const authHeader = getBackendAuthorizationHeader(request, user);

  try {
    const apiRes = await fetchBackendWithRetry(
      `${backendUrl}/symptom-assessments?patient_id=${encodeURIComponent(patientId)}`,
      {
        headers: authHeader ? { Authorization: authHeader } : {},
        timeoutMs: 12000
      }
    );
    if (apiRes.ok || !isLocalPythonBridgeAllowed(backendUrl) || apiRes.status < 500) {
      return await forwardJsonResponse(apiRes, "Failed to fetch symptom assessments.");
    }
  } catch (netErr: unknown) {
    if (!isLocalPythonBridgeAllowed(backendUrl)) {
      return backendErrorResponse(netErr, "Symptom assessment service");
    }
  }

  const result = callDbBridge<any[]>("list_assessments", [patientId]);
  return NextResponse.json(Array.isArray(result) ? result : []);
}
