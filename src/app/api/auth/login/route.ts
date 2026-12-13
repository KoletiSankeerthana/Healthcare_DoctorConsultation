import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/dbBridge";
import {
  backendErrorResponse,
  fetchBackendWithRetry,
  getBackendApiUrl,
  isLocalPythonBridgeAllowed,
  isRemoteBackendUrl
} from "@/lib/backendUrl";
import { createSignedSessionToken, invalidateSession } from "@/lib/server-auth";

export const dynamic = "force-dynamic";
export const maxDuration = 60;

export async function POST(request: NextRequest) {
  try {
    let body: any;
    try {
      body = await request.json();
    } catch {
      return NextResponse.json({ error: "Invalid login request payload." }, { status: 400 });
    }

    const identifier = body.identifier || body.email || body.phone || "";
    const password = body.password || "";
    const expected_role = body.expected_role || body.role;

    if (!identifier.trim()) {
      return NextResponse.json(
        { error: "Please enter your registered email address or mobile number." },
        { status: 400 }
      );
    }

    if (!password) {
      return NextResponse.json(
        { error: "Please enter your password." },
        { status: 400 }
      );
    }

    // Clear any prior cached session token cleanly when switching accounts
    const previousToken = request.cookies.get("mediverse_session")?.value;
    if (previousToken) {
      invalidateSession(previousToken);
    }

    const backendUrl = getBackendApiUrl();
    const allowLocal = isLocalPythonBridgeAllowed(backendUrl);
    let result: any = null;

    // 1. Call FastAPI backend with bounded cold-start retries ONLY for 502/503/504/network timeouts
    try {
      const apiRes = await fetchBackendWithRetry(`${backendUrl}/auth/login`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          identifier: identifier.trim(),
          email: identifier.trim(),
          password,
          expected_role
        }),
        timeoutMs: 18000,
        maxAttempts: isRemoteBackendUrl(backendUrl) ? 3 : 1,
        retryDelayMs: 1200
      });

      const rawText = await apiRes.text().catch(() => "");
      let parsed: any = null;
      if (rawText) {
        try {
          parsed = JSON.parse(rawText);
        } catch {
          parsed = null;
        }
      }

      if (apiRes.ok) {
        if (!parsed || typeof parsed !== "object") {
          return NextResponse.json(
            { error: "Authentication server returned an invalid response. Please try again." },
            { status: 502 }
          );
        }
        result = parsed;
      } else if ([502, 503, 504].includes(apiRes.status)) {
        if (!allowLocal) {
          const upstreamErr =
            parsed && typeof parsed === "object"
              ? parsed.detail || parsed.error || parsed.message
              : null;
          const upstreamDetails =
            parsed && Array.isArray(parsed.details) && parsed.details.length > 0
              ? ` (${parsed.details[0]})`
              : "";
          return NextResponse.json(
            {
              error:
                typeof upstreamErr === "string" && upstreamErr.trim()
                  ? `${upstreamErr}${upstreamDetails}`
                  : apiRes.status === 504
                  ? "Authentication server timed out while waking up. Please retry in a few seconds."
                  : "Authentication server is starting up or temporarily unavailable. Please retry in a few seconds."
            },
            { status: apiRes.status === 504 ? 504 : 503 }
          );
        }
      } else if (
        allowLocal &&
        apiRes.status === 422 &&
        rawText.includes("Extra inputs are not permitted") &&
        (rawText.includes("identifier") || rawText.includes("expected_role"))
      ) {
        // Port 8000 on localhost is occupied by another service with an incompatible schema;
        // fall back cleanly to local Python DB bridge so localhost login works.
        console.warn("[Login] Port 8000 returned incompatible schema VALIDATION_ERROR; falling back to local dbBridge.");
      } else {
        // Authoritative 400 / 401 / 403 / 404 / 500 from backend — NEVER retry or mask as 200/401
        const rawErr = parsed && (parsed.detail || parsed.error || parsed.message);
        const errorMessage =
          typeof rawErr === "string"
            ? rawErr
            : rawErr && typeof rawErr === "object" && typeof rawErr.message === "string"
            ? rawErr.message
            : apiRes.status === 401
            ? "Invalid email or password. Please verify your credentials."
            : apiRes.status === 403
            ? "Access denied for this account or portal role."
            : "Authentication server error. Please try again shortly.";
        return NextResponse.json({ error: errorMessage }, { status: apiRes.status });
      }
    } catch (netErr: any) {
      console.warn("[Login] FastAPI network/timeout failure:", netErr?.message);
      if (!allowLocal) {
        return backendErrorResponse(netErr, "Authentication server");
      }
    }

    // 2. Direct Python DB bridge fallback (local development only)
    if (!result && allowLocal) {
      result = callDbBridge("auth_login", [], {
        identifier: identifier.trim(),
        password,
        expected_role
      });
      if (!result) {
        return NextResponse.json(
          { error: "Local authentication service unavailable. Ensure backend or local database is accessible." },
          { status: 503 }
        );
      }
    }

    if (!result || result.error || !result.success) {
      return NextResponse.json(
        { error: result?.error || "Invalid email or password. Please verify your email/phone and password." },
        { status: 401 }
      );
    }

    const userWithToken = {
      ...result.user,
      session_token: result.session_token
    };

    const response = NextResponse.json({
      success: true,
      user: userWithToken,
      session_token: result.session_token,
      redirect_url: result.redirect_url,
      message: `Welcome back, ${result.user.full_name}!`
    });

    // Set secure HTTP-only cookies with session token and cryptographic signature
    // Honor actual HTTPS transport so Vercel HTTPS sets Secure=true while localhost `next start` over HTTP works cleanly.
    const forwardedProto = (request.headers.get("x-forwarded-proto") || "").split(",")[0].trim().toLowerCase();
    const isHttpsRequest = request.nextUrl.protocol === "https:" || forwardedProto === "https";
    if (result.session_token) {
      response.cookies.set("mediverse_session", result.session_token, {
        httpOnly: true,
        secure: isHttpsRequest,
        sameSite: "lax",
        path: "/",
        maxAge: 7 * 24 * 60 * 60 // 7 days
      });

      // Set cryptographically signed session token for zero-latency serverless verification
      const signedAuth = createSignedSessionToken(userWithToken, result.session_token);
      response.cookies.set("mediverse_auth", signedAuth, {
        httpOnly: true,
        secure: isHttpsRequest,
        sameSite: "lax",
        path: "/",
        maxAge: 7 * 24 * 60 * 60
      });

      // Client-accessible role cookie for frontend UI routing
      response.cookies.set("mediverse_role", result.user.role, {
        httpOnly: false,
        secure: isHttpsRequest,
        sameSite: "lax",
        path: "/",
        maxAge: 7 * 24 * 60 * 60
      });
    }

    return response;
  } catch (err: any) {
    return NextResponse.json(
      { error: err.message || "Server error during authentication." },
      { status: 500 }
    );
  }
}
