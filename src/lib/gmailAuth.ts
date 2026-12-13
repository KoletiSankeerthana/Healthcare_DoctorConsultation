/**
 * Healvia Production Gmail OAuth 2.0 Token Manager
 * Handles OAuth configuration, persistent backend SQLite token storage (via FastAPI on Render
 * or local dbBridge on localhost), automatic token refresh, and safe status reporting.
 * NEVER exposes secrets, refresh tokens, or access tokens to clients or logs.
 */

import fs from "fs";
import path from "path";
import { callDbBridge } from "./pythonBridge";
import {
  fetchBackendWithRetry,
  getBackendApiUrl,
  isLocalPythonBridgeAllowed
} from "./backendUrl";

export interface StoredOAuthTokens {
  id?: string;
  provider?: string;
  account_email?: string;
  access_token?: string;
  refresh_token?: string;
  scope?: string;
  token_type?: string;
  expires_at?: number; // Unix timestamp in milliseconds
  created_at?: string;
  updated_at?: string;
}

export interface GmailOAuthStatus {
  isConfigured: boolean;
  isAuthorized: boolean;
  accountEmail: string | null;
  scope: string | null;
  expiresAt: string | null;
  hasRefreshToken: boolean;
  tokenExpired?: boolean;
  needsReauthorization?: boolean;
  lastError?: string | null;
  smtpConfigured?: boolean;
  redirectUri?: string;
  storageBackend?: string;
}

const TOKEN_STORAGE_DIR = path.join(process.cwd(), "backend", "storage", "tokens");
const TOKEN_FILE_PATH = path.join(TOKEN_STORAGE_DIR, "gmail_oauth.json");
const PROD_CANONICAL_APP_URL = "https://healthcare-doctor-consultation.vercel.app";

// In-memory cache used only within a local process; Render DB is authoritative in production
let memoryTokenCache: StoredOAuthTokens | null = null;
let lastOAuthError: string | null = null;

export function getLastGmailAuthError(): string | null {
  return lastOAuthError;
}

function isProductionDeployment(): boolean {
  return (
    process.env.VERCEL === "1" ||
    Boolean(process.env.VERCEL) ||
    Boolean(process.env.VERCEL_ENV) ||
    (process.env.ENVIRONMENT || "").toLowerCase().trim() === "production" ||
    process.env.NODE_ENV === "production"
  );
}

export function getCanonicalAppUrl(): string {
  const envUrl = (process.env.NEXT_PUBLIC_APP_URL || process.env.FRONTEND_URL || "").trim().replace(/\/+$/, "");
  if (isProductionDeployment()) {
    if (envUrl && envUrl.startsWith("https://") && !envUrl.includes("localhost") && !envUrl.includes("127.0.0.1")) {
      return envUrl;
    }
    if (process.env.VERCEL_PROJECT_PRODUCTION_URL) {
      return `https://${process.env.VERCEL_PROJECT_PRODUCTION_URL.replace(/^https?:\/\//, "").replace(/\/+$/, "")}`;
    }
    return PROD_CANONICAL_APP_URL;
  }
  return envUrl || "http://localhost:3000";
}

/**
 * Returns Google OAuth client ID from server environment.
 */
export function getGoogleClientId(): string {
  return (
    process.env.GOOGLE_CLIENT_ID ||
    process.env.GMAIL_CLIENT_ID ||
    ""
  ).trim();
}

/**
 * Returns Google OAuth client secret from server environment.
 */
export function getGoogleClientSecret(): string {
  return (
    process.env.GOOGLE_CLIENT_SECRET ||
    process.env.GMAIL_CLIENT_SECRET ||
    ""
  ).trim();
}

/**
 * Returns authoritative OAuth redirect URI.
 * Never returns localhost defaults when deployed in production / Vercel.
 */
export function getGoogleRedirectUri(): string {
  const explicit = (process.env.GOOGLE_REDIRECT_URI || process.env.GMAIL_REDIRECT_URI || "").trim();
  const prodDefault = `${getCanonicalAppUrl()}/api/auth/callback/google`;

  if (explicit) {
    if (
      isProductionDeployment() &&
      (explicit.includes("localhost") || explicit.includes("127.0.0.1") || !explicit.startsWith("https://"))
    ) {
      return prodDefault;
    }
    return explicit;
  }

  return isProductionDeployment()
    ? prodDefault
    : "http://localhost:3000/api/auth/callback/google";
}

