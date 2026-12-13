import { NextRequest, NextResponse } from "next/server";
import crypto from "crypto";
import { callDbBridge } from "@/lib/dbBridge";
import { getBackendApiUrl, isLocalPythonBridgeAllowed } from "./backendUrl";

export interface AuthUser {
  id: string;
  email: string;
  full_name: string;
  role: string;
  phone?: string;
  patient_id?: string;
  doctor_id?: string;
  session_id?: string;
  session_token?: string;
  expires_at?: string;
}

// In-memory session cache (60s TTL) for high throughput
const sessionCache = new Map<string, { user: AuthUser; expiresAt: number }>();

const AUTH_SECRET = process.env.SECRET_KEY || "mediverse-secure-auth-secret-key-2026-healvia";

export function invalidateSession(sessionToken: string) {
  sessionCache.delete(sessionToken);
}

/**
 * Creates an HMAC-SHA256 signed tamper-proof token containing the user identity and session token.
 * Enables zero-latency stateless verification on Vercel serverless without round-trips.
 */
export function createSignedSessionToken(user: AuthUser, sessionToken: string): string {
  const payload = {
    u: {
      id: user.id,
      email: user.email,
      full_name: user.full_name,
      role: user.role,
      phone: user.phone,
      patient_id: user.patient_id,
      doctor_id: user.doctor_id,
      session_id: user.session_id,
      session_token: sessionToken
    },
    st: sessionToken,
    iat: Math.floor(Date.now() / 1000),
    exp: Math.floor(Date.now() / 1000) + 7 * 86400 // 7 days
  };
  const data = Buffer.from(JSON.stringify(payload)).toString("base64url");
  const sig = crypto.createHmac("sha256", AUTH_SECRET).update(data).digest("base64url");
  return `${data}.${sig}`;
}

/**
 * Cryptographically verifies an HMAC-SHA256 signed session token.
 */
export function verifySignedSessionToken(token: string): { user: AuthUser; sessionToken: string } | null {
  try {
    const parts = token.split(".");
    if (parts.length !== 2) return null;
    const [data, sig] = parts;
    const expectedSig = crypto.createHmac("sha256", AUTH_SECRET).update(data).digest("base64url");
    if (!crypto.timingSafeEqual(Buffer.from(sig), Buffer.from(expectedSig))) {
      return null;
    }
    const payload = JSON.parse(Buffer.from(data, "base64url").toString("utf-8"));
    if (payload.exp && payload.exp < Math.floor(Date.now() / 1000)) {
      return null;
    }
    return { user: payload.u, sessionToken: payload.st };
  } catch {
    return null;
  }
}

/**
 * Synchronous extraction and validation of authenticated user from:
 * 1. Cryptographically signed cookie (mediverse_auth)
 * 2. In-memory session cache
 * 3. Signed Bearer token in Authorization header
 * 4. Local Python DB bridge (local development only)
 */
export function getAuthenticatedUser(request: NextRequest): AuthUser | null {
  try {
    // 1. Check signed cookie first (zero network latency, tamper-proof verification on Vercel)
    const signedAuth = request.cookies.get("mediverse_auth")?.value;
    if (signedAuth) {
      const verified = verifySignedSessionToken(signedAuth);
      if (verified && verified.user && verified.user.id) {
        if (verified.sessionToken) {
          sessionCache.set(verified.sessionToken, {
            user: verified.user,
            expiresAt: Date.now() + 60000
          });
        }
        return verified.user;
      }
    }

    // 2. Extract session token from cookie, header, or query
    let sessionToken = request.cookies.get("mediverse_session")?.value;
    if (!sessionToken) {
      const authHeader = request.headers.get("authorization");
      if (authHeader && authHeader.startsWith("Bearer ")) {
        sessionToken = authHeader.substring(7).trim();
      }
    }
    if (!sessionToken) {
      sessionToken = request.headers.get("x-session-token")?.trim();
    }

    if (!sessionToken) {
      return null;
    }

    // Check if the session token itself is a signed token
    if (sessionToken.includes(".")) {
      const verified = verifySignedSessionToken(sessionToken);
      if (verified && verified.user && verified.user.id) {
        return verified.user;
      }
    }

    // 3. Check in-memory cache
    const cached = sessionCache.get(sessionToken);
    if (cached && cached.expiresAt > Date.now()) {
      return cached.user;
    }

    // 4. Validate session via local dbBridge (local development only)
    if (isLocalPythonBridgeAllowed()) {
      try {
        const res = callDbBridge<{ authenticated: boolean; user: AuthUser }>("auth_me", [sessionToken]);
        if (res && res.authenticated && res.user && res.user.id) {
          sessionCache.set(sessionToken, {
            user: res.user,
            expiresAt: Date.now() + 60000
          });
          return res.user;
        }
      } catch {
        // dbBridge not available on serverless
      }
    }
  } catch (err) {
    console.error("[server-auth] Error in getAuthenticatedUser:", err);
  }

  return null;
}

