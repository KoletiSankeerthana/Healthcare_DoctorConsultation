import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/dbBridge";
import { invalidateSession } from "@/lib/server-auth";
import { getBackendApiUrl, isLocalPythonBridgeAllowed } from "@/lib/backendUrl";

export async function POST(request: NextRequest) {
  try {
    let sessionToken = request.cookies.get("mediverse_session")?.value;
    if (!sessionToken) {
      const authHeader = request.headers.get("authorization");
      if (authHeader && authHeader.startsWith("Bearer ")) {
        sessionToken = authHeader.substring(7).trim();
      }
    }

    if (sessionToken) {
      invalidateSession(sessionToken);

      const backendUrl = getBackendApiUrl();
      try {
        const controller = new AbortController();
        const timeoutId = setTimeout(() => controller.abort(), 5000);
        await fetch(`${backendUrl}/auth/logout?token=${encodeURIComponent(sessionToken)}`, {
          method: "POST",
          headers: { Authorization: `Bearer ${sessionToken}` },
          signal: controller.signal
        });
        clearTimeout(timeoutId);
      } catch {
        if (isLocalPythonBridgeAllowed(backendUrl)) {
          callDbBridge("auth_logout", [sessionToken]);
        }
      }
    }

    const response = NextResponse.json({ success: true, message: "Logged out successfully." });
    response.cookies.delete("mediverse_session");
    response.cookies.delete("mediverse_role");
    response.cookies.delete("mediverse_auth");
    response.cookies.set("mediverse_session", "", { path: "/", maxAge: 0, expires: new Date(0) });
    response.cookies.set("mediverse_role", "", { path: "/", maxAge: 0, expires: new Date(0) });
    response.cookies.set("mediverse_auth", "", { path: "/", maxAge: 0, expires: new Date(0) });
    return response;
  } catch (err: any) {
    return NextResponse.json({ error: err.message }, { status: 500 });
  }
}
