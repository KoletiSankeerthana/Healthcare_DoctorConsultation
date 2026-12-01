import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/dbBridge";
import { getBackendAuthorizationHeader, requireAuth } from "@/lib/server-auth";
import { fetchBackendWithRetry, getBackendApiUrl, isRemoteBackendUrl } from "@/lib/backendUrl";

export const dynamic = "force-dynamic";

export async function POST(
  request: NextRequest,
  { params }: { params: Promise<{ paymentId: string }> | { paymentId: string } }
) {
  try {
    const { user, error } = await requireAuth(request);
    if (error) return error;
    const resolved = await params;
    const paymentId = resolved.paymentId;
    const body = await request.json().catch(() => ({}));

    const payload = {
      payment_id: paymentId,
      user_id: user.id,
      amount: body.amount,
      reason: body.reason || "Patient requested refund"
    };

    const backendUrl = getBackendApiUrl();
    const authHeader = getBackendAuthorizationHeader(request, user);

    try {
      const apiRes = await fetchBackendWithRetry(
        `${backendUrl}/payments/${encodeURIComponent(paymentId)}/refund`,
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            ...(authHeader ? { Authorization: authHeader } : {})
          },
          body: JSON.stringify(payload),
          timeoutMs: 20000
        }
      );
      const data = await apiRes.json().catch(() => ({}));
      if (apiRes.ok) {
        return NextResponse.json(data, { status: 200 });
      }
      if (isRemoteBackendUrl(backendUrl) || apiRes.status >= 400) {
        return NextResponse.json({ error: data.detail || data.error || "Failed to process refund." }, { status: apiRes.status });
      }
    } catch (e: any) {
      if (isRemoteBackendUrl(backendUrl)) {
        return NextResponse.json({ error: e?.message || "Refund service temporarily unreachable." }, { status: 503 });
      }
    }

    const result = callDbBridge("payment_refund", [paymentId, user.id], payload);

    if (!result || !result.success) {
      return NextResponse.json(
        { error: result?.error || "Failed to process refund." },
        { status: 400 }
      );
    }

    return NextResponse.json(result, { status: 200 });
  } catch (err: any) {
    return NextResponse.json({ error: err.message }, { status: 500 });
  }
}
