import { NextRequest, NextResponse } from "next/server";
import { getBackendAuthorizationHeader, requireAuth } from "@/lib/server-auth";
import {
  backendErrorResponse,
  fetchBackendWithRetry,
  forwardJsonResponse,
  getBackendApiUrl
} from "@/lib/backendUrl";

export const dynamic = "force-dynamic";

function checkDoctorOwnership(user: any, doctorId: string): NextResponse | null {
  if (user.role === "doctor" && (!user.doctor_id || user.doctor_id !== doctorId)) {
    return NextResponse.json(
      { error: "Forbidden: You can only manage your own practice location." },
      { status: 403 }
    );
  }
  return null;
}

export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> | { id: string } }
) {
  const { user, error } = await requireAuth(request, ["doctor", "admin"]);
  if (error) return error;

  const { id } = await params;
  const forbidden = checkDoctorOwnership(user, id);
  if (forbidden) return forbidden;

  const backendUrl = getBackendApiUrl();
  const authHeader = getBackendAuthorizationHeader(request, user);
  try {
    const apiRes = await fetchBackendWithRetry(`${backendUrl}/doctors/${encodeURIComponent(id)}/locations`, {
      headers: authHeader ? { Authorization: authHeader } : {},
      timeoutMs: 12000
    });
    return await forwardJsonResponse(apiRes, "Failed to load doctor practice location.");
  } catch (err: unknown) {
    return backendErrorResponse(err, "Doctor practice location service");
  }
}

export async function PUT(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> | { id: string } }
) {
  const { user, error } = await requireAuth(request, ["doctor", "admin"]);
  if (error) return error;

  const { id } = await params;
  const forbidden = checkDoctorOwnership(user, id);
  if (forbidden) return forbidden;

  let body: any;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON request body." }, { status: 400 });
  }

  const backendUrl = getBackendApiUrl();
  const authHeader = getBackendAuthorizationHeader(request, user);
  try {
    const apiRes = await fetchBackendWithRetry(`${backendUrl}/doctors/${encodeURIComponent(id)}/location`, {
      method: "PUT",
      headers: {
        "Content-Type": "application/json",
        ...(authHeader ? { Authorization: authHeader } : {})
      },
      body: JSON.stringify(body),
      timeoutMs: 15000
    });
    return await forwardJsonResponse(apiRes, "Failed to update doctor practice location.");
  } catch (err: unknown) {
    return backendErrorResponse(err, "Doctor practice location service");
  }
}

export async function POST(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> | { id: string } }
) {
  return PUT(request, { params });
}
