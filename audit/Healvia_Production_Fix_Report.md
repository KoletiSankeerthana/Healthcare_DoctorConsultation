# Healvia Healthcare Platform — Complete Production Fix & Validation Report

**Date:** 2026-12-01  
**Repository:** `https://github.com/KoletiSankeerthana/Healthcare_DoctorConsultation.git`  
**Base Commit:** `b7e207e` (All Phases 1–8 fixes and test suites are currently staged/uncommitted in the local working tree pending `git commit` & `git push`)  
**Production Frontend (Vercel):** `https://healthcare-doctor-consultation.vercel.app/`  
**Production Backend (Render):** `https://healthcare-doctorconsultation.onrender.com/`  

---

## 1. Executive Summary & Deployment Status

All code-level fixes across **Phases 1–7** have been implemented, built cleanly with **Next.js `14.2.35`**, and verified end-to-end against compiled `next start` + `uvicorn` + isolated WAL SQLite databases (**18/18 pytest tests passed**, `0` failures, `0` skipped).

> [!IMPORTANT]
> **Live Deployment Status (`2026-12-01`):**
> Live read-only probes executed against `https://healthcare-doctorconsultation.onrender.com/` and `https://healthcare-doctor-consultation.vercel.app/` show **production is still serving commit `b7e207e`**:
> - `GET https://healthcare-doctorconsultation.onrender.com/health` returned `200` (after initial Render cold-start timeout on first probe) with `"sqlite_path": "/opt/render/project/src/backend/healthcare_records.db"`, `"storage_persistent": false`, `"is_ephemeral_render": true`.
> - `GET https://healthcare-doctor-consultation.vercel.app/api/payments/diagnostics` returned `200` unauthenticated showing `vercel_environment.is_production: false` (`app_id_configured: false`) vs `effective_cashfree_env: "PRODUCTION"`.
> - `GET https://healthcare-doctor-consultation.vercel.app/api/admin/test-email` returned `200` unauthenticated with `isConfigured: false, isAuthorized: false, hasRefreshToken: false`.
> - `GET https://healthcare-doctorconsultation.onrender.com/api/v1/patient/admin/all-patients` returned `200` unauthenticated.
> - `GET https://healthcare-doctor-consultation.vercel.app/doctor/doc-1` followed a middleware redirect to `/login` (`40156` bytes, identical to `/login`).
>
> **Why:** Changes are verified in the local repository and have **not yet been pushed to GitHub (`origin`) or redeployed to Vercel & Render**, and cloud dashboard environment variables / Render Persistent Disk require manual configuration by the project owner.

---

## 2. Detailed Issue Breakdown (Audit → Root Cause → Fixes → Verification)

### Phase 1 (`AUD-INFRA-01`, `AUD-DB-02`): Persistent SQLite Storage & File Storage Paths
- **Original Audit Issue:** Render deployed SQLite and uploaded medical documents / doctor credentials onto ephemeral container storage (`/opt/render/project/src/backend/healthcare_records.db` and `uploads/doctor_credentials`), wiping newly created schedules, bookings, documents, and credentials across redeploys/restarts.
- **Root Cause:** No persistent disk was mounted at `/var/data` on Render, `backend/app/config.py` allowed silent fallback to ephemeral paths in production, and `doctor_verification.py` hardcoded `uploads/doctor_credentials` outside `STORAGE_DIR`.
- **Files Modified:** `render.yaml`, `backend/app/config.py`, `backend/app/db/database.py`, `backend/app/main.py`, `backend/app/services/document_service.py`, `backend/app/api/v1/doctor_verification.py`.
- **Changes Implemented:**
  - Added production persistence enforcement in `backend/app/config.py` (`is_strict_persistence_enabled`, `is_persistent_mount_path`, `_is_posix_mounted_disk`, `_ensure_subdir_safely`) to refuse silent empty DB creation on unmounted ephemeral Render storage unless explicitly authorized.
  - Unified `STORAGE_DIR`, `DOCTOR_CREDENTIALS_DIR`, and `TOKENS_DIR` resolution under persistent storage (`/var/data/storage/...` on Render).
  - Updated `render.yaml` with `STORAGE_DIR`, `DOCTOR_CREDENTIALS_DIR`, `TOKENS_DIR`, `SQLITE_DB_PATH=/var/data/healthcare_records.db`, and `/var/data` disk definition.
