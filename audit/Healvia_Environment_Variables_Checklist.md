# Healvia Healthcare Platform — Production Environment Variables & Secrets Checklist

**Audit Date:** 2026-12-01  
**Repository:** `KoletiSankeerthana/Healthcare_DoctorConsultation` (`HEAD`: `b7e207e`)  
**Production Frontend (Vercel):** `https://healthcare-doctor-consultation.vercel.app/`  
**Production Backend (Render):** `https://healthcare-doctorconsultation.onrender.com/`  

> [!IMPORTANT]
> **Audit Policy:** No real secret values, passwords, OAuth refresh tokens, or API keys are included in this checklist. All examples use placeholder formats only. Values observed via public diagnostic endpoints are noted strictly by status (`configured` vs `unconfigured` / `default_fallback`).

---

## 1. Master Environment Variable Inventory (All 41 Referenced Variables)

Scanned across `src/`, `backend/`, `scripts/`, and `next.config.mjs`.

### A. Core Connectivity & Deployment URLs

| Variable Name | Service(s) | Required? | Public vs Secret | Expected Production Value Format | Exact Fallback Behavior If Missing | Missing / Misconfigured Consequence |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `BACKEND_API_URL` | Vercel (Next.js Server Routes) & Render (Cashfree `notify_url`) | **Required** | Non-secret config | `https://healthcare-doctorconsultation.onrender.com/api/v1` | `src/lib/backendUrl.ts`: returns Render `/api/v1` when `NODE_ENV==="production"`, else `http://127.0.0.1:8000/api/v1`. `payment_service.py` defaults to Render URL. | Next.js API routes would hit wrong backend or localhost in non-prod builds; Cashfree `notify_url` breaks if pointed to localhost. |
| `NEXT_PUBLIC_API_URL` | Vercel Client (`apiClient.ts`) & `next.config.mjs` (`/fastapi/*` rewrite) | **Recommended** | Public (`NEXT_PUBLIC_*`) | `https://healthcare-doctorconsultation.onrender.com` | `next.config.mjs` falls back to `http://127.0.0.1:8000`; `apiClient.ts` falls back to `window.location.origin` (or `http://127.0.0.1:8000` SSR). | `/fastapi/:path*` rewrite targets `127.0.0.1:8000` and fails (`502/500`) on Vercel; client calls to direct backend path break. |
| `NEXT_PUBLIC_APP_URL` | Vercel Server & Client, Cashfree `return_url`, Email links | **Required** | Public (`NEXT_PUBLIC_*`) | `https://healthcare-doctor-consultation.vercel.app` | **INCONSISTENT:** `cashfreeServer.ts:115` & `emailService.ts:1228` default to Vercel URL; **`emailService.ts` lines 296, 580, 718, 815, 965, 1105 & `change-password/route.ts:109` default to `http://localhost:3000`!** | Appointment confirmation links, doctor approval emails, password alerts, and video room URLs sent to patients/doctors point to **`http://localhost:3000`**! |
| `FRONTEND_URL` | Render Backend (`email_service.py`, `payment_service.py`) | Optional (alias) | Non-secret config | `https://healthcare-doctor-consultation.vercel.app` | Falls back to `https://healthcare-doctor-consultation.vercel.app`. | Same domain mismatch if custom domain is introduced without updating both `NEXT_PUBLIC_APP_URL` and `FRONTEND_URL`. |
| `BACKEND_HOST` | Render Backend (`config.py:259`, local uvicorn `__main__`) | Optional (Local only) | Non-secret | `0.0.0.0` (Render uses `$PORT` via `startCommand`) | `127.0.0.1`. | Not used by `render.yaml` (`uvicorn --host 0.0.0.0 --port $PORT`), only if running `python backend/app/main.py`. |
| `BACKEND_PORT` | Local uvicorn `__main__` (`config.py:260`) | Optional (Local only) | Non-secret | `8000` | `8000`. | Render injects `$PORT` automatically. |