function ensureStorageDirectory() {
  if (!isLocalPythonBridgeAllowed()) return;
  try {
    if (!fs.existsSync(TOKEN_STORAGE_DIR)) {
      fs.mkdirSync(TOKEN_STORAGE_DIR, { recursive: true });
    }
  } catch {
    // Non-fatal in non-writable filesystems
  }
}

/**
 * Reads stored OAuth tokens for local development or in-memory usage.
 * On Vercel production, use `getGmailOAuthStatusAsync` and backend persistence instead.
 */
export function getStoredOAuthTokens(): StoredOAuthTokens | null {
  if (
    memoryTokenCache &&
    memoryTokenCache.access_token &&
    memoryTokenCache.expires_at &&
    memoryTokenCache.expires_at > Date.now() + 120 * 1000
  ) {
    return memoryTokenCache;
  }

  if (isLocalPythonBridgeAllowed()) {
    try {
      const dbRes = callDbBridge("get_oauth_token", ["gmail"]) as any;
      if (dbRes?.success && dbRes.token && (dbRes.token.refresh_token || dbRes.token.access_token)) {
        const tok = dbRes.token;
        const normalized: StoredOAuthTokens = {
          id: tok.id,
          provider: tok.provider,
          account_email: tok.account_email,
          access_token: tok.access_token,
          refresh_token: tok.refresh_token,
          scope: tok.scope,
          token_type: tok.token_type,
          expires_at: tok.expires_at ? (tok.expires_at > 10000000000 ? tok.expires_at : tok.expires_at * 1000) : undefined,
          created_at: tok.created_at,
          updated_at: tok.updated_at
        };
        memoryTokenCache = normalized;
        return normalized;
      }
    } catch {
      // Fall through to local token file or env fallback
    }

    try {
      if (fs.existsSync(TOKEN_FILE_PATH)) {
        const content = fs.readFileSync(TOKEN_FILE_PATH, "utf-8");
        if (content.trim()) {
          const parsed = JSON.parse(content);
          if (parsed.refresh_token || parsed.access_token) {
            memoryTokenCache = parsed;
            return parsed;
          }
        }
      }
    } catch {
      // Ignore corrupt local file
    }
  }

  const envRefreshToken = (process.env.GMAIL_REFRESH_TOKEN || process.env.GOOGLE_REFRESH_TOKEN || "").trim();
  const envAccessToken = (process.env.GMAIL_ACCESS_TOKEN || process.env.GOOGLE_OAUTH_ACCESS_TOKEN || "").trim();
  const envSender = (process.env.GMAIL_SENDER_EMAIL || process.env.GMAIL_USER || "").trim();

  if (envRefreshToken || envAccessToken) {
    const fromEnv: StoredOAuthTokens = {
      id: "gmail",
      provider: "google",
      account_email: envSender || undefined,
      access_token: envAccessToken || undefined,
      refresh_token: envRefreshToken || undefined,
      token_type: "Bearer",
      expires_at: envAccessToken ? Date.now() + 3600 * 1000 : 0
    };
    memoryTokenCache = fromEnv;
    return fromEnv;
  }

  return null;
}

/**
 * Persists OAuth tokens cleanly in backend SQLite (`oauth_tokens`) via HTTP API,
 * falling back to local DB/file ONLY in localhost development.
 */