- **Tests Performed & Results (`backend/tests/test_phase1_persistence.py`):**
  - `test_refuses_silent_creation_of_missing_production_database` — **PASSED**
  - `test_detects_ephemeral_render_filesystem_and_blocks_boot` — **PASSED**
  - `test_configurable_path_wal_concurrency_and_persistence_across_restart` — **PASSED**
  - `test_local_default_health_and_existing_records_preserved` — **PASSED**

---

### Phase 2 (`AUD-SEC-01`, `AUD-SEC-03`, `AUD-SEC-04`, `AUD-RTC-01`): Authentication, RBAC & Removal of Fallback Patient IDs
- **Original Audit Issue:** Sensitive FastAPI and Next.js endpoints (`/api/v1/patient/admin/all-patients`, `/api/v1/doctors/admin/all-doctors`, `/api/v1/doctor-verification/admin/stats`, `/api/v1/medical-documents`, `/api/admin/test-email`, `/api/payments/diagnostics`, appointment/consultation endpoints) returned HTTP 200 without authentication; payment/document routes defaulted to `"usr-pat-101"` / `"pat-101"`; `SECRET_KEY` defaults differed between Next.js and FastAPI.
- **Root Cause:** Missing FastAPI `Depends(...)` guards, missing `requireAuth` in several Next.js routes, demo fallback IDs when `Authorization` was omitted, and unaligned `SECRET_KEY` handling.
- **Files Modified:** `backend/app/dependencies/auth.py`, `backend/app/api/v1/patient.py`, `backend/app/api/v1/doctors.py`, `backend/app/api/v1/doctor_verification.py`, `backend/app/api/v1/medical_documents.py`, `backend/app/api/v1/payments.py`, `backend/app/api/v1/symptom_assessments.py`, `backend/app/api/v1/auth.py`, `backend/app/schemas/doctor_verification.py`, `src/lib/server-auth.ts`, `src/contexts/AuthContext.tsx`, `src/app/api/admin/doctors/route.ts`, `src/app/api/admin/patients/route.ts`, `src/app/api/admin/test-email/route.ts`, `src/app/api/appointments/[id]/route.ts`, `src/app/api/appointments/hold/route.ts`, `src/app/api/consultations/[roomId]/{end,join,messages,signal}/route.ts`, `src/app/api/doctor-verification/[...path]/route.ts`, `src/app/api/medical-documents/[...path]/route.ts`, `src/app/api/notifications/route.ts`, `src/app/api/payments/diagnostics/route.ts`.
- **Changes Implemented:**
  - Enforced FastAPI `get_current_user`, `require_admin`, `require_patient_or_admin`, `verify_appointment_access`, and `verify_consultation_room_access` across all private/admin endpoints.
  - Removed all hardcoded `"usr-pat-101"` / `"pat-101"` / `"admin-gov-1"` identity fallbacks.
  - Added strict `requireAuth` + role checks across all private Next.js API routes and forwarded verified auth tokens/HMAC headers.
- **Tests Performed & Results (`backend/tests/test_phase2_security.py` + `test_phase8_e2e_workflows.py`):**
  - `test_phase2_rbac_ownership_and_webhook_security` — **PASSED** (verified `401`/`403` across admin, patient, doctor, medical documents, consultations, and payments).

---

