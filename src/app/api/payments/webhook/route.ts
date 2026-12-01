import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/dbBridge";
import { fetchBackendWithRetry, getBackendApiUrl, isRemoteBackendUrl } from "@/lib/backendUrl";

export const dynamic = "force-dynamic";

export async function POST(request: NextRequest) {
  try {
    const rawBody = await request.text();
    const signatureHeader =
      request.headers.get("x-webhook-signature") ||
      request.headers.get("x-razorpay-signature") ||
      "";
    const timestampHeader = request.headers.get("x-webhook-timestamp") || "";

    let eventData: any = {};
    try {
      eventData = JSON.parse(rawBody);
    } catch (e) {
      // Malformed JSON
    }

    const backendUrl = getBackendApiUrl();

    // Forward to FastAPI backend with retry on transient cold start
    try {
      const fastApiRes = await fetchBackendWithRetry(`${backendUrl}/payments/webhook`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "x-webhook-signature": signatureHeader,
          "x-webhook-timestamp": timestampHeader
        },
        body: rawBody,
        timeoutMs: 20000
      });
      const data = await fastApiRes.json().catch(() => ({}));
      if (fastApiRes.ok) {
        return NextResponse.json(data, { status: 200 });
      }
      if (fastApiRes.status === 400 || isRemoteBackendUrl(backendUrl)) {
        return NextResponse.json(data, { status: fastApiRes.status });
      }
    } catch (e: any) {
      if (isRemoteBackendUrl(backendUrl)) {
        return NextResponse.json({ error: e?.message || "Webhook forwarding failed" }, { status: 503 });
      }
    }

    const payload = {
      raw_body: rawBody,
      signature_header: signatureHeader,
      timestamp_header: timestampHeader,
      event_data: eventData
    };

    const result = callDbBridge("payment_webhook", [], payload);

    if (!result || !result.success) {
      if (result?.status_code === 400) {
        return NextResponse.json({ error: result.error || "Invalid webhook signature" }, { status: 400 });
      }
    }

    return NextResponse.json(
      { status: "ok", received: true, message: result?.message || "Cashfree webhook processed" },
      { status: 200 }
    );
  } catch (err: any) {
    console.error("[Cashfree Webhook] Processing error:", err);
    return NextResponse.json(
      { error: err.message || "Webhook handling error" },
      { status: 500 }
    );
  }
}
