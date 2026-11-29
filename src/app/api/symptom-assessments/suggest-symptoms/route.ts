import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/dbBridge";
import { requireAuth } from "@/lib/server-auth";
import { getBackendApiUrl } from "@/lib/backendUrl";

export async function POST(request: NextRequest) {
  const { user, error } = await requireAuth(request);
  if (error) return error;

  try {
    const body = await request.json();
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

    // 1. Try FastAPI backend over HTTP
    try {
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 8000);
      const apiRes = await fetch(`${backendUrl}/symptom-assessments/suggest-symptoms`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: request.headers.get("authorization") || ""
        },
        body: JSON.stringify(payload),
        signal: controller.signal
      });
      clearTimeout(timeoutId);

      if (apiRes.ok) {
        const data = await apiRes.json();
        return NextResponse.json(data);
      }
    } catch (netErr: any) {
      console.warn("[SuggestSymptoms] FastAPI unreachable, falling back to local dbBridge:", netErr.message);
    }

    // 2. Local fallback
    const res = callDbBridge("suggest_symptoms", [], payload);
    if (!res || res.error) {
      return NextResponse.json(
        { error: res?.error || "Failed to generate symptom suggestions." },
        { status: 500 }
      );
    }

    return NextResponse.json(res);
  } catch (err: any) {
    return NextResponse.json(
      { error: err.message || "Internal server error generating symptom suggestions." },
      { status: 500 }
    );
  }
}