### Phase 3 (`AUD-PAY-01`): Cashfree Production/Sandbox Mismatch & Secret Fallbacks
- **Original Audit Issue:** Render ran `PRODUCTION` while Vercel fell back to `SANDBOX` (`app_id_configured: false`); hardcoded Cashfree test App ID & Base64 secret fallbacks existed in `src/lib/cashfreeServer.ts` and `backend/app/config.py`.
- **Root Cause:** Missing Cashfree production variables on Vercel combined with hardcoded fallback credentials and silent mode downgrade.
- **Files Modified:** `src/lib/cashfree.ts`, `src/lib/cashfreeServer.ts`, `src/lib/paymentConfig.ts`, `src/app/api/payments/create-order/route.ts`, `src/app/api/payments/diagnostics/route.ts`, `src/app/api/payments/mode/route.ts`, `src/app/checkout/page.tsx`, `backend/app/config.py`, `backend/app/services/payment_service.py`, `backend/app/api/v1/payments.py`.
- **Changes Implemented:**
  - Removed all hardcoded Cashfree App IDs and secret fallbacks from frontend and backend code.
  - Added authoritative environment validation (`get_cashfree_config`) so Production requires Production credentials, Sandbox requires Sandbox credentials, and silent Production→Sandbox downgrade is blocked.
  - Kept Cashfree App Secret strictly server-side (`NEXT_PUBLIC_*` never exposes secrets).
- **Tests Performed & Results (`backend/tests/test_phase3_cashfree.py` + `test_phase8_e2e_workflows.py`):**
  - `test_no_hardcoded_cashfree_secrets_or_public_secret_env` — **PASSED**
  - `test_phase3_cashfree_validation_and_payment_flow` — **PASSED**
  - `test_phase8_payment_gateway_states_and_webhooks` — **PASSED** (Sandbox order creation, HMAC-SHA256 `PAYMENT_SUCCESS_WEBHOOK`, `PAYMENT_FAILED_WEBHOOK`, `TERMINATED` order verification, duplicate webhook replay).

---

### Phase 4 (`AUD-INFRA-02`): Vercel Serverless API Routes (`callDbBridge` Migration)
- **Original Audit Issue:** `payments/stream`, `doctors/nearby`, `symptom-assessments/[id]/{answers,complete,doctors,messages}`, and `PATCH /api/appointments/[id]` relied only on local Python subprocess calls (`callDbBridge`), failing on Vercel Serverless.
- **Root Cause:** Next.js route handlers called `child_process` Python bridge directly instead of proxying over HTTP to FastAPI (`getBackendApiUrl()`).
- **Files Modified:** `src/lib/backendUrl.ts`, `src/lib/dbBridge.ts`, `src/app/api/payments/stream/route.ts`, `src/app/api/doctors/nearby/route.ts`, `src/app/api/appointments/[id]/route.ts`, `src/app/api/symptom-assessments/**`, `src/app/api/auth/**`, `src/app/api/doctors/**`, `backend/app/api/v1/symptom_assessments.py`, `backend/app/api/v1/doctors.py`, `backend/app/api/v1/payments.py`.
- **Changes Implemented:**
  - Added/aligned FastAPI HTTP endpoints for symptom triage steps, nearby doctors, and appointment updates (`PATCH`).
  - Migrated affected Next.js routes to HTTP communication (`fetchBackendWithRetry`, `forwardJsonResponse`, `backendErrorResponse`), gating `callDbBridge` strictly via `isLocalPythonBridgeAllowed(backendUrl)`.
- **Tests Performed & Results (`backend/tests/test_phase4_serverless_routes.py`):**
  - `test_every_nextjs_bridge_route_has_http_and_serverless_guard` — **PASSED**
  - `test_phase4_fastapi_routes_and_contracts` — **PASSED**

---

