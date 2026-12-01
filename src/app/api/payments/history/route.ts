import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/dbBridge";
import { getBackendAuthorizationHeader, requireAuth } from "@/lib/server-auth";
import { fetchBackendWithRetry, getBackendApiUrl, isRemoteBackendUrl } from "@/lib/backendUrl";

export const dynamic = "force-dynamic";

const NO_STORE_HEADERS = {
  "Cache-Control": "no-store, no-cache, must-revalidate"
};

export async function GET(request: NextRequest) {
  try {
    const { user, error } = await requireAuth(request);
    if (error) return error;

    const backendUrl = getBackendApiUrl();
    const authHeader = getBackendAuthorizationHeader(request, user);

    try {
      const apiRes = await fetchBackendWithRetry(
        `${backendUrl}/payments/history?user_id=${encodeURIComponent(user.id)}&role=${encodeURIComponent(user.role)}`,
        {
          headers: authHeader ? { Authorization: authHeader } : {},
          timeoutMs: 15000
        }
      );
      if (apiRes.ok) {
        const data = await apiRes.json();
        return NextResponse.json(data, { status: 200, headers: NO_STORE_HEADERS });
      }
      if (isRemoteBackendUrl(backendUrl)) {
        const errBody = await apiRes.json().catch(() => ({ error: "Failed to load payment history" }));
        return NextResponse.json(errBody, { status: apiRes.status, headers: NO_STORE_HEADERS });
      }
    } catch (err: any) {
      if (isRemoteBackendUrl(backendUrl)) {
        return NextResponse.json(
          { error: "Payment history service temporarily unreachable" },
          { status: 503, headers: NO_STORE_HEADERS }
        );
      }
    }

    const result = callDbBridge("payment_history", [user.id, user.role]);
    return NextResponse.json(result || [], { status: 200, headers: NO_STORE_HEADERS });
  } catch (err: any) {
    return NextResponse.json({ error: err.message }, { status: 500 });
  }
}
