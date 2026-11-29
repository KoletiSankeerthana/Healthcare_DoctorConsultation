import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/dbBridge";
import { requireAuth } from "@/lib/server-auth";
import { getBackendApiUrl } from "@/lib/backendUrl";

export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> }
) {
  const { user, error } = await requireAuth(request);
  if (error) return error;

  try {
    const { id } = await params;
    const patientId = user.patient_id || user.id;
    const backendUrl = getBackendApiUrl();

    // 1. Try FastAPI backend over HTTP
    try {
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 8000);
      const apiRes = await fetch(`${backendUrl}/symptom-assessments/${id}?patient_id=${encodeURIComponent(patientId)}`, {
        headers: {
          Authorization: request.headers.get("authorization") || ""
        },
        signal: controller.signal
      });
      clearTimeout(timeoutId);

      if (apiRes.ok) {
        const data = await apiRes.json();
        return NextResponse.json(data);
      }
    } catch (netErr: any) {
      console.warn("[GetAssessment] FastAPI unreachable, falling back to local dbBridge:", netErr.message);
    }

    // 2. Local fallback
    const result = callDbBridge("get_assessment", [id, patientId]);

    if (!result || result.error) {
      return NextResponse.json(
        { error: "Assessment not found or unauthorized access." },
        { status: 404 }
      );
    }

    return NextResponse.json(result);
  } catch (err: any) {
    return NextResponse.json(
      { error: err.message || "Failed to retrieve assessment." },
      { status: 500 }
    );
  }
}

export async function DELETE(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> }
) {
  const { user, error } = await requireAuth(request);
  if (error) return error;

  try {
    const { id } = await params;
    const patientId = user.patient_id || user.id;
    const backendUrl = getBackendApiUrl();

    // 1. Try FastAPI backend over HTTP
    try {
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 8000);
      const apiRes = await fetch(`${backendUrl}/symptom-assessments/${id}?patient_id=${encodeURIComponent(patientId)}`, {
        method: "DELETE",
        headers: {
          Authorization: request.headers.get("authorization") || ""
        },
        signal: controller.signal
      });
      clearTimeout(timeoutId);

      if (apiRes.ok) {
        const data = await apiRes.json();
        return NextResponse.json(data);
      }
    } catch (netErr: any) {
      console.warn("[DeleteAssessment] FastAPI unreachable, falling back to local dbBridge:", netErr.message);
    }

    // 2. Local fallback
    const result = callDbBridge("delete_assessment", [id, patientId]);

    if (!result || result.error) {
      return NextResponse.json(
        { error: result?.error || "Failed to delete assessment." },
        { status: 400 }
      );
    }

    return NextResponse.json(result);
  } catch (err: any) {
    return NextResponse.json(
      { error: err.message || "Failed to delete assessment." },
      { status: 500 }
    );
  }
}