### Phase 5 (`AUD-API-01`, `AUD-SEC-02`): Cold-Start Login Errors & Edge Middleware Routing
- **Original Audit Issue:** Login made one 25s attempt and turned Render cold-start timeouts into false `401 Invalid email or password`; `src/middleware.ts` matched `pathname.startsWith("/doctor/")`, incorrectly blocking patient visits to `/doctor/[id]` profiles and checking cookie presence without HMAC signature validation.
- **Root Cause:** Unretried cold-start timeout caught as `null` login failure; prefix collision between `/doctor/dashboard` and `/doctor/[id]`; Node `crypto` incompatible with Edge Runtime.
- **Files Modified:** `src/app/api/auth/login/route.ts`, `src/lib/apiClient.ts`, `src/lib/server-auth.ts`, `src/contexts/AuthContext.tsx`, `src/app/login/page.tsx`, `src/app/register/doctor/page.tsx`, `src/middleware.ts`.
- **Changes Implemented:**
  - Added bounded cold-start retries and distinct error classification in `login/route.ts` (`401` only for invalid credentials, `503`/`504` for backend unreachable/timeout).
  - Updated `src/middleware.ts` to verify `mediverse_auth` HMAC signatures using Web Crypto (`crypto.subtle`) and allow public/patient access to `/doctor/[id]` while restricting `/doctor`, `/doctor/dashboard`, and non-profile doctor routes.
- **Tests Performed & Results (`backend/tests/test_phase5_login_middleware.py` + `test_phase8_e2e_workflows.py`):**
  - `test_phase5_login_coldstart_and_middleware` — **PASSED**
  - Patient SSR check `GET /doctor/doc-p8-1` under `VERCEL=1` `next start` — **PASSED (`200 OK`, zero redirect)**

---

### Phase 6 (`AUD-EMAIL-01`): Gmail OAuth & Email Notification Hardening
- **Original Audit Issue:** Production reported `isConfigured: false`, `isAuthorized: false`, `hasRefreshToken: false`; redirect URI defaulted to `http://localhost:3000/api/auth/callback/google`; OAuth tokens saved only to Vercel `/tmp` or local `dbBridge`; `emailService.ts` had `http://localhost:3000` fallbacks and personal email fallbacks.
- **Root Cause:** No server-to-server persistence of Gmail tokens into Render's SQLite `oauth_tokens` table and local dev defaults left active in production code paths.
- **Files Modified:** `backend/app/services/email_service.py`, `backend/app/api/v1/email_oauth.py` *(new)*, `backend/app/main.py`, `src/lib/gmailAuth.ts`, `src/lib/emailService.ts`, `src/app/api/auth/google/route.ts`, `src/app/api/auth/callback/google/route.ts`, `src/app/api/admin/test-email/route.ts`.
- **Changes Implemented:**
  - Created Admin-only FastAPI router `/api/v1/email` (`GET /oauth/status`, `POST /oauth/token`, `POST /oauth/refresh`, `POST /test`) backed persistently by SQLite `oauth_tokens`.
  - Enforced HTTPS production redirect URI (`https://healthcare-doctor-consultation.vercel.app/api/auth/callback/google`), blocking `localhost` / non-HTTPS redirect defaults in production.
  - Removed hardcoded personal fallback emails in `src/lib/emailService.ts` and replaced `http://localhost:3000` email links with `getCanonicalAppUrl()`.
  - Hardened `dispatch_appointment_confirmed_emails` to verify DB `Appointment.status` and linked `Payment.payment_status` before dispatching booking confirmations, while keeping `PAYMENT_SUCCESS` restricted strictly to patients and deduplicating via `EmailNotificationLog.idempotency_key`.
- **Tests Performed & Results (`backend/tests/test_phase6_gmail_email.py`):**
  - `test_gmail_oauth_static_security_and_redirect_uri` — **PASSED**
  - `test_phase6_backend_oauth_storage_refresh_and_email_rules` — **PASSED**
  - `test_phase6_nextjs_admin_oauth_proxy_and_redirect_uri` — **PASSED**

---

