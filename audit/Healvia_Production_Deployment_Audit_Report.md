# Healvia Healthcare Platform — Comprehensive Production Deployment Audit Report

**Repository:** `https://github.com/KoletiSankeerthana/Healthcare_DoctorConsultation.git` (`HEAD`: `b7e207e`)  
**Production Frontend (Vercel):** `https://healthcare-doctor-consultation.vercel.app/`  
**Production Backend (Render):** `https://healthcare-doctorconsultation.onrender.com/`  
**Audit Date:** 2026-12-01  
**Audit Mode:** Strictly Read-Only Investigation (Zero source code, database, or production configuration changes performed)

---

## 1. Executive Summary & Overall Deployment Readiness

Healvia works reliably on `http://localhost:3000` + `http://127.0.0.1:8000` because Next.js API routes and FastAPI share one local filesystem, one local Python process bridge (`callDbBridge`), one SQLite database file (`backend/healthcare_records.db`), instant localhost latency, and local `.env` / token files.

In production across **Vercel (stateless serverless + Edge Middleware)** and **Render (Python container + currently ephemeral filesystem)**, that shared-machine assumption breaks in **seven major architectural and operational areas**:

| Overall Verdict | Status | Summary |
| :--- | :--- | :--- |
| **Production Readiness** | **HIGH RISK — Requires Remediations Before Unattended Clinical/Payment Use** | Core build (`next build` 52/52 pages) passes and FastAPI boots cleanly, **but** live probes and code audit confirm critical persistence, authorization, split-brain payment/OAuth config, cold-start login, routing, and serverless-bridge failures. |

### Top 10 Critical Production Findings (Live-Verified & Code-Confirmed)

1. **`AUD-CRIT-01` (Live-Confirmed): Render SQLite Database Runs on Ephemeral Storage (`storage_persistent: false`).** Live `/health` on `2026-12-01` returned `sqlite_path: "/opt/render/project/src/backend/healthcare_records.db"`, `is_ephemeral_render: true` despite `render.yaml` (`b7e207e`) declaring `/var/data`. Every redeploy/restart wipes newly registered doctors, schedules, bookings, and payment rows.
2. **`AUD-CRIT-02` (Live-Confirmed): Unauthenticated Public Access to Sensitive FastAPI & Next.js Endpoints (PHI/PII & Admin Controls).** Live `GET /api/v1/patient/admin/all-patients`, `/api/v1/doctors/admin/all-doctors`, `/api/v1/doctor-verification/admin/stats`, `/api/v1/medical-documents`, and Vercel `/api/admin/test-email` all returned **HTTP 200 without authentication**. FastAPI verification decisions, appointment cancellation/lookup, patient profile reads/writes, payment order/refund/reconcile endpoints, and consultation signaling lack backend token verification.
3. **`AUD-CRIT-03` (Live-Confirmed): Cashfree Environment Split-Brain & Hardcoded Sandbox Secrets.** Live Vercel `/api/payments/diagnostics` shows `vercel_environment` has `app_id_configured: false` (`app_id_type: "default_fallback"`, hitting `https://sandbox.cashfree.com/pg`), while Render `backend_environment` runs `PRODUCTION` (`https://api.cashfree.com/pg`). Both `src/lib/cashfreeServer.ts` and `backend/app/config.py` embed hardcoded Cashfree sandbox credentials as fallbacks.
4. **`AUD-CRIT-04` (Live-Confirmed): Gmail OAuth Unconfigured & Broken Persistence on Vercel.** Live Vercel `/api/admin/test-email` returns `isConfigured: false, isAuthorized: false, hasRefreshToken: false`. `src/lib/gmailAuth.ts` defaults `GOOGLE_REDIRECT_URI` to `http://localhost:3000/api/auth/callback/google` and persists tokens only to `/tmp/gmail_oauth.json` or local `callDbBridge("save_oauth_token")`, never syncing over HTTP to Render's database.
5. **`AUD-CRIT-05`: Next.js Edge Middleware Breaks Patient Visits to `/doctor/[id]`.** `src/middleware.ts:46` checks `pathname.startsWith("/doctor/")` to enforce the `doctor` role, inadvertently intercepting public/patient doctor profile routes (`/doctor/doc-sankeerthana`) and redirecting patients away from booking.
6. **`AUD-CRIT-06`: 6 Next.js API Routes + `PATCH /api/appointments/[id]` Rely Exclusively on Local `callDbBridge()`.** Symptom assessment answers/completion/doctor-matching/chat, nearby doctor lookup, SSE payment stream, and appointment rescheduling execute `child_process` Python subprocesses against local SQLite instead of calling FastAPI over HTTP — guaranteeing failure on Vercel serverless.
7. **`AUD-CRIT-07`: First-Attempt Login Fails During Render Cold Start With False HTTP 401.** `src/app/api/auth/login/route.ts:31-79` makes a single `25s` attempt without retry; if Render cold-starts (>25s), the catch falls back to `callDbBridge()` (which fails on Vercel) and converts `result === null` into `401 Invalid email or password`.
8. **`AUD-HIGH-01`: Missing System/Python Dependencies & Ephemeral Document Uploads on Render.** Both `requirements.txt` files omit `google-generativeai`, `pydicom`, `pytesseract`, and declare `opencv-python` instead of `opencv-python-headless` (risking `libGL.so.1` import failures on minimal Linux containers). Uploaded medical PDFs and doctor credentials default to ephemeral container paths outside `/var/data`.
9. **`AUD-HIGH-02`: Default Secret Key Mismatch & Unverified Edge Cookies.** `src/lib/server-auth.ts` and `backend/app/config.py` have *different* hardcoded default `SECRET_KEY` values (`mediverse-secure-auth-secret-key-2026-healvia` vs `healthcare-luxury-secret-key-2026-production`), and `src/middleware.ts` only checks cookie presence (`mediverse_session`, `mediverse_role`) without HMAC validation.
10. **`AUD-HIGH-03`: Critical Known CVEs in Production `npm` Dependencies & `emailService.ts` `http://localhost:3000` Links.** `npm audit --omit=dev` flagged **1 critical (`next@14.2.18` including Middleware Authorization Bypass `GHSA-f82v-jwr5-mffw`) and 2 high (`postcss`, `zod`) vulnerabilities**. `src/lib/emailService.ts` falls back to `"http://localhost:3000"` in 6 email generators if `NEXT_PUBLIC_APP_URL` is absent.

---

## 2. Classification Matrix: Evidence & Verification Scope

