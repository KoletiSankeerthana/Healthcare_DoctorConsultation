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

  let body: any;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON request body." }, { status: 400 });
  }

  const question = body.question || "";
  const answer = body.answer || "";

  if (!answer.trim()) {
    return NextResponse.json(
      { error: "Please enter your answer to continue." },
      { status: 400 }
    );
  }

  const backendUrl = getBackendApiUrl();
  const authHeader = getBackendAuthorizationHeader(request, user);

  try {
    const apiRes = await fetchBackendWithRetry(
      `${backendUrl}/symptom-assessments/${encodeURIComponent(id)}/answers?patient_id=${encodeURIComponent(patientId)}`,
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(authHeader ? { Authorization: authHeader } : {})
        },
        body: JSON.stringify({
          question: question.trim(),
          answer: answer.trim()
        }),
        timeoutMs: 15000
      }
    );
    if (apiRes.ok || !isLocalPythonBridgeAllowed(backendUrl) || apiRes.status < 500) {
      return await forwardJsonResponse(apiRes, "Failed to submit follow-up answer.");
    }
  } catch (err: unknown) {
    if (!isLocalPythonBridgeAllowed(backendUrl)) {
      return backendErrorResponse(err, "Symptom assessment service");
    }
  }

  const result = callDbBridge("answer_question", [], {
    assessment_id: id,
    patient_id: patientId,
    question: question.trim(),
    answer: answer.trim()
  });

  if (!result || result.error) {
    return NextResponse.json(
      { error: result?.error || "Failed to submit follow-up answer." },
      { status: 400 }
    );
  }

  return NextResponse.json(result);
}