export async function saveOAuthTokensPersistent(
  tokens: StoredOAuthTokens,
  backendAuthHeader?: string
): Promise<{ success: boolean; error?: string }> {
  const existing = memoryTokenCache || getStoredOAuthTokens();
  const finalTokens: StoredOAuthTokens = {
    id: "gmail",
    provider: "google",
    account_email: tokens.account_email || existing?.account_email,
    access_token: tokens.access_token || existing?.access_token,
    refresh_token: tokens.refresh_token || existing?.refresh_token,
    scope: tokens.scope || existing?.scope || "https://www.googleapis.com/auth/gmail.send",
    token_type: tokens.token_type || existing?.token_type || "Bearer",
    expires_at: tokens.expires_at || existing?.expires_at,
    updated_at: new Date().toISOString()
  };

  memoryTokenCache = finalTokens;
  lastOAuthError = null;

  const backendUrl = getBackendApiUrl();
  const payloadForBackend = {
    provider: "google",
    account_email: finalTokens.account_email,
    access_token: finalTokens.access_token,
    refresh_token: finalTokens.refresh_token,
    scope: finalTokens.scope,
    token_type: finalTokens.token_type,
    expires_at: finalTokens.expires_at ? Math.floor(finalTokens.expires_at / 1000) : null
  };

  if (backendAuthHeader) {
    try {
      const apiRes = await fetchBackendWithRetry(`${backendUrl}/email/oauth/token`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: backendAuthHeader
        },
        body: JSON.stringify(payloadForBackend),
        timeoutMs: 12000
      });
      if (apiRes.ok) {
        return { success: true };
      }
      if (!isLocalPythonBridgeAllowed(backendUrl)) {
        const errBody = await apiRes.json().catch(() => ({}));
        return {
          success: false,
          error: errBody.detail || errBody.error || `Backend refused storing OAuth token (HTTP ${apiRes.status}).`
        };
      }
    } catch (err: any) {
      if (!isLocalPythonBridgeAllowed(backendUrl)) {
        return {
          success: false,
          error: `Persistent backend storage unavailable for Gmail OAuth token: ${err?.message || "network error"}`
        };
      }
    }
  } else if (!isLocalPythonBridgeAllowed(backendUrl)) {
    return {
      success: false,
      error: "Admin authorization required to persist Gmail OAuth token on backend."
    };
  }

  // Local development only: persist via local file + Python dbBridge
  if (isLocalPythonBridgeAllowed(backendUrl)) {
    try {
      ensureStorageDirectory();
      fs.writeFileSync(TOKEN_FILE_PATH, JSON.stringify(finalTokens, null, 2), "utf-8");
    } catch {}
    try {
      const dbRes = callDbBridge("save_oauth_token", [], {
        id: "gmail",
        ...payloadForBackend
      }) as any;
      if (dbRes?.success) {
        return { success: true };
      }
    } catch {}
  }

  return { success: false, error: "Unable to persist Gmail OAuth token locally or via backend." };
}

export function saveOAuthTokens(tokens: StoredOAuthTokens): boolean {
  const existing = memoryTokenCache || getStoredOAuthTokens();
  const finalTokens: StoredOAuthTokens = {
    id: "gmail",
    provider: "google",
    account_email: tokens.account_email || existing?.account_email,
    access_token: tokens.access_token || existing?.access_token,
    refresh_token: tokens.refresh_token || existing?.refresh_token,
    scope: tokens.scope || existing?.scope || "https://www.googleapis.com/auth/gmail.send",
    token_type: tokens.token_type || existing?.token_type || "Bearer",
    expires_at: tokens.expires_at || existing?.expires_at,
    updated_at: new Date().toISOString()
  };
  memoryTokenCache = finalTokens;
  lastOAuthError = null;

  if (!isLocalPythonBridgeAllowed()) {
    return false;
  }

  try {
    ensureStorageDirectory();
    fs.writeFileSync(TOKEN_FILE_PATH, JSON.stringify(finalTokens, null, 2), "utf-8");
  } catch {}
  try {
    callDbBridge("save_oauth_token", [], {
      id: "gmail",
      provider: "google",
      account_email: finalTokens.account_email,
      access_token: finalTokens.access_token,
      refresh_token: finalTokens.refresh_token,
      scope: finalTokens.scope,
      token_type: finalTokens.token_type,
      expires_at: finalTokens.expires_at ? Math.floor(finalTokens.expires_at / 1000) : null
    });
    return true;
  } catch {
    return false;
  }
}

/**
 * Exchanges OAuth authorization code with Google token endpoint and persists tokens in backend SQLite.
 */