### B. Security, Auth, Database & Persistent Storage

| Variable Name | Service(s) | Required? | Public vs Secret | Expected Production Value Format | Exact Fallback Behavior If Missing | Missing / Misconfigured Consequence |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `SECRET_KEY` | **Both** Vercel & Render (**must match!**) | **CRITICAL Required** | **SECRET** | 64-char cryptographically random hex/base64 string (`>= 32 bytes`) | **MISMATCHED DEFAULTS:** `src/lib/server-auth.ts:22` defaults to `"mediverse-secure-auth-secret-key-2026-healvia"`; `backend/app/config.py:261` defaults to `"healthcare-luxury-secret-key-2026-production"`. | **Hardcoded known secret** allows forging `mediverse_auth` HMAC cookies; mismatched fallback strings between Vercel and Render break cross-service verification if enabled. |
| `SQLITE_DB_PATH` | Render Backend (`config.py`, `render.yaml`) | **CRITICAL Required** | Non-secret config | `/var/data/healthcare_records.db` (matching Render Persistent Disk mount `/var/data`) | `config.py` scans `/var/data` -> `/data` -> `backend/healthcare_records.db`. Currently live Render reports **`/opt/render/project/src/backend/healthcare_records.db`** (`storage_persistent: false`). | **CRITICAL DATA LOSS:** All users, doctor schedules, appointments, payments, and uploaded metadata reset to seed defaults on every Render deploy/restart! |
| `DATABASE_URL` | Render Backend (`config.py:210,246`) | Optional (only if Postgres/external DB) | **SECRET** if DB credentials included | Omit for Render persistent SQLite, or set `sqlite:////var/data/healthcare_records.db` | Calculated from `SQLITE_DB_PATH` if not `postgresql://` / `mysql://`. Note `.env.example` suggests local SQLite. | Invalid `sqlite:///./...` relative path inside ephemeral container directory resets on redeploy. |
| `STORAGE_DIR` | Render Backend (`config.py:225`) | **Required on Render** | Non-secret config | `/var/data/storage/documents` (subdirectory inside mounted Render Persistent Disk) | `backend/storage/documents` (`BASE_DIR / "storage" / "documents"`). | **CRITICAL DATA LOSS:** Uploaded patient medical PDFs/images disappear on every Render deploy/spin-down, leaving orphan DB rows returning 404 on download/re-analysis. |
| `RENDER` / `RENDER_SERVICE_ID` | Render Runtime (auto-injected by Render) | Platform-injected | Platform metadata | Auto-set (`true` / service ID) | Empty locally. | Used by `get_database_persistence_diagnostics()` (`config.py:161`) to flag `running_on_render` and `is_ephemeral_render`. |
| `VERCEL_ENV` / `NODE_ENV` / `ENVIRONMENT` | Vercel & Render Runtime | Platform-injected / Optional | Non-secret config | `production` | Vercel injects `VERCEL_ENV="production"` & `NODE_ENV="production"`. | Controls `paymentConfig.ts` live vs mock mode warnings and `cookie.secure` flag. |

### C. Cashfree Payment Gateway Configuration