### Phase 7 (`AUD-DEP-01`, `AUD-DEP-02`, `AUD-DB-01`): Dependencies, Security Vulnerabilities & SQLite Concurrency
- **Original Audit Issue:** `npm audit --omit=dev` flagged `next@14.2.18` (critical Middleware bypass `GHSA-f82v-jwr5-mffw` + DoS/SSRF CVEs), `postcss`, `zod`; backend `requirements.txt` omitted `google-generativeai`, `pydicom`, `pytesseract`, `openpyxl`, `httpx` and used desktop `opencv-python` instead of `opencv-python-headless`; SQLite `busy_timeout` (`15000`ms) mismatched `timeout=30.0`, WAL lacked filesystem guards, and concurrent writes risked `database is locked`.
- **Root Cause:** Unpatched Next.js 14.2.18 lockfile; local desktop Python environment masked missing headless/OCR/Excel packages; implicit `DEFERRED` SQLite transactions failed mid-function `BEGIN IMMEDIATE` calls without lock retry handling.
- **Files Modified:** `package.json`, `package-lock.json`, `backend/requirements.txt`, `requirements.txt`, `backend/app/db/database.py`, `backend/app/services/scheduling_service.py`, `backend/app/services/payment_service.py`.
- **Changes Implemented:**
  - Upgraded `next` & `eslint-config-next` to **`14.2.35`** (staying compatible with Next 14 / React 18 / TypeScript 5) and applied `npm audit fix` (upgraded `cross-spawn` `7.0.6` → `7.1.2`).
  - Replaced `opencv-python` with `opencv-python-headless>=4.8.0` and declared `google-generativeai>=0.7.0`, `pydicom>=2.4.0`, `pytesseract>=0.3.10`, `openpyxl>=3.1.2`, and `httpx>=0.27.0`.
  - Aligned `SQLITE_CONNECT_TIMEOUT` (`30.0`s) and `PRAGMA busy_timeout` (`30000`ms), added `supports_sqlite_wal()` / `resolve_sqlite_journal_mode()` filesystem safety checks (with clean `DELETE` + `synchronous=FULL` fallback), added `is_sqlite_locked_error()`, `begin_sqlite_immediate()`, and `run_sqlite_write_with_retry()`, and fixed `book_appointment_atomic` / `hold_appointment_slot` / `payment_service` transactions.
- **Tests Performed & Results:**
  - `npm ci` — **PASSED** (`exit code 0`, `added 519 packages`)
  - `npm run build` — **PASSED** (`exit code 0`, Next.js `14.2.35`, `42/42` static pages + dynamic API routes)
  - `npm audit --omit=dev` — **3 remaining advisories (`1` critical `next`, `2` high `postcss`, `zod`)**, all requiring breaking major upgrades (`next@16.4.6`, `zod@4.6.7`). Verified `"use server"` / `serverActions` (`0` hits), `zod` (`0` imports in `src/`), `images.remotePatterns` (`images.unsplash.com` only, SVG disabled), and Vercel Linux hosting mitigate runtime exploitability.
  - `backend/tests/test_phase7_deps_concurrency.py` (`3/3` tests) — **PASSED** (dependency checks, 22-module Python 3.12 import check, 6-way concurrent booking contention + 5-way concurrent payment completion on isolated WAL SQLite).

---

### Phase 8: Complete End-to-End Workflow Validation
- **Full-Stack E2E Validation (`backend/tests/test_phase8_e2e_workflows.py`):**
  - `test_phase8_full_stack_patient_doctor_admin_workflows` — **PASSED** against live compiled `next start` (`VERCEL=1`, `NODE_ENV=production`) + live `uvicorn` FastAPI + isolated WAL SQLite DB (`tmp_path`):
    - **Admin Workflow:** Admin login, admin dashboard verification stats (`/api/doctor-verification/admin/stats`), doctor management (`/api/admin/doctors`), patient management (`/api/admin/patients`), Gmail OAuth status (`/api/admin/test-email`), public admin registration rejected (`403`), anonymous & non-admin requests rejected (`401`/`403`).
    - **Doctor Workflow:** Doctor login, calendar availability create/save (`/api/doctors/[id]/calendar`), logout & re-login persistence verified, cross-doctor access blocked (`403`), appointment & booking notification delivered to correct doctor only.
    - **Patient Workflow:** Registration & re-login, patient dashboard (`/patient/dashboard` `200`), doctor discovery (`/api/doctors`), doctor profile SSR (`/doctor/[id]` `200`, middleware allows access), dynamic slot availability (`/api/doctors/[id]/availability`), slot hold (`/api/appointments/hold`), payment order + verification (`/api/payments/create-order`, `/api/payments/verify`), confirmed appointment visible in patient & doctor dashboards across logout/re-login and restart, pre-existing baseline records preserved.
  - `test_phase8_payment_gateway_states_and_webhooks` — **PASSED** with `PAYMENT_MODE=cashfree` + `CASHFREE_ENV=SANDBOX` (mocked Cashfree PG REST & Gmail transport):
    - Verified cancelled/terminated order rejection, failed payment (`PAYMENT_FAILED_WEBHOOK` releasing hold with no confirmed appointment), signed `PAYMENT_SUCCESS_WEBHOOK` confirming appointment once, and duplicate webhook replay idempotency.

