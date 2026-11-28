import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/dbBridge";
import { sendPasswordResetOtpEmail } from "@/lib/emailService";

const BACKEND_URL = process.env.BACKEND_API_URL || "https://healthcare-doctorconsultation.onrender.com/api/v1";

export async function POST(request: NextRequest) {
  try {
    const body = await request.json();
    const email = (body.email || body.identifier || "").trim().toLowerCase();
    const role = (body.role || "patient").trim().toLowerCase();

    if (!email || !email.includes("@")) {
      return NextResponse.json(
        { error: "Please provide a valid registered email address." },
        { status: 400 }
      );
    }

    if (!["patient", "doctor"].includes(role)) {
      return NextResponse.json(
        { error: "Invalid account type. Please select Patient or Doctor." },
        { status: 400 }
      );
    }

    let dbRes: any = null;

    // 1. Try FastAPI backend over HTTP (Render or Localhost)
    try {
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 7000);
      const apiRes = await fetch(`${BACKEND_URL}/auth/forgot-password`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, role }),
        signal: controller.signal
      });
      clearTimeout(timeoutId);

      if (apiRes.ok) {
        dbRes = await apiRes.json();
      } else {
        const errJson = await apiRes.json().catch(() => ({}));
        if (apiRes.status === 404) {
          return NextResponse.json(
            { error: errJson.detail || `No registered ${role} account found with that email address.` },
            { status: 404 }
          );
        }
      }
    } catch (netErr: any) {
      console.warn("[ForgotPassword] FastAPI call timed out or unreachable, using local bridge fallback:", netErr.message);
    }

    // 2. Direct Python DB bridge fallback
    if (!dbRes) {
      dbRes = callDbBridge("auth_request_password_reset_otp", [], { email, role });
    }

    if (!dbRes || !dbRes.success) {
      return NextResponse.json(
        { error: dbRes?.error || `No registered ${role} account found with that email address.` },
        { status: 404 }
      );
    }

    // 3. Dispatch OTP via Gmail OAuth
    let emailDispatched = false;
    let emailError: string | null = null;
    try {
      const emailRes = await sendPasswordResetOtpEmail({
        email: dbRes.email,
        recipientName: dbRes.user_name,
        role: dbRes.role,
        otp: dbRes.otp,
        expiresInMinutes: dbRes.expires_in_minutes || 10
      });
      emailDispatched = emailRes?.success ?? false;
      if (!emailDispatched) {
        emailError = emailRes?.error || "Email delivery failed";
        console.warn("[ForgotPassword] Gmail dispatch note:", emailError);
      }
    } catch (emailErr: any) {
      emailError = emailErr?.message || "Email dispatch exception";
      console.warn("[ForgotPassword] Non-fatal email dispatch warning:", emailError);
    }

    const responseMessage = emailDispatched
      ? `A 6-digit verification code has been dispatched to ${dbRes.email}.`
      : `A 6-digit verification code has been generated for ${dbRes.email}.`;

    return NextResponse.json({
      success: true,
      message: responseMessage,
      email: dbRes.email,
      role: dbRes.role,
      email_delivered: emailDispatched,
      expires_in_minutes: dbRes.expires_in_minutes || 10,
      ...((process.env.NODE_ENV !== "production" || !emailDispatched) && { debug_otp: dbRes.otp })
    });
  } catch (err: any) {
    console.error("[ForgotPassword] Unhandled exception:", err);
    return NextResponse.json(
      { error: err.message || "An unexpected error occurred while requesting password reset." },
      { status: 500 }
    );
  }
}