| Variable Name | Service(s) | Required? | Public vs Secret | Expected Production Value Format | Exact Fallback Behavior If Missing | Missing / Misconfigured Consequence |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `PAYMENT_MODE` | Vercel & Render | **Required** | Non-secret config | `cashfree` | `"cashfree"` (`paymentConfig.ts`, `config.py:276`). | Setting `"mock"` is blocked/warned in Vercel prod (`paymentConfig.ts`) and unacceptable in live payments. |
| `CASHFREE_ENV` | **Both** Vercel & Render | **Required** | Non-secret config | `PRODUCTION` (or `SANDBOX` only for staging) | Auto-detects `PRODUCTION` ONLY if `CASHFREE_APP_ID` lacks `TEST` prefix or `CASHFREE_SECRET_KEY` starts with `cfsk_ma_prod_`, else defaults to `SANDBOX`. | Live `/api/payments/diagnostics` shows **Render=`PRODUCTION` while Vercel=`SANDBOX` (unset)** — split-brain checkout/signature validation! |
| `CASHFREE_APP_ID` | **Both** Vercel & Render | **CRITICAL Required** | Sensitive Config | Live merchant App ID from Cashfree Production Dashboard (e.g. `<34-char live ID>`) | **HARDCODED TEST CREDENTIAL FALLBACK:** `cashfreeServer.ts:21` & `config.py:277` fall back to `TEST1138...38311`! | Live Vercel reports `app_id_configured: false, app_id_type: "default_fallback"`. Next.js fallback calls hit Cashfree Sandbox using leaked test key! |
| `CASHFREE_SECRET_KEY` | **Both** Vercel & Render | **CRITICAL Required** | **SECRET** | `cfsk_ma_prod_...` (exact secret from Cashfree Production Dashboard) | **HARDCODED BASE64 TEST SECRET FALLBACK:** `cashfreeServer.ts:24-32` & `config.py:278-279` decode a hardcoded test `cfsk_ma_test_...` key! | Next.js webhook/verification helpers cannot verify production webhooks or query live Cashfree APIs; hardcoded sandbox credential committed to GitHub. |
| `CASHFREE_API_VERSION` | Vercel & Render | Recommended | Non-secret | `2023-08-01` | `2023-08-01`. | Cashfree API schema mismatch if omitted/changed. |
| `HEALVIA_PLATFORM_FEE` (or `PLATFORM_FEE`) | **Both** Vercel & Render (must match) | Recommended | Non-secret | `10.0` (INR Rs 10 convenience fee) | `10.0`. Note `create-order/route.ts:166`, `config.py:290`, `payment_service.py:192`. | If Vercel and Render differ, frontend display fee and backend order amount diverge (e.g., causing order reconciliation mismatches). |

### D. Gmail OAuth 2.0 & Automated Email Notifications

| Variable Name | Service(s) | Required? | Public vs Secret | Expected Production Value Format | Exact Fallback Behavior If Missing | Missing / Misconfigured Consequence |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `GOOGLE_CLIENT_ID` (or `GMAIL_CLIENT_ID`) | **Both** Vercel & Render | **Required for Email** | Sensitive Config | `<id>.apps.googleusercontent.com` | Empty string `""` (`gmailAuth.ts:46-47`, `email_service.py:109`). | Live `/api/admin/test-email` returns `isConfigured: false`. Patient confirmations & doctor alerts fail completely in production. |
| `GOOGLE_CLIENT_SECRET` (or `GMAIL_CLIENT_SECRET`) | **Both** Vercel & Render | **Required for Email** | **SECRET** | `GOCSPX-...` | Empty string `""`. | Token exchange and refresh token renewal fail with `401 invalid_client`. |
| `GOOGLE_REDIRECT_URI` (or `GMAIL_REDIRECT_URI`) | Vercel (and Google Cloud Console) | **Required for OAuth flow** | Non-secret URL | `https://healthcare-doctor-consultation.vercel.app/api/auth/callback/google` | **`http://localhost:3000/api/auth/callback/google`** (`gmailAuth.ts:70`)! | Clicking "Connect Gmail" in production sends `redirect_uri=http://localhost:3000/...` which Google rejects with `Error 400: redirect_uri_mismatch` or redirects back to localhost! |
| `GOOGLE_REFRESH_TOKEN` (or `GMAIL_REFRESH_TOKEN`) | **Both** Vercel & Render | **CRITICAL Required for Prod Email** | **SECRET** | `1//0...` (long-lived refresh token from OAuth offline consent) | File fallback `backend/storage/tokens/gmail_oauth.json` or `/tmp/gmail_oauth.json` (ephemeral!) + local `db_bridge` only. | Without env var or shared DB persistence, Vercel serverless restarts lose OAuth tokens immediately (`/api/admin/test-email` shows `hasRefreshToken: false`). |
| `GOOGLE_OAUTH_ACCESS_TOKEN` (or `GMAIL_ACCESS_TOKEN`) | Optional | Optional | **SECRET** | Short-lived access token (prefer `REFRESH_TOKEN`) | Refreshed automatically when `REFRESH_TOKEN` + client secret exist. | Ignored/expires in 1 hour. |
| `GMAIL_SENDER_EMAIL` (or `GMAIL_USER`) | **Both** Vercel & Render | **Required for Email** | Non-secret | Verified Healvia admin Gmail address | Empty unless `gmail_oauth.json` stores `account_email`. | `From:` header falls back to blank/malformed header in raw RFC 2822 MIME payload. |
| `ADMIN_NOTIFICATION_EMAIL` | Vercel (`emailService.ts:577`) | Recommended | Non-secret | Admin operational email address | Hardcoded fallback Gmail string inside `emailService.ts:578`. | Doctor registration notifications go to the hardcoded developer address instead of configured admin mailbox. |

