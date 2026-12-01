import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/pythonBridge";
import {
  fetchBackendWithRetry,
  getBackendApiUrl,
  isRemoteBackendUrl
} from "@/lib/backendUrl";

export const dynamic = "force-dynamic";

const NO_STORE_HEADERS = {
  "Cache-Control": "no-store, no-cache, must-revalidate"
};

export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> | { id: string } }
) {
  const resolved = await params;
  const id = resolved.id;
  const { searchParams } = new URL(request.url);
  const mode = searchParams.get("mode") || "all";
  const startDate = searchParams.get("start_date") || "";
  const endDate = searchParams.get("end_date") || "";

  const backendUrl = getBackendApiUrl();

  try {
    const qs = new URLSearchParams({ mode });
    if (startDate) qs.set("start_date", startDate);
    if (endDate) qs.set("end_date", endDate);

    const apiRes = await fetchBackendWithRetry(
      `${backendUrl}/doctors/${encodeURIComponent(id)}/available-dates?${qs.toString()}`,
      { timeoutMs: 12000 }
    );

    if (apiRes.ok) {
      const data = await apiRes.json();
      return NextResponse.json(data, { status: 200, headers: NO_STORE_HEADERS });
    }
    if (isRemoteBackendUrl(backendUrl)) {
      const errBody = await apiRes.json().catch(() => ({ error: "Failed to load available dates" }));
      return NextResponse.json(errBody, { status: apiRes.status, headers: NO_STORE_HEADERS });
    }
  } catch (err: any) {
    console.warn("[AvailableDates] FastAPI unreachable, falling back to dbBridge:", err.message);
    if (isRemoteBackendUrl(backendUrl)) {
      return NextResponse.json(
        { error: "Doctor availability service temporarily unreachable", doctor_id: id, available_dates: [], dates: [] },
        { status: 503, headers: NO_STORE_HEADERS }
      );
    }
  }

  const fallback = callDbBridge("available_dates", [id, mode]);
  if (fallback) {
    return NextResponse.json(fallback, { status: 200, headers: NO_STORE_HEADERS });
  }

  return NextResponse.json(
    { doctor_id: id, available_dates: [], dates: [] },
    { status: 200, headers: NO_STORE_HEADERS }
  );
}