- **Combined Regression Suite Result (`2026-12-01`):**
  - Command: `python -m pytest backend/tests/test_phase1_persistence.py backend/tests/test_phase2_security.py backend/tests/test_phase3_cashfree.py backend/tests/test_phase4_serverless_routes.py backend/tests/test_phase5_login_middleware.py backend/tests/test_phase6_gmail_email.py backend/tests/test_phase7_deps_concurrency.py backend/tests/test_phase8_e2e_workflows.py -v`
  - Result: **`18 passed, 1 warning in 142.15s (0:02:22)`** (`0` failed, `0` skipped).

---

## 3. Manual Configuration & Actions Still Required (User Action)

The following actions **cannot** be automated locally and must be performed by you to take the fixes live in production:

### A. Git Push & Cloud Redeploy
1. Review `git status` / `git diff`, commit all Phase 1–8 changes, and push to GitHub (`origin`) so Vercel and Render deploy the updated code.
2. **Wait for both Vercel and Render builds to complete**, then check `/health` on Render.

### B. Render Dashboard (`healthcare-doctorconsultation`)
1. **Persistent Disk (`/var/data`) — CRITICAL:**
   - Open **Render Dashboard → `healthcare-doctorconsultation` → Disks** (or re-sync `render.yaml` Blueprint) and ensure a **Persistent Disk (`>= 1 GB`)** is mounted at **`/var/data`**.
   - Keep **Instances = `1`** (required for single-writer SQLite persistence).
   - Set environment variables:
     - `ENVIRONMENT=production`
     - `SQLITE_DB_PATH=/var/data/healthcare_records.db`
     - `STORAGE_DIR=/var/data/storage/documents`
     - `DOCTOR_CREDENTIALS_DIR=/var/data/storage/doctor_credentials`
     - `TOKENS_DIR=/var/data/storage/tokens`
     - `ALLOW_NEW_PRODUCTION_DB=true` *(set ONLY on the very first deploy to initialize a fresh disk DB, then remove or set to `false` once initialized!)*
2. **Matching Auth & Gateway Secrets on Render:**
   - `SECRET_KEY` = identical 64-char random secret across both Render and Vercel.
   - `NEXT_PUBLIC_APP_URL` / `FRONTEND_URL` = `https://healthcare-doctor-consultation.vercel.app`
   - `PAYMENT_MODE=cashfree`, `CASHFREE_ENV=PRODUCTION`, `CASHFREE_APP_ID`, `CASHFREE_SECRET_KEY`, `CASHFREE_WEBHOOK_SECRET`, `CASHFREE_API_VERSION=2023-08-01`.
   - `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI=https://healthcare-doctor-consultation.vercel.app/api/auth/callback/google`, `GMAIL_SENDER_EMAIL`, `ADMIN_NOTIFICATION_EMAIL`.
   - *(Optional AI / OCR)* `GEMINI_API_KEY` (note: native Render `runtime: python` does not bundle OS `tesseract-ocr`, so scanned OCR relies on `GEMINI_API_KEY` unless deployed with Docker + `apt-get install tesseract-ocr`).

