import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";

const EDGE_AUTH_SECRET = process.env.SECRET_KEY || "mediverse-secure-auth-secret-key-2026-healvia";

function getEdgeBackendApiUrl(): string {
  let url = (process.env.BACKEND_API_URL || "").trim();
  if (!url) {
    return process.env.NODE_ENV === "production"
      ? "https://healthcare-doctorconsultation.onrender.com/api/v1"
      : "http://127.0.0.1:8000/api/v1";
  }
  url = url.replace(/\/+$/, "");
  if (!url.endsWith("/api/v1")) {
    url = url.endsWith("/api") ? `${url}/v1` : `${url}/api/v1`;
  }
  return url;
}

function base64UrlToUint8Array(b64url: string): Uint8Array {
  const padded = b64url.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - (b64url.length % 4)) % 4);
  const raw = atob(padded);
  const bytes = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
  return bytes;
}

async function verifyEdgeSignedAuthCookie(token?: string): Promise<{ id: string; role: string } | null> {
  if (!token || !token.includes(".")) return null;
  try {
    const parts = token.split(".");
    if (parts.length !== 2) return null;
    const [dataB64, sigB64] = parts;
    const enc = new TextEncoder();
    const key = await crypto.subtle.importKey(
      "raw",
      enc.encode(EDGE_AUTH_SECRET),
      { name: "HMAC", hash: "SHA-256" },
      false,
      ["verify"]
    );
    const sigBytes = base64UrlToUint8Array(sigB64);
    const valid = await crypto.subtle.verify("HMAC", key, sigBytes as BufferSource, enc.encode(dataB64));
    if (!valid) return null;
    const payloadJson = new TextDecoder().decode(base64UrlToUint8Array(dataB64));
    const payload = JSON.parse(payloadJson);
    if (payload.exp && payload.exp < Math.floor(Date.now() / 1000)) return null;
    if (payload.u && payload.u.id && payload.u.role) {
      return { id: String(payload.u.id), role: String(payload.u.role).toLowerCase().trim() };
    }
    return null;
  } catch {
    return null;
  }
}

async function validateSessionTokenWithBackend(sessionToken?: string): Promise<{ id: string; role: string } | null> {
  if (!sessionToken || sessionToken.trim().length < 8) return null;
  try {
    const res = await fetch(`${getEdgeBackendApiUrl()}/auth/me`, {
      headers: { Authorization: `Bearer ${sessionToken}` },
      cache: "no-store",
      signal: AbortSignal.timeout(5000)
    });
    if (!res.ok) return null;
    const data = await res.json().catch(() => null);
    if (data && data.authenticated && data.user && data.user.id && data.user.role) {
      return { id: String(data.user.id), role: String(data.user.role).toLowerCase().trim() };
    }
    return null;
  } catch {
    return null;
  }
}

function isDoctorWorkspacePath(pathname: string): boolean {
  return (
    pathname === "/doctor" ||
    pathname === "/doctor/dashboard" ||
    pathname.startsWith("/doctor/dashboard/") ||
    pathname === "/doctor/availability" ||
    pathname.startsWith("/doctor/availability/") ||
    pathname === "/doctor/appointments" ||
    pathname.startsWith("/doctor/appointments/") ||
    pathname === "/doctor/workspace" ||
    pathname.startsWith("/doctor/workspace/")
  );
}

function isPublicDoctorProfilePath(pathname: string): boolean {
  // Public doctor profile / booking views live under /doctors and /doctor/<doctorId>
  // (excluding doctor workspace /doctor, /doctor/dashboard/*, /doctor/workspace/*).
  if (pathname === "/doctors" || pathname.startsWith("/doctors/")) return true;
  if (pathname.startsWith("/doctor/") && !isDoctorWorkspacePath(pathname)) return true;
  return false;
}

