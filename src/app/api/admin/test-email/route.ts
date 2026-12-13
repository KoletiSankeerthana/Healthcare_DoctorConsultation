import { NextRequest, NextResponse } from "next/server";
import { sendAdminTestEmail } from "@/lib/emailService";
import { getGmailOAuthStatusAsync } from "@/lib/gmailAuth";
import { getBackendAuthorizationHeader, requireAuth } from "@/lib/server-auth";
import {
  backendErrorResponse,
  fetchBackendWithRetry,
  forwardJsonResponse,
  getBackendApiUrl,
  isLocalPythonBridgeAllowed
} from "@/lib/backendUrl";

export const dynamic = "force-dynamic";

export async function GET(request: NextRequest) {
  const { user, error } = await requireAuth(request, ["admin"]);
  if (error) return error;
  try {
    const authHeader = getBackendAuthorizationHeader(request, user);
    let status = await getGmailOAuthStatusAsync(authHeader);

    // If backend only holds a raw environment refresh_token (no cached access_token/expiry yet),
    // verify it once against Google OAuth2 so revoked env tokens immediately surface in Admin Dashboard.
    if (
      status &&
      status.isConfigured &&
      status.hasRefreshToken &&
      status.storageBackend === "environment" &&
      !status.expiresAt &&
      !status.needsReauthorization
    ) {
      const backendUrl = getBackendApiUrl();
      try {
        const refRes = await fetchBackendWithRetry(`${backendUrl}/email/oauth/refresh`, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            ...(authHeader ? { Authorization: authHeader } : {})
          },
          body: JSON.stringify({}),
          timeoutMs: 10000
        });
        if (refRes.ok) {
          const refJson = await refRes.json().catch(() => null);
          if (refJson?.status) status = refJson.status;
        } else {
          status = await getGmailOAuthStatusAsync(authHeader);
        }
      } catch {
        // Keep best-effort status if backend refresh check times out
      }
    }

    return NextResponse.json(status);
  } catch (err: any) {
    return NextResponse.json({ error: err.message || "Failed to query OAuth status" }, { status: 500 });
  }
}

export async function POST(request: NextRequest) {
  const { user, error } = await requireAuth(request, ["admin"]);
  if (error) return error;

  try {
    const body = await request.json().catch(() => ({}));
    const recipient = (body.recipient || process.env.ADMIN_NOTIFICATION_EMAIL || "adminhealthcare4@gmail.com").trim();

    const emailRegex = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
    if (!emailRegex.test(recipient)) {
      return NextResponse.json(
        {
          success: false,
          error: "Invalid email address format.",
          recipient
        },
        { status: 400 }
      );
    }

    const backendUrl = getBackendApiUrl();
    const authHeader = getBackendAuthorizationHeader(request, user);

    // 1. Authoritative dispatch via persistent backend (uses Render SQLite oauth_tokens)
    try {
      const apiRes = await fetchBackendWithRetry(`${backendUrl}/email/test`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(authHeader ? { Authorization: authHeader } : {})
        },
        body: JSON.stringify({ recipient }),
        timeoutMs: 18000
      });
      if (apiRes.ok || !isLocalPythonBridgeAllowed(backendUrl) || apiRes.status < 500) {
        return await forwardJsonResponse(apiRes, "Gmail API rejected test email transmission.");
      }
    } catch (err: unknown) {
      if (!isLocalPythonBridgeAllowed(backendUrl)) {
        return backendErrorResponse(err, "Backend email service");
      }
    }

    // 2. Local development fallback only
    console.info("[admin/test-email] Dispatching test email locally...");
    const result = await sendAdminTestEmail(recipient);

    if (result.success) {
      return NextResponse.json({
        success: true,
        status: result.status,
        messageId: result.message_id,
        recipient: result.recipient_email,
        timestamp: new Date().toISOString(),
        message: `Live test email successfully delivered to ${result.recipient_email} via Gmail REST API.`
      });
    }

    return NextResponse.json(
      {
        success: false,
        status: result.status,
        recipient: result.recipient_email,
        error: result.error || "Gmail API rejected the transmission request."
      },
      { status: 400 }
    );
  } catch (err: any) {
    console.error("[admin/test-email] Error during test email dispatch.");
    return NextResponse.json(
      {
        success: false,
        error: err.message || "An unexpected internal error occurred."
      },
      { status: 500 }
    );
  }
}