### E. AI Medical Document Intelligence & Telehealth Keys

| Variable Name | Service(s) | Required? | Public vs Secret | Expected Production Value Format | Exact Fallback Behavior If Missing | Missing / Misconfigured Consequence |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `GEMINI_API_KEY` (or `GOOGLE_API_KEY`) | Render Backend | **Recommended** (Required for LLM synthesis/vision) | **SECRET** | `AIza...` | Empty string `""`. Engines fall back to deterministic rule-based extraction & Q&A, **AND `google-generativeai` is NOT in `requirements.txt`!** | No Gemini multimodal OCR fallback for handwritten/scanned docs or AI narrative synthesis on Render. |
| `AI_MODEL_NAME` | Render Backend | Optional | Non-secret | `gemini-1.5-pro` (or valid supported model) | `gemini-1.5-pro`. | Uses default model name if `google-generativeai` is installed and key is set. |
| `OPENAI_API_KEY` | Render Backend (`config.py:253`) | Optional (declared, unused by `requirements.txt`) | **SECRET** | `sk-...` | Empty string `""`. | Reserved config field; `openai` SDK not in `requirements.txt`. |
| `ANTHROPIC_API_KEY` | Render Backend (`config.py:254`) | Optional (declared, unused) | **SECRET** | `sk-ant-...` | Empty string `""`. | Reserved config field; `anthropic` SDK not in `requirements.txt`. |
| `AGORA_APP_ID` | Render Backend (`scheduling_service.py:2730`) | Optional | Sensitive Config | Agora App ID string (if Agora used) | Empty / custom WebRTC room signaling via SQLite polling. | Only inspected in `scheduling_service.py`; primary `/consultation/[id]` uses DB signaling. |

---

## 2. Outdated / Unused `.env.example` Variables (Drift Alert)