export async function middleware(request: NextRequest) {
  const { pathname, search } = request.nextUrl;

  // Bypass public assets, API routes, static files, and patient-facing public doctor profile pages
  if (
    pathname.startsWith("/_next") ||
    pathname.startsWith("/api") ||
    pathname.startsWith("/static") ||
    pathname.includes(".") ||
    isPublicDoctorProfilePath(pathname)
  ) {
    return NextResponse.next();
  }

  const sessionToken = request.cookies.get("mediverse_session")?.value;
  const signedCookie = request.cookies.get("mediverse_auth")?.value;

  // Never trust bare cookie presence or unverified mediverse_role cookie:
  // require valid HMAC signature or live backend /auth/me verification.
  let verifiedUser = await verifyEdgeSignedAuthCookie(signedCookie);
  if (!verifiedUser && sessionToken) {
    verifiedUser = await validateSessionTokenWithBackend(sessionToken);
  }

  const hasValidSession = Boolean(verifiedUser && sessionToken);
  const userRole = verifiedUser ? verifiedUser.role : null;

  const fullDestination = pathname + (search || "");

  const buildLoginRedirect = (requiredRole?: string, clearCookies: boolean = false) => {
    const loginUrl = new URL("/login", request.url);
    loginUrl.searchParams.set("redirect", fullDestination);
    if (requiredRole) {
      loginUrl.searchParams.set("role", requiredRole);
    }
    const resp = NextResponse.redirect(loginUrl);
    if (clearCookies) {
      resp.cookies.delete("mediverse_session");
      resp.cookies.delete("mediverse_auth");
      resp.cookies.delete("mediverse_role");
    }
    return resp;
  };

  // 1. Admin Protected Routes (/admin/*)
  if (pathname === "/admin" || pathname.startsWith("/admin/")) {
    if (!hasValidSession || !userRole) {
      return buildLoginRedirect("admin", Boolean(sessionToken || signedCookie));
    }
    if (userRole !== "admin") {
      const redirectUrl = new URL(
        userRole === "doctor" ? "/doctor/dashboard" : "/patient/dashboard",
        request.url
      );
      return NextResponse.redirect(redirectUrl);
    }
  }

  // 2. Doctor Workspace Protected Routes (/doctor and /doctor/dashboard/* ONLY)
  if (isDoctorWorkspacePath(pathname)) {
    if (!hasValidSession || !userRole) {
      return buildLoginRedirect("doctor", Boolean(sessionToken || signedCookie));
    }
    if (userRole !== "doctor" && userRole !== "admin") {
      return NextResponse.redirect(new URL("/patient/dashboard", request.url));
    }
  }

  // 3. Patient Protected Routes (/patient/*)
  if (pathname === "/patient" || pathname.startsWith("/patient/")) {
    if (!hasValidSession || !userRole) {
      return buildLoginRedirect("patient", Boolean(sessionToken || signedCookie));
    }
    if (userRole === "doctor") {
      return NextResponse.redirect(new URL("/doctor/dashboard", request.url));
    }
    if (userRole === "admin") {
      return NextResponse.redirect(new URL("/admin/dashboard", request.url));
    }
  }

  // 4. Clinical Features Protected Routes (/ai-assistant, /checkout, /consultation, /payment)
  if (
    pathname === "/ai-assistant" ||
    pathname.startsWith("/ai-assistant/") ||
    pathname === "/checkout" ||
    pathname.startsWith("/checkout/") ||
    pathname === "/consultation" ||
    pathname.startsWith("/consultation/") ||
    pathname.startsWith("/payment/")
  ) {
    if (!hasValidSession || !userRole) {
      return buildLoginRedirect("patient", Boolean(sessionToken || signedCookie));
    }
  }

  return NextResponse.next();
}

export const config = {
  matcher: [
    "/admin/:path*",
    "/admin",
    "/doctor/:path*",
    "/doctor",
    "/patient/:path*",
    "/patient",
    "/ai-assistant/:path*",
    "/ai-assistant",
    "/checkout/:path*",
    "/checkout",
    "/consultation/:path*",
    "/consultation",
    "/payment/:path*",
    "/login",
    "/register"
  ]
};
