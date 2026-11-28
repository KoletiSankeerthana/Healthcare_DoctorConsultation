import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/dbBridge";

const BACKEND_URL = process.env.BACKEND_API_URL || "https://healthcare-doctorconsultation.onrender.com/api/v1";

export async function POST(request: NextRequest) {
  try {
    const body = await request.json();
    const reset_token = (body.reset_token || body.token || "").trim();
    const new_password = body.new_password || body.password || "";
    const confirm_password = body.confirm_password || body.confirmPassword || "";

    if (!reset_token) {
      return NextResponse.json(
        { error: "Reset session token is missing or expired. Please start over." },
        { status: 400 }
      );
    }

    if (!new_password) {
      return NextResponse.json(
        { error: "Please enter a new password." },
        { status: 400 }
      );
    }

    if (new_password.length < 8) {
      return NextResponse.json(
        { error: "Password must be at least 8 characters in length." },
        { status: 400 }
      );
    }

    if (confirm_password && new_password !== confirm_password) {
      return NextResponse.json(
        { error: "Passwords do not match. Please verify your entries." },
        { status: 400 }
      );
    }

    let dbRes: any = null;

    // 1. Try FastAPI backend over HTTP (Render or Localhost)
    try {
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 7000);
      const apiRes = await fetch(`${BACKEND_URL}/auth/reset-password`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ reset_token, new_password }),
        signal: controller.signal
      });
      clearTimeout(timeoutId);

      if (apiRes.ok) {
        dbRes = await apiRes.json();
      } else {
        const errJson = await apiRes.json().catch(() => ({}));
        return NextResponse.json(
          { error: errJson.detail || "Failed to reset password. The reset session may have expired." },
          { status: apiRes.status }
        );
      }
    } catch (netErr: any) {
      console.warn("[ResetPassword] FastAPI call timed out or unreachable, using local bridge fallback:", netErr.message);
    }

    // 2. Direct Python DB bridge fallback
    if (!dbRes) {
      dbRes = callDbBridge("auth_reset_password_with_token", [], {
        reset_token,
        new_password
      });
    }

    if (!dbRes || !dbRes.success) {
      return NextResponse.json(
        { error: dbRes?.error || "Failed to reset password. The reset session may have expired." },
        { status: 400 }
      );
    }

    return NextResponse.json({
      success: true,
      message: "Your password has been successfully reset. You can now log in with your new credentials.",
      role: dbRes.role,
      email: dbRes.email
    });
  } catch (err: any) {
    console.error("[ResetPassword] Exception:", err);
    return NextResponse.json(
      { error: err.message || "An unexpected error occurred during password reset." },
      { status: 500 }
    );
  }
}