/**
 * Asynchronously validates session token against:
 * 1. Synchronous check (signed cookie / cache)
 * 2. Live FastAPI backend (Render) over HTTP
 * 3. Local database bridge fallback
 */
export async function getAuthenticatedUserAsync(request: NextRequest): Promise<AuthUser | null> {
  try {
    // 1. Try instant synchronous check
    const syncUser = getAuthenticatedUser(request);
    if (syncUser) {
      return syncUser;
    }

    // 2. Extract session token
    let sessionToken = request.cookies.get("mediverse_session")?.value;
    if (!sessionToken) {
      const authHeader = request.headers.get("authorization");
      if (authHeader && authHeader.startsWith("Bearer ")) {
        sessionToken = authHeader.substring(7).trim();
      }
    }
    if (!sessionToken) {
      sessionToken = request.headers.get("x-session-token")?.trim();
    }
    if (!sessionToken) {
      sessionToken = request.nextUrl.searchParams.get("token")?.trim();
    }

    if (!sessionToken) {
      return null;
    }

    // 3. Fetch from FastAPI backend (Render)
    try {
      const backendUrl = getBackendApiUrl();
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 15000);
      const res = await fetch(`${backendUrl}/auth/me?token=${encodeURIComponent(sessionToken)}`, {
        headers: { Authorization: `Bearer ${sessionToken}` },
        signal: controller.signal
      });
      clearTimeout(timeoutId);

      if (res.ok) {
        const data = await res.json();
        if (data && data.authenticated && data.user && data.user.id) {
          const userWithToken: AuthUser = {
            ...data.user,
            session_token: sessionToken
          };
          sessionCache.set(sessionToken, {
            user: userWithToken,
            expiresAt: Date.now() + 60000
          });
          return userWithToken;
        }
      }
    } catch (netErr: any) {
      console.warn("[server-auth] FastAPI /auth/me call failed:", netErr.message);
    }

    // 4. Fallback to local dbBridge (local development only)
    if (isLocalPythonBridgeAllowed()) {
      try {
        const dbRes = callDbBridge<{ authenticated: boolean; user: AuthUser }>("auth_me", [sessionToken]);
        if (dbRes && dbRes.authenticated && dbRes.user && dbRes.user.id) {
          const userWithToken: AuthUser = {
            ...dbRes.user,
            session_token: sessionToken
          };
          sessionCache.set(sessionToken, {
            user: userWithToken,
            expiresAt: Date.now() + 60000
          });
          return userWithToken;
        }
      } catch {
        // Serverless environment
      }
    }

    sessionCache.delete(sessionToken);
  } catch (err) {
    console.error("[server-auth] Error in getAuthenticatedUserAsync:", err);
  }
  return null;
}

/**
 * Enforces authentication and optional role-based access control on backend API routes.
 * Asynchronously validates session against cryptographically signed cookies or live backend.
 * Returns { user, error: null } on success.
 * Returns { user: null, error: NextResponse } with HTTP 401 or 403 on failure.
 */
export async function requireAuth(
  request: NextRequest,
  allowedRoles?: string[]
): Promise<{ user: AuthUser; error: null } | { user: null; error: NextResponse }> {
  let user = getAuthenticatedUser(request);
  if (!user) {
    user = await getAuthenticatedUserAsync(request);
  }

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

// Backwards-compatible alias
export const requireAuthAsync = requireAuth;

/**
 * Resolves the freshest Authorization Bearer header to forward to the FastAPI backend.
 * Prefers cryptographically signed cookie (`mediverse_auth`) or HttpOnly session cookie
 * (`mediverse_session`) over client-supplied headers so stale browser localStorage tokens
 * never trigger spurious 401s after a re-login or backend restart.
 */
export function getBackendAuthorizationHeader(
  request: NextRequest,
  user?: AuthUser | null
): string {
  const signedAuth = request.cookies.get("mediverse_auth")?.value?.trim();
  if (signedAuth) return `Bearer ${signedAuth}`;

  const cookieSession = request.cookies.get("mediverse_session")?.value?.trim();
  if (cookieSession) return `Bearer ${cookieSession}`;

  if (user?.session_token) return `Bearer ${user.session_token}`;

  const header = request.headers.get("authorization")?.trim();
  return header || "";
}