### C. Vercel Dashboard (`healthcare-doctor-consultation`)
Add in **Settings → Environment Variables (Production)** and redeploy:
- `NEXT_PUBLIC_APP_URL=https://healthcare-doctor-consultation.vercel.app`
- `BACKEND_API_URL=https://healthcare-doctorconsultation.onrender.com/api/v1`
- `NEXT_PUBLIC_API_URL=https://healthcare-doctorconsultation.onrender.com/api/v1`
- `SECRET_KEY` *(exact match with Render `SECRET_KEY`)*
- `PAYMENT_MODE=cashfree`
- `CASHFREE_ENV=PRODUCTION`
- `CASHFREE_APP_ID` *(Production App ID)*
- `CASHFREE_SECRET_KEY` *(Server-side only — never `NEXT_PUBLIC_`)*
- `CASHFREE_WEBHOOK_SECRET` *(if verifying webhook signatures)*
- `CASHFREE_API_VERSION=2023-08-01`
- `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` *(server-side only)*, `GOOGLE_REDIRECT_URI=https://healthcare-doctor-consultation.vercel.app/api/auth/callback/google`, `GMAIL_SENDER_EMAIL`, `ADMIN_NOTIFICATION_EMAIL`

### D. Cashfree Merchant Dashboard (Production)
- Confirm **Developers → Webhooks** points to `https://healthcare-doctorconsultation.onrender.com/api/v1/payments/webhook` (or `https://healthcare-doctor-consultation.vercel.app/api/payments/webhook`) using API version `2023-08-01`.

### E. Google Cloud Console (OAuth 2.0)
- Enable **Gmail API**.
- Under **Credentials → OAuth 2.0 Client ID → Authorized redirect URIs**, include `https://healthcare-doctor-consultation.vercel.app/api/auth/callback/google`.
- Publish the **OAuth Consent Screen** (`In production`) so Google does not revoke the `refresh_token` every 7 days (`Testing` mode).
- After redeploying Vercel & Render, log in as Admin on production and complete the one-time Gmail OAuth consent at `/admin/dashboard` (`/api/auth/google`), then verify `/api/admin/test-email`.

---

## 4. Remaining Risks & Unverified Items

### Remaining Risks
1. **Free/Starter Render Cold Starts (`>30s` observed live):** Live `/health` timed out at `45s` on cold wake before responding `200`. Phase 5 prevents false `401` by returning `503`/`504` + retry, but upgrading Render to an always-on tier or using an external `/health` keepalive ping avoids user-facing wake delays.
2. **Remaining `npm audit --omit=dev` Major Advisories:** `next@14.2.35`, nested `postcss`, and unused `zod@3.25.76` still appear in `npm audit --omit=dev` because upstream patches require major upgrades (`next@16.4.6`, `zod@4.6.7`). Exploitability is mitigated in this app's Next.js 14 configuration, though migrating to Next.js 15/16 should be scheduled cleanly later.
3. **Ephemeral Render Disk Risk Until Mounted:** Until `/var/data` is attached in Render Dashboard, live `/health` confirms production data remains on `/opt/render/project/src/backend/healthcare_records.db` (`storage_persistent: false`).
4. **System `tesseract-ocr` Binary:** `pytesseract` is declared in `requirements.txt`, but standard Render Python runtime lacks the OS `tesseract` binary; OCR relies on PDF embedded text + Gemini Vision (`GEMINI_API_KEY`).

### Issues That Could Not Be Verified Locally
1. **Post-deploy live production behavior:** Changes have not been pushed to GitHub or deployed to Vercel/Render yet, so post-fix live Render `/health` (`storage_persistent: true`), live cold-start auth retry, and live post-deploy endpoints must be re-checked after deployment.
2. **Vercel & Render runtime logs and dashboard secret values:** Cloud dashboard env vars and server logs are outside local sandbox access.
3. **Interactive Chrome browser session on live Vercel:** `browser` subagent could not attach because Chrome remote debugging (`DevToolsActivePort`) was not enabled locally (`ERR: ENOENT`).
4. **Real financial Cashfree Production transactions & real Gmail delivery:** Prohibited in automated testing to avoid real charges and mutating real user/patient data; verified using Cashfree Sandbox simulation, HMAC-SHA256 webhook verification, and mocked Google OAuth/Gmail REST transport.

