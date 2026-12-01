import { NextRequest, NextResponse } from "next/server";
import { getBackendAuthorizationHeader, requireAuth } from "@/lib/server-auth";
import { fetchBackendWithRetry, getBackendApiUrl } from "@/lib/backendUrl";

export const dynamic = "force-dynamic";

export async function POST(request: NextRequest) {
  try {
    const { user, error } = await requireAuth(request);
    if (error) return error;

    const body = await request.json().catch(() => ({}));
    const paymentOrOrderId = body.payment_or_order_id || body.cf_order_id || body.order_id || body.payment_id;
    if (!paymentOrOrderId) {
      return NextResponse.json({ error: "payment_or_order_id is required." }, { status: 400 });
    }

    const backendUrl = getBackendApiUrl();
    const authHeader = getBackendAuthorizationHeader(request, user);

    const apiRes = await fetchBackendWithRetry(`${backendUrl}/payments/reconcile`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(authHeader ? { Authorization: authHeader } : {})
      },
      body: JSON.stringify({
        payment_or_order_id: paymentOrOrderId,
        user_id: user.id
      }),
      timeoutMs: 20000
    });

    const data = await apiRes.json().catch(() => ({}));
    return NextResponse.json(data, { status: apiRes.status });
  } catch (err: any) {
    return NextResponse.json({ error: err?.message || "Reconciliation error" }, { status: 500 });
  }
}