| Category | Count / Key Examples |
| :--- | :--- |
| **Confirmed Issues (Direct Code + Live/Build Output)** | Live Render `is_ephemeral_render: true` (`/health`); Vercel vs Render Cashfree split-brain (`/api/payments/diagnostics`); Vercel Gmail unconfigured + unauthenticated `/api/admin/test-email` (live `200`); unauthenticated FastAPI `/patient/admin/all-patients`, `/doctors/admin/all-doctors`, `/doctor-verification/admin/stats`, `/medical-documents` (live `200`); `middleware.ts:46` blocking `/doctor/[id]`; 6 `bridge-only` Next.js routes; `login/route.ts` 25s cold-start `401`; `requirements.txt` missing `google-generativeai`/`pydicom`/`pytesseract` + `opencv-python` vs headless; `emailService.ts` `http://localhost:3000` fallbacks; `npm audit` `next@14.2.18` CVEs; `.env.example` Razorpay drift; 11 unused `package.json` dependencies. |
| **Potential / Environment-Dependent Issues** | SQLite `database is locked` under concurrent writes without `PRAGMA journal_mode=WAL` & `busy_timeout`; Render container failure if `libGL.so.1` is absent when importing `cv2`; Gmail OAuth refusal due to `GOOGLE_REDIRECT_URI` fallback to `localhost:3000`; WebRTC STUN/TURN traversal across restrictive NATs (only signaling inspected). |
| **Items Not Verifiable Locally / From Read-Only Audit** | Actual values inside Vercel Dashboard & Render Dashboard environment variable UIs; whether `render.yaml` Blueprint Sync is enabled on the Render Dashboard; live Render server stdout logs; Google Cloud Console OAuth Consent Screen publishing mode (`Testing` vs `In production`) & Authorized Redirect URIs; Cashfree Merchant Dashboard webhook URL (`https://healthcare-doctorconsultation.onrender.com/api/v1/payments/webhook` vs `/api/payments/webhook`), KYC/settlement status; authenticated runtime DB contents on Render. |

---

## 3. Repository Structure & Local-vs-Production Architectural Comparison

### 3.1 Repository Structure Assessment

- **Strengths:** Clean Next.js 14 App Router (`src/app`, `src/components`, `src/lib`, `src/contexts`) + modular FastAPI (`backend/app/api/v1`, `backend/app/services`, `backend/app/db`) cleanly unified at `HEAD b7e207e`. `.gitignore` properly excludes `.env*`, `*.db`, `*.sqlite*`, `backend/storage/`, `uploads/`, and `*token*.json`; `git ls-files` confirms zero tracked `.env`, `.db`, or credential files.
- **Structural Weaknesses:**
  1. **Dual-Runtime Drift:** Next.js API routes frequently duplicate business logic via local Python subprocess bridges (`src/lib/dbBridge.ts` and duplicate `src/lib/pythonBridge.ts`) calling `backend/app/services/db_bridge.py` instead of calling FastAPI over HTTP exclusively in production.
  2. **Legacy Artifact Bloat:** `package.json` retains 11 unused dependencies (`express`, `mongoose`, `razorpay`, `socket.io`, `cors`, `dotenv`, `jsonwebtoken`, `bcryptjs`, `zod`, `react-hook-form`, `@hookform/resolvers`), inflating cold installs and security surface (`zod` high CVE).
  3. **Duplicate Root DB File & Requirement Files:** Top-level `healthcare_records.db` exists alongside `backend/healthcare_records.db`, and both root `requirements.txt` and `backend/requirements.txt` exist (differing only in header comments), risking drift.
  4. **Outdated `.env.example` & Hardcoded Developer Path:** `.env.example` still documents Razorpay and `./uploads`; `src/lib/pythonBridge.ts:12` and `scripts/dev.js:19` hardcode `C:\Users\saipa\AppData\Local\Programs\Python\Python312\python.exe`.

### 3.2 Side-by-Side Architecture & Runtime Comparison

| Dimension | Localhost (`http://localhost:3000` + `:8000`) | Production (`Vercel` + `Render`) | Impact on Behavior |
| :--- | :--- | :--- | :--- |
| **Frontend Runtime** | Single persistent Node.js process (`scripts/dev.js` / `start_frontend.bat`) | Stateless ephemeral Serverless Lambdas + Edge Middleware | Edge Middleware runs without Node/DB; Lambdas lose in-memory `sessionCache` & `/tmp` on scale/recycle |
| **Backend Availability** | Always warm locally on `127.0.0.1:8000` | Render free/starter container sleeps after idle; `25-50s+` cold start | First-attempt login (`25s` timeout) & short API timeouts abort with false errors |
| **Python Subprocess Bridge** | Works (`callDbBridge` executes local `python` directly on local SQLite) | **Broken on Vercel** (no Python FastAPI repo/shared SQLite disk in Vercel Lambda) | 6 Next.js API routes & fallback paths return `null` / `500` / false `401` |
| **SQLite Persistence** | Local SSD (`backend/healthcare_records.db`, 9.05 MB locally) | **Currently Ephemeral** (`/opt/render/project/src/backend/healthcare_records.db`, 1.15 MB on live Render) | Data created since last Render deploy vanishes on restart/deploy |
| **File Storage (PDFs/Images)** | Shared local `backend/storage/documents` & `uploads/` | Vercel cannot read local Render disk; Render disk outside `/var/data` resets on deploy | Medical docs & doctor credentials disappear after Render redeploys |
| **API Routing / Rewrites** | `next.config.mjs` proxies `/docs`, `/fastapi/*` to `127.0.0.1:8000` | `/docs` rewrite hardcodes `127.0.0.1:8000`; `/fastapi/*` breaks if `NEXT_PUBLIC_API_URL` unset | Browser/API calls relying on Next.js rewrites fail on Vercel |
| **Cashfree Config** | Local `.env` shared by both runtimes | Render = `PRODUCTION`, Vercel = unconfigured (`default_fallback` Sandbox!) | Signature verification / direct Next.js checks mismatch Cashfree live keys |
| **Gmail OAuth Storage** | Local `backend/storage/tokens/gmail_oauth.json` + local DB write | Vercel `/api/admin/test-email` shows unconfigured/unauthorized; writes only to Lambda `/tmp` | Emails work locally if authorized, silently fail in production |

---

## 4. Detailed Findings Catalog

### Section A — Deployment & Hosting Infrastructure (Vercel & Render)

#### `AUD-INFRA-01` (`AUD-CRIT-01`) — Ephemeral SQLite Path Active on Live Render Service
- **Severity:** **Critical**
- **Affected file:** `render.yaml`, `backend/app/config.py`, `backend/app/main.py`
- **Location / Function:** `render.yaml:12-20`; `backend/app/config.py:137-218` (`resolve_sqlite_db_path`, `get_database_persistence_diagnostics`); `GET /health`
- **What is wrong:** Even though `render.yaml` (`b7e207e`) declares a `1 GB` disk mounted at `/var/data` and `SQLITE_DB_PATH=/var/data/healthcare_records.db`, live production Render `GET https://healthcare-doctorconsultation.onrender.com/health` on `2026-12-01` returned:
  `"sqlite_path": "/opt/render/project/src/backend/healthcare_records.db", "running_on_render": true, "storage_persistent": false, "is_ephemeral_render": true`.