---

## 5. Final Summary Table

| Issue | Fix status | Test status | Manual action needed |
| :--- | :--- | :--- | :--- |
| Ephemeral SQLite DB & uploaded files wiped on Render restarts (`AUD-INFRA-01`, `AUD-DB-02`) | Fixed in code & `render.yaml` | Passed locally (`test_phase1_persistence.py`, 4/4) | Attach `/var/data` disk (`>=1 GB`, 1 instance) in Render, set env vars, push & deploy |
| Unauthenticated admin/patient/document/payment/consultation APIs & fallback IDs (`AUD-SEC-01`, `AUD-SEC-04`, `AUD-RTC-01`) | Fixed in FastAPI & Next.js routes | Passed locally (`test_phase2_security.py`, `test_phase8_e2e_workflows.py`) | Set identical `SECRET_KEY` in Render & Vercel; push & deploy |
| Cashfree Production/Sandbox split-brain & hardcoded secrets (`AUD-PAY-01`) | Fixed in frontend & backend; hardcoded secrets removed | Passed locally (`test_phase3_cashfree.py` 2/2, `test_phase8_e2e_workflows.py` Sandbox/webhook simulation) | Configure `CASHFREE_*` Production env vars in Vercel & Render; verify webhook URL in Cashfree Dashboard |
| Vercel serverless `callDbBridge` failures (`AUD-INFRA-02`) | Fixed; 6 routes + `PATCH /api/appointments/[id]` proxy FastAPI over HTTP | Passed locally (`test_phase4_serverless_routes.py` 2/2, `test_phase8_e2e_workflows.py`) | Ensure `BACKEND_API_URL` / `NEXT_PUBLIC_API_URL` set in Vercel; push & deploy |
| Render cold-start false `401` on login & middleware blocking `/doctor/[id]` (`AUD-API-01`, `AUD-SEC-02`) | Fixed in `login/route.ts`, `middleware.ts` (Web Crypto HMAC + `/doctor/[id]` open) | Passed locally (`test_phase5_login_middleware.py`, `test_phase8_e2e_workflows.py` `200` on `/doctor/doc-p8-1`) | Push & deploy; verify live `/doctor/[id]` & login after deploy (consider always-on Render tier) |
| Gmail OAuth unconfigured on Vercel, `localhost` redirect & `/tmp` token loss (`AUD-EMAIL-01`) | Fixed; persistent DB OAuth storage `/api/v1/email/oauth/*`, HTTPS redirect URI, strict email recipient separation | Passed locally (`test_phase6_gmail_email.py` 3/3) | Add Google Cloud redirect URI + publish Consent Screen; set `GOOGLE_*`/`GMAIL_*` in Vercel & Render; run one-time admin OAuth connect |
| Frontend CVEs (`next@14.2.18`, `cross-spawn`), backend headless OpenCV/deps, SQLite WAL & lock handling (`AUD-DEP-01`, `AUD-DEP-02`, `AUD-DB-01`) | Fixed (`next@14.2.35`, `cross-spawn@7.1.2`, `opencv-python-headless`, missing deps added, SQLite WAL guards & lock retry) | Passed (`npm ci` 0, `npm run build` 0, `test_phase7_deps_concurrency.py` 3/3); 3 major-only npm advisories documented | Push & deploy (`render.yaml` installs updated `backend/requirements.txt`); schedule future Next 15/16 migration if needed |
| End-to-end Patient, Doctor, Admin & Payment workflows without real charges | Fixed across integrated stack | Passed locally against compiled `next start` + `uvicorn` (`test_phase8_e2e_workflows.py` 2/2; 18/18 total suite); live Chrome UI interactive pass blocked by disabled DevTools port | After pushing & configuring cloud vars, run one manual smoke check across patient/doctor/admin logins on Vercel |
