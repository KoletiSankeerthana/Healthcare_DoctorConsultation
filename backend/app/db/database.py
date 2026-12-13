import sys
import os
import time
import random
import logging
import sqlite3
from pathlib import Path
from typing import Optional, Callable, TypeVar
from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker, declarative_base

logger = logging.getLogger("healvia.database")
_T = TypeVar("_T")

# Ensure project root and backend dir are in sys.path
_current_file = Path(__file__).resolve()
_backend_dir = _current_file.parent.parent.parent  # backend/
_root_dir = _backend_dir.parent                    # project root/

for _p in [str(_root_dir), str(_backend_dir)]:
    if _p not in sys.path:
        sys.path.insert(0, _p)

try:
    from backend.app.config import settings, _ensure_subdir_safely, _parse_sqlite_url_path
except ImportError:
    from app.config import settings, _ensure_subdir_safely, _parse_sqlite_url_path

_VALID_JOURNAL_MODES = {"WAL", "DELETE", "TRUNCATE", "PERSIST", "MEMORY"}
_UNSUPPORTED_WAL_FS_TYPES = {"nfs", "nfs4", "cifs", "smb", "smbfs", "sshfs", "9p", "fuse.sshfs", "fuse.rclone"}


def supports_sqlite_wal(db_path: Path) -> bool:
    """
    Returns True when the target SQLite storage layer supports WAL shared-memory locking safely.
    Local filesystems and Render single-container persistent disks (/var/data) support WAL;
    network/cluster filesystems (NFS/CIFS/SMB) or explicit overrides fall back to DELETE mode.
    """
    if os.getenv("SQLITE_DISABLE_WAL", "").strip().lower() in ("1", "true", "yes"):
        return False
    if os.getenv("SQLITE_SHARED_NETWORK_FS", "").strip().lower() in ("1", "true", "yes"):
        return False

    mounts_file = Path("/proc/mounts")
    if os.name == "posix" and mounts_file.exists():
        try:
            resolved = str(db_path.resolve())
            best_mount = ""
            best_fstype = ""
            for line in mounts_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                parts = line.split()
                if len(parts) >= 3:
                    mnt_point, fstype = parts[1], parts[2].lower()
                    if (resolved == mnt_point or resolved.startswith(mnt_point.rstrip("/") + "/") or mnt_point == "/") and len(mnt_point) >= len(best_mount):
                        best_mount = mnt_point
                        best_fstype = fstype
            if best_fstype in _UNSUPPORTED_WAL_FS_TYPES:
                return False
        except Exception:
            pass
    return True


def resolve_sqlite_journal_mode(database_url: str) -> Optional[str]:
    """Resolves the safest SQLite journal mode for the current URL and filesystem."""
    if not database_url.startswith("sqlite") or ":memory:" in database_url or "mode=memory" in database_url:
        return None
    override = os.getenv("SQLITE_JOURNAL_MODE", "").strip().upper()
    if override in _VALID_JOURNAL_MODES:
        return override
    try:
        db_path = _parse_sqlite_url_path(database_url)
        return "WAL" if supports_sqlite_wal(db_path) else "DELETE"
    except Exception:
        return "DELETE"


SQLITE_CONNECT_TIMEOUT = max(5.0, float(os.getenv("SQLITE_CONNECT_TIMEOUT", "30.0")))
SQLITE_BUSY_TIMEOUT_MS = max(1000, int(os.getenv("SQLITE_BUSY_TIMEOUT_MS", str(int(SQLITE_CONNECT_TIMEOUT * 1000)))))

# For SQLite, check_same_thread=False and generous timeout=30.0 prevent lock contention.
# Never auto-create top-level Render mount directories (/var/data); only nested subdirs if mounted.
connect_args = {}
if settings.DATABASE_URL.startswith("sqlite"):
    connect_args = {"check_same_thread": False, "timeout": SQLITE_CONNECT_TIMEOUT}
    if ":memory:" not in settings.DATABASE_URL and "mode=memory" not in settings.DATABASE_URL:
        try:
            db_path = _parse_sqlite_url_path(settings.DATABASE_URL)
            _ensure_subdir_safely(db_path.parent)
        except Exception:
            pass