- **Why it happens:** Pre-existing manually configured Render web services do not retroactively attach disks declared in `render.yaml` unless synced as a Render Blueprint or manually configured under **Render Dashboard -> Disks**. Without `/var/data` mounted, `resolve_sqlite_db_path` falls back to `/opt/render/project/src/backend/healthcare_records.db` inside the ephemeral container root.
- **Production impact:** Every Render deploy, manual restart, or container cycle completely wipes newly registered patients/doctors, doctor availability schedules, confirmed appointments, payment records, and consultation logs, resetting the database back to seed records.
- **Recommended fix:** Attach a Render Persistent Disk (`>= 1 GB`) mounted at `/var/data` in Render Dashboard (or re-deploy via Blueprint sync), set `SQLITE_DB_PATH=/var/data/healthcare_records.db` and `STORAGE_DIR=/var/data/storage/documents`, and verify `/health` reports `"storage_persistent": true`. Note: SQLite requires single-instance scaling (`numInstances: 1`) because SQLite files cannot safely be shared across horizontal replicas.
- **Verification:** Re-query `GET https://healthcare-doctorconsultation.onrender.com/health` after attaching disk & redeploying; confirm `storage_persistent === true`, `is_ephemeral_render === false`, and `sqlite_path === "/var/data/healthcare_records.db"`. Create a test doctor schedule slot, trigger a manual Render restart, and confirm the slot survives restart.

#### `AUD-INFRA-02` (`AUD-CRIT-06`) — 6 Next.js API Routes + `PATCH /api/appointments/[id]` Fail Completely on Vercel Serverless
- **Severity:** **Critical**
- **Affected file:**
  - `src/app/api/payments/stream/route.ts`
  - `src/app/api/doctors/nearby/route.ts`
  - `src/app/api/symptom-assessments/[id]/answers/route.ts`
  - `src/app/api/symptom-assessments/[id]/complete/route.ts`
  - `src/app/api/symptom-assessments/[id]/doctors/route.ts`
  - `src/app/api/symptom-assessments/[id]/messages/route.ts`
  - `src/app/api/appointments/[id]/route.ts` (`PATCH` handler)
- **Location / Function:** Each route's HTTP handler calls `callDbBridge(...)` directly with zero `fetchBackendWithRetry` / FastAPI HTTP call (`payments/stream/route.ts:41`, `doctors/nearby/route.ts:23,57`, `complete/route.ts:16`, etc.).
- **What is wrong:** `callDbBridge` (`src/lib/dbBridge.ts`) spawns a local `python` child process running `backend/app/services/db_bridge.py` against local SQLite.
- **Why it happens:** Vercel Serverless Functions run Node.js without the `backend/` Python runtime, dependencies, or Render's SQLite file. Routes written during local-only development were never migrated to HTTP proxy calls to `getBackendApiUrl()`.
- **Production impact:** On `https://healthcare-doctor-consultation.vercel.app/`, symptom triage submission/completion/doctor matching, nearby doctor discovery, appointment rescheduling (`PATCH`), and SSE payment streaming fail or stall silently in production even while working on localhost. (Note also that Vercel serverless functions have streaming/execution duration limits for SSE `maxIterations = 60` in `payments/stream/route.ts`.)
- **Recommended fix:** Add corresponding FastAPI HTTP endpoints (where missing) and update all 6 Next.js routes plus `PATCH /api/appointments/[id]` to proxy via `fetchBackendWithRetry(getBackendApiUrl() + ...)`, using `callDbBridge()` strictly only when `!isRemoteBackendUrl(backendUrl)`. Replace long-lived Next.js SSE streaming with direct FastAPI SSE or client polling against `/api/payments/status`.
- **Verification:** Deploy and exercise Symptom Checker end-to-end, `/api/doctors/nearby`, and `PATCH /api/appointments/[id]` against Vercel production and verify HTTP 200 persisted responses from Render.

#### `AUD-INFRA-03` — Broken Production Rewrites in `next.config.mjs` & Build Metadata Default
- **Severity:** **Medium**
- **Affected file:** `next.config.mjs`, Next.js root layout metadata
- **Location / Function:** `next.config.mjs:6-24` (`rewrites`) and `next.config.mjs:25-39` (`images.remotePatterns`)
- **What is wrong:**
  1. `next.config.mjs:8-11` hardcodes destination `http://127.0.0.1:8000/docs`, `/openapi.json`, and `/redoc`.
  2. `next.config.mjs:16` uses `process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000"` for `/fastapi/:path*`.
  3. `next build` emits 11 warnings that `metadataBase property in metadata export is not set ... using "http://localhost:3000"`.
  4. `images.remotePatterns` only allows `images.unsplash.com`; external avatars/uploads hosted on Render or CDNs are blocked by `next/image`.
- **Why it happens:** Local development ports and omitted `NEXT_PUBLIC_API_URL` / `metadataBase` env defaults.
- **Production impact:** Navigating to `/docs`, `/openapi.json`, `/redoc`, or `/fastapi/*` on Vercel fails (`502` / connection refused to `127.0.0.1:8000` inside Vercel). OpenGraph/Twitter image URLs resolve to `http://localhost:3000`.
- **Recommended fix:** Derive rewrite origin dynamically from `BACKEND_API_URL` (stripping `/api/v1`) or `NEXT_PUBLIC_API_URL` with Render fallback when `NODE_ENV === "production"`, add `metadataBase: new URL(process.env.NEXT_PUBLIC_APP_URL || "https://healthcare-doctor-consultation.vercel.app")`, and whitelist the Render hostname in `images.remotePatterns`.
- **Verification:** `curl -I https://healthcare-doctor-consultation.vercel.app/fastapi/health` returns 200; inspect `<meta property="og:image">` in rendered HTML.

---

### Section B — Dependency & Build Verification Audit

#### `AUD-DEP-01` (`AUD-HIGH-01`) — Missing Python Dependencies & Non-Headless OpenCV in `requirements.txt`
- **Severity:** **High**
- **Affected file:** `requirements.txt`, `backend/requirements.txt`, `backend/app/services/extractor.py`, `analysis_engine.py`, `qa_engine.py`
- **Location / Function:** `requirements.txt:1-20`, `backend/requirements.txt:1-20`, `extractor.py:17,22,25,30,427`, `analysis_engine.py:1303`, `qa_engine.py:1185`
- **What is wrong:**
  1. Python AST import scan vs `requirements.txt` shows 3rd-party imports **`google` (`google-generativeai`), `pydicom`, and `pytesseract` are NOT listed** in either `requirements.txt` or `backend/requirements.txt`.
  2. **`opencv-python>=4.8.0`** is listed (and imported unguarded at top-level `extractor.py:22`: `import cv2` — and `main.py` eagerly imports `medical_documents` -> `extractor` at startup!) instead of **`opencv-python-headless`**.
  3. System binary `tesseract-ocr` is not declared in `render.yaml` / apt build script.
