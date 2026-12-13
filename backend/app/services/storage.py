import os
import re
import uuid
import hashlib
from pathlib import Path
from typing import Optional, Tuple
from fastapi import HTTPException

try:
    from backend.app.config import BASE_DIR, settings
except ImportError:
    from app.config import BASE_DIR, settings

# Recognized magic bytes signatures for medical and standard document formats
MAGIC_SIGNATURES = {
    # PDF: starts with %PDF-
    b"%PDF": "application/pdf",
    # JPEG: starts with \xFF\xD8\xFF
    b"\xFF\xD8\xFF": "image/jpeg",
    # PNG: starts with \x89PNG\r\n\x1a\n
    b"\x89PNG": "image/png",
    # WEBP: RIFF....WEBP
    b"RIFF": "image/webp",
    # TIFF: II*\x00 (little endian) or MM\x00* (big endian)
    b"II*\x00": "image/tiff",
    b"MM\x00*": "image/tiff",
    # BMP: starts with BM
    b"BM": "image/bmp",
    # ZIP / DOCX / XLSX (PKzip format)
    b"PK\x03\x04": "application/zip",
    # Legacy Word / Excel / RTF
    b"\xD0\xCF\x11\xE0\xA1\xB1\x1A\xE1": "application/msword",
    b"{\\rtf": "application/rtf",
    # DICOM: prefix at offset 128 is "DICM"
}

# Executable / dangerous signatures to strictly reject
FORBIDDEN_SIGNATURES = [
    b"MZ",       # DOS / PE executable (.exe, .dll)
    b"\x7FELF",  # Linux ELF executable
    b"#!",       # Shell script
    b"<?php",    # PHP script
    b"<script",  # HTML / JS script injection
]

FORBIDDEN_EXTENSIONS = {
    ".exe", ".bat", ".cmd", ".sh", ".vbs", ".dll", ".so", ".bin", ".com",
    ".msi", ".jar", ".py", ".php", ".js", ".html", ".htm", ".ps1"
}