The repository file [`.env.example`](file:///C:/Users/saipa/OneDrive/Desktop/Healthcare_Platform/Healthcare_Platform/.env.example) is **critically outdated** and documents legacy Razorpay/local-only settings instead of current production Cashfree/Render variables:

- **Legacy / Unused in Current Production Codebase:**
  - `PAYMENT_MODE=mock` (unsafe in prod; current code expects `cashfree`)
  - `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`, `NEXT_PUBLIC_RAZORPAY_KEY_ID` (codebase migrated to Cashfree)
  - `UPLOAD_STORAGE_PATH=./uploads`, `MAX_UPLOAD_SIZE_MB=25` (backend actually reads `STORAGE_DIR`, ignoring `UPLOAD_STORAGE_PATH` & `MAX_UPLOAD_SIZE_MB`)
  - `NEXT_PUBLIC_GOOGLE_MAPS_API_KEY`, `GOOGLE_MAPS_SERVER_API_KEY` (declared in `.env.example`, not used in `src/app/api/location/geocode/route.ts` or `src/`)
  - `NEXT_PUBLIC_EMERGENCY_NUMBER`, `NEXT_PUBLIC_AMBULANCE_NUMBER`
- **Completely Missing from `.env.example` (High Risk of Misconfiguration):**
  - `SQLITE_DB_PATH`, `STORAGE_DIR`
  - `CASHFREE_ENV`, `CASHFREE_APP_ID`, `CASHFREE_SECRET_KEY`, `CASHFREE_API_VERSION`, `HEALVIA_PLATFORM_FEE`
  - `GOOGLE_REFRESH_TOKEN` / `GMAIL_REFRESH_TOKEN`
  - `GEMINI_API_KEY`

---

## 3. Separate Deployment Dashboards Checklist

### Checklist 1: Vercel Dashboard (`Settings -> Environment Variables`, Production Scope)

Verify and set all variables below in Vercel Project Settings (`Production`, plus `Preview` if needed):

- [ ] `NODE_ENV` = `production` *(auto-provided by Vercel)*
- [ ] `BACKEND_API_URL` = `https://healthcare-doctorconsultation.onrender.com/api/v1`
- [ ] `NEXT_PUBLIC_API_URL` = `https://healthcare-doctorconsultation.onrender.com`
- [ ] `NEXT_PUBLIC_APP_URL` = `https://healthcare-doctor-consultation.vercel.app` *(CRITICAL: fixes `http://localhost:3000` in email links!)*
- [ ] `SECRET_KEY` = `<STRONG_RANDOM_64_CHAR_SECRET>` *(MUST be byte-for-byte identical to Render's `SECRET_KEY`!)*
- [ ] `PAYMENT_MODE` = `cashfree`
- [ ] `CASHFREE_ENV` = `PRODUCTION`
- [ ] `CASHFREE_APP_ID` = `<LIVE_CASHFREE_APP_ID>` *(Currently MISSING on Vercel — live diagnostics confirmed `default_fallback`!)*
- [ ] `CASHFREE_SECRET_KEY` = `<LIVE_CASHFREE_SECRET_KEY>` *(Currently MISSING on Vercel!)*
- [ ] `CASHFREE_API_VERSION` = `2023-08-01`
- [ ] `HEALVIA_PLATFORM_FEE` = `10.0`
- [ ] `GOOGLE_CLIENT_ID` = `<GOOGLE_OAUTH_CLIENT_ID>` *(Currently MISSING on Vercel!)*
- [ ] `GOOGLE_CLIENT_SECRET` = `<GOOGLE_OAUTH_CLIENT_SECRET>` *(Currently MISSING on Vercel!)*
- [ ] `GOOGLE_REDIRECT_URI` = `https://healthcare-doctor-consultation.vercel.app/api/auth/callback/google` *(Also add in Google Cloud Console Authorized Redirect URIs!)*
- [ ] `GOOGLE_REFRESH_TOKEN` = `<OFFLINE_GMAIL_REFRESH_TOKEN>` *(Currently MISSING on Vercel!)*
- [ ] `GMAIL_SENDER_EMAIL` = `<VERIFIED_SENDER_EMAIL>`
- [ ] `ADMIN_NOTIFICATION_EMAIL` = `<ADMIN_EMAIL>`
- [ ] **Trigger a fresh Vercel deployment after saving env vars** (Next.js inlines `NEXT_PUBLIC_*` only at build time!).

### Checklist 2: Render Dashboard (`Environment` + `Disks`)

Verify Persistent Disk + Environment Variables on service `healthcare-doctorconsultation`:

- [ ] **Persistent Disk Attached (CRITICAL):** Mount Path = `/var/data` (minimum `1 GB` matching `render.yaml`). *Live `/health` probe on 2026-12-01 confirmed `storage_persistent: false` & `is_ephemeral_render: true` — disk is NOT currently active!*
- [ ] `SQLITE_DB_PATH` = `/var/data/healthcare_records.db`
- [ ] `STORAGE_DIR` = `/var/data/storage/documents` *(CRITICAL: keeps uploaded medical reports persistent across redeploys!)*
- [ ] `SECRET_KEY` = `<EXACT_SAME_64_CHAR_SECRET_AS_VERCEL>`
- [ ] `FRONTEND_URL` = `https://healthcare-doctor-consultation.vercel.app`
- [ ] `NEXT_PUBLIC_APP_URL` = `https://healthcare-doctor-consultation.vercel.app`
- [ ] `BACKEND_API_URL` = `https://healthcare-doctorconsultation.onrender.com/api/v1`
- [ ] `PAYMENT_MODE` = `cashfree` *(Confirmed configured on Render)*
- [ ] `CASHFREE_ENV` = `PRODUCTION` *(Confirmed configured on Render)*
- [ ] `CASHFREE_APP_ID` = `<LIVE_CASHFREE_APP_ID>` *(Confirmed configured on Render)*
- [ ] `CASHFREE_SECRET_KEY` = `<LIVE_CASHFREE_SECRET_KEY>` *(Confirmed configured on Render)*
- [ ] `CASHFREE_API_VERSION` = `2023-08-01`
- [ ] `HEALVIA_PLATFORM_FEE` = `10.0`
- [ ] `GOOGLE_CLIENT_ID` = `<GOOGLE_OAUTH_CLIENT_ID>`
- [ ] `GOOGLE_CLIENT_SECRET` = `<GOOGLE_OAUTH_CLIENT_SECRET>`
- [ ] `GOOGLE_REFRESH_TOKEN` = `<OFFLINE_GMAIL_REFRESH_TOKEN>`
- [ ] `GMAIL_SENDER_EMAIL` = `<VERIFIED_SENDER_EMAIL>`
- [ ] `GEMINI_API_KEY` = `<GEMINI_API_KEY>` *(Recommended if multimodal report synthesis is desired, alongside adding `google-generativeai` to `requirements.txt`)*
- [ ] Verify in Render Logs & `/health` after deploy: `"persistence": {"storage_persistent": true, "is_ephemeral_render": false, "sqlite_path": "/var/data/healthcare_records.db"}`.

---

## 4. Verification Sources

- Codebase environment scan across `src/`, `backend/`, `scripts/`, `next.config.mjs` (41 referenced variables).
- Inspected [`backend/app/config.py`](file:///C:/Users/saipa/OneDrive/Desktop/Healthcare_Platform/Healthcare_Platform/backend/app/config.py#L197-L295), [`render.yaml`](file:///C:/Users/saipa/OneDrive/Desktop/Healthcare_Platform/Healthcare_Platform/render.yaml), [`src/lib/backendUrl.ts`](file:///C:/Users/saipa/OneDrive/Desktop/Healthcare_Platform/Healthcare_Platform/src/lib/backendUrl.ts), [`src/lib/cashfreeServer.ts`](file:///C:/Users/saipa/OneDrive/Desktop/Healthcare_Platform/Healthcare_Platform/src/lib/cashfreeServer.ts), [`src/lib/gmailAuth.ts`](file:///C:/Users/saipa/OneDrive/Desktop/Healthcare_Platform/Healthcare_Platform/src/lib/gmailAuth.ts), [`src/lib/emailService.ts`](file:///C:/Users/saipa/OneDrive/Desktop/Healthcare_Platform/Healthcare_Platform/src/lib/emailService.ts), [`src/lib/server-auth.ts`](file:///C:/Users/saipa/OneDrive/Desktop/Healthcare_Platform/Healthcare_Platform/src/lib/server-auth.ts), [`.env.example`](file:///C:/Users/saipa/OneDrive/Desktop/Healthcare_Platform/Healthcare_Platform/.env.example).
- Live non-destructive GET diagnostics checked on 2026-12-01 against `https://healthcare-doctorconsultation.onrender.com/health`, `/api/v1/payments/diagnostics`, and `https://healthcare-doctor-consultation.vercel.app/api/payments/diagnostics`, `/api/admin/test-email`.
