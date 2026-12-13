import { NextRequest } from "next/server";
import { callDbBridge } from "@/lib/dbBridge";
import { getBackendAuthorizationHeader, requireAuth } from "@/lib/server-auth";
import { getBackendApiUrl, isLocalPythonBridgeAllowed } from "@/lib/backendUrl";

export const dynamic = "force-dynamic";

export async function GET(request: NextRequest) {
  const { searchParams } = new URL(request.url);
  const paymentId = searchParams.get("payment_id") || searchParams.get("order_id");

  if (!paymentId) {
    return new Response("Missing payment_id or order_id parameter", { status: 400 });
  }

  const { user, error } = await requireAuth(request);
  if (error) return error;

  const backendUrl = getBackendApiUrl();
  const authHeader = getBackendAuthorizationHeader(request, user);
  const allowLocalFallback = isLocalPythonBridgeAllowed(backendUrl);
  const encoder = new TextEncoder();

  const stream = new ReadableStream({
    async start(controller) {
      let closed = false;
      let lastStatus = "";
      let iterations = 0;
      const maxIterations = 30; // Poll cleanly every 2s up to 60s

      const closeStream = () => {
        if (!closed) {
          closed = true;
          try {
            controller.close();
          } catch {}
        }
      };

      const pollOnce = async () => {
        if (closed || iterations >= maxIterations) {
          clearInterval(interval);
          closeStream();
          return;
        }
        iterations++;

        try {
          let resData: any = null;

          try {
            const apiRes = await fetch(
              `${backendUrl}/payments/${encodeURIComponent(paymentId)}/status`,
              {
                headers: authHeader ? { Authorization: authHeader } : {},
                cache: "no-store",
                signal: AbortSignal.timeout(8000)
              }
            );
            if (apiRes.ok) {
              resData = await apiRes.json();
            } else if ([401, 403, 404].includes(apiRes.status) || !allowLocalFallback) {
              const errBody = await apiRes.json().catch(() => ({ error: "Payment status check failed." }));
              if (apiRes.status < 500) {
                controller.enqueue(
                  encoder.encode(
                    `data: ${JSON.stringify({
                      error: errBody.detail || errBody.error || "Payment unavailable.",
                      status_code: apiRes.status,
                      timestamp: new Date().toISOString()
                    })}\n\n`
                  )
                );
                clearInterval(interval);
                closeStream();
                return;
              }
            }
          } catch {
            if (allowLocalFallback) {
              resData = callDbBridge("payment_status", [paymentId, user.id]);
            }
          }

          if (resData && resData.success) {
            const currentStatus = resData.status;
            if (currentStatus !== lastStatus || iterations % 3 === 0) {
              lastStatus = currentStatus;
              controller.enqueue(
                encoder.encode(
                  `data: ${JSON.stringify({
                    status: currentStatus,
                    payment: resData.payment,
                    order: resData.order,
                    appointment: resData.appointment,
                    timestamp: new Date().toISOString()
                  })}\n\n`
                )
              );
            }

            if (["SUCCESS", "TEST_SUCCESS", "FAILED", "CANCELLED", "REFUNDED"].includes(currentStatus)) {
              clearInterval(interval);
              setTimeout(closeStream, 500);
            }
          }
        } catch (err) {
          console.error("Payment stream check error:", err);
        }
      };

      const interval = setInterval(pollOnce, 2000);
      pollOnce();

      request.signal.addEventListener("abort", () => {
        clearInterval(interval);
        closeStream();
      });
    }
  });

  return new Response(stream, {
    headers: {
      "Content-Type": "text/event-stream",
      "Cache-Control": "no-cache, no-transform",
      Connection: "keep-alive"
    }
  });
}
