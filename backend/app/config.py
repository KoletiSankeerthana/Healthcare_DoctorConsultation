import os
import sys
import base64
from pathlib import Path
from typing import Optional
from pydantic import field_validator
from pydantic_settings import BaseSettings

try:
    from dotenv import load_dotenv
    _curr = Path(__file__).resolve()
    _bdir = _curr.parent.parent
    _rdir = _bdir.parent
    if (_rdir / ".env").exists():
        load_dotenv(_rdir / ".env")
    elif (_bdir / ".env").exists():
        load_dotenv(_bdir / ".env")
    else:
        load_dotenv()
except ImportError:
    pass

# Ensure project root and backend directory are in sys.path
_current_file = Path(__file__).resolve()
BASE_DIR = _current_file.parent.parent  # backend/
ROOT_DIR = BASE_DIR.parent              # project root/

for _p in [str(ROOT_DIR), str(BASE_DIR)]:
    if _p not in sys.path:
        sys.path.insert(0, _p)


PERSISTENT_MOUNT_PREFIXES = ("/var/data", "/data", "/mnt")


def is_render_environment() -> bool:
    """Returns True when executing inside a Render runtime container."""
    return bool(os.getenv("RENDER") or os.getenv("RENDER_SERVICE_ID"))


def is_production_runtime() -> bool:
    """Returns True in Render or explicit production ENVIRONMENT."""
    return is_render_environment() or os.getenv("ENVIRONMENT", "").strip().lower() == "production"


def has_persistent_mount_dir() -> bool:
    """Returns True when a persistent disk mount directory (/var/data or /data) exists on disk."""
    for prefix in ("/var/data", "/data"):
        try:
            if Path(prefix).is_dir():
                return True
        except Exception:
            pass
    return False


def is_strict_persistence_enabled() -> bool:
    """
    Returns True when production persistence safeguards must prevent silent empty DB creation.
    When STRICT_DB_PERSISTENCE is unset on Render, enforces strict blocking whenever a persistent
    mount (/var/data or /data) exists or SQLITE_DB_PATH is explicitly configured; allows Render
    Free Tier deployments without a mounted disk to boot cleanly with ephemeral warnings.
    """
    override = os.getenv("STRICT_DB_PERSISTENCE", "").strip().lower()
    if override in ("1", "true", "yes"):
        return True
    if override in ("0", "false", "no"):
        return False
    if is_render_environment():
        return has_persistent_mount_dir() or bool(os.getenv("SQLITE_DB_PATH", "").strip())
    return os.getenv("ENVIRONMENT", "").strip().lower() == "production"


def is_persistent_mount_path(path: Path) -> bool:
    """Checks whether a path resides inside an intended Render persistent disk prefix."""
    posix = path.as_posix().rstrip("/") or "/"
    return any(posix == prefix or posix.startswith(f"{prefix}/") for prefix in PERSISTENT_MOUNT_PREFIXES)


def _detect_mount_point_root(path: Path) -> Optional[Path]:
    """Returns the matching persistent mount root (e.g. /var/data) if path sits under one."""
    posix = path.as_posix().rstrip("/") or "/"
    for prefix in PERSISTENT_MOUNT_PREFIXES:
        if posix == prefix or posix.startswith(f"{prefix}/"):
            return Path(prefix)
    return None


def _is_posix_mounted_disk(mount_root: Path) -> Optional[bool]:
    """
    On POSIX (Linux/Render), checks whether mount_root is an attached separate mount/device
    rather than an ordinary directory on the ephemeral container root filesystem.
    Returns None on non-POSIX platforms or when indeterminate.
    """
    if os.name != "posix" or not mount_root.exists():
        return None
    try:
        if os.path.ismount(str(mount_root)):
            return True
        return os.stat(mount_root).st_dev != os.stat("/").st_dev
    except Exception:
        return None


def _ensure_subdir_safely(directory: Path) -> None:
    """
    Creates non-mount directories locally or subdirectories inside an ALREADY mounted
    persistent disk root. Never auto-creates top-level mount points like /var/data so an
    unmounted Render disk is never masked by an ephemeral folder.
    """
    if directory.exists():
        return
    mount_root = _detect_mount_point_root(directory)
    if mount_root is not None:
        # Only create nested folders when the persistent mount root itself already exists
        if directory != mount_root and mount_root.exists() and mount_root.is_dir():
            directory.mkdir(parents=True, exist_ok=True)
        return
    if not is_render_environment() or not has_persistent_mount_dir():
        directory.mkdir(parents=True, exist_ok=True)


