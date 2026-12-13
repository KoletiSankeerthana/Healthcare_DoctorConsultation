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
  { params }: { params: Promise<{ id: string; docId: string }> | { id: string; docId: string } }
) {
  const { user, error } = await requireAuth(request, ["patient", "doctor"]);
  if (error) return error;

  const { id, docId } = await params;
  const inlineParam = request.nextUrl.searchParams.get("inline");
  const isInline = inlineParam === "1" || inlineParam === "true";

  const backendUrl = getBackendApiUrl();
  const authHeader = getBackendAuthorizationHeader(request, user);
  const cookieHeader = request.headers.get("cookie") || "";

  try {
    const res = await fetchBackendWithRetry(
      `${backendUrl}/appointments/${encodeURIComponent(id)}/shared-documents/${encodeURIComponent(docId)}/file?inline=${isInline ? "true" : "false"}`,
      {
        headers: {
          ...(authHeader ? { Authorization: authHeader } : {}),
          ...(cookieHeader ? { Cookie: cookieHeader } : {})
        },
        timeoutMs: 30000
      }
    );

    if (res.ok) {
      const buf = await res.arrayBuffer();
      return new NextResponse(buf, {
        status: 200,
        headers: {
          "Content-Type": res.headers.get("content-type") || "application/octet-stream",
          "Content-Disposition": res.headers.get("content-disposition") || (isInline ? "inline" : "attachment"),
          "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"
        }
      });
    }

    return await forwardJsonResponse(res, "Unable to retrieve shared medical report.");
  } catch (err: unknown) {
    return backendErrorResponse(err, "Appointment medical report stream");
  }
}
