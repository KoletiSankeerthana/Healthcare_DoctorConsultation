import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/dbBridge";
import {
  backendErrorResponse,
  fetchBackendWithRetry,
  forwardJsonResponse,
  getBackendApiUrl,
  isLocalPythonBridgeAllowed
} from "@/lib/backendUrl";

export const dynamic = "force-dynamic";

const NO_STORE_HEADERS = {
  "Cache-Control": "no-store, no-cache, must-revalidate"
};

export async function GET(request: NextRequest) {
  const backendUrl = getBackendApiUrl();
  const clientIp =
    request.headers.get("cf-connecting-ip") ||
    request.headers.get("x-forwarded-for") ||
    request.headers.get("x-real-ip") ||
    "";

  try {
    const apiRes = await fetchBackendWithRetry(`${backendUrl}/location/ip`, {
      headers: clientIp ? { "X-Forwarded-For": clientIp } : {},
      timeoutMs: 8000
    });
    if (apiRes.ok) {
      return await forwardJsonResponse(apiRes, "Network location lookup failed.");
    }
    if (!(apiRes.status === 404 || apiRes.status >= 500) || !isLocalPythonBridgeAllowed(backendUrl)) {
      return await forwardJsonResponse(apiRes, "Network location lookup failed.");
    }
  } catch (err: unknown) {
    if (!isLocalPythonBridgeAllowed(backendUrl)) {
      return backendErrorResponse(err, "Network location service");
    }
  }

  const localRes = callDbBridge<any>("ip_locate", [], { client_ip: clientIp });
  if (!localRes || !localRes.success) {
    return NextResponse.json(
      { success: false, error: localRes?.error || "Network location lookup unavailable." },
      { status: 503, headers: NO_STORE_HEADERS }
    );
  }
  return NextResponse.json(localRes, { status: 200, headers: NO_STORE_HEADERS });
}
