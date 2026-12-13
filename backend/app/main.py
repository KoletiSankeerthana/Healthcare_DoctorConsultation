"""
FastAPI Application Entry Point
AI Medical Document Intelligence and Doctor Consultation Platform
"""

import sys
import os
from pathlib import Path

# Ensure both project root and backend dir are in sys.path
_current_dir = Path(__file__).resolve().parent
_backend_dir = _current_dir.parent
_root_dir = _backend_dir.parent

for _p in [str(_root_dir), str(_backend_dir)]:
    if _p not in sys.path:
        sys.path.insert(0, _p)

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

try:
    from backend.app.config import (
        settings,
        validate_startup_persistence,
        get_database_persistence_diagnostics,
        get_storage_persistence_diagnostics,
        is_strict_persistence_enabled,
    )
    from backend.app.db.database import Base, engine, ensure_schema_migrations
    from backend.app.api.v1.medical_documents import (
        router as medical_docs_router,
        documents_alias_router,
    )
    from backend.app.api.v1.doctor_verification import router as doctor_verification_router
    from backend.app.api.v1.payments import router as payments_router
    from backend.app.api.v1.doctors import router as doctors_router
    from backend.app.api.v1.appointment_documents import router as appointment_documents_router
    from backend.app.api.v1.symptom_assessments import router as symptom_assessments_router
    from backend.app.api.v1.patient import router as patient_router, patients_alias_router
    from backend.app.api.v1.auth import router as auth_router
    from backend.app.api.v1.email_oauth import router as email_oauth_router
except ImportError:
    from app.config import (
        settings,
        validate_startup_persistence,
        get_database_persistence_diagnostics,
        get_storage_persistence_diagnostics,
        is_strict_persistence_enabled,
    )
    from app.db.database import Base, engine, ensure_schema_migrations
    from app.api.v1.medical_documents import (
        router as medical_docs_router,
        documents_alias_router,
    )
    from app.api.v1.doctor_verification import router as doctor_verification_router
    from app.api.v1.payments import router as payments_router
    from app.api.v1.doctors import router as doctors_router
    from app.api.v1.appointment_documents import router as appointment_documents_router
    from app.api.v1.symptom_assessments import router as symptom_assessments_router
    from app.api.v1.patient import router as patient_router, patients_alias_router
    from app.api.v1.auth import router as auth_router
    from app.api.v1.email_oauth import router as email_oauth_router

# Run startup persistence validation BEFORE creating tables or opening SQLite connections
STARTUP_PERSISTENCE_REPORT = validate_startup_persistence(settings, strict=False)
_DB_INIT_BLOCKED = bool(STARTUP_PERSISTENCE_REPORT["should_block_db_init"])

for _warn in STARTUP_PERSISTENCE_REPORT.get("warnings", []):
    print(f"[Healvia Persistence Warning] {_warn}")

if _DB_INIT_BLOCKED:
    print("[Healvia Persistence CRITICAL] Startup persistence validation FAILED; refusing to create empty database or run schema init:")
    for _err in STARTUP_PERSISTENCE_REPORT.get("errors", []):
        print(f"  - {_err}")
else:
    print(f"[Healvia Database] Initializing schema tables on {settings.DATABASE_URL}...")
    Base.metadata.create_all(bind=engine)
    ensure_schema_migrations(engine)

    # Seed Chennai doctors and default accounts automatically
    try:
        from backend.app.services.seed_chennai_doctors import seed_chennai_doctors
        from backend.app.services.auth_service import seed_default_accounts
    except ImportError:
        from app.services.seed_chennai_doctors import seed_chennai_doctors
        from app.services.auth_service import seed_default_accounts

    try:
        seed_chennai_doctors()
    except Exception as seed_doc_err:
        import traceback
        print(f"[Healvia Database Error] Doctor seeding failed: {seed_doc_err}")
        traceback.print_exc()

    try:
        seed_default_accounts()
    except Exception as seed_auth_err:
        import traceback
        print(f"[Healvia Database Error] Default account seeding failed: {seed_auth_err}")
        traceback.print_exc()

    print("[Healvia Database] Base schema tables, column migrations, and seed data verified and ready.")

app = FastAPI(
    title=settings.PROJECT_NAME,
    openapi_url="/openapi.json",
    docs_url="/docs",
    redoc_url="/redoc"
)


@app.middleware("http")
async def persistence_safety_guard(request: Request, call_next):
    """Prevent DB-backed routes from touching/creating an empty SQLite file when persistence validation blocked boot."""
    if _DB_INIT_BLOCKED and request.url.path not in ("/health", "/", "/docs", "/openapi.json", "/redoc"):
        return JSONResponse(
            status_code=503,
            content={
                "error": "Database persistence validation failed; service refuses to create an empty or ephemeral database.",
                "details": STARTUP_PERSISTENCE_REPORT.get("errors", []),
            },
        )
    return await call_next(request)

# Set all CORS enabled origins for frontend dev and production
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.BACKEND_CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"],
    allow_headers=["*"],
    expose_headers=["*"],
)