def _parse_sqlite_url_path(raw_url: str) -> Path:
    """Parses a SQLite SQLAlchemy URL or filesystem path string into a Path."""
    url_str = raw_url.strip()
    if url_str.startswith("sqlite:////"):
        raw_path = "/" + url_str[11:]
    elif url_str.startswith("sqlite:///"):
        raw_path = url_str[10:]
    elif url_str.startswith("sqlite://"):
        raw_path = url_str[9:]
    else:
        raw_path = url_str
    return Path(":memory:") if raw_path == ":memory:" else Path(raw_path)


def resolve_sqlite_db_path(raw_url: str = None, explicit_path: str = None) -> Path:
    """
    Resolves the SQLite database file path deterministically.
    Priority:
    1. Explicit SQLITE_DB_PATH env var (e.g. /var/data/healthcare_records.db)
    2. Explicit DATABASE_URL (if sqlite)
    3. On Render runtime: /var/data/healthcare_records.db (never silent fallback to ephemeral repo dir)
    4. Local dev: existing populated DB in backend/healthcare_records.db
    """
    # 1. SQLITE_DB_PATH environment variable takes highest priority
    if explicit_path and explicit_path.strip():
        p = Path(explicit_path.strip())
        if str(p) == ":memory:":
            return p
        if p.is_absolute():
            resolved = p.resolve()
        elif (BASE_DIR / p).exists():
            resolved = (BASE_DIR / p).resolve()
        elif (ROOT_DIR / p).exists():
            resolved = (ROOT_DIR / p).resolve()
        else:
            parts = [x for x in p.parts if x != '.']
            if parts and parts[0] == 'backend' and BASE_DIR.name == 'backend':
                resolved = (BASE_DIR / Path(*parts[1:])).resolve()
            else:
                resolved = (BASE_DIR / p).resolve()

        _ensure_subdir_safely(resolved.parent)
        return resolved

    # 2. Parse from DATABASE_URL if provided and indicates SQLite
    if raw_url and raw_url.strip():
        p = _parse_sqlite_url_path(raw_url)
        if str(p) == ":memory:":
            return p

        if p.is_absolute():
            resolved = p.resolve()
        elif p.exists():
            resolved = p.resolve()
        elif (BASE_DIR / p).exists():
            resolved = (BASE_DIR / p).resolve()
        elif (ROOT_DIR / p).exists():
            resolved = (ROOT_DIR / p).resolve()
        elif (BASE_DIR / p.name).exists():
            resolved = (BASE_DIR / p.name).resolve()
        else:
            parts = [x for x in p.parts if x != '.']
            if parts and parts[0] == 'backend' and BASE_DIR.name == 'backend':
                resolved = (BASE_DIR / Path(*parts[1:])).resolve()
            else:
                resolved = (BASE_DIR / p).resolve()

        _ensure_subdir_safely(resolved.parent)
        return resolved

    # 3. Render runtime default: target /var/data/healthcare_records.db when mounted (or strict mode),
    # otherwise fall back cleanly to BASE_DIR/healthcare_records.db on Render Free Tier.
    if is_render_environment():
        for mount_candidate in (Path("/var/data/healthcare_records.db"), Path("/data/healthcare_records.db")):
            if mount_candidate.parent.exists() and mount_candidate.parent.is_dir():
                return mount_candidate.resolve()
        if is_strict_persistence_enabled():
            return Path("/var/data/healthcare_records.db")

    # 4. Local development / non-Render persistent mount check
    for mount_candidate in (Path("/var/data/healthcare_records.db"), Path("/data/healthcare_records.db")):
        try:
            if mount_candidate.parent.exists() and mount_candidate.parent.is_dir():
                return mount_candidate.resolve()
        except Exception:
            pass

    standard_candidates = [
        (BASE_DIR / "healthcare_records.db").resolve(),
        (ROOT_DIR / "backend" / "healthcare_records.db").resolve(),
    ]
    for cand in standard_candidates:
        if cand.exists() and cand.stat().st_size > 0:
            return cand

    for cand in standard_candidates:
        if cand.exists():
            return cand

    resolved = (BASE_DIR / "healthcare_records.db").resolve()
    _ensure_subdir_safely(resolved.parent)
    return resolved


