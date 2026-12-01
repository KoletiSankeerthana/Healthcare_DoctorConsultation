import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/dbBridge";
import { getBackendApiUrl } from "@/lib/backendUrl";
import { createSignedSessionToken } from "@/lib/server-auth";

export async function POST(request: NextRequest) {
  try {
    const body = await request.json();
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

    const backendUrl = getBackendApiUrl();
    let result: any = null;

    // 1. Try FastAPI backend over HTTP (Render or Localhost)
    try {
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 25000);
      const apiRes = await fetch(`${backendUrl}/auth/login`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          identifier: identifier.trim(),
          email: identifier.trim(),
          password,
          expected_role
        }),
        signal: controller.signal
      });
      clearTimeout(timeoutId);

      if (apiRes.ok) {
        result = await apiRes.json();
      } else {
        const errJson = await apiRes.json().catch(() => ({}));
        const errorMessage =
          errJson.detail ||
          errJson.message ||
          (apiRes.status === 401
            ? "Invalid email or password. Please check your credentials."
            : "Authentication failed. Please verify your credentials.");
        return NextResponse.json(
          { error: errorMessage },
          { status: apiRes.status }
        );
      }
    } catch (netErr: any) {
      console.warn("[Login] FastAPI call timed out or unreachable, using local bridge fallback:", netErr.message);
    }

    // 2. Direct Python DB bridge fallback
    if (!result) {
      result = callDbBridge("auth_login", [], {
        identifier: identifier.trim(),
        password,
        expected_role
      });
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
    if (result.session_token) {
      response.cookies.set("mediverse_session", result.session_token, {
        httpOnly: true,
        secure: process.env.NODE_ENV === "production",
        sameSite: "lax",
        path: "/",
        maxAge: 7 * 24 * 60 * 60 // 7 days
      });

      // Set cryptographically signed session token for zero-latency serverless verification
      const signedAuth = createSignedSessionToken(userWithToken, result.session_token);
      response.cookies.set("mediverse_auth", signedAuth, {
        httpOnly: true,
        secure: process.env.NODE_ENV === "production",
        sameSite: "lax",
        path: "/",
        maxAge: 7 * 24 * 60 * 60
      });

      // Client-accessible role cookie for frontend UI routing
      response.cookies.set("mediverse_role", result.user.role, {
        httpOnly: false,
        secure: process.env.NODE_ENV === "production",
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
