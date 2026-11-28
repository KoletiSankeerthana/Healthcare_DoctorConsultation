import { NextRequest, NextResponse } from "next/server";
import { callDbBridge } from "@/lib/dbBridge";
import { getBackendApiUrl } from "./backendUrl";

export interface AuthUser {
  id: string;
  email: string;
  full_name: string;
  role: string;
  phone?: string;
  patient_id?: string;
  doctor_id?: string;
  session_id?: string;
  expires_at?: string;
}

// In-memory session cache (60s TTL) for high throughput
const sessionCache = new Map<string, { user: AuthUser; expiresAt: number }>();

const BACKEND_URL = process.env.BACKEND_API_URL || "https://healthcare-doctorconsultation.onrender.com/api/v1";

export function invalidateSession(sessionToken: string) {
  sessionCache.delete(sessionToken);
}

/**
 * Asynchronously validates session token against FastAPI backend (Render) or local fallback.
 * Essential for Vercel deployment where child_process cannot run Python.
 */
export async function getAuthenticatedUserAsync(request: NextRequest): Promise<AuthUser | null> {
  try {
    let sessionToken = request.cookies.get("mediverse_session")?.value;
    if (!sessionToken) {
      const authHeader = request.headers.get("authorization");
      if (authHeader && authHeader.startsWith("Bearer ")) {
        sessionToken = authHeader.substring(7).trim();
      }
    }

    if (!sessionToken) {
      return null;
    }

    // 1. Check in-memory cache
    const cached = sessionCache.get(sessionToken);
    if (cached && cached.expiresAt > Date.now()) {
      return cached.user;
    }

    // 2. Fetch from FastAPI backend
    try {
      const backendUrl = getBackendApiUrl();
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 6000);
      const res = await fetch(`${backendUrl}/auth/me?token=${encodeURIComponent(sessionToken)}`, {
        headers: { Authorization: `Bearer ${sessionToken}` },
        signal: controller.signal
      });
      clearTimeout(timeoutId);

      if (res.ok) {
        const data = await res.json();
        if (data && data.authenticated && data.user && data.user.id) {
          sessionCache.set(sessionToken, {
            user: data.user,
            expiresAt: Date.now() + 60000
          });
          return data.user;
        }
      }
    } catch (_) {
      // Network timeout or offline, fall back to local bridge
    }

    // 3. Fallback to local dbBridge
    const dbRes = callDbBridge<{ authenticated: boolean; user: AuthUser }>("auth_me", [sessionToken]);
    if (dbRes && dbRes.authenticated && dbRes.user && dbRes.user.id) {
      sessionCache.set(sessionToken, {
        user: dbRes.user,
        expiresAt: Date.now() + 60000
      });
      return dbRes.user;
    }

    sessionCache.delete(sessionToken);
  } catch (err) {
    console.error("[server-auth] Error in getAuthenticatedUserAsync:", err);
  }
  return null;
}

/**
 * Extracts and strictly validates the session token from cookies or Authorization header.
 * Returns the authenticated user or null if unauthenticated or expired.
 * NEVER returns a hardcoded or dummy user.
 */
export function getAuthenticatedUser(request: NextRequest): AuthUser | null {
  try {
    let sessionToken = request.cookies.get("mediverse_session")?.value;
    if (!sessionToken) {
      const authHeader = request.headers.get("authorization");
      if (authHeader && authHeader.startsWith("Bearer ")) {
        sessionToken = authHeader.substring(7).trim();
      }
    }

    if (!sessionToken) {
      return null;
    }

    // 1. Check in-memory cache
    const cached = sessionCache.get(sessionToken);
    if (cached && cached.expiresAt > Date.now()) {
      return cached.user;
    }

    // 2. Validate session via dbBridge (which queries UserSession table for active, non-revoked session)
    const res = callDbBridge<{ authenticated: boolean; user: AuthUser }>("auth_me", [sessionToken]);
    if (res && res.authenticated && res.user && res.user.id) {
      sessionCache.set(sessionToken, {
        user: res.user,
        expiresAt: Date.now() + 60000 // 60-second TTL
      });
      return res.user;
    }

    // Invalidate cached session if expired/revoked
    sessionCache.delete(sessionToken);
  } catch (err) {
    console.error("[server-auth] Error resolving session user:", err);
  }

  return null;
}

/**
 * Enforces authentication and optional role-based access control on backend API routes.
 * Returns { user, error: null } on success.
 * Returns { user: null, error: NextResponse } with HTTP 401 or 403 on failure.
 */
export function requireAuth(
  request: NextRequest,
  allowedRoles?: string[]
): { user: AuthUser; error: null } | { user: null; error: NextResponse } {
  const user = getAuthenticatedUser(request);

  if (!user) {
    return {
      user: null,
      error: NextResponse.json(
        {
          error: "Authentication required. Please sign in to access this healthcare service.",
          authenticated: false,
          code: "AUTH_REQUIRED"
        },
        { status: 401 }
      )
    };
  }

  if (allowedRoles && allowedRoles.length > 0) {
    const userRole = user.role?.toLowerCase();
    const isAllowed = allowedRoles.some((r) => r.toLowerCase() === userRole);
    if (!isAllowed) {
      return {
        user: null,
        error: NextResponse.json(
          {
            error: `Access denied. This feature requires ${allowedRoles.join(" or ")} privileges.`,
            authenticated: true,
            code: "FORBIDDEN"
          },
          { status: 403 }
        )
      };
    }
  }

  return { user, error: null };
}
