import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/dbBridge";
import { getBackendAuthorizationHeader, requireAuth } from "@/lib/server-auth";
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
  const { user, error } = await requireAuth(request, ["patient", "admin"]);
  if (error) return error;

  const backendUrl = getBackendApiUrl();
  const authHeader = getBackendAuthorizationHeader(request, user);

  try {
    const apiRes = await fetchBackendWithRetry(`${backendUrl}/patient/location`, {
      headers: authHeader ? { Authorization: authHeader } : {},
      timeoutMs: 12000
    });
    if (apiRes.ok || !isLocalPythonBridgeAllowed(backendUrl) || (apiRes.status !== 404 && apiRes.status < 500)) {
      return await forwardJsonResponse(apiRes, "Failed to load patient location.");
    }
  } catch (err: unknown) {
    if (!isLocalPythonBridgeAllowed(backendUrl)) {
      return backendErrorResponse(err, "Patient location service");
    }
  }

  const targetId = user.patient_id || user.id;
  const localRes = callDbBridge("get_patient_location", [targetId]);
  if (!localRes) {
    return NextResponse.json({ has_location: false }, { status: 200, headers: NO_STORE_HEADERS });
  }
  return NextResponse.json(localRes, { status: 200, headers: NO_STORE_HEADERS });
}

export async function PUT(request: NextRequest) {
  const { user, error } = await requireAuth(request, ["patient", "admin"]);
  if (error) return error;

  let body: any;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON request body." }, { status: 400, headers: NO_STORE_HEADERS });
  }

  const backendUrl = getBackendApiUrl();
  const authHeader = getBackendAuthorizationHeader(request, user);

  try {
    const apiRes = await fetchBackendWithRetry(`${backendUrl}/patient/location`, {
      method: "PUT",
      headers: {
        "Content-Type": "application/json",
        ...(authHeader ? { Authorization: authHeader } : {})
      },
      body: JSON.stringify(body),
      timeoutMs: 15000
    });
    if (apiRes.ok || !isLocalPythonBridgeAllowed(backendUrl) || (apiRes.status !== 404 && apiRes.status < 500)) {
      return await forwardJsonResponse(apiRes, "Failed to update patient location.");
    }
  } catch (err: unknown) {
    if (!isLocalPythonBridgeAllowed(backendUrl)) {
      return backendErrorResponse(err, "Patient location service");
    }
  }

  const targetId = user.patient_id || user.id;
  const localRes = callDbBridge("save_patient_location", [targetId], body);
  if (!localRes || !localRes.success) {
    return NextResponse.json(
      { error: localRes?.error || "Failed to save patient location." },
      { status: 400, headers: NO_STORE_HEADERS }
    );
  }
  return NextResponse.json(localRes, { status: 200, headers: NO_STORE_HEADERS });
}

export async function POST(request: NextRequest) {
  return PUT(request);
}