- **Why it happens:** Local Windows Python has GUI OpenCV DLLs, Tesseract, DICOM, and Gemini libraries installed globally, masking missing Render Linux build dependencies.
- **Production impact:**
  - `import cv2` (with `opencv-python` instead of `opencv-python-headless`) crashes FastAPI startup (`ImportError: libGL.so.1: cannot open shared object file`) on any slim Linux container lacking X11/OpenGL libraries! (Render's current Python native runtime apparently ships `libGL` or older layer, making this a latent upgrade-breaking hazard).
  - Gemini multimodal vision fallback, DICOM `.dcm` parsing, and Tesseract OCR silently degrade or are unavailable on Render.
- **Recommended fix:** Replace `opencv-python>=4.8.0` with `opencv-python-headless>=4.8.0` in both `requirements.txt` and `backend/requirements.txt` (or consolidate to one file referenced by `render.yaml`), add `pydicom` & `google-generativeai` (and `pytesseract` with apt/Docker `tesseract-ocr` if scanned image OCR is needed without Gemini), and guard `cv2`/`fitz` imports if optional.
- **Verification:** Fresh virtualenv `pip install -r backend/requirements.txt` in a clean Linux container (`python:3.12-slim`) followed by `python -c "from backend.app.main import app"` passes with zero `libGL` or `ModuleNotFoundError`.

#### `AUD-DEP-02` (`AUD-HIGH-03`) — Critical & High Security Vulnerabilities in Production `npm` Dependencies + 11 Unused Packages
- **Severity:** **High**
- **Affected file:** `package.json`, `package-lock.json`
- **Location / Function:** `package.json:11-34` (`dependencies`)
- **What is wrong:**
  1. `npm audit --omit=dev` (run `2026-12-01`) reported **3 vulnerabilities (1 Critical, 2 High)**:
     - `next` (`14.2.18`, advisory range `<=16.3.0-preview.10`, **Critical**) — includes Middleware Authorization Bypass (`GHSA-f82v-jwr5-mffw`), SSRF (`GHSA-4342-x723-ch2f`, `GHSA-p9j2-gv94-2wf4`), Server Actions DoS, and Image Optimizer RCE/DoS advisories.
     - `postcss` (nested under `next`, **High**).
     - `zod` (`^4.3.6` resolved `<4.6.6`, **High** — `GHSA-mrhx-c7xc-m3w5` memory exhaustion).
  2. 11 packages in `dependencies` (`@hookform/resolvers`, `bcryptjs`, `cors`, `dotenv`, `express`, `jsonwebtoken`, `mongoose`, `razorpay`, `react-hook-form`, `socket.io`, `zod`) are **not imported anywhere in `src/` or `scripts/`**.
  3. `package.json` lacks an `"engines"` field (`"node": ">=20.x"`), leaving Vercel/local Node versions implicit (`v22.12.0` locally).
- **Why it happens:** Legacy Express/Mongo/Razorpay/Socket.IO architecture dependencies remained in `package.json` after refactoring to Next.js 14 + FastAPI + Cashfree, and `next` hasn't been patched to a fixed release.
- **Production impact:** Exposure to known Next.js Middleware bypass CVEs (compounded by relying on `src/middleware.ts` for route gating), plus bloated serverless bundle/install times.
- **Recommended fix:** Upgrade `next` & `eslint-config-next` to the latest patched Next.js 14.2.x / 15.x / 16.x release addressing `GHSA-f82v-jwr5-mffw` (per compatibility testing), remove the 11 unused legacy dependencies from `package.json`, regenerate `package-lock.json`, and add `"engines": { "node": ">=20 <23" }`.
- **Verification:** Re-run `npm audit --omit=dev` (confirm critical Next.js/zod advisories resolved) and `npm run build` (`0` errors).

---

### Section C — Frontend & Backend API Communication, Timeout & Retry Audit

#### `AUD-API-01` (`AUD-CRIT-07`) — Render Cold-Start Timeouts Cause First-Attempt Login HTTP 401 & Inconsistent Route Responses
- **Severity:** **Critical**
- **Affected file:** `src/app/api/auth/login/route.ts`, `src/lib/backendUrl.ts`, `src/lib/server-auth.ts`, `src/app/api/medical-documents/[...path]/route.ts`
- **Location / Function:** `src/app/api/auth/login/route.ts:31-79` (`POST`); `src/lib/server-auth.ts:183-196` (`getAuthenticatedUserAsync`)
- **What is wrong:**
  1. `login/route.ts:31-45` calls `fetch(`${backendUrl}/auth/login`, ...)` with a **single attempt** (`25000ms` timeout, NOT using `fetchBackendWithRetry`). If Render takes >25s to cold-start (common on free/starter tiers), `fetch` aborts into `catch`, `result` remains `null`, `callDbBridge("auth_login")` returns `null` on Vercel serverless, and **lines 75-79 return `HTTP 401: "Invalid email or password..."`** instead of `503 Service Waking Up / Retry`.
  2. `src/lib/server-auth.ts:187` sets only `15000ms` timeout without retry when validating non-signed tokens against `/auth/me`.
  3. Multiple Next.js routes silently fall back to `callDbBridge(...)` (producing empty/404/503 responses) when FastAPI returns 5xx or times out during Render wake-up.
- **Why it happens:** Mixing local SQLite fallback error handling with remote Render HTTP errors masks transient network/cold-start failures as authentication rejections or missing data.
- **Production impact:** Directly explains why login and initial API fetches fail on first visit in production ("Invalid credentials" / empty dashboards) and succeed on subsequent refresh once Render is warm.
- **Recommended fix:** Distinguish network/timeout errors (`503/504`) from real `401` rejections when `isRemoteBackendUrl(backendUrl)` is true — never execute `callDbBridge` on remote production deployments. Use `fetchBackendWithRetry` with warm-up retry budget (`>= 35s-45s` total for cold-start auth) or keep Render always-on / external `/health` ping cron.
- **Verification:** Cold-start test against slept Render container: confirm retry succeeds cleanly or returns clear `503 Backend waking up` rather than false `401`.

---

### Section D — Authentication, Session Management & Security Audit

#### `AUD-SEC-01` (`AUD-CRIT-02`) — Unauthenticated Access to Patient PHI/PII, Admin Governance, Financial Operations & Consultations
- **Severity:** **Critical**
- **Affected file:**
  - **FastAPI:** `backend/app/api/v1/patient.py`, `backend/app/api/v1/doctors.py`, `backend/app/api/v1/doctor_verification.py`, `backend/app/api/v1/medical_documents.py`, `backend/app/api/v1/payments.py`, `backend/app/api/v1/symptom_assessments.py`, `backend/app/api/v1/auth.py`
  - **Next.js API:** `src/app/api/admin/test-email/route.ts`, `src/app/api/appointments/[id]/route.ts`, `src/app/api/consultations/[roomId]/{end,messages,signal}/route.ts`, `src/app/api/auth/{google,callback/google}/route.ts`, `src/app/api/payments/diagnostics/route.ts`
- **Location / Function & Live Proof (`2026-12-01`):**
  - `GET /api/v1/patient/admin/all-patients` -> **Live HTTP 200 (`1045` bytes) unauthenticated!** (`patient.py:37`)
  - `GET /api/v1/doctors/admin/all-doctors` -> **Live HTTP 200 (`6428` bytes) unauthenticated!**
  - `GET /api/v1/doctor-verification/admin/stats` -> **Live HTTP 200 (`162` bytes) unauthenticated!**
  - `GET /api/v1/medical-documents` -> **Live HTTP 200 unauthenticated!** (defaults `patient_id` to `"pat-101"`, `medical_documents.py:584`)
  - `GET /api/admin/test-email` (Vercel) -> **Live HTTP 200 unauthenticated!** (`test-email/route.ts` lacks `requireAuth(["admin"])` for both `GET` & `POST`)
  - `backend/app/api/v1/payments.py:150,174,221,238,249,279,294`: endpoints inject optional auth and fall back to `req.user_id or "usr-pat-101"` when `Authorization` header is missing!
  - `backend/app/api/v1/doctor_verification.py:407,439`: admin document review & doctor approval/suspension endpoints have zero FastAPI role check!
  - `src/app/api/auth/callback/google/route.ts:40`: OAuth `state` mismatch only logs `console.warn` instead of aborting (CSRF risk), and initiating `/api/auth/google` requires no admin login.
  - `src/app/api/appointments/[id]/route.ts` & `consultations/[roomId]/*` skip `requireAuth`.
- **Why it happens:** Authentication checks (`requireAuth`) were added selectively in Next.js proxy routes while leaving several Next.js endpoints and almost all direct FastAPI routers (`https://healthcare-doctorconsultation.onrender.com/docs`) open or defaulting to demo IDs (`pat-101`, `usr-pat-101`, `admin-gov-1`).
- **Production impact:** Any external attacker hitting the public Render URL (`NEXT_PUBLIC_API_URL`) or unauthenticated Vercel routes can enumerate patients/doctors, view/manipulate medical records and symptom assessments, approve/suspend doctors, trigger test emails, modify/cancel appointments, spy on/end video rooms, or spoof payment queries/refunds.
- **Recommended fix:** Enforce mandatory FastAPI `Depends(get_current_user)` / `require_roles(...)` on ALL non-public endpoints (removing all `"pat-101"` / `"usr-pat-101"` / `"admin-gov-1"` defaults in production), forward verified Bearer/signed identity headers from every Next.js proxy route, add `requireAuth(["admin"])` to `/api/admin/test-email`, `/api/payments/diagnostics`, `/api/auth/google`, and strictly reject OAuth `state` mismatches with HTTP 403.
- **Verification:** Unauthenticated `curl` to `/api/v1/patient/admin/all-patients`, `/api/v1/doctors/admin/all-doctors`, `/api/v1/medical-documents`, `/api/admin/test-email`, `/api/appointments/1` must return HTTP `401` / `403`.

#### `AUD-SEC-02` (`AUD-CRIT-05`) — Next.js Edge Middleware Redirects Patients Visiting `/doctor/[id]` & Lacks Signature Verification
- **Severity:** **Critical**
- **Affected file:** `src/middleware.ts`
- **Location / Function:** `src/middleware.ts:39-75` (`middleware`)
- **What is wrong:**
  1. Line 46 defines doctor-protected routes as `pathname.startsWith("/doctor/") || pathname === "/doctor"`. However, public/patient doctor booking profile pages live at **`/doctor/[id]`** (e.g., `/doctor/doc-sankeerthana`, confirmed in `next build` route tree `├ ƒ /doctor/[id]`). Any patient or logged-out visitor clicking a doctor profile is intercepted by `/doctor/` role gating and redirected to `/patient/dashboard` or `/login?role=doctor`!
  2. Lines 23-24 trust raw `request.cookies.get("mediverse_session")` presence and `mediverse_role` (which `login/route.ts:117` explicitly sets `httpOnly: false`!) without verifying the HMAC signature on `mediverse_auth`. Any browser user can set `mediverse_role=admin` + dummy `mediverse_session=1` to bypass Edge UI gating.
- **Why it happens:** Prefix collision between `/doctor/dashboard` (role-restricted workspace) and `/doctor/[id]` (patient-facing doctor profile), plus Edge Middleware incompatibility with Node `crypto` unless converted to Web Crypto (`crypto.subtle`).
- **Production impact:** Patients cannot reliably open direct doctor profile links (`/doctor/<id>`) without being bounced to `/patient/dashboard` or login; cookie tampering bypasses UI middleware redirects.
- **Recommended fix:** Narrow doctor workspace protection explicitly to `/doctor/dashboard` (and `/doctor` exact or `/doctor/schedule` etc., excluding `/doctor/[id]` or moving public profiles under `/doctors/[id]`), and verify `mediverse_auth` HMAC-SHA256 signature inside Edge Middleware using Web Crypto API (`crypto.subtle`) against `process.env.SECRET_KEY`.
- **Verification:** Authenticated patient visiting `/doctor/doc-sankeerthana` renders HTTP 200 without redirect; forged `mediverse_role=admin` cookie redirects to `/login`.

#### `AUD-SEC-03` (`AUD-HIGH-02`) — Hardcoded Mismatched `SECRET_KEY` Defaults & `localStorage` Session Exposure
- **Severity:** **High**
- **Affected file:** `src/lib/server-auth.ts`, `backend/app/config.py`, `src/contexts/AuthContext.tsx`
- **Location / Function:** `src/lib/server-auth.ts:22`; `backend/app/config.py:261`; `src/contexts/AuthContext.tsx:37,82,137`
- **What is wrong:**
  1. If `SECRET_KEY` is omitted from Vercel/Render env vars, `server-auth.ts` uses `"mediverse-secure-auth-secret-key-2026-healvia"` while `backend/app/config.py` uses `"healthcare-luxury-secret-key-2026-production"`. Both secrets are committed in public/Git source!
  2. `AuthContext.tsx` persists user session metadata including `session_token` inside `localStorage` (`mediverse_auth_user`), accessible to any XSS script.
- **Production impact:** Anyone with repository access can forge `mediverse_auth` cookies accepted by Next.js serverless (`getAuthenticatedUser`) unless `SECRET_KEY` is configured as a strong secret in Vercel Dashboard! Also if `AUTH_SECRET` is ever shared with FastAPI (`payments.py:51`), mismatch breaks verification.
- **Recommended fix:** Fail startup / reject tokens in production (`NODE_ENV === "production"`) if `SECRET_KEY` is unset or matches a dev placeholder; set the exact same strong 64-char secret on both Vercel & Render; omit raw `session_token` from `localStorage` user object (rely exclusively on `HttpOnly; Secure; SameSite=Lax` cookies).
- **Verification:** Confirm `SECRET_KEY` identical across Vercel & Render; inspect `localStorage.getItem("mediverse_auth_user")` contains no bearer token.

#### `AUD-SEC-04` — Unprotected `GET /api/payments/diagnostics` Leaks Configuration Posture
- **Severity:** **Medium**
- **Affected file:** `src/app/api/payments/diagnostics/route.ts`, `backend/app/api/v1/payments.py`
- **Location / Function:** Live `https://healthcare-doctor-consultation.vercel.app/api/payments/diagnostics` (`GET` returned 200 unauthenticated)
- **What is wrong:** Exposes partial key prefixes (`154864...`, `cfsk_ma_prod...`), Vercel fallback posture, key lengths, deployment version, and platform fee structure to any anonymous user.
- **Recommended fix:** Require `requireAuth(["admin"])` on `/api/payments/diagnostics` and backend `/payments/diagnostics` in production.
- **Verification:** Anonymous `GET /api/payments/diagnostics` returns `401 Unauthorized`.

---

### Section E — Database Persistence, Concurrency & File Storage Audit

#### `AUD-DB-01` — SQLite Concurrency Gaps (Missing `WAL` Journal Mode & `busy_timeout`) + Subprocess Lock Contention
- **Severity:** **High**
- **Affected file:** `backend/app/db/database.py`, `backend/app/services/db_bridge.py`
- **Location / Function:** `backend/app/db/database.py:22-45` (`create_engine`)
- **What is wrong:** `create_engine` configures `connect_args={"check_same_thread": False}` and `pool_pre_ping=True`, but **does not configure `timeout=30` on `connect_args` or execute `PRAGMA journal_mode=WAL;`, `PRAGMA synchronous=NORMAL;`, `PRAGMA busy_timeout=15000;`, `PRAGMA foreign_keys=ON;`** on SQLite connections. Additionally, local Next.js routes run `callDbBridge` as separate Python OS processes concurrently with FastAPI.
- **Production impact:** Under concurrent Cashfree webhook + client `/verify` polling + Uvicorn worker requests against SQLite on `/var/data`, default `DELETE` journal mode blocks readers/writers and throws `sqlite3.OperationalError: database is locked`, failing booking creation or payment updates mid-transaction.
- **Recommended fix:** Register SQLAlchemy `@event.listens_for(engine, "connect")` for SQLite to set `PRAGMA journal_mode=WAL;`, `PRAGMA synchronous=NORMAL;`, `PRAGMA busy_timeout=15000;`, `PRAGMA foreign_keys=ON;` and set `connect_args={"check_same_thread": False, "timeout": 30.0}` (with single Uvicorn worker `--workers 1` on Render SQLite disk). Route all production DB calls exclusively through FastAPI HTTP APIs.
- **Verification:** Execute concurrent payment + booking + slot read test on Render and confirm zero `database is locked` errors; confirm `PRAGMA journal_mode` returns `wal`.

#### `AUD-DB-02` — Ephemeral Local Paths for Uploaded Medical Documents & Doctor Verification Credentials
- **Severity:** **High**
- **Affected file:** `backend/app/config.py`, `backend/app/api/v1/doctor_verification.py`
- **Location / Function:** `backend/app/config.py:225` (`STORAGE_DIR`); `doctor_verification.py:37` (`os.path.join(os.getcwd(), "uploads", "doctor_credentials")`)
- **What is wrong:** Even after mounting a Render persistent disk at `/var/data` for SQLite, **`STORAGE_DIR` defaults to `BASE_DIR / "storage" / "documents"`** unless `STORAGE_DIR=/var/data/storage/documents` is explicitly set, and **`doctor_verification.py:37` hardcodes `uploads/doctor_credentials`** completely ignoring `STORAGE_DIR` and `/var/data`!
- **Production impact:** Even with persistent SQLite fixed, patient-uploaded PDFs/X-rays and doctor medical council certificates wipe on every Render deploy/spin-down, leaving DB rows pointing to missing files (404 errors when doctors or patients open attachments). Also local `healthcare_records.db` at repo root vs `backend/healthcare_records.db` can confuse local troubleshooting.
- **Recommended fix:** Set `STORAGE_DIR=/var/data/storage/documents` on Render, auto-resolve `STORAGE_DIR` under `/var/data` when running on Render (`config.py`), and update `doctor_verification.py` to store credentials under `settings.STORAGE_DIR / "doctor_credentials"` instead of `os.getcwd()/uploads/...`.
- **Verification:** Upload a patient report and a doctor verification PDF, restart Render service, and confirm both files download cleanly (`200 OK`) post-restart.

---

### Section F — Cashfree Payment Gateway Audit

#### `AUD-PAY-01` (`AUD-CRIT-03`) — Live Vercel vs Render Cashfree Split-Brain + Hardcoded Sandbox Secrets
- **Severity:** **Critical**
- **Affected file:** `src/lib/cashfreeServer.ts`, `backend/app/config.py`, `src/app/api/payments/webhook/route.ts`
- **Location / Function:** `src/lib/cashfreeServer.ts:19-45`; `backend/app/config.py:276-288`
- **What is wrong:**
  1. Live probe `https://healthcare-doctor-consultation.vercel.app/api/payments/diagnostics` confirmed:
     - **Vercel:** `is_production: false`, `base_url: "https://sandbox.cashfree.com/pg"`, `app_id_configured: false`, `app_id_type: "default_fallback"`, `secret_configured: false`.
     - **Render:** `cashfree_env: "PRODUCTION"`, `cashfree_base_url: "https://api.cashfree.com/pg"`, `app_id_configured: true`, `app_id_type: "production"`.
  2. Both `cashfreeServer.ts:21-32` and `backend/app/config.py:277-279` contain **hardcoded sandbox `TEST113834...` App ID and base64-decoded `cfsk_ma_test_...` Secret Key** committed directly in the GitHub repository.
- **Why it happens:** Cashfree production environment variables were added to Render Dashboard, but **never added to Vercel Dashboard** (`Settings -> Environment Variables`), causing Vercel's `cashfreeServer.ts` to silently fall back to sandbox credentials.
- **Production impact:** Any server-side payment operation or fallback executed in Vercel Next.js API routes uses Sandbox credentials/URLs while Render processes Production orders. Furthermore, having hardcoded Cashfree secrets (even sandbox) in source control fails security compliance and creates dangerous silent fallback behavior instead of failing loudly when production env vars are missing.
- **Recommended fix:** Add `CASHFREE_ENV=PRODUCTION`, `CASHFREE_APP_ID`, `CASHFREE_SECRET_KEY`, and `CASHFREE_API_VERSION=2023-08-01` to **Vercel Production Environment Variables** matching Render exactly, redeploy Vercel, and remove hardcoded App ID / base64 secret fallbacks in `cashfreeServer.ts` and `config.py` (throw explicit configuration error in production if missing). Verify in Cashfree Production Dashboard that webhook points to **`https://healthcare-doctorconsultation.onrender.com/api/v1/payments/webhook`** (primary) or Vercel `/api/payments/webhook` (forwarded to Render).
- **Verification:** Re-query `/api/payments/diagnostics` (after securing it with admin auth) and confirm both `vercel_environment.is_production === true` and `backend_environment.cashfree_env === "PRODUCTION"`.

---

### Section G — Email Notifications & Gmail OAuth 2.0 Audit

#### `AUD-EMAIL-01` (`AUD-CRIT-04`) — Live Gmail OAuth Unconfigured on Vercel & Broken OAuth Persistence Architecture
- **Severity:** **Critical**
- **Affected file:** `src/lib/gmailAuth.ts`, `src/lib/emailService.ts`, `src/app/api/auth/google/route.ts`, `src/app/api/auth/callback/google/route.ts`, `backend/app/services/email_service.py`
- **Location / Function:** `src/lib/gmailAuth.ts:66-72,188-232`; live `GET https://healthcare-doctor-consultation.vercel.app/api/admin/test-email`
- **What is wrong:**
  1. Live Vercel `/api/admin/test-email` returned `{"isConfigured":false,"isAuthorized":false,"accountEmail":null,"scope":null,"expiresAt":null,"hasRefreshToken":false}` — **zero Gmail credentials/tokens exist in Vercel production**.
  2. `src/lib/gmailAuth.ts:70` defaults `GOOGLE_REDIRECT_URI` to `"http://localhost:3000/api/auth/callback/google"`.
  3. `saveOAuthTokens()` (`gmailAuth.ts:188-231`) writes tokens only to container disk (`backend/storage/tokens/gmail_oauth.json` or ephemeral `/tmp/gmail_oauth.json`) and local `callDbBridge("save_oauth_token")` — **it never calls FastAPI over HTTP to persist tokens into Render's `oauth_tokens` table!**
  4. `src/lib/emailService.ts` lines `296, 580, 718, 815, 965, 1105` (and `change-password/route.ts:109`) hardcode fallback **`"http://localhost:3000"`** for `appUrl` if `NEXT_PUBLIC_APP_URL` is missing!
- **Why it happens:** Local OAuth flow relied on `localhost:3000`, local JSON file storage, and `dbBridge`, none of which work persistently in Vercel Serverless.
- **Production impact:** Appointment confirmation emails to patients, new doctor registration alerts to admin, approval emails, and password alerts either **fail silently on Vercel** or contain broken `http://localhost:3000/...` links!
- **Recommended fix:** Configure `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REFRESH_TOKEN`, `GMAIL_SENDER_EMAIL`, `GOOGLE_REDIRECT_URI=https://healthcare-doctor-consultation.vercel.app/api/auth/callback/google`, and `NEXT_PUBLIC_APP_URL=https://healthcare-doctor-consultation.vercel.app` in **both Vercel & Render** dashboards. Add FastAPI endpoints `GET/POST /api/v1/auth/oauth/gmail` so `/api/auth/callback/google` persists refreshed tokens in Render's persistent SQLite `oauth_tokens` table, fix `"http://localhost:3000"` fallbacks in `emailService.ts` to default to Vercel URL in `NODE_ENV==="production"`, and verify Google Cloud Console OAuth Consent Screen is published (`In production` rather than `Testing`, which expires refresh tokens after 7 days!).
- **Verification:** Trigger admin-authenticated `GET /api/admin/test-email` -> `isConfigured: true, isAuthorized: true, hasRefreshToken: true`; test email delivers with `https://healthcare-doctor-consultation.vercel.app/...` links.

---

### Section H — Video Consultation (WebRTC) & Realtime Chat Audit

#### `AUD-RTC-01` — Unauthenticated Consultation Signaling + HTTP Polling Overhead + Missing `call` / TURN Verification
- **Severity:** **High** (Security) / **Medium** (Reliability)
- **Affected file:** `src/app/api/consultations/[roomId]/signal/route.ts`, `messages/route.ts`, `end/route.ts`
- **Location / Function:** Route handlers (`POST`/`GET`)
- **What is wrong:** Noticeable from `src/app/api/consultations/[roomId]/{signal,messages,end}/route.ts`: none call `requireAuth(request)` (unlike `join/route.ts` which enforces `requireAuth`); they forward `Authorization` only if manually present and fall back to local `callDbBridge`. Signaling uses HTTP polling rather than WebSockets, and ICE configuration relies on STUN without guaranteed TURN relay credentials in repo env variables.
- **Production impact:** Unauthorized actors knowing a `roomId` can read chat messages, inject WebRTC SDP offers/ICE candidates, or prematurely terminate consultations. On restrictive corporate/mobile carrier symmetric NATs without a configured TURN server, WebRTC peer-to-peer video may hang on "Connecting".
- **Recommended fix:** Enforce `requireAuth` + participant validation (`join` room membership) on `signal`, `messages`, and `end`; provision managed metered TURN credentials (`NEXT_PUBLIC_TURN_*`) for reliable mobile/hospital Wi-Fi video calls.
- **Verification:** Attempt unauthenticated `GET /api/consultations/<room>/messages` -> `401`. Test WebRTC video connection across two separate mobile LTE networks.

---

## 5. Production Readiness & Prioritized Remediation Roadmap

| Priority | Timeline | Action Items | Issue IDs Resolved |
| :--- | :--- | :--- | :--- |
| **P0 (Immediate — Production Outage / Data Loss / Security)** | **Today (Pre-Demo / Live Users)** | 1. Attach `/var/data` Persistent Disk (`>=1 GB`) on Render + set `SQLITE_DB_PATH=/var/data/healthcare_records.db` + `STORAGE_DIR=/var/data/storage/documents` -> verify `/health` shows `storage_persistent: true`.<br>2. Add `CASHFREE_ENV=PRODUCTION`, `CASHFREE_APP_ID`, `CASHFREE_SECRET_KEY`, `NEXT_PUBLIC_APP_URL`, `NEXT_PUBLIC_API_URL`, exact matching `SECRET_KEY`, and `GOOGLE_*` / `GMAIL_*` vars on **Vercel Dashboard** and redeploy.<br>3. Lock down unauthenticated endpoints (`/api/admin/test-email`, `/api/payments/diagnostics`, `/patient/admin/*`, `/doctors/admin/*`, `/doctor-verification/admin/*`, `/medical-documents`, `/payments/*`, `/appointments/[id]`, `/consultations/*`) with real FastAPI token auth + remove `"pat-101"` / `"usr-pat-101"` fallbacks. | `AUD-CRIT-01`, `AUD-CRIT-02`, `AUD-CRIT-03`, `AUD-CRIT-04`, `AUD-SEC-04` |
| **P1 (Urgent — Core Functional Bugs & CVEs)** | **Next 48 Hours** | 1. Fix `src/middleware.ts:46` so `/doctor/[id]` does not bounce patients, and add Web Crypto HMAC verification for `mediverse_auth`.<br>2. Migrate 6 `bridge-only` Next.js routes + `PATCH /api/appointments/[id]` to FastAPI HTTP endpoints.<br>3. Fix `login/route.ts` 25s single-attempt timeout using `fetchBackendWithRetry` (`503` on cold start, never false `401`).<br>4. Add SQLite `PRAGMA journal_mode=WAL`, `busy_timeout=15000`, `timeout=30.0` in `database.py` and move `doctor_verification` uploads into `STORAGE_DIR`.<br>5. Upgrade `next` (`14.2.18` -> patched release) to eliminate `GHSA-f82v-jwr5-mffw` & critical CVEs. | `AUD-CRIT-05`, `AUD-CRIT-06`, `AUD-CRIT-07`, `AUD-DB-01`, `AUD-DB-02`, `AUD-HIGH-03` |
| **P2 (Hardening & Cleanliness)** | **This Week** | 1. Swap `opencv-python` -> `opencv-python-headless` and add `pydicom`, `google-generativeai` (plus `pytesseract`/apt if OCR needed) in unified `requirements.txt`.<br>2. Remove hardcoded Cashfree sandbox fallbacks & default `SECRET_KEY` strings; enforce matching `SECRET_KEY` at startup.<br>3. Fix `emailService.ts` `localhost:3000` fallbacks; sync Gmail tokens via FastAPI HTTP to `oauth_tokens` table.<br>4. Clean 11 unused npm packages from `package.json`, add `"engines"`, remove hardcoded Windows Python path in `pythonBridge.ts`, and update `.env.example`. | `AUD-HIGH-01`, `AUD-HIGH-02`, `AUD-DEP-02`, `AUD-INFRA-03`, `AUD-EMAIL-01` |

---

## 6. Manual Dashboard Checks Required From User

Because local audit tooling cannot log into your external cloud consoles, please manually inspect and verify the following 4 dashboards:

1. **Render Dashboard (`healthcare-doctorconsultation` service):**
   - **Disks tab:** Confirm whether a disk mounted at `/var/data` exists and is healthy (on `2026-12-01` it was NOT active per `/health`).
   - **Blueprint / Auto-Deploy:** Confirm `render.yaml` (`b7e207e`) is synced or apply disk + env vars manually; confirm `Instances = 1` (required for SQLite).
   - **Environment tab:** Confirm `SQLITE_DB_PATH=/var/data/healthcare_records.db`, `STORAGE_DIR=/var/data/storage/documents`, `SECRET_KEY`, `CASHFREE_*`, `GOOGLE_*`, `GMAIL_SENDER_EMAIL`, `GEMINI_API_KEY`.
   - **Logs tab:** Check startup logs for any `ImportError` (`cv2`, `pytesseract`, `pydicom`, `google.generativeai`), `[Healvia Database]` path, or `sqlite3.OperationalError`.
2. **Vercel Dashboard (`healthcare-doctor-consultation` project):**
   - **Settings -> Environment Variables:** Confirm Production scope has ALL variables in `audit/Healvia_Environment_Variables_Checklist.md`, especially `CASHFREE_APP_ID`, `CASHFREE_SECRET_KEY`, `CASHFREE_ENV=PRODUCTION`, `NEXT_PUBLIC_APP_URL`, `NEXT_PUBLIC_API_URL`, `BACKEND_API_URL`, matching `SECRET_KEY`, and `GOOGLE_*` / `GMAIL_*`. Re-deploy after updating!
   - **Functions -> Logs:** Check 500/504/401 spikes on `/api/auth/login`, `/api/payments/*`, `/api/symptom-assessments/*`.
3. **Cashfree Merchant Dashboard (Production Mode):**
   - **Developers -> Webhooks:** Confirm active webhook endpoint (`https://healthcare-doctorconsultation.onrender.com/api/v1/payments/webhook` or Vercel forwarding URL) & signature verification version (`2023-08-01`).
   - **Settlements / KYC:** Confirm bank settlement status and IP whitelisting (if enabled — Render outbound IPs are dynamic unless static outbound add-ons are used; Cashfree PG API v2023-08-01 normally uses key+secret without mandatory IP allowlist unless enabled in Cashfree settings).
4. **Google Cloud Console (OAuth 2.0 Client & Consent Screen):**
   - **Authorized Redirect URIs:** Confirm `https://healthcare-doctor-consultation.vercel.app/api/auth/callback/google` is listed alongside localhost.
   - **OAuth Consent Screen -> Publishing Status:** Confirm **"In production"** (if left in **"Testing"**, Google revokes `refresh_token` every **7 days**!).

---

## 7. Companion Audit Deliverable & Verification Record

- **Environment Variables Checklist:** [`audit/Healvia_Environment_Variables_Checklist.md`](file:///C:/Users/saipa/OneDrive/Desktop/Healthcare_Platform/Healthcare_Platform/audit/Healvia_Environment_Variables_Checklist.md)
- **Local Verification Executed (`2026-12-01`):**
  - `node -v` -> `v22.12.0`, `python --version` -> `Python 3.12.6`
  - `npm run build` -> Exited `0` (52/52 Next.js routes compiled cleanly; ESLint hook warnings and `metadataBase` default localhost warnings observed)
  - FastAPI backend startup/import check (`from backend.app.main import app`) -> Exited `0` (`IMPORT_OK`)
  - `npm audit --omit=dev` -> Reported `3 vulnerabilities (2 high, 1 critical)` (`next`, `postcss`, `zod`)
  - Live non-destructive GET checks against Render & Vercel public endpoints executed `2026-12-01` confirmed live persistence, payment diagnostics split-brain, OAuth unconfigured status, CORS preflight (`200`), and unauthenticated admin/document endpoint exposure (`200`).
