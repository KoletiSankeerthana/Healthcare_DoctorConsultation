import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/dbBridge";

const BACKEND_URL = process.env.BACKEND_API_URL || "https://healthcare-doctorconsultation.onrender.com/api/v1";

export async function POST(request: NextRequest) {
  try {
    const body = await request.json();
    const email = (body.email || "").trim().toLowerCase();
    const role = (body.role || "patient").trim().toLowerCase();
    const otp = (body.otp || "").trim();

    if (!email || !email.includes("@")) {
      return NextResponse.json(
        { error: "Email address is required." },
        { status: 400 }
      );
    }

    if (!otp || otp.length !== 6) {
      return NextResponse.json(
        { error: "Please enter the complete 6-digit verification code." },
        { status: 400 }
      );
    }

    let dbRes: any = null;

    // 1. Try FastAPI backend over HTTP (Render or Localhost)
    try {
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 7000);
      const apiRes = await fetch(`${BACKEND_URL}/auth/verify-otp`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, role, otp }),
        signal: controller.signal
      });
      clearTimeout(timeoutId);

      if (apiRes.ok) {
        dbRes = await apiRes.json();
      } else {
        const errJson = await apiRes.json().catch(() => ({}));
        return NextResponse.json(
          { error: errJson.detail || "Invalid or expired verification code." },
          { status: apiRes.status }
        );
      }
    } catch (netErr: any) {
      console.warn("[VerifyOTP] FastAPI call timed out or unreachable, using local bridge fallback:", netErr.message);
    }

    // 2. Direct Python DB bridge fallback
    if (!dbRes) {
      dbRes = callDbBridge("auth_verify_password_reset_otp", [], { email, role, otp });
    }

    if (!dbRes || !dbRes.success) {
      return NextResponse.json(
        { error: dbRes?.error || "Invalid or expired verification code." },
        { status: 400 }
      );
    }

    return NextResponse.json({
      success: true,
      message: "Verification code verified successfully.",
      reset_token: dbRes.reset_token,
      email: dbRes.email,
      role: dbRes.role
    });
  } catch (err: any) {
    console.error("[VerifyOTP] Exception:", err);
    return NextResponse.json(
      { error: err.message || "An error occurred while verifying the code." },
      { status: 500 }
    );
  }
}