engine = create_engine(
    settings.DATABASE_URL,
    connect_args=connect_args,
    pool_pre_ping=True
)

if settings.DATABASE_URL.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def _configure_sqlite_pragmas(dbapi_connection, connection_record):
        """Enable verified SQLite concurrency pragmas safely without failing on non-WAL filesystems."""
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute(f"PRAGMA busy_timeout={SQLITE_BUSY_TIMEOUT_MS};")
            cursor.execute("PRAGMA foreign_keys=ON;")

            target_mode = resolve_sqlite_journal_mode(settings.DATABASE_URL)
            if target_mode:
                active_mode = target_mode
                try:
                    cursor.execute(f"PRAGMA journal_mode={target_mode};")
                    row = cursor.fetchone()
                    if row and row[0]:
                        active_mode = str(row[0]).strip().upper()
                except Exception as exc:
                    logger.warning("[SQLite] Failed setting journal_mode=%s (%s); falling back to DELETE.", target_mode, exc)
                    try:
                        cursor.execute("PRAGMA journal_mode=DELETE;")
                        active_mode = "DELETE"
                    except Exception:
                        active_mode = "DELETE"

                if active_mode == "WAL":
                    cursor.execute("PRAGMA synchronous=NORMAL;")
                    cursor.execute("PRAGMA wal_autocheckpoint=1000;")
                else:
                    cursor.execute("PRAGMA synchronous=FULL;")
            else:
                cursor.execute("PRAGMA synchronous=NORMAL;")
        finally:
            cursor.close()


def is_sqlite_locked_error(exc: BaseException) -> bool:
    """Returns True when an exception represents a transient SQLite lock/busy condition."""
    candidates = [exc, getattr(exc, "orig", None), getattr(exc, "__cause__", None)]
    for item in candidates:
        if item is None:
            continue
        if isinstance(item, (OperationalError, sqlite3.OperationalError)):
            msg = str(item).lower()
            if any(token in msg for token in ("database is locked", "database table is locked", "database schema is locked", "sqlite_busy", "locking protocol")):
                return True
    return False


def begin_sqlite_immediate(db) -> None:
    """
    Acquires an explicit SQLite RESERVED write lock upfront before reading/modifying rows
    to avoid immediate DEFERRED-to-RESERVED SQLITE_BUSY snapshot upgrade failures.
    """
    if not (db.bind and db.bind.dialect.name == "sqlite"):
        return
    if db.in_transaction():
        if db.new or db.dirty or db.deleted:
            return
        db.rollback()
    db.execute(text("BEGIN IMMEDIATE"))


def run_sqlite_write_with_retry(
    operation: Callable[[], _T],
    *,
    max_attempts: int = 5,
    base_delay: float = 0.04,
) -> _T:
    """Retries transient SQLite lock/busy failures with bounded exponential backoff."""
    attempts = max(1, int(max_attempts))
    for attempt in range(attempts):
        try:
            return operation()
        except Exception as exc:
            if not is_sqlite_locked_error(exc) or attempt >= attempts - 1:
                if is_sqlite_locked_error(exc):
                    logger.error("[SQLite] Write lock persisted after %d attempts: %s", attempts, exc)
                raise
            delay = min(1.0, base_delay * (2 ** attempt) + random.uniform(0.0, 0.03))
            logger.warning("[SQLite] Database locked on attempt %d/%d; retrying in %.3fs.", attempt + 1, attempts, delay)
            time.sleep(delay)
    raise RuntimeError("Unreachable SQLite retry loop exit")


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

