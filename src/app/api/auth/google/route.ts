import { NextRequest, NextResponse } from "next/server";
import crypto from "crypto";
import {
  getGoogleClientId,
  getGoogleClientSecret,
  getGoogleRedirectUri,
  getGmailOAuthStatusAsync
} from "@/lib/gmailAuth";
import { getBackendAuthorizationHeader, requireAuth } from "@/lib/server-auth";

export const dynamic = "force-dynamic";

export async function GET(request: NextRequest) {
  const { user, error } = await requireAuth(request, ["admin"]);
  if (error) return error;

  const { searchParams } = new URL(request.url);
  const authHeader = getBackendAuthorizationHeader(request, user);

  // Return non-sensitive OAuth configuration and authorization status
  if (searchParams.get("status") === "1" || searchParams.get("format") === "json") {
    const status = await getGmailOAuthStatusAsync(authHeader);
    return NextResponse.json(status);
  }

  const clientId = getGoogleClientId();
  const clientSecret = getGoogleClientSecret();
  const redirectUri = getGoogleRedirectUri();

  if (!clientId || !clientSecret) {
    return NextResponse.json(
      {
        error: "Google OAuth Client ID or Client Secret is not configured.",
        redirectUri
      },
      { status: 500 }
    );
  }

  // Generate cryptographically random state for CSRF protection
  const state = crypto.randomBytes(24).toString("hex");

  // Construct Google OAuth 2.0 authorization URL
  const googleAuthUrl = new URL("https://accounts.google.com/o/oauth2/v2/auth");
  googleAuthUrl.searchParams.set("client_id", clientId);
  googleAuthUrl.searchParams.set("redirect_uri", redirectUri);
  googleAuthUrl.searchParams.set("response_type", "code");
  googleAuthUrl.searchParams.set("scope", "https://www.googleapis.com/auth/gmail.send");
  googleAuthUrl.searchParams.set("access_type", "offline");
  googleAuthUrl.searchParams.set("prompt", "consent select_account");
  googleAuthUrl.searchParams.set("state", state);

  const loginHint = searchParams.get("login_hint");
  if (loginHint) {
    googleAuthUrl.searchParams.set("login_hint", loginHint);
  }

  // Redirect admin to Google OAuth consent page and set CSRF state cookie
  const response = NextResponse.redirect(googleAuthUrl.toString());
  const forwardedProto = (request.headers.get("x-forwarded-proto") || "").split(",")[0].trim().toLowerCase();
  const isHttpsRequest = request.nextUrl.protocol === "https:" || forwardedProto === "https";

  response.cookies.set("mediverse_oauth_state", state, {
    httpOnly: true,
    secure: isHttpsRequest,
    sameSite: "lax",
    path: "/",
    maxAge: 10 * 60 // 10 minutes
  });

  return response;
}