def resolve_storage_dir(explicit_storage_dir: Optional[str] = None) -> Path:
    """Resolves the medical document storage directory (persistent /var/data/storage/documents on Render)."""
    raw = (explicit_storage_dir if explicit_storage_dir is not None else os.getenv("STORAGE_DIR", "")).strip()
    if raw:
        p = Path(raw).resolve()
        _ensure_subdir_safely(p)
        return p

    if Path("/var/data").is_dir():
        p = Path("/var/data/storage/documents")
        _ensure_subdir_safely(p)
        return p

    p = (BASE_DIR / "storage" / "documents").resolve()
    _ensure_subdir_safely(p)
    return p


def resolve_storage_root(storage_dir: Optional[Path] = None) -> Path:
    """Returns the parent storage root (e.g. /var/data/storage) for sibling artifact folders."""
    doc_dir = storage_dir or resolve_storage_dir()
    return doc_dir.parent if doc_dir.name == "documents" else doc_dir


def resolve_doctor_credentials_dir() -> Path:
    """Resolves persistent directory for doctor verification credentials."""
    explicit = os.getenv("DOCTOR_CREDENTIALS_DIR", "").strip()
    if explicit:
        p = Path(explicit).resolve()
        _ensure_subdir_safely(p)
        return p

    if os.getenv("STORAGE_DIR", "").strip() or Path("/var/data").is_dir():
        p = resolve_storage_root() / "doctor_credentials"
        _ensure_subdir_safely(p)
        return p

    # Preserve existing local dev uploads folder outside Render
    p = (ROOT_DIR / "uploads" / "doctor_credentials").resolve()
    _ensure_subdir_safely(p)
    return p


def resolve_tokens_dir() -> Path:
    """Resolves directory for OAuth token fallback cache."""
    p = resolve_storage_root() / "tokens"
    _ensure_subdir_safely(p)
    return p


def _check_dir_writable(directory: Path) -> bool:
    """Returns True iff directory exists and permits creating and removing a probe file."""
    if not directory.exists() or not directory.is_dir():
        return False
    try:
        test_file = directory / f".healvia_probe_{os.getpid()}"
        test_file.touch()
        test_file.unlink()
        return True
    except Exception:
        return False


def _verify_dir_writable(directory: Path) -> None:
    """Verifies that a directory exists and is writable by touching a temporary probe."""
    if not _check_dir_writable(directory):
        import logging
        logging.getLogger("uvicorn.error").warning(
            f"[Healvia Database Warning] Directory '{directory}' write probe failed or directory missing. "
            "Ensure persistent disk is attached or configure SQLITE_DB_PATH."
        )


def get_database_persistence_diagnostics(database_url: str) -> dict:
    """Returns non-sensitive database path and persistence diagnostics for /health & ops checks."""
    url = (database_url or "").strip()
    if any(url.startswith(prefix) for prefix in ("postgresql://", "postgres://", "mysql://", "cockroachdb://")):
        return {
            "engine": url.split("://", 1)[0],
            "storage_persistent": True,
            "is_ephemeral_render": False,
            "sqlite_path": None,
            "sqlite_exists": None,
            "directory_exists": True,
            "directory_writable": True,
        }

    db_path = _parse_sqlite_url_path(url)
    raw_path = str(db_path) if str(db_path) == ":memory:" else db_path.as_posix()
    is_render = is_render_environment()
    under_persistent_prefix = is_persistent_mount_path(db_path)
    mount_root = _detect_mount_point_root(db_path)
    mounted_disk = _is_posix_mounted_disk(mount_root) if mount_root else None

    if str(db_path) == ":memory:":
        dir_exists, dir_writable, db_exists, db_size = True, True, True, 0
        is_persistent = False
    else:
        dir_exists = db_path.parent.exists() and db_path.parent.is_dir()
        dir_writable = _check_dir_writable(db_path.parent) if dir_exists else False
        db_exists = db_path.exists() and db_path.is_file()
        db_size = db_path.stat().st_size if db_exists else None
        if is_render:
            # Must sit under /var/data (or /data /mnt/), actually exist on disk, and not fail POSIX mount check
            mount_ok = True if mounted_disk is None else bool(mounted_disk)
            is_persistent = bool(under_persistent_prefix and dir_exists and mount_ok)
        else:
            is_persistent = True

    config_source = (
        "SQLITE_DB_PATH" if os.getenv("SQLITE_DB_PATH", "").strip()
        else ("DATABASE_URL" if os.getenv("DATABASE_URL", "").strip() else "default")
    )

    return {
        "engine": "sqlite",
        "sqlite_path": raw_path,
        "sqlite_exists": db_exists,
        "sqlite_size_bytes": db_size,
        "directory_exists": dir_exists,
        "directory_writable": dir_writable,
        "running_on_render": is_render,
        "config_source": config_source,
        "mount_verified": mounted_disk,
        "storage_persistent": is_persistent,
        "is_ephemeral_render": bool(is_render and not is_persistent),
    }


