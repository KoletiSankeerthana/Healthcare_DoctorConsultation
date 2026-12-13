import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/dbBridge";
import { sendDoctorRegistrationNotification } from "@/lib/emailService";
import {
  backendErrorResponse,
  fetchBackendWithRetry,
  getBackendApiUrl,
  isLocalPythonBridgeAllowed
} from "@/lib/backendUrl";
import { createSignedSessionToken } from "@/lib/server-auth";

export async function POST(request: NextRequest) {
  try {
    const body = await request.json();
    const role = (body.role || "patient").toLowerCase();

    // STRICT SECURITY: Reject any attempt to register an admin account publicly
    if (role === "admin") {
      return NextResponse.json(
        { error: "System administrator accounts cannot be registered publicly. They must be provisioned securely via system administration." },
        { status: 403 }
      );
    }

    const backendUrl = getBackendApiUrl();
    let result: any = null;

    // 1. Try FastAPI backend over HTTP (Render or Localhost)
    try {
      const apiRes = await fetchBackendWithRetry(`${backendUrl}/auth/register`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
        timeoutMs: 15000
      });

      if (apiRes.ok) {
        result = await apiRes.json();
      } else {
        const errJson = await apiRes.json().catch(() => ({}));
        return NextResponse.json(
          { error: errJson.detail || "Registration failed. Please check your information and try again." },
          { status: apiRes.status }
        );
      }
    } catch (netErr: any) {
      console.warn("[Register] FastAPI call failed:", netErr?.message);
      if (!isLocalPythonBridgeAllowed(backendUrl)) {
        return backendErrorResponse(netErr, "Registration service");
      }
    }

    // 2. Direct Python DB bridge fallback (local development only)
    if (!result && isLocalPythonBridgeAllowed(backendUrl)) {
      result = callDbBridge("auth_register", [], body);
    }

    if (!result || result.error || !result.success) {
      return NextResponse.json(
        { error: result?.error || "Registration failed. Please check your information and try again." },
        { status: 400 }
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
      redirect_url: result.redirect_url || "/patient/dashboard",
      message: "Account created successfully."
    });

    // Set authenticated session cookies (Secure strictly matches HTTPS transport)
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

      // Also set client-readable role hint
      response.cookies.set("mediverse_role", result.user.role, {
        httpOnly: false,
        secure: isHttpsRequest,
        sameSite: "lax",
        path: "/",
        maxAge: 7 * 24 * 60 * 60
      });
    }

    // Asynchronously dispatch admin alert ONLY if a genuine new doctor has registered
    if (role === "doctor") {
      sendDoctorRegistrationNotification({
        doctorId: result.user?.id,
        doctorName: body.full_name || body.name || "Doctor",
        doctorEmail: body.email,
        doctorPhone: body.phone,
        specialty: body.specialty || body.department || "General Practice",
        qualification: body.qualification || body.highest_qualification || "MBBS",
        experienceYears: body.experience_years || body.experience,
        hospital: body.hospital || body.current_hospital || body.clinic_name || "Private Practice",
        clinicDetails: body.address || body.clinic_address,
        registrationNumber: body.registration_number,
        council: body.council || body.issuing_council,
        applicationReference: `REG-${result.user?.id || Date.now()}`,
        status: "pending_review",
        submittedAt: new Date().toISOString()
      }).catch((err) => {
        console.error("[auth_register] Non-fatal admin email dispatch failure:", err);
      });
    }

    return response;
  } catch (err: any) {
    return NextResponse.json(
      { error: err.message || "An unexpected error occurred during registration." },
      { status: 500 }
    );
  }
}
