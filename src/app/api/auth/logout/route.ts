import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/dbBridge";
import { invalidateSession } from "@/lib/server-auth";

const BACKEND_URL = process.env.BACKEND_API_URL || "https://healthcare-doctorconsultation.onrender.com/api/v1";

export async function POST(request: NextRequest) {
  try {
    const sessionToken = request.cookies.get("mediverse_session")?.value;

    if (sessionToken) {
      invalidateSession(sessionToken);

      // 1. Try FastAPI backend over HTTP
      try {
        const controller = new AbortController();
        const timeoutId = setTimeout(() => controller.abort(), 4000);
        await fetch(`${BACKEND_URL}/auth/logout?token=${encodeURIComponent(sessionToken)}`, {
          method: "POST",
          headers: { Authorization: `Bearer ${sessionToken}` },
          signal: controller.signal
        });
        clearTimeout(timeoutId);
      } catch (_) {
        // Fallback to local dbBridge
        callDbBridge("auth_logout", [sessionToken]);
      }
    }

    const response = NextResponse.json({ success: true, message: "Logged out successfully." });
    response.cookies.delete("mediverse_session");
    response.cookies.delete("mediverse_role");
    response.cookies.set("mediverse_session", "", { path: "/", maxAge: 0, expires: new Date(0) });
    response.cookies.set("mediverse_role", "", { path: "/", maxAge: 0, expires: new Date(0) });
    return response;
  } catch (err: any) {
    return NextResponse.json({ error: err.message }, { status: 500 });
  }
}
