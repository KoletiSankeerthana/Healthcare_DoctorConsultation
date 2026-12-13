import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/pythonBridge";
import {
  backendErrorResponse,
  fetchBackendWithRetry,
  forwardJsonResponse,
  getBackendApiUrl,
  isLocalPythonBridgeAllowed
} from "@/lib/backendUrl";
import { getAuthenticatedUserAsync, getBackendAuthorizationHeader } from "@/lib/server-auth";

export const dynamic = "force-dynamic";

export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> }
) {
  const { id } = await params;

  if (!id) {
    return NextResponse.json({ error: "Doctor ID is required" }, { status: 400 });
  }

  const isWorkspace = request.nextUrl.searchParams.get("workspace") === "true";
  const backendUrl = getBackendApiUrl();

  let authHeader = request.headers.get("authorization") || "";
  if (isWorkspace) {
    const authUser = await getAuthenticatedUserAsync(request);
    if (!authUser) {
      return NextResponse.json({ error: "Authentication required." }, { status: 401 });
    }
    const role = (authUser.role || "").toLowerCase();
    if (role !== "admin" && (role !== "doctor" || authUser.doctor_id !== id)) {
      return NextResponse.json({ error: "Forbidden: You can only view your own workspace profile." }, { status: 403 });
    }
    authHeader = getBackendAuthorizationHeader(request, authUser) || authHeader;
  }

  try {
    const fastApiUrl = `${backendUrl}/doctors/${encodeURIComponent(id)}${isWorkspace ? "?workspace=true" : ""}`;
    const res = await fetchBackendWithRetry(fastApiUrl, {
      headers: authHeader ? { Authorization: authHeader } : {},
      timeoutMs: 12000
    });
    if (res.ok || !isLocalPythonBridgeAllowed(backendUrl) || res.status < 500) {
      return await forwardJsonResponse(
        res,
        "Doctor profile not found or currently under administrative review"
      );
    }
  } catch (err: unknown) {
    if (!isLocalPythonBridgeAllowed(backendUrl)) {
      return backendErrorResponse(err, "Doctor profile service");
    }
  }

  // Local development fallback
  const bridgeAction = isWorkspace ? "doctor_workspace_detail" : "doctor_detail";
  const doctor = callDbBridge(bridgeAction, [id]);

  if (!doctor || doctor.error || doctor.status === 404) {
    return NextResponse.json(
      { error: "Doctor profile not found or currently under administrative review" },
      { status: 404 }
    );
  }

  return NextResponse.json(doctor, { status: 200 });
}