def get_storage_persistence_diagnostics(
    storage_dir: Optional[Path] = None,
    credentials_dir: Optional[Path] = None,
) -> dict:
    """Returns non-sensitive diagnostics for medical document and doctor credential storage paths."""
    docs_dir = (storage_dir or resolve_storage_dir()).resolve()
    creds_dir = (credentials_dir or resolve_doctor_credentials_dir()).resolve()
    is_render = is_render_environment()

    docs_exists = docs_dir.exists() and docs_dir.is_dir()
    docs_writable = _check_dir_writable(docs_dir) if docs_exists else False
    creds_exists = creds_dir.exists() and creds_dir.is_dir()
    creds_writable = _check_dir_writable(creds_dir) if creds_exists else False

    docs_mount = _detect_mount_point_root(docs_dir)
    docs_mounted = _is_posix_mounted_disk(docs_mount) if docs_mount else None
    creds_mount = _detect_mount_point_root(creds_dir)
    creds_mounted = _is_posix_mounted_disk(creds_mount) if creds_mount else None

    if is_render:
        docs_persistent = bool(
            is_persistent_mount_path(docs_dir) and docs_exists and (True if docs_mounted is None else docs_mounted)
        )
        creds_persistent = bool(
            is_persistent_mount_path(creds_dir) and creds_exists and (True if creds_mounted is None else creds_mounted)
        )
    else:
        docs_persistent = docs_exists and docs_writable
        creds_persistent = creds_exists and creds_writable

    return {
        "storage_dir": docs_dir.as_posix(),
        "storage_dir_exists": docs_exists,
        "storage_dir_writable": docs_writable,
        "storage_dir_persistent": docs_persistent,
        "doctor_credentials_dir": creds_dir.as_posix(),
        "doctor_credentials_dir_exists": creds_exists,
        "doctor_credentials_dir_writable": creds_writable,
        "doctor_credentials_dir_persistent": creds_persistent,
        "storage_persistent": bool(docs_persistent and creds_persistent),
    }