# Common documentation aliases and redirects (prevents 404 or 405 on typos, trailing slashes, or HEAD probes)
@app.api_route("/doc", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/doc/", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/docs/", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/documentation", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/swagger", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/swagger/", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/api/docs", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/api/docs/", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/api/v1/docs", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/api/v1/docs/", methods=["GET", "HEAD"], include_in_schema=False)
def redirect_to_docs():
    return RedirectResponse(url="/docs")

@app.get("/api/v1/openapi.json", include_in_schema=False)
def openapi_v1_alias():
    return RedirectResponse(url="/openapi.json")

@app.get("/health", tags=["Health"])
def health_check():
    """Health check endpoint reporting safe database connection, path, persistence, and storage diagnostics."""
    db_diag = get_database_persistence_diagnostics(settings.DATABASE_URL)
    storage_diag = get_storage_persistence_diagnostics(
        storage_dir=settings.STORAGE_DIR,
        credentials_dir=settings.DOCTOR_CREDENTIALS_DIR,
    )
    active_db_path = db_diag.get("sqlite_path") or db_diag.get("engine")

    startup_summary = {
        "passed": STARTUP_PERSISTENCE_REPORT.get("passed", True),
        "checks": STARTUP_PERSISTENCE_REPORT.get("checks", {}),
        "errors": STARTUP_PERSISTENCE_REPORT.get("errors", []),
    }

    # Never call engine.connect() when initialization was blocked (calling SQLAlchemy connect on a missing SQLite path creates a 0-byte file)
    if _DB_INIT_BLOCKED:
        return JSONResponse(
            status_code=503,
            content={
                "status": "unhealthy",
                "service": "Healthcare Platform API",
                "database": "blocked_missing_or_ephemeral_db",
                "database_path": active_db_path,
                "storage_persistent": bool(db_diag.get("storage_persistent") and storage_diag.get("storage_persistent")),
                "persistence": db_diag,
                "storage": storage_diag,
                "startup_validation": startup_summary,
            }
        )

    sqlite_journal_mode = None
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
            if db_diag.get("engine") == "sqlite":
                row = conn.execute(text("PRAGMA journal_mode")).fetchone()
                sqlite_journal_mode = row[0] if row else None
            db_status = "connected"
    except Exception as e:
        return JSONResponse(
            status_code=503,
            content={
                "status": "unhealthy",
                "service": "Healthcare Platform API",
                "database": f"error: {type(e).__name__}",
                "database_path": active_db_path,
                "storage_persistent": bool(db_diag.get("storage_persistent") and storage_diag.get("storage_persistent")),
                "persistence": db_diag,
                "storage": storage_diag,
                "startup_validation": startup_summary,
            }
        )

    strict_persistence = is_strict_persistence_enabled()
    is_healthy = (
        (not strict_persistence and bool(storage_diag.get("storage_dir_writable")))
        or (
            not db_diag.get("is_ephemeral_render")
            and bool(db_diag.get("storage_persistent"))
            and bool(storage_diag.get("storage_dir_writable"))
            and STARTUP_PERSISTENCE_REPORT.get("passed", True)
        )
    )
    health_label = (
        "healthy"
        if (not db_diag.get("is_ephemeral_render") and bool(db_diag.get("storage_persistent")) and STARTUP_PERSISTENCE_REPORT.get("passed", True))
        else ("degraded_ephemeral" if is_healthy else "unhealthy")
    )
    return JSONResponse(
        status_code=200 if is_healthy else 503,
        content={
            "status": health_label,
            "service": "Healthcare Platform API",
            "database": db_status,
            "database_path": active_db_path,
            "sqlite_journal_mode": sqlite_journal_mode,
            "storage_persistent": bool(db_diag.get("storage_persistent") and storage_diag.get("storage_persistent")),
            "persistence": db_diag,
            "storage": storage_diag,
            "startup_validation": startup_summary,
            "api_version": settings.API_V1_STR,
            "docs": "/docs"
        }
    )

@app.get("/", tags=["Root"])
def root():
    return {
        "message": "Welcome to Healthcare Platform API",
        "docs": "/docs",
        "health": "/health",
        "status": "healthy"
    }

# Include API v1 Routers (specific routers registered BEFORE doctors_router so its trailing /{doctor_id} wildcard never shadows them)
app.include_router(auth_router, prefix=settings.API_V1_STR)
app.include_router(auth_router, prefix="", tags=["Auth Direct Alias"])
app.include_router(medical_docs_router, prefix=settings.API_V1_STR)
app.include_router(documents_alias_router, prefix=settings.API_V1_STR)
app.include_router(doctor_verification_router, prefix=f"{settings.API_V1_STR}/doctor-verification", tags=["Doctor Verification"])
app.include_router(payments_router, prefix=settings.API_V1_STR)
app.include_router(symptom_assessments_router, prefix=settings.API_V1_STR)
app.include_router(patient_router, prefix=settings.API_V1_STR)
app.include_router(patients_alias_router, prefix=settings.API_V1_STR)
app.include_router(email_oauth_router, prefix=settings.API_V1_STR)
app.include_router(appointment_documents_router, prefix=settings.API_V1_STR)
app.include_router(appointment_documents_router, prefix="", tags=["Appointment Sharing Direct Alias"])
app.include_router(doctors_router, prefix=settings.API_V1_STR)
app.include_router(doctors_router, prefix="", tags=["Doctors Direct Alias"])

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("backend.app.main:app", host=settings.HOST, port=settings.PORT, reload=True)
