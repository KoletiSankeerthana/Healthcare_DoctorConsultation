import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/pythonBridge";
import { getBackendApiUrl } from "@/lib/backendUrl";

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

    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 8000);
    const apiRes = await fetch(
      `${backendUrl}/doctors/${encodeURIComponent(id)}/available-dates?${qs.toString()}`,
      { signal: controller.signal, cache: "no-store" }
    );
    clearTimeout(timeoutId);

    if (apiRes.ok) {
      const data = await apiRes.json();
      return NextResponse.json(data, { status: 200 });
    }
  } catch (err: any) {
    console.warn("[AvailableDates] FastAPI unreachable, falling back to dbBridge:", err.message);
  }

  const fallback = callDbBridge("available_dates", [id, mode]);
  if (fallback) {
    return NextResponse.json(fallback, { status: 200 });
  }

  return NextResponse.json(
    { doctor_id: id, available_dates: [], dates: [] },
    { status: 200 }
  );
}
