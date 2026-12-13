import { NextRequest } from "next/server";
import {
  backendErrorResponse,
  fetchBackendWithRetry,
  forwardJsonResponse,
  getBackendApiUrl
} from "@/lib/backendUrl";
import { getBackendAuthorizationHeader, requireAuth } from "@/lib/server-auth";

export const dynamic = "force-dynamic";

export async function DELETE(
  request: NextRequest,
  { params }: { params: Promise<{ id: string; docId: string }> | { id: string; docId: string } }
) {
  const { user, error } = await requireAuth(request, ["patient"]);
  if (error) return error;

  const { id, docId } = await params;
  const backendUrl = getBackendApiUrl();
  const authHeader = getBackendAuthorizationHeader(request, user);
  const cookieHeader = request.headers.get("cookie") || "";

  try {
    const res = await fetchBackendWithRetry(
      `${backendUrl}/appointments/${encodeURIComponent(id)}/shared-documents/${encodeURIComponent(docId)}`,
      {
        method: "DELETE",
        headers: {
          ...(authHeader ? { Authorization: authHeader } : {}),
          ...(cookieHeader ? { Cookie: cookieHeader } : {})
        },
        timeoutMs: 15000
      }
    );
    return await forwardJsonResponse(res, "Unable to revoke shared report access.");
  } catch (err: unknown) {
    return backendErrorResponse(err, "Appointment document sharing service");
  }
}

export async function POST(
  request: NextRequest,
  context: { params: Promise<{ id: string; docId: string }> | { id: string; docId: string } }
) {
  return DELETE(request, context);
}