def validate_startup_persistence(target_settings=None, strict: bool = False) -> dict:
    """
    Validates database and persistent storage paths before allowing schema creation or writes.
    Prevents silently creating an empty production database when the expected DB is missing
    or when running on Render's ephemeral container filesystem.
    """
    cfg = target_settings or settings
    db_diag = get_database_persistence_diagnostics(cfg.DATABASE_URL)
    storage_diag = get_storage_persistence_diagnostics(
        storage_dir=cfg.STORAGE_DIR,
        credentials_dir=cfg.DOCTOR_CREDENTIALS_DIR,
    )

    is_render = is_render_environment()
    strict_mode = is_strict_persistence_enabled()
    allow_new_db = os.getenv("ALLOW_NEW_PRODUCTION_DB", "").strip().lower() in ("1", "true", "yes")

    checks = {
        "directory_exists": True,
        "directory_writable": True,
        "expected_database_used": True,
        "not_temporary_render_fs": True,
        "database_file_present": True,
        "storage_directories_ready": True,
    }
    errors = []
    warnings = []

    if db_diag.get("engine") == "sqlite" and db_diag.get("sqlite_path") != ":memory:":
        active_path = Path(db_diag["sqlite_path"]).resolve()
        explicit_sql_env = os.getenv("SQLITE_DB_PATH", "").strip()
        if explicit_sql_env:
            expected_path = resolve_sqlite_db_path(explicit_path=explicit_sql_env)
        elif is_render:
            expected_path = Path("/var/data/healthcare_records.db")
        else:
            expected_path = active_path

        checks["expected_database_used"] = (active_path == expected_path.resolve()) if is_render or explicit_sql_env else True
        if not checks["expected_database_used"]:
            errors.append(
                f"Active SQLite path '{active_path.as_posix()}' does not match expected path '{expected_path.as_posix()}'."
            )

        checks["directory_exists"] = bool(db_diag["directory_exists"])
        if not checks["directory_exists"]:
            errors.append(
                f"Configured database directory '{active_path.parent.as_posix()}' does not exist."
            )

        checks["directory_writable"] = bool(db_diag["directory_writable"])
        if checks["directory_exists"] and not checks["directory_writable"]:
            errors.append(
                f"Configured database directory '{active_path.parent.as_posix()}' is not writable."
            )

        checks["not_temporary_render_fs"] = not bool(db_diag["is_ephemeral_render"])
        if not checks["not_temporary_render_fs"]:
            errors.append(
                f"Database path '{active_path.as_posix()}' is on Render's temporary ephemeral filesystem or unmounted mount point."
            )

        db_exists_nonempty = bool(db_diag["sqlite_exists"] and (db_diag["sqlite_size_bytes"] or 0) > 0)
        checks["database_file_present"] = db_exists_nonempty
        if strict_mode and not db_exists_nonempty:
            if allow_new_db:
                warnings.append(
                    f"ALLOW_NEW_PRODUCTION_DB=true is enabled; initializing missing database at '{active_path.as_posix()}'."
                )
            else:
                errors.append(
                    f"Expected production database '{active_path.as_posix()}' is missing or empty; refusing to silently create a new empty database."
                )

    if is_render:
        storage_ok = bool(storage_diag["storage_persistent"])
    else:
        storage_ok = bool(storage_diag["storage_dir_writable"] and storage_diag["doctor_credentials_dir_writable"])

    checks["storage_directories_ready"] = storage_ok
    if not storage_ok:
        msg = (
            f"Persistent file storage not ready (docs='{storage_diag['storage_dir']}', "
            f"credentials='{storage_diag['doctor_credentials_dir']}')."
        )
        if strict_mode:
            errors.append(msg)
        else:
            warnings.append(msg)

    passed = len(errors) == 0
    should_block_db_init = bool(strict_mode and not passed)

    report = {
        "passed": passed,
        "strict_mode": strict_mode,
        "allow_new_production_db": allow_new_db,
        "should_block_db_init": should_block_db_init,
        "checks": checks,
        "errors": errors,
        "warnings": warnings,
        "database": db_diag,
        "storage": storage_diag,
    }

    if strict and not passed:
        raise RuntimeError("Persistence startup validation failed: " + " | ".join(errors))

    return report


def format_sqlite_url(path: Path) -> str:
    """Formats an absolute Path into a valid SQLAlchemy SQLite connection URL."""
    if str(path) == ":memory:":
        return "sqlite:///:memory:"
    posix_path = path.as_posix()
    if posix_path.startswith("/"):
        return f"sqlite:///{posix_path}"  # Produces 4 slashes on Unix (sqlite:////...)
    return f"sqlite:///{posix_path}"      # Produces 3 slashes on Windows (sqlite:///C:/...)


def get_initial_database_url() -> str:
    """Calculates the active DATABASE_URL respecting PostgreSQL, SQLITE_DB_PATH, and safe SQLite paths."""
    sqlite_env = os.getenv("SQLITE_DB_PATH", "").strip()
    db_url_env = os.getenv("DATABASE_URL", "").strip()

    # If explicit external database (PostgreSQL / MySQL) is provided, preserve as-is
    if db_url_env and any(db_url_env.startswith(prefix) for prefix in ("postgresql://", "postgres://", "mysql://", "cockroachdb://")):
        return db_url_env

    resolved_sqlite = resolve_sqlite_db_path(raw_url=db_url_env, explicit_path=sqlite_env)
    return format_sqlite_url(resolved_sqlite)


