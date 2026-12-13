import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/dbBridge";
import { sendPasswordResetOtpEmail } from "@/lib/emailService";
import { backendErrorResponse, fetchBackendWithRetry, getBackendApiUrl, isLocalPythonBridgeAllowed } from "@/lib/backendUrl";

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

    const backendUrl = getBackendApiUrl();
    let dbRes: any = null;

    // 1. Try FastAPI backend over HTTP (Render or Localhost)
    try {
      const apiRes = await fetchBackendWithRetry(`${backendUrl}/auth/forgot-password`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, role }),
        timeoutMs: 12000
      });

      if (apiRes.ok) {
        dbRes = await apiRes.json();
      } else {
        const errJson = await apiRes.json().catch(() => ({}));
        if (!isLocalPythonBridgeAllowed(backendUrl) || apiRes.status < 500) {
          return NextResponse.json(
            { error: errJson.detail || `No registered ${role} account found with that email address.` },
            { status: apiRes.status }
          );
        }
      }
    } catch (netErr: any) {
      console.warn("[ForgotPassword] FastAPI call failed:", netErr?.message);
      if (!isLocalPythonBridgeAllowed(backendUrl)) {
        return backendErrorResponse(netErr, "Password reset service");
      }
    }

    // 2. Direct Python DB bridge fallback (local development only)
    if (!dbRes && isLocalPythonBridgeAllowed(backendUrl)) {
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
