import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/dbBridge";
import { requireAuth } from "@/lib/server-auth";
import { getBackendApiUrl } from "@/lib/backendUrl";

export async function GET(request: NextRequest) {
  const { user, error } = await requireAuth(request);
  if (error) return error;

  try {
    const patientId = user.patient_id || user.id;
    const backendUrl = getBackendApiUrl();

    // 1. Try FastAPI backend over HTTP
    try {
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 8000);
      const apiRes = await fetch(`${backendUrl}/patient/profile?patient_id=${encodeURIComponent(patientId)}`, {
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
      console.warn("[PatientProfile] FastAPI unreachable, falling back to local dbBridge:", netErr.message);
    }

    // 2. Local fallback
    const profile = callDbBridge("get_patient_profile", [patientId]);
    if (!profile || profile.error) {
      return NextResponse.json(
        { error: profile?.error || "Failed to load patient profile." },
        { status: 404 }
      );
    }
    return NextResponse.json(profile);
  } catch (err: any) {
    return NextResponse.json(
      { error: err.message || "Internal server error fetching patient profile." },
      { status: 500 }
    );
  }
}

export async function PUT(request: NextRequest) {
  const { user, error } = await requireAuth(request);
  if (error) return error;

  try {
    const patientId = user.patient_id || user.id;
    const body = await request.json();
    const backendUrl = getBackendApiUrl();

    // 1. Try FastAPI backend over HTTP
    try {
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 8000);
      const apiRes = await fetch(`${backendUrl}/patient/profile`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: request.headers.get("authorization") || ""
        },
        body: JSON.stringify({ patient_id: patientId, ...body }),
        signal: controller.signal
      });
      clearTimeout(timeoutId);

      if (apiRes.ok) {
        const data = await apiRes.json();
        return NextResponse.json(data);
      }
    } catch (netErr: any) {
      console.warn("[SavePatientProfile] FastAPI unreachable, falling back to local dbBridge:", netErr.message);
    }

    // 2. Local fallback
    const res = callDbBridge("save_patient_profile", [patientId], body);
    if (!res || res.error) {
      return NextResponse.json(
        { error: res?.error || "Failed to save patient profile." },
        { status: 400 }
      );
    }
    return NextResponse.json(res);
  } catch (err: any) {
    return NextResponse.json(
      { error: err.message || "Internal server error saving patient profile." },
      { status: 500 }
    );
  }
}

export async function POST(request: NextRequest) {
  return PUT(request);
}