export async function exchangeAuthCodeForTokens(
  code: string,
  backendAuthHeader?: string
): Promise<{
  success: boolean;
  tokens?: StoredOAuthTokens;
  accountEmail?: string;
  error?: string;
}> {
  const clientId = getGoogleClientId();
  const clientSecret = getGoogleClientSecret();
  const redirectUri = getGoogleRedirectUri();

  if (!clientId || !clientSecret) {
    return {
      success: false,
      error: "Google OAuth Client ID or Client Secret is missing from server configuration."
    };
  }

  try {
    const tokenUrl = "https://oauth2.googleapis.com/token";
    const bodyParams = new URLSearchParams({
      code,
      client_id: clientId,
      client_secret: clientSecret,
      redirect_uri: redirectUri,
      grant_type: "authorization_code"
    });

    const res = await fetch(tokenUrl, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: bodyParams.toString(),
      cache: "no-store"
    });

    const data = await res.json();
    if (!res.ok || data.error) {
      const detail = data.error_description || data.error || "Token exchange failed";
      console.error("[gmailAuth] Google token exchange rejected:", detail);
      return { success: false, error: detail };
    }

    let accountEmail = (process.env.GMAIL_SENDER_EMAIL || process.env.GMAIL_USER || "").trim();
    if (data.access_token) {
      try {
        const profileRes = await fetch("https://gmail.googleapis.com/gmail/v1/users/me/profile", {
          headers: { Authorization: `Bearer ${data.access_token}` },
          cache: "no-store"
        });
        if (profileRes.ok) {
          const profileData = await profileRes.json();
          if (profileData.emailAddress) {
            accountEmail = profileData.emailAddress;
          }
        }
      } catch {
        console.warn("[gmailAuth] Could not fetch Gmail profile email.");
      }
    }

    const expiresInMs = (Number(data.expires_in) || 3600) * 1000;
    const expiresAt = Date.now() + expiresInMs;

    const tokenPayload: StoredOAuthTokens = {
      id: "gmail",
      provider: "google",
      account_email: accountEmail,
      access_token: data.access_token,
      refresh_token: data.refresh_token,
      scope: data.scope || "https://www.googleapis.com/auth/gmail.send",
      token_type: data.token_type || "Bearer",
      expires_at: expiresAt
    };

    const persistRes = await saveOAuthTokensPersistent(tokenPayload, backendAuthHeader);
    if (!persistRes.success) {
      return {
        success: false,
        error: persistRes.error || "Token exchange succeeded, but persistent storage failed."
      };
    }

    return {
      success: true,
      tokens: tokenPayload,
      accountEmail
    };
  } catch (err: any) {
    console.error("[gmailAuth] Token exchange failed cleanly:", err?.message || "network error");
    return {
      success: false,
      error: "Network or configuration error while exchanging authorization code with Google."
    };
  }
}

/**
 * Returns a valid, non-expired access token.
 * Automatically refreshes the token using refresh_token if expired or nearing expiration.
 */
export async function getValidGmailAccessToken(): Promise<string | null> {
  const tokens = getStoredOAuthTokens();
  const envRefresh = (process.env.GMAIL_REFRESH_TOKEN || process.env.GOOGLE_REFRESH_TOKEN || "").trim();
  if (!tokens && !envRefresh) {
    lastOAuthError = "No Gmail OAuth credentials stored. Authorize Gmail OAuth at /api/auth/google.";
    return null;
  }

  const isFresh = tokens?.access_token && tokens?.expires_at && tokens.expires_at > Date.now() + 5 * 60 * 1000;
  if (isFresh && tokens?.access_token) {
    lastOAuthError = null;
    return tokens.access_token;
  }

  const candidateRefreshTokens = Array.from(
    new Set([tokens?.refresh_token, envRefresh].map((v) => (v || "").trim()).filter(Boolean))
  );
  if (candidateRefreshTokens.length === 0) {
    lastOAuthError = "Stored Gmail OAuth access token is expired and no refresh token is available.";
    console.warn("[gmailAuth] Stored access token is expired and no refresh token is available.");
    return null;
  }

  const clientId = getGoogleClientId();
  const clientSecret = getGoogleClientSecret();

  if (!clientId || !clientSecret) {
    console.warn("[gmailAuth] Missing GOOGLE_CLIENT_ID or GOOGLE_CLIENT_SECRET to refresh token.");
    if (tokens?.access_token) return tokens.access_token;
    lastOAuthError = "GOOGLE_CLIENT_ID or GOOGLE_CLIENT_SECRET is missing.";
    return null;
  }

  let errDetail = "OAuth token refresh failed.";
  for (const refreshToken of candidateRefreshTokens) {
    try {
      console.info("[gmailAuth] Refreshing expired Gmail OAuth access token...");
      const res = await fetch("https://oauth2.googleapis.com/token", {
        method: "POST",
        headers: { "Content-Type": "application/x-www-form-urlencoded" },
        body: new URLSearchParams({
          client_id: clientId,
          client_secret: clientSecret,
          refresh_token: refreshToken,
          grant_type: "refresh_token"
        }).toString(),
        cache: "no-store"
      });

      const data = await res.json();
      if (!res.ok || data.error) {
        errDetail = String(data.error_description || data.error || `HTTP ${res.status}`);
        console.error("[gmailAuth] Token refresh failed:", errDetail);
        continue;
      }

      const expiresInMs = (Number(data.expires_in) || 3600) * 1000;
      const newExpiresAt = Date.now() + expiresInMs;

      const updatedTokens: StoredOAuthTokens = {
        ...(tokens || { id: "gmail", provider: "google" }),
        access_token: data.access_token,
        refresh_token: data.refresh_token || refreshToken,
        expires_at: newExpiresAt
      };

      if (isLocalPythonBridgeAllowed()) {
        saveOAuthTokens(updatedTokens);
      } else {
        memoryTokenCache = updatedTokens;
      }
      lastOAuthError = null;
      console.info("[gmailAuth] Access token refreshed successfully.");
      return data.access_token;
    } catch {
      errDetail = "Network error while refreshing Gmail OAuth token.";
      console.error("[gmailAuth] Error while refreshing access token.");
    }
  }

  lastOAuthError = errDetail;
  return null;
}

