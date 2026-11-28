/**
 * Authoritative Backend API URL resolver for Healvia Healthcare Platform.
 * Resolves the FastAPI backend API v1 URL across all environments (Vercel, Render, Localhost).
 * Automatically handles:
 * - Bare domain (e.g. "https://healthcare-doctorconsultation.onrender.com" -> appends "/api/v1")
 * - Trailing slashes (e.g. ".../api/v1/" -> ".../api/v1")
 * - Trailing /api (e.g. ".../api" -> ".../api/v1")
 * - Production fallback to Render
 * - Local development fallback to localhost:8000
 */
export function getBackendApiUrl(): string {
  let url = (process.env.BACKEND_API_URL || "").trim();

  if (!url) {
    if (process.env.NODE_ENV === "production") {
      return "https://healthcare-doctorconsultation.onrender.com/api/v1";
    }
    return "http://127.0.0.1:8000/api/v1";
  }

  // Strip trailing slashes
  url = url.replace(/\/+$/, "");

  // If user entered bare domain without /api/v1, append /api/v1
  if (!url.endsWith("/api/v1")) {
    if (url.endsWith("/api")) {
      url = `${url}/v1`;
    } else {
      url = `${url}/api/v1`;
    }
  }

  return url;
}
