import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/pythonBridge";
import {
  backendErrorResponse,
  fetchBackendWithRetry,
  forwardJsonResponse,
  getBackendApiUrl,
  isLocalPythonBridgeAllowed
} from "@/lib/backendUrl";

export const dynamic = "force-dynamic";

export async function GET(request: NextRequest) {
  const { searchParams } = new URL(request.url);
  const backendUrl = getBackendApiUrl();

  try {
    const fastApiUrl = `${backendUrl}/doctors?${searchParams.toString()}`;
    const res = await fetchBackendWithRetry(fastApiUrl, { timeoutMs: 12000 });
    if (res.ok || !isLocalPythonBridgeAllowed(backendUrl) || res.status < 500) {
      return await forwardJsonResponse(res, "Failed to load doctors.");
    }
  } catch (err: unknown) {
    if (!isLocalPythonBridgeAllowed(backendUrl)) {
      return backendErrorResponse(err, "Doctors directory service");
    }
  }

  // Local development fallback via SQLite bridge
  const payload = {
    search: searchParams.get("search") || "",
    specialty: searchParams.get("specialty") || "",
    city: searchParams.get("city") || "",
    consult_type: searchParams.get("type") || searchParams.get("consult_type") || "",
    min_exp: parseInt(searchParams.get("minExp") || searchParams.get("min_exp") || "0", 10),
    max_fee: parseFloat(searchParams.get("maxFee") || searchParams.get("max_fee") || "0"),
    min_rating: parseFloat(searchParams.get("minRating") || searchParams.get("min_rating") || "0"),
    language: searchParams.get("language") || "",
    sort_by: searchParams.get("sortBy") || searchParams.get("sort_by") || "rating"
  };

  const doctors = callDbBridge("approved_doctors", [JSON.stringify(payload)]);
  if (!doctors || !Array.isArray(doctors)) {
    return NextResponse.json({ error: "Doctors directory unavailable." }, { status: 503 });
  }
  return NextResponse.json(doctors, { status: 200 });
}