def ensure_schema_migrations(target_engine=None):
    """Safely adds missing columns to existing SQLite tables."""
    eng = target_engine or engine
    from sqlalchemy import text
    new_cols = [
        ("document_analyses", "language", "VARCHAR(16) DEFAULT 'en'"),
        ("medical_documents", "patient_age_value", "VARCHAR(32)"),
        ("medical_documents", "patient_age_unit", "VARCHAR(32)"),
        ("medical_documents", "patient_dob", "VARCHAR(64)"),
        ("medical_documents", "patient_gender", "VARCHAR(32)"),
        ("medical_documents", "patient_uhid", "VARCHAR(128)"),
        ("medical_documents", "referring_doctor", "VARCHAR(255)"),
        ("medical_documents", "sample_collection_date", "VARCHAR(64)"),
        ("medical_documents", "specimen_type", "VARCHAR(128)"),
        ("medical_documents", "demographics_json", "JSON"),
        # Patient Health Profile extensions
        ("patient_profiles", "preferred_language", "VARCHAR(64) DEFAULT 'English'"),
        ("patient_profiles", "country", "VARCHAR(128)"),
        ("patient_profiles", "state", "VARCHAR(128)"),
        ("patient_profiles", "city", "VARCHAR(128)"),
        ("doctor_profiles", "clinic_country", "VARCHAR(128)"),
        ("doctor_locations", "country", "VARCHAR(128)"),
        ("patient_profiles", "locality", "VARCHAR(128)"),
        ("patient_profiles", "street_address", "VARCHAR(255)"),
        ("patient_profiles", "house_flat", "VARCHAR(128)"),
        ("patient_profiles", "landmark", "VARCHAR(255)"),
        ("patient_profiles", "postal_code", "VARCHAR(32)"),
        ("patient_profiles", "home_latitude", "FLOAT"),
        ("patient_profiles", "home_longitude", "FLOAT"),
        ("patient_profiles", "preferred_location_latitude", "FLOAT"),
        ("patient_profiles", "preferred_location_longitude", "FLOAT"),
        ("patient_profiles", "preferred_location_address", "VARCHAR(255)"),
        ("patient_profiles", "medical_history", "JSON"),
        ("patient_profiles", "current_medications", "JSON"),
        ("patient_profiles", "previous_surgeries", "JSON"),
        ("patient_profiles", "emergency_contact_name", "VARCHAR(255)"),
        ("patient_profiles", "emergency_contact_phone", "VARCHAR(64)"),
        ("patient_profiles", "doctor_notes", "TEXT"),
        ("patient_profiles", "profile_completed", "BOOLEAN DEFAULT FALSE"),
        # Patient Location Architecture extensions
        ("patient_profiles", "registered_address", "TEXT"),
        ("patient_profiles", "registered_locality", "VARCHAR(128)"),
        ("patient_profiles", "registered_city", "VARCHAR(128)"),
        ("patient_profiles", "registered_state", "VARCHAR(128)"),
        ("patient_profiles", "registered_postal_code", "VARCHAR(32)"),
        ("patient_profiles", "registered_latitude", "FLOAT"),
        ("patient_profiles", "registered_longitude", "FLOAT"),
        ("patient_profiles", "current_latitude", "FLOAT"),
        ("patient_profiles", "current_longitude", "FLOAT"),
        ("patient_profiles", "current_accuracy", "FLOAT"),
        ("patient_profiles", "current_locality", "VARCHAR(128)"),
        ("patient_profiles", "current_city", "VARCHAR(128)"),
        ("patient_profiles", "current_state", "VARCHAR(128)"),
        ("patient_profiles", "current_postal_code", "VARCHAR(32)"),
        ("patient_profiles", "current_address", "VARCHAR(512)"),
        ("patient_profiles", "current_detected_at", "DATETIME"),
        ("patient_profiles", "search_latitude", "FLOAT"),
        ("patient_profiles", "search_longitude", "FLOAT"),
        ("patient_profiles", "search_address", "VARCHAR(512)"),
        ("patient_profiles", "search_city", "VARCHAR(128)"),
        ("patient_profiles", "search_radius_km", "FLOAT DEFAULT 5.0"),
        ("patient_profiles", "location_source", "VARCHAR(64) DEFAULT 'REGISTERED_ADDRESS'"),
        ("patient_profiles", "location_updated_at", "DATETIME"),
        ("patient_profiles", "district", "VARCHAR(128)"),
        ("patient_profiles", "registered_district", "VARCHAR(128)"),
        ("patient_profiles", "current_district", "VARCHAR(128)"),
        # Doctor Profile Geospatial extensions
        ("doctor_profiles", "clinic_locality", "VARCHAR(128)"),
        ("doctor_profiles", "clinic_district", "VARCHAR(128)"),
        ("doctor_profiles", "clinic_state", "VARCHAR(128)"),
        ("doctor_profiles", "latitude", "FLOAT"),
        ("doctor_profiles", "longitude", "FLOAT"),
        ("doctor_locations", "district", "VARCHAR(128)"),
        ("doctor_locations", "is_primary", "BOOLEAN DEFAULT TRUE"),
        # Doctor Availability & Concurrency extensions
        ("appointment_slot_holds", "consultation_mode", "VARCHAR(32) DEFAULT 'online'"),
        ("appointment_slot_holds", "idempotency_key", "VARCHAR(128)"),
        ("doctor_schedule_overrides", "consultation_modes", "JSON"),
        ("doctor_schedule_overrides", "clinic_location_id", "VARCHAR(64)"),
        # Cashfree Payment Gateway extensions
        ("payments", "cf_order_id", "VARCHAR(128)"),
        ("payments", "cf_payment_id", "VARCHAR(128)"),
        ("payments", "payment_session_id", "VARCHAR(512)"),
        ("payments", "cf_refund_id", "VARCHAR(128)"),
        ("payments", "bank_reference", "VARCHAR(128)"),
        ("payments", "payment_completion_time", "VARCHAR(64)"),
        ("payments", "reconciliation_status", "VARCHAR(64) DEFAULT 'NONE'"),
        ("payments", "reconciliation_reason", "TEXT"),
        ("orders", "cf_order_id", "VARCHAR(128)"),
        ("orders", "payment_session_id", "VARCHAR(512)"),
        # Appointment Payment Linkage & Fee Breakdown extensions
        ("appointments", "consultation_amount", "FLOAT"),
        ("appointments", "platform_fee", "FLOAT DEFAULT 10.0"),
        ("appointments", "total_amount", "FLOAT"),
        ("appointments", "order_id", "VARCHAR(64)"),
        ("appointments", "cf_order_id", "VARCHAR(128)"),
        ("appointments", "payment_id", "VARCHAR(64)"),
        ("appointments", "booking_timestamp", "DATETIME"),
        # Document Access Audit & Appointment Sharing extensions
        ("document_access_logs", "appointment_id", "VARCHAR(64)"),
        ("document_access_logs", "details", "TEXT"),
        # Email Notification Log extensions
        ("email_notification_logs", "message_id", "VARCHAR(128)"),
        ("email_notification_logs", "notification_type", "VARCHAR(64)"),
        ("email_notification_logs", "updated_at", "DATETIME")
    ]
    try:
        try:
            from backend.app.db.models import AppointmentDocumentShare
        except ImportError:
            from app.db.models import AppointmentDocumentShare
        AppointmentDocumentShare.__table__.create(bind=eng, checkfirst=True)
    except Exception as exc:
        logger.warning("[SQLite] Could not ensure appointment_document_shares table: %s", exc)
    existing_cols_cache: Dict[str, set] = {}
    with eng.connect() as conn:
        for table, col, col_type in new_cols:
            if table not in existing_cols_cache:
                try:
                    if str(eng.url).startswith("sqlite"):
                        rows = conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
                        existing_cols_cache[table] = {r[1] for r in rows}
                    else:
                        from sqlalchemy import inspect as sa_inspect
                        existing_cols_cache[table] = {c["name"] for c in sa_inspect(eng).get_columns(table)}
                except Exception:
                    existing_cols_cache[table] = set()

            if col in existing_cols_cache.get(table, set()):
                continue

            def _alter():
                try:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col} {col_type}"))
                    conn.commit()
                    existing_cols_cache.setdefault(table, set()).add(col)
                except Exception as exc:
                    conn.rollback()
                    if is_sqlite_locked_error(exc):
                        raise
            try:
                run_sqlite_write_with_retry(_alter, max_attempts=4, base_delay=0.05)
            except Exception as exc:
                if is_sqlite_locked_error(exc):
                    logger.warning("[SQLite] Migration skipped due to persistent lock on %s.%s: %s", table, col, exc)

def get_db():
    """FastAPI Dependency for database session management."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