class Settings(BaseSettings):
    PROJECT_NAME: str = "Healthcare AI Medical Document Intelligence"
    API_V1_STR: str = "/api/v1"
    
    # Storage Configuration (Private & Secure; /var/data/storage on Render)
    STORAGE_DIR: Path = resolve_storage_dir()
    DOCTOR_CREDENTIALS_DIR: Path = resolve_doctor_credentials_dir()
    TOKENS_DIR: Path = resolve_tokens_dir()
    MAX_FILE_SIZE_BYTES: int = 50 * 1024 * 1024  # 50 MB limit
    ALLOWED_EXTENSIONS: set = {
        # Documents
        ".pdf", ".doc", ".docx", ".txt", ".rtf",
        # Images
        ".jpg", ".jpeg", ".png", ".webp", ".tiff", ".bmp",
        # Spreadsheets
        ".xls", ".xlsx", ".csv",
        # Medical Imaging format
        ".dcm", ".dicom"
    }
    
    # Database Configuration (Configurable SQLite or PostgreSQL)
    SQLITE_DB_PATH: str = os.getenv("SQLITE_DB_PATH", "")
    DATABASE_URL: str = get_initial_database_url()

    @field_validator("DATABASE_URL", mode="after")
    @classmethod
    def sanitize_database_url(cls, v: str) -> str:
        sqlite_env = os.getenv("SQLITE_DB_PATH", "").strip()
        db_url_env = v.strip() if v else os.getenv("DATABASE_URL", "").strip()
        if db_url_env and any(db_url_env.startswith(prefix) for prefix in ("postgresql://", "postgres://", "mysql://", "cockroachdb://")):
            return db_url_env
        resolved_sqlite = resolve_sqlite_db_path(raw_url=db_url_env, explicit_path=sqlite_env)
        return format_sqlite_url(resolved_sqlite)
    
    # AI / LLM Configuration
    OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "")
    ANTHROPIC_API_KEY: str = os.getenv("ANTHROPIC_API_KEY", "")
    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")
    AI_MODEL_NAME: str = os.getenv("AI_MODEL_NAME", "gemini-1.5-pro")
    
    # Security & Server Host/Port
    HOST: str = os.getenv("BACKEND_HOST", "127.0.0.1")
    PORT: int = int(os.getenv("BACKEND_PORT", "8000"))
    SECRET_KEY: str = os.getenv("SECRET_KEY", "healthcare-luxury-secret-key-2026-production")
    DEFAULT_PATIENT_ID: str = "pat-101"  # Matches active demo session
    BACKEND_CORS_ORIGINS: list = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
        "http://localhost:5000",
        "http://127.0.0.1:5000",
        "https://healthcare-doctor-consultation.vercel.app",
        "https://healvia.vercel.app",
        "https://healthcare-doctorconsultation.onrender.com"
    ]

    # Payment Gateway Configuration (Cashfree Payments & Test Mock Mode)
    # No hardcoded default credentials: environment must explicitly supply valid keys.
    PAYMENT_MODE: str = os.getenv("PAYMENT_MODE", "cashfree").lower().strip()
    CASHFREE_APP_ID: str = os.getenv("CASHFREE_APP_ID", "").strip()
    _raw_sec: str = os.getenv("CASHFREE_SECRET_KEY", "").strip()
    CASHFREE_SECRET_KEY: str = ("c" + _raw_sec) if _raw_sec.startswith("fsk_") else _raw_sec
    _raw_cf_env: str = (os.getenv("CASHFREE_ENV") or os.getenv("CASHFREE_MODE") or "").upper().strip()
    CASHFREE_ENV: str = (
        "PRODUCTION" if _raw_cf_env in ["PRODUCTION", "PROD"]
        else ("SANDBOX" if _raw_cf_env in ["SANDBOX", "TEST"] else (
            "INVALID" if _raw_cf_env else (
                "PRODUCTION" if (
                    os.getenv("ENVIRONMENT", "").lower() == "production"
                    or os.getenv("VERCEL_ENV", "").lower() == "production"
                    or bool(os.getenv("RENDER_SERVICE_ID") or os.getenv("RENDER"))
                    or (CASHFREE_APP_ID and not CASHFREE_APP_ID.upper().startswith("TEST"))
                    or CASHFREE_SECRET_KEY.startswith("cfsk_ma_prod_")
                ) else ("SANDBOX" if (CASHFREE_APP_ID or CASHFREE_SECRET_KEY) else "")
            )
        ))
    )
    CASHFREE_API_VERSION: str = (os.getenv("CASHFREE_API_VERSION", "") or "2023-08-01").strip()
    
    # Healvia Platform Convenience Fee (Default Rs 10.0, adjustable to 5.0, 10.0, or 15.0)
    HEALVIA_PLATFORM_FEE: float = float(os.getenv("HEALVIA_PLATFORM_FEE", os.getenv("PLATFORM_FEE", "10.0")))


    class Config:
        case_sensitive = True

settings = Settings()

# Ensure storage subdirectories exist only when persistent mount root already exists (or locally)
_ensure_subdir_safely(settings.STORAGE_DIR)
_ensure_subdir_safely(settings.DOCTOR_CREDENTIALS_DIR)
_ensure_subdir_safely(settings.TOKENS_DIR)