class StorageService:
    @staticmethod
    def sanitize_filename(filename: str) -> str:
        """Strip dangerous characters and directory traversal elements."""
        base = Path(filename).name
        # Allow alphanumeric, hyphens, underscores, dots, spaces
        cleaned = re.sub(r"[^\w\s\.-]", "_", base).strip()
        return cleaned or "document"

    @staticmethod
    def validate_file_security(file_bytes: bytes, original_filename: str) -> str:
        """
        Verify file size, extension, forbidden signatures, and MIME signature.
        Never trust file extension alone.
        """
        if not file_bytes:
            raise HTTPException(status_code=400, detail="The uploaded file is empty.")

        if len(file_bytes) > settings.MAX_FILE_SIZE_BYTES:
            max_mb = settings.MAX_FILE_SIZE_BYTES // (1024 * 1024)
            raise HTTPException(
                status_code=413,
                detail=f"File exceeds maximum allowable size of {max_mb} MB."
            )

        ext = Path(original_filename).suffix.lower()
        if ext in FORBIDDEN_EXTENSIONS:
            raise HTTPException(status_code=400, detail="Executable and script file uploads are forbidden.")

        if ext not in settings.ALLOWED_EXTENSIONS:
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported format '{ext}'. Allowed: {', '.join(sorted(settings.ALLOWED_EXTENSIONS))}"
            )

        # Check for forbidden executable signatures
        for forbidden in FORBIDDEN_SIGNATURES:
            if file_bytes.startswith(forbidden):
                raise HTTPException(status_code=400, detail="Security violation: Executable payload detected.")

        # Check DICOM: DICOM files usually have a 128-byte preamble followed by 'DICM'
        if ext in {".dcm", ".dicom"} or (len(file_bytes) > 132 and file_bytes[128:132] == b"DICM"):
            return "application/dicom"

        # Check known signatures
        matched_mime = None
        for sig, mime in MAGIC_SIGNATURES.items():
            if file_bytes.startswith(sig):
                if mime == "image/webp" and b"WEBP" not in file_bytes[:16]:
                    continue
                matched_mime = mime
                break

        # Tolerate PDFs with leading whitespace/BOM before %PDF- header (common in clinical exports)
        if not matched_mime and ext == ".pdf" and b"%PDF-" in file_bytes[:1024]:
            matched_mime = "application/pdf"

        # Plain text and CSV fallback
        if not matched_mime:
            if ext in {".txt", ".csv"}:
                try:
                    file_bytes[:1024].decode("utf-8")
                    return "text/plain" if ext == ".txt" else "text/csv"
                except UnicodeDecodeError:
                    raise HTTPException(status_code=400, detail="Invalid character encoding for text file.")
            else:
                # If extension is docx/xlsx, PK signature is verified
                if ext in {".docx", ".xlsx"} and file_bytes.startswith(b"PK\x03\x04"):
                    return "application/vnd.openxmlformats-officedocument"
                raise HTTPException(status_code=400, detail="File content does not match its stated signature.")

        return matched_mime

    @staticmethod
    def sanitize_patient_folder(patient_id: str) -> str:
        """Sanitize patient_id into a flat directory name without traversal characters."""
        cleaned = re.sub(r"[^A-Za-z0-9_-]", "_", (patient_id or "").strip())
        if not cleaned or cleaned in {".", ".."}:
            raise HTTPException(status_code=400, detail="Invalid patient storage identifier.")
        return cleaned

    @classmethod
    def get_allowed_roots(cls) -> Tuple[Path, ...]:
        roots = [
            Path(settings.STORAGE_DIR).resolve(),
            (BASE_DIR / "storage" / "documents").resolve(),
            (BASE_DIR / "storage" / "medical_documents").resolve(),
            (BASE_DIR / "uploads").resolve(),
        ]
        deduped = []
        for r in roots:
            if r not in deduped:
                deduped.append(r)
        return tuple(deduped)

    @classmethod
    def resolve_existing_file(cls, storage_path: str, patient_id: Optional[str] = None) -> Optional[Path]:
        """Resolves an authorized storage file safely across configured persistent roots."""
        raw = (storage_path or "").strip()
        if not raw or ".." in Path(raw).parts:
            return None
        try:
            candidate = Path(raw).resolve()
        except Exception:
            return None

        allowed_roots = cls.get_allowed_roots()
        if any(root in candidate.parents for root in allowed_roots):
            if candidate.exists() and candidate.is_file():
                return candidate

        # Handle moved root directory (e.g., repository relocated or mounted onto /var/data)
        parts_lower = [part.lower() for part in Path(raw).parts]
        has_doc_root_marker = "documents" in parts_lower or "uploads" in parts_lower
        if has_doc_root_marker:
            active_root = Path(settings.STORAGE_DIR).resolve()
            folder_candidates = []
            if patient_id:
                folder_candidates.append(cls.sanitize_patient_folder(patient_id))
            parent_name = Path(raw).parent.name
            if parent_name and parent_name not in {".", ".."}:
                folder_candidates.append(re.sub(r"[^A-Za-z0-9_-]", "_", parent_name))
            fname = Path(raw).name
            for folder in folder_candidates:
                rel_target = (active_root / folder / fname).resolve()
                if active_root in rel_target.parents and rel_target.exists() and rel_target.is_file():
                    return rel_target
        return None

    @classmethod
    def save_document(cls, file_bytes: bytes, original_filename: str, patient_id: str) -> Tuple[str, str, str, str]:
        """
        Securely save document to private persistent storage and verify physical write before returning.
        Returns: (doc_id, storage_path, mime_type, file_hash)
        """
        mime_type = cls.validate_file_security(file_bytes, original_filename)
        sanitized_name = cls.sanitize_filename(original_filename)
        safe_patient_dir = cls.sanitize_patient_folder(patient_id)

        doc_id = f"doc_{uuid.uuid4().hex[:16]}"
        file_hash = hashlib.sha256(file_bytes).hexdigest()

        # Partition directory by patient to prevent cross-contamination and ensure isolated traversal
        base_storage = Path(settings.STORAGE_DIR).resolve()
        patient_storage_dir = (base_storage / safe_patient_dir).resolve()
        if base_storage not in patient_storage_dir.parents and patient_storage_dir != base_storage:
            raise HTTPException(status_code=403, detail="Invalid patient storage target.")
        patient_storage_dir.mkdir(parents=True, exist_ok=True)

        ext = Path(sanitized_name).suffix.lower()
        storage_filename = f"{doc_id}{ext}"
        target_path = (patient_storage_dir / storage_filename).resolve()

        with open(target_path, "wb") as f:
            f.write(file_bytes)
            f.flush()
            os.fsync(f.fileno())

        if not target_path.is_file() or target_path.stat().st_size != len(file_bytes):
            raise HTTPException(status_code=500, detail="Failed to persist uploaded document to disk storage.")

        return doc_id, str(target_path), mime_type, file_hash

    @classmethod
    def read_document_bytes(cls, storage_path: str, patient_id: str) -> bytes:
        """Securely read document verifying patient boundary."""
        raw = (storage_path or "").strip()
        if not raw or ".." in Path(raw).parts:
            raise HTTPException(status_code=403, detail="Access denied: invalid storage path.")

        resolved = cls.resolve_existing_file(raw, patient_id=patient_id)
        if not resolved:
            path = Path(raw).resolve()
            if not any(root in path.parents for root in cls.get_allowed_roots()):
                raise HTTPException(status_code=403, detail="Access denied: invalid storage path.")
            raise HTTPException(status_code=404, detail="Requested medical document file not found.")

        expected_folder = cls.sanitize_patient_folder(patient_id)
        if resolved.parent.name != expected_folder:
            raise HTTPException(status_code=403, detail="Access denied: patient boundary violation.")

        with open(resolved, "rb") as f:
            return f.read()

    @classmethod
    def save_uploaded_file(cls, file_bytes: bytes, original_filename: str, patient_id: str) -> dict:
        """Convenience method returning dictionary of stored file metadata."""
        doc_id, storage_path, mime_type, file_hash = cls.save_document(file_bytes, original_filename, patient_id)
        return {
            "document_id": doc_id,
            "stored_path": storage_path,
            "mime_type": mime_type,
            "file_hash": file_hash,
            "file_size_bytes": len(file_bytes)
        }

    @classmethod
    def delete_file(cls, storage_path: str, patient_id: Optional[str] = None) -> bool:
        """Convenience delete method safely deleting authorized file path if it exists."""
        try:
            target = cls.resolve_existing_file(storage_path, patient_id=patient_id)
            if target and target.exists() and target.is_file():
                target.unlink()
                return True
        except Exception:
            pass
        return False

    @classmethod
    def delete_document_file(cls, storage_path: str, patient_id: str) -> bool:
        """Securely remove document from private disk storage with strict patient boundary check."""
        try:
            target = cls.resolve_existing_file(storage_path, patient_id=patient_id)
            expected_folder = cls.sanitize_patient_folder(patient_id)
            if target and target.parent.name == expected_folder and target.exists():
                target.unlink()
                return True
        except Exception:
            pass
        return False
