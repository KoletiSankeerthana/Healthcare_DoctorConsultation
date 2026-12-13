import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/dbBridge";
import { getBackendAuthorizationHeader, requireAuth } from "@/lib/server-auth";
import { fetchBackendWithRetry, getBackendApiUrl, isRemoteBackendUrl } from "@/lib/backendUrl";
import { sendAppointmentConfirmationEmails, sendPaymentReceiptEmail } from "@/lib/emailService";

export const dynamic = "force-dynamic";

const NO_STORE_HEADERS = {
  "Cache-Control": "no-store, no-cache, must-revalidate"
};

export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ paymentId: string }> | { paymentId: string } }
) {
  try {
    const { user, error } = await requireAuth(request);
    if (error) return error;
    const resolved = await params;
    const paymentId = resolved.paymentId;

    if (!paymentId) {
      return NextResponse.json({ error: "paymentId parameter required" }, { status: 400 });
    }

    const backendUrl = getBackendApiUrl();
    const authHeader = getBackendAuthorizationHeader(request, user);

    // 1. Try FastAPI backend over HTTP (includes real-time Cashfree reconciliation)
    try {
      const fastApiRes = await fetchBackendWithRetry(
        `${backendUrl}/payments/${encodeURIComponent(paymentId)}/status?user_id=${encodeURIComponent(user.id)}`,
        {
          headers: authHeader ? { Authorization: authHeader } : {},
          timeoutMs: 18000
        }
      );
      if (fastApiRes.ok) {
        const data = await fastApiRes.json();
        const confEmails = data?.email_results?.appointment_confirmation;
        const patOk = Boolean(confEmails?.patient?.success || confEmails?.patient?.status === "duplicate");
        const docOk = Boolean(confEmails?.doctor?.success || confEmails?.doctor?.status === "duplicate");
        if (
          data?.appointment &&
          !data?.reconciliation_required &&
          ["SUCCESS", "TEST_SUCCESS", "PAID"].includes(String(data?.status || data?.payment?.payment_status || "").toUpperCase()) &&
          (!patOk || !docOk)
        ) {
          await sendAppointmentConfirmationEmails(data.appointment).catch((e) => {
            console.warn("[Payment Status] Non-fatal confirmation email fallback warning:", e?.message || e);
          });
        }
        return NextResponse.json(data, { status: 200, headers: NO_STORE_HEADERS });
      }
      if (isRemoteBackendUrl(backendUrl)) {
        const errBody = await fastApiRes.json().catch(() => ({ error: "Payment record not found." }));
        return NextResponse.json(errBody, { status: fastApiRes.status, headers: NO_STORE_HEADERS });
      }
    } catch (e: any) {
      if (isRemoteBackendUrl(backendUrl)) {
        return NextResponse.json(
          { error: e?.message || "Payment status service temporarily unavailable." },
          { status: 503, headers: NO_STORE_HEADERS }
        );
      }
    }

    // 2. Direct Python DB bridge fallback (local dev)
    const result = callDbBridge("payment_status", [paymentId, user.id]);

    if (!result || !result.success) {
      return NextResponse.json(
        { error: result?.error || "Payment record not found." },
        { status: 404, headers: NO_STORE_HEADERS }
      );
    }

    if (result?.appointment && !result?.reconciliation_required && ["SUCCESS", "TEST_SUCCESS", "PAID"].includes(String(result?.status || result?.payment?.payment_status || "").toUpperCase())) {
      await sendAppointmentConfirmationEmails(result.appointment).catch((e) => {
        console.warn("[Payment Status] Non-fatal confirmation email fallback warning:", e?.message || e);
      });
    }

    return NextResponse.json(result, { status: 200, headers: NO_STORE_HEADERS });
  } catch (err: any) {
    return NextResponse.json({ error: err.message }, { status: 500 });
  }
}