/**
 * Authoritative async OAuth status lookup: queries Render backend DB (`oauth_tokens`)
 * and merges with frontend server OAuth client configuration without ever exposing secrets/tokens.
 */
export async function getGmailOAuthStatusAsync(backendAuthHeader?: string): Promise<GmailOAuthStatus> {
  const clientId = getGoogleClientId();
  const clientSecret = getGoogleClientSecret();
  const frontendConfigured = Boolean(clientId && clientSecret);
  const redirectUri = getGoogleRedirectUri();
  const backendUrl = getBackendApiUrl();

  if (backendAuthHeader) {
    try {
      const res = await fetchBackendWithRetry(`${backendUrl}/email/oauth/status`, {
        headers: { Authorization: backendAuthHeader },
        timeoutMs: 10000
      });
      if (res.ok) {
        const remote = await res.json();
        return {
          isConfigured: frontendConfigured || Boolean(remote?.isConfigured),
          isAuthorized: Boolean(remote?.isAuthorized),
          accountEmail: remote?.accountEmail || process.env.GMAIL_SENDER_EMAIL || null,
          scope: remote?.scope || null,
          expiresAt: remote?.expiresAt || null,
          hasRefreshToken: Boolean(remote?.hasRefreshToken),
          tokenExpired: Boolean(remote?.tokenExpired),
          needsReauthorization: Boolean(remote?.needsReauthorization),
          lastError: remote?.lastError || null,
          smtpConfigured: Boolean(remote?.smtpConfigured),
          redirectUri,
          storageBackend: remote?.storageBackend || "database"
        };
      }
    } catch {
      if (!isLocalPythonBridgeAllowed(backendUrl)) {
        return {
          isConfigured: frontendConfigured,
          isAuthorized: false,
          accountEmail: process.env.GMAIL_SENDER_EMAIL || null,
          scope: null,
          expiresAt: null,
          hasRefreshToken: false,
          tokenExpired: true,
          needsReauthorization: true,
          lastError: "Backend email service unreachable.",
          smtpConfigured: false,
          redirectUri,
          storageBackend: "backend_unavailable"
        };
      }
    }
  }

  return getGmailOAuthStatus();
}

/**
 * Synchronous status helper (local dev or fallback). Never reveals secrets or tokens.
 */
export function getGmailOAuthStatus(): GmailOAuthStatus {
  const clientId = getGoogleClientId();
  const clientSecret = getGoogleClientSecret();
  const isConfigured = Boolean(clientId && clientSecret);

  const tokens = getStoredOAuthTokens();
  const hasRefreshToken = Boolean(tokens?.refresh_token || process.env.GMAIL_REFRESH_TOKEN || process.env.GOOGLE_REFRESH_TOKEN);
  const tokenExpired = Boolean(tokens?.expires_at && tokens.expires_at <= Date.now());
  const accessValid = Boolean(tokens?.access_token && !tokenExpired);
  const needsReauthorization = !tokens || (!accessValid && !hasRefreshToken) || (!accessValid && lastOAuthError !== null);
  const isAuthorized = Boolean(tokens && (accessValid || (hasRefreshToken && lastOAuthError === null)));
  const smtpConfigured = Boolean(process.env.SMTP_PASS || process.env.SMTP_PASSWORD || process.env.GMAIL_APP_PASSWORD);

  return {
    isConfigured,
    isAuthorized,
    accountEmail: tokens?.account_email || process.env.GMAIL_SENDER_EMAIL || null,
    scope: tokens?.scope || null,
    expiresAt: tokens?.expires_at ? new Date(tokens.expires_at).toISOString() : null,
    hasRefreshToken,
    tokenExpired,
    needsReauthorization,
    lastError: lastOAuthError,
    smtpConfigured,
    redirectUri: getGoogleRedirectUri(),
    storageBackend: isLocalPythonBridgeAllowed() ? "local_sqlite" : "memory_only"
  };
}
