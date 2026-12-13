import { NextRequest, NextResponse } from "next/server";
import {
  backendErrorResponse,
  fetchBackendWithRetry,
  forwardJsonResponse,
  getBackendApiUrl
} from "@/lib/backendUrl";
import { getBackendAuthorizationHeader, requireAuth } from "@/lib/server-auth";

export const dynamic = "force-dynamic";

export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> | { id: string } }
) {
  const { user, error } = await requireAuth(request, ["patient", "doctor"]);
  if (error) return error;

  const { id } = await params;
  const backendUrl = getBackendApiUrl();
  const authHeader = getBackendAuthorizationHeader(request, user);
  const cookieHeader = request.headers.get("cookie") || "";

  try {
    const res = await fetchBackendWithRetry(
      `${backendUrl}/appointments/${encodeURIComponent(id)}/shared-documents`,
      {
        headers: {
          ...(authHeader ? { Authorization: authHeader } : {}),
          ...(cookieHeader ? { Cookie: cookieHeader } : {})
        },
        timeoutMs: 15000
      }
    );
    return await forwardJsonResponse(res, "Unable to fetch shared medical documents.");
  } catch (err: unknown) {
    return backendErrorResponse(err, "Appointment document sharing service");
  }
}

export async function POST(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> | { id: string } }
) {
  const { user, error } = await requireAuth(request, ["patient"]);
  if (error) return error;

  const { id } = await params;
  const body = await request.json().catch(() => null);
  if (!body || !Array.isArray(body.document_ids)) {
    return NextResponse.json({ error: "document_ids list is required." }, { status: 400 });
  }

  const backendUrl = getBackendApiUrl();
  const authHeader = getBackendAuthorizationHeader(request, user);
  const cookieHeader = request.headers.get("cookie") || "";

  try {
    const res = await fetchBackendWithRetry(
      `${backendUrl}/appointments/${encodeURIComponent(id)}/shared-documents`,
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(authHeader ? { Authorization: authHeader } : {}),
          ...(cookieHeader ? { Cookie: cookieHeader } : {})
        },
        body: JSON.stringify(body),
        timeoutMs: 15000
      }
    );
    return await forwardJsonResponse(res, "Unable to share medical documents.");
  } catch (err: unknown) {
    return backendErrorResponse(err, "Appointment document sharing service");
  }
}
