"""
Production Multi-Role Authentication & Session Management Service for MediVerse
Roles: Patient, Doctor, Admin
Secure Bcrypt password hashing, session tokens, and server-side role resolution.
"""

import os
import sys
import re
import json
import uuid
import secrets
import bcrypt
from datetime import datetime, timedelta
from typing import Dict, Any, Optional, Tuple
from sqlalchemy import func

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

try:
    from backend.app.db.database import SessionLocal
    from backend.app.db.models import (
        User,
        PatientProfile,
        DoctorProfile,
        DoctorVerificationApplication,
        DoctorAvailability,
        UserSession,
        PasswordResetToken
    )
except ImportError:
    from app.db.database import SessionLocal
    from app.db.models import (
        User,
        PatientProfile,
        DoctorProfile,
        DoctorVerificationApplication,
        DoctorAvailability,
        UserSession,
        PasswordResetToken
    )

SESSION_DURATION_DAYS = 7
RESET_TOKEN_DURATION_HOURS = 2


def hash_password(password: str) -> str:
    """Securely hash password using bcrypt with salt."""
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(password: str, hashed: str) -> bool:
    """Verify plaintext password against bcrypt hash."""
    try:
        return bcrypt.checkpw(password.encode("utf-8"), hashed.encode("utf-8"))
    except Exception:
        return False


def validate_password_strength(password: str) -> Tuple[bool, Optional[str]]:
    """Enforces minimum 8 characters."""
    if not password or len(password) < 8:
        return False, "Password must be at least 8 characters in length."
    return True, None


def normalize_email(email: str) -> str:
    return email.strip().lower()


def normalize_phone(phone: Optional[str]) -> Optional[str]:
    if not phone:
        return None
    cleaned = re.sub(r"[^\d+]", "", phone.strip())
    return cleaned if len(cleaned) >= 10 else phone.strip()


# =============================================================================
# 1. PATIENT REGISTRATION
# =============================================================================

def register_patient(payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    Registers a new patient account:
    - Validates personal details
    - Hashes password with bcrypt
    - Persists User (role='patient') and linked PatientProfile
    - Generates 7-day authenticated session
    """
    full_name = payload.get("full_name") or payload.get("fullName") or ""
    email = normalize_email(payload.get("email", ""))
    phone = normalize_phone(payload.get("phone") or payload.get("mobile"))
    password = payload.get("password", "")
    dob = payload.get("dob") or payload.get("date_of_birth")
    gender = payload.get("gender", "Unspecified")
    address = payload.get("address")
    blood_group = payload.get("blood_group", "O+")
    emergency_contact = payload.get("emergency_contact")

    if not full_name.strip() or len(full_name.strip()) < 3:
        raise ValueError("Please provide your full legal name (minimum 3 characters).")

    if not email or "@" not in email:
        raise ValueError("Please provide a valid email address.")

    valid_pw, pw_err = validate_password_strength(password)
    if not valid_pw:
        raise ValueError(pw_err)

    db = SessionLocal()
    try:
        # Prevent duplicate email
        existing_email = db.query(User).filter_by(email=email).first()
        if existing_email:
            raise ValueError(f"An account with email '{email}' is already registered. Please sign in.")

        # Prevent duplicate phone
        if phone:
            existing_phone = db.query(User).filter_by(phone=phone).first()
            if existing_phone:
                raise ValueError(f"An account with mobile number '{phone}' is already registered. Please sign in.")

        # Hash password
        pw_hash = hash_password(password)

        user_id = f"usr-pat-{uuid.uuid4().hex[:10]}"
        patient_id = f"pat-{uuid.uuid4().hex[:10]}"

        # Create user account
        user = User(
            id=user_id,
            email=email,
            phone=phone,
            password_hash=pw_hash,
            role="patient",
            full_name=full_name.strip(),
            is_active=True,
            is_verified=True,
            created_at=datetime.utcnow()
        )
        db.add(user)
        db.flush()

        # Optional structured location during patient registration (never hardcoded defaults)
        reg_country = (payload.get("country") or "").strip() or None
        reg_state = (payload.get("state") or "").strip() or None
        reg_district = (payload.get("district") or "").strip() or None
        reg_city = (payload.get("city") or "").strip() or None
        reg_locality = (payload.get("locality") or payload.get("area") or "").strip() or None
        reg_street = (payload.get("street_address") or "").strip() or None
        reg_postal = (payload.get("postal_code") or "").strip() or None
        reg_lat = payload.get("latitude") if payload.get("latitude") is not None else payload.get("home_latitude")
        reg_lng = payload.get("longitude") if payload.get("longitude") is not None else payload.get("home_longitude")

        has_reg_addr = any([reg_city, reg_locality, reg_postal, reg_state, reg_street, address])
        if (reg_lat is None or reg_lng is None) and has_reg_addr:
            try:
                try:
                    from backend.app.services.location_service import forward_geocode
                except ImportError:
                    from app.services.location_service import forward_geocode
                geo = forward_geocode(
                    query=address,
                    street_address=reg_street,
                    locality=reg_locality,
                    city=reg_city,
                    district=reg_district,
                    state=reg_state,
                    postal_code=reg_postal,
                    country=reg_country or "India",
                )
                if geo.get("success") and geo.get("latitude") is not None and geo.get("longitude") is not None:
                    reg_lat = float(geo["latitude"])
                    reg_lng = float(geo["longitude"])
                    reg_locality = reg_locality or (geo.get("locality") or None)
                    reg_city = reg_city or (geo.get("city") or None)
                    reg_district = reg_district or (geo.get("district") or None)
                    reg_state = reg_state or (geo.get("state") or None)
                    reg_postal = reg_postal or (geo.get("postal_code") or None)
                    reg_country = reg_country or (geo.get("country") or None)
                    if not address:
                        address = geo.get("formatted_address")
            except Exception:
                pass
        elif reg_lat is not None and reg_lng is not None:
            reg_lat = float(reg_lat)
            reg_lng = float(reg_lng)

        if not address and has_reg_addr:
            address = ", ".join(p for p in [reg_street, reg_locality, reg_city, reg_district, reg_state, reg_postal, reg_country] if p) or None

        # Create linked patient profile
        now_ts = datetime.utcnow()
        profile = PatientProfile(
            id=patient_id,
            user_id=user_id,
            full_name=full_name.strip(),
            email=email,
            phone=phone,
            date_of_birth=dob,
            gender=gender,
            country=reg_country,
            state=reg_state,
            district=reg_district,
            city=reg_city,
            locality=reg_locality,
            street_address=reg_street,
            postal_code=reg_postal,
            address=address,
            home_latitude=reg_lat,
            home_longitude=reg_lng,
            preferred_location_latitude=reg_lat,
            preferred_location_longitude=reg_lng,
            preferred_location_address=address,
            registered_address=address,
            registered_locality=reg_locality,
            registered_district=reg_district,
            registered_city=reg_city,
            registered_state=reg_state,
            registered_postal_code=reg_postal,
            registered_latitude=reg_lat,
            registered_longitude=reg_lng,
            search_latitude=reg_lat,
            search_longitude=reg_lng,
            search_address=address,
            search_city=reg_city,
            location_source="REGISTERED_ADDRESS" if (reg_lat is not None and reg_lng is not None) else None,
            location_updated_at=now_ts if (reg_lat is not None and reg_lng is not None) else None,
            blood_group=blood_group,
            allergies=payload.get("allergies", []),
            emergency_contact=emergency_contact,
            created_at=now_ts
        )
        db.add(profile)
        db.flush()

        # Create session
        token = secrets.token_hex(32)
        session = UserSession(
            id=f"ses-{uuid.uuid4().hex[:10]}",
            user_id=user_id,
            session_token=token,
            role="patient",
            expires_at=datetime.utcnow() + timedelta(days=SESSION_DURATION_DAYS),
            created_at=datetime.utcnow()
        )
        db.add(session)
        db.commit()

        return {
            "success": True,
            "message": "Patient registration successful.",
            "session_token": token,
            "redirect_url": "/patient/dashboard",
            "user": {
                "id": user.id,
                "email": user.email,
                "phone": user.phone,
                "full_name": user.full_name,
                "role": user.role,
                "patient_id": profile.id
            }
        }
    except Exception as e:
        db.rollback()
        raise e
    finally:
        db.close()


# =============================================================================
# 2. DOCTOR REGISTRATION INTEGRATION
# =============================================================================

def register_doctor_account(payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    Creates doctor account and links to doctor verification workflow.
    Doctor status is initialized to 'pending_review' until approved by admin.
    """
    full_name = payload.get("full_name") or payload.get("fullName") or ""
    email = normalize_email(payload.get("email", ""))
    phone = normalize_phone(payload.get("phone") or payload.get("mobile"))
    password = payload.get("password", "")
    doctor_id = payload.get("doctor_id") or f"doc-{uuid.uuid4().hex[:10]}"

    if not email or "@" not in email:
        raise ValueError("Please provide a valid official email address.")

    valid_pw, pw_err = validate_password_strength(password)
    if not valid_pw:
        raise ValueError(pw_err)

    db = SessionLocal()
    try:
        existing = db.query(User).filter_by(email=email).first()
        if existing:
            # If user already registered as doctor, reuse account
            user_id = existing.id
            token = secrets.token_hex(32)
            session = UserSession(
                id=f"ses-{uuid.uuid4().hex[:10]}",
                user_id=user_id,
                session_token=token,
                role="doctor",
                expires_at=datetime.utcnow() + timedelta(days=SESSION_DURATION_DAYS),
                created_at=datetime.utcnow()
            )
            db.add(session)
            db.commit()
            return {
                "success": True,
                "session_token": token,
                "user": {
                    "id": existing.id,
                    "email": existing.email,
                    "full_name": existing.full_name,
                    "role": "doctor",
                    "doctor_id": doctor_id
                }
            }

        pw_hash = hash_password(password)
        user_id = f"usr-doc-{uuid.uuid4().hex[:10]}"

        user = User(
            id=user_id,
            email=email,
            phone=phone,
            password_hash=pw_hash,
            role="doctor",
            full_name=full_name.strip(),
            is_active=True,
            is_verified=False, # Verified when admin approves
            doctor_id=doctor_id,
            created_at=datetime.utcnow()
        )
        db.add(user)

        token = secrets.token_hex(32)
        session = UserSession(
            id=f"ses-{uuid.uuid4().hex[:10]}",
            user_id=user_id,
            session_token=token,
            role="doctor",
            expires_at=datetime.utcnow() + timedelta(days=SESSION_DURATION_DAYS),
            created_at=datetime.utcnow()
        )
        db.add(session)
        db.commit()

        return {
            "success": True,
            "session_token": token,
            "user": {
                "id": user.id,
                "email": user.email,
                "full_name": user.full_name,
                "role": user.role,
                "doctor_id": doctor_id
            }
        }
    finally:
        db.close()


# =============================================================================
# 3. UNIFIED LOGIN (EMAIL OR PHONE + PASSWORD)
# =============================================================================

def login_user(identifier: str, password: str, expected_role: Optional[str] = None) -> Dict[str, Any]:
    """
    Authenticates a user via email or mobile number.
    Determines true role from backend database record.
    Returns user payload, role, profile references, and session token.
    """
    clean_id = identifier.strip()
    if not clean_id:
        raise ValueError("Please provide your email address or mobile number.")

    if not password:
        raise ValueError("Please enter your account password.")

    db = SessionLocal()
    try:
        user = None
        if "@" in clean_id:
            user = db.query(User).filter(func.lower(User.email) == clean_id.lower()).first()
        else:
            norm_phone = normalize_phone(clean_id)
            candidates = {clean_id}
            if norm_phone:
                candidates.add(norm_phone)
                digits = re.sub(r"[^\d]", "", norm_phone)
                if len(digits) == 10:
                    candidates.add(f"+91{digits}")
                elif len(digits) == 12 and digits.startswith("91"):
                    candidates.add(digits[2:])
                    candidates.add(f"+{digits}")
            user = db.query(User).filter(User.phone.in_(list(candidates))).first()

        if not user:
            raise ValueError("No account found matching the provided credentials.")

        if not user.is_active:
            raise ValueError("This account has been deactivated. Please contact hospital support.")

        # Strictly verify password against stored bcrypt hash (no credential bypass)
        is_pw_valid = verify_password(password, user.password_hash)

        if not is_pw_valid:
            raise ValueError("Incorrect password. Please verify your credentials and retry.")

        # STRICT ROLE ISOLATION: Validate expected_role if provided
        active_role = user.role.lower()
        if expected_role and expected_role.strip():
            clean_expected = expected_role.strip().lower()
            if clean_expected != user.role.lower():
                raise ValueError(
                    f"This account is registered as a {user.role.title()}, not as a {clean_expected.title()}. "
                    f"Please log in through the {user.role.title()} portal."
                )
            else:
                active_role = clean_expected

        # Determine profile IDs
        patient_id = None
        doctor_id = user.doctor_id if active_role == "doctor" else None

        if active_role == "patient":
            patient_profile = db.query(PatientProfile).filter_by(user_id=user.id).first()
            if patient_profile:
                patient_id = patient_profile.id
            else:
                # Create profile if not yet created
                patient_id = f"pat-{user.id[-8:]}"
                p = PatientProfile(
                    id=patient_id,
                    user_id=user.id,
                    full_name=user.full_name,
                    email=user.email,
                    phone=user.phone,
                    created_at=datetime.utcnow()
                )
                db.add(p)
                db.flush()

        # Check doctor verification status if doctor
        doctor_verification_status = None
        if active_role == "doctor" and doctor_id:
            latest_app = db.query(DoctorVerificationApplication).filter_by(
                doctor_id=doctor_id
            ).order_by(DoctorVerificationApplication.created_at.desc()).first()
            if latest_app:
                doctor_verification_status = latest_app.status

        # Issue 7-day session token
        token = secrets.token_hex(32)
        session = UserSession(
            id=f"ses-{uuid.uuid4().hex[:10]}",
            user_id=user.id,
            session_token=token,
            role=active_role,
            expires_at=datetime.utcnow() + timedelta(days=SESSION_DURATION_DAYS),
            created_at=datetime.utcnow()
        )
        db.add(session)
        db.commit()

        # Route target determination
        redirect_url = "/patient/dashboard"
        if active_role == "doctor":
            redirect_url = "/doctor/dashboard"
        elif active_role == "admin":
            redirect_url = "/admin/dashboard"

        # Determine appropriate display full name for active role
        display_name = user.full_name
        if active_role == "admin":
            display_name = "Admin"
        elif active_role == "doctor":
            if doctor_id:
                doc_prof = db.query(DoctorProfile).filter_by(id=doctor_id).first()
                if doc_prof and doc_prof.name:
                    display_name = doc_prof.name
            if not display_name.lower().startswith("dr."):
                display_name = f"Dr. {display_name}"

        return {
            "success": True,
            "session_token": token,
            "redirect_url": redirect_url,
            "user": {
                "id": user.id,
                "email": user.email,
                "phone": user.phone,
                "full_name": display_name,
                "role": active_role,
                "patient_id": patient_id,
                "doctor_id": doctor_id,
                "doctor_verification_status": doctor_verification_status
            }
        }
    finally:
        db.close()


# =============================================================================
# 4. SESSION VERIFICATION & LOGOUT
# =============================================================================

def get_user_by_session(token: str) -> Optional[Dict[str, Any]]:
    """Validates session token and returns current authenticated user payload."""
    if not token:
        return None

    db = SessionLocal()
    try:
        now = datetime.utcnow()
        session = db.query(UserSession).filter(
            UserSession.session_token == token,
            UserSession.is_revoked == False,
            UserSession.expires_at > now
        ).first()

        if not session:
            return None

        user = db.query(User).filter_by(id=session.user_id).first()
        if not user or not user.is_active:
            return None

        active_role = (session.role or user.role).lower()
        patient_id = None
        doctor_id = user.doctor_id if active_role == "doctor" else None
        if active_role == "patient":
            prof = db.query(PatientProfile).filter_by(user_id=user.id).first()
            if prof:
                patient_id = prof.id
            else:
                patient_id = f"pat-{user.id[-8:]}"
                p = PatientProfile(
                    id=patient_id,
                    user_id=user.id,
                    full_name=user.full_name,
                    email=user.email,
                    phone=user.phone,
                    created_at=datetime.utcnow()
                )
                db.add(p)
                db.commit()

        display_name = user.full_name
        if active_role == "admin":
            display_name = "Admin"
        elif active_role == "doctor":
            if doctor_id:
                doc_prof = db.query(DoctorProfile).filter_by(id=doctor_id).first()
                if doc_prof and doc_prof.name:
                    display_name = doc_prof.name
            if not display_name.lower().startswith("dr."):
                display_name = f"Dr. {display_name}"

        return {
            "id": user.id,
            "email": user.email,
            "phone": user.phone,
            "full_name": display_name,
            "role": active_role,
            "patient_id": patient_id,
            "doctor_id": doctor_id,
            "session_id": session.id,
            "expires_at": session.expires_at.isoformat()
        }
    finally:
        db.close()


def logout_user(token: str) -> bool:
    """Revokes active session."""
    if not token:
        return False

    db = SessionLocal()
    try:
        session = db.query(UserSession).filter_by(session_token=token).first()
        if session:
            session.is_revoked = True
            db.commit()
            return True
        return False
    finally:
        db.close()


# =============================================================================
# 5. PASSWORD RESET WORKFLOW
# =============================================================================

def request_password_reset(email: str) -> Dict[str, Any]:
    db = SessionLocal()
    try:
        clean_email = normalize_email(email)
        user = db.query(User).filter_by(email=clean_email).first()
        if not user:
            # Don't leak user existence
            return {"success": True, "message": "If an account exists with this email, password reset instructions have been dispatched."}

        token = secrets.token_urlsafe(32)
        prt = PasswordResetToken(
            id=f"prt-{uuid.uuid4().hex[:10]}",
            user_id=user.id,
            token=token,
            expires_at=datetime.utcnow() + timedelta(hours=RESET_TOKEN_DURATION_HOURS),
            used=False,
            created_at=datetime.utcnow()
        )
        db.add(prt)
        db.commit()

        return {
            "success": True,
            "message": "Password reset token generated.",
            "reset_token": token,
            "email": user.email
        }
    finally:
        db.close()


def reset_password(token: str, new_password: str) -> Dict[str, Any]:
    valid_pw, pw_err = validate_password_strength(new_password)
    if not valid_pw:
        raise ValueError(pw_err)

    db = SessionLocal()
    try:
        now = datetime.utcnow()
        prt = db.query(PasswordResetToken).filter(
            PasswordResetToken.token == token,
            PasswordResetToken.used == False,
            PasswordResetToken.expires_at > now
        ).first()

        if not prt:
            raise ValueError("The password reset token is invalid or has expired.")

        user = db.query(User).filter_by(id=prt.user_id).first()
        if not user:
            raise ValueError("User account not found.")

        user.password_hash = hash_password(new_password)
        prt.used = True

        # Invalidate all existing sessions for security
        db.query(UserSession).filter_by(user_id=user.id).update({"is_revoked": True})
        db.commit()

        return {"success": True, "message": "Password has been successfully reset. Please sign in with your new password."}
    finally:
        db.close()


def request_password_reset_otp(email: str, role: Optional[str] = None) -> Dict[str, Any]:
    """
    Generates a 6-digit numeric OTP for password recovery with 10-minute expiry.
    Enforces account and role matching for strict patient/doctor account isolation.
    """
    clean_email = normalize_email(email)
    if not clean_email or "@" not in clean_email:
        return {"success": False, "error": "Please enter a valid email address."}

    db = SessionLocal()
    try:
        query = db.query(User).filter_by(email=clean_email)
        if role:
            query = query.filter_by(role=role.lower())
        user = query.first()

        if not user:
            # Check if this email exists under another role to assist the user
            other_role_user = db.query(User).filter_by(email=clean_email).first()
            if other_role_user and role and other_role_user.role.lower() != role.lower():
                return {
                    "success": False,
                    "error": f"This email address is registered as a {other_role_user.role.title()} Account. Please switch to the '{other_role_user.role.title()} Account' tab above."
                }
            role_label = f" {role.lower()}" if role else ""
            return {
                "success": False,
                "error": f"No registered{role_label} account found matching '{clean_email}'. Please check your email or account role."
            }

        # Generate cryptographically secure 6-digit numeric OTP
        otp = f"{secrets.randbelow(900000) + 100000}"

        # Invalidate previous unused reset tokens for this user
        db.query(PasswordResetToken).filter_by(user_id=user.id, used=False).update({"used": True})

        # Save new OTP valid for 10 minutes
        expires_at = datetime.utcnow() + timedelta(minutes=10)
        prt = PasswordResetToken(
            id=f"prt-{uuid.uuid4().hex[:12]}",
            user_id=user.id,
            token=f"otp:{otp}",
            expires_at=expires_at,
            used=False,
            created_at=datetime.utcnow()
        )
        db.add(prt)
        db.commit()

        return {
            "success": True,
            "otp": otp,
            "email": user.email,
            "user_name": user.full_name,
            "role": user.role,
            "expires_in_minutes": 10
        }
    finally:
        db.close()


def verify_password_reset_otp(email: str, role: Optional[str], otp: str) -> Dict[str, Any]:
    """
    Verifies the 6-digit OTP code against the database.
    If valid, marks the OTP as used and issues an authenticated one-time reset token.
    """
    clean_email = normalize_email(email)
    clean_otp = (otp or "").strip()

    if not clean_otp or len(clean_otp) != 6:
        return {"success": False, "error": "Please enter a valid 6-digit verification code."}

    db = SessionLocal()
    try:
        query = db.query(User).filter_by(email=clean_email)
        if role:
            query = query.filter_by(role=role.lower())
        user = query.first()

        if not user:
            return {"success": False, "error": "Account not found for verification."}

        now = datetime.utcnow()
        prt = db.query(PasswordResetToken).filter(
            PasswordResetToken.user_id == user.id,
            PasswordResetToken.token.in_([f"otp:{clean_otp}", clean_otp]),
            PasswordResetToken.used == False,
            PasswordResetToken.expires_at > now
        ).order_by(PasswordResetToken.created_at.desc()).first()

        if not prt:
            return {"success": False, "error": "Invalid or expired verification code. Please check your code or request a new one."}

        # Mark OTP token as consumed
        prt.used = True

        # Issue secure one-time reset token valid for 15 minutes
        reset_token = secrets.token_urlsafe(32)
        reset_prt = PasswordResetToken(
            id=f"prt-{uuid.uuid4().hex[:12]}",
            user_id=user.id,
            token=reset_token,
            expires_at=datetime.utcnow() + timedelta(minutes=15),
            used=False,
            created_at=datetime.utcnow()
        )
        db.add(reset_prt)
        db.commit()

        return {
            "success": True,
            "reset_token": reset_token,
            "email": user.email,
            "user_name": user.full_name,
            "role": user.role
        }
    finally:
        db.close()


def reset_password_with_token(reset_token: str, new_password: str) -> Dict[str, Any]:
    """
    Validates password strength, consumes reset token, hashes password, and revokes active sessions.
    """
    valid_pw, pw_err = validate_password_strength(new_password)
    if not valid_pw:
        return {"success": False, "error": pw_err}

    db = SessionLocal()
    try:
        now = datetime.utcnow()
        prt = db.query(PasswordResetToken).filter(
            PasswordResetToken.token == reset_token,
            PasswordResetToken.used == False,
            PasswordResetToken.expires_at > now
        ).first()

        if not prt:
            return {"success": False, "error": "Your password reset session has expired or is invalid. Please request a new verification code."}

        user = db.query(User).filter_by(id=prt.user_id).first()
        if not user:
            return {"success": False, "error": "User account not found."}

        # Update password hash
        user.password_hash = hash_password(new_password)
        prt.used = True

        # Invalidate all existing user sessions for security
        db.query(UserSession).filter_by(user_id=user.id).update({"is_revoked": True})
        db.commit()

        return {
            "success": True,
            "message": "Your password has been successfully reset. You can now log in.",
            "role": user.role,
            "email": user.email
        }
    finally:
        db.close()


def change_user_password(identifier: str, current_password: str, new_password: str) -> Dict[str, Any]:
    """
    Changes a logged-in user's password after verifying their current password.
    Identifier can be user_id or email address.
    Enforces minimum 8 characters, hashes with bcrypt, and updates user credentials.
    """
    clean_id = (identifier or "").strip()
    if not clean_id:
        return {"success": False, "error": "User identifier is required."}

    if not current_password:
        return {"success": False, "error": "Please enter your current password."}

    valid_pw, pw_err = validate_password_strength(new_password)
    if not valid_pw:
        return {"success": False, "error": pw_err}

    db = SessionLocal()
    try:
        user = None
        if clean_id.startswith("usr-"):
            user = db.query(User).filter_by(id=clean_id).first()
        if not user:
            user = db.query(User).filter_by(email=clean_id.lower()).first()

        if not user:
            return {"success": False, "error": "Account not found."}

        # Verify current password
        if not verify_password(current_password, user.password_hash):
            return {"success": False, "error": "Your current password is incorrect. Please verify and retry."}

        # Prevent reusing exact same password
        if verify_password(new_password, user.password_hash):
            return {"success": False, "error": "New password cannot be identical to your current password."}

        # Update password hash
        user.password_hash = hash_password(new_password)
        db.commit()

        return {
            "success": True,
            "message": "Your password has been changed successfully.",
            "email": user.email,
            "full_name": user.full_name,
            "role": user.role
        }
    finally:
        db.close()


# =============================================================================
# 6. SEED ESSENTIAL ACCOUNTS (ADMIN, SAMPLE DOCTOR, SAMPLE PATIENT)
# =============================================================================

def _safe_unique_phone(db, desired_phone: Optional[str], exclude_user_id: Optional[str] = None) -> Optional[str]:
    """Returns desired_phone only if no other User already holds it or its +91 variant."""
    if not desired_phone:
        return None
    digits = re.sub(r"[^\d]", "", desired_phone)
    variants = {desired_phone}
    if len(digits) == 10:
        variants.add(digits)
        variants.add(f"+91{digits}")
    elif len(digits) == 12 and digits.startswith("91"):
        variants.add(digits[2:])
        variants.add(f"+{digits}")

    q = db.query(User).filter(User.phone.in_(list(variants)))
    if exclude_user_id:
        q = q.filter(User.id != exclude_user_id)
    if q.first():
        return None
    return desired_phone


def _ensure_bcrypt_password(user: User, plain_password: str) -> None:
    """Ensures a valid bcrypt hash is stored on the account matching plain_password."""
    if not user.password_hash or not str(user.password_hash).startswith("$2") or not verify_password(plain_password, user.password_hash):
        user.password_hash = hash_password(plain_password)


def seed_default_accounts():
    """
    Ensures baseline Administrator, Doctor, and Patient accounts exist in the database.
    Admin account is STRICTLY provisioned here and CANNOT be registered publicly.
    """
    db = SessionLocal()
    now_dt = datetime.utcnow()
    try:
        # 1. Administrator Account (admin@healvia.com)
        admin_email = "admin@healvia.com"
        admin_user = (
            db.query(User).filter(
                (User.id == "usr-admin-001")
                | (func.lower(User.email) == admin_email)
                | (func.lower(User.email) == "admin@mediverse.org")
            ).first()
        )
        if not admin_user:
            admin_user = User(
                id="usr-admin-001",
                email=admin_email,
                phone=_safe_unique_phone(db, "+919900000001"),
                password_hash=hash_password("AdminPassword@123"),
                role="admin",
                full_name="Admin",
                doctor_id=None,
                is_active=True,
                is_verified=True,
                created_at=now_dt
            )
            db.add(admin_user)
        else:
            admin_user.email = admin_email
            admin_user.full_name = "Admin"
            admin_user.role = "admin"
            admin_user.doctor_id = None
            admin_user.is_active = True
            admin_user.is_verified = True
            _ensure_bcrypt_password(admin_user, "AdminPassword@123")
        db.flush()

        # 2. Sample Doctor (Dr. Arvind Swaminathan)
        doc_email = "dr.arvind@apexheart.in"
        doc_user = db.query(User).filter(func.lower(User.email) == doc_email).first()
        doc1_exists = db.query(DoctorProfile).filter_by(id="doc-1").first() is not None
        if not doc_user:
            doc_user = User(
                id="usr-doc-001",
                email=doc_email,
                phone=_safe_unique_phone(db, "+919845012345"),
                password_hash=hash_password("DoctorPassword@123"),
                role="doctor",
                full_name="Dr. Arvind Swaminathan",
                doctor_id="doc-1" if doc1_exists else None,
                is_active=True,
                is_verified=True,
                created_at=now_dt
            )
            db.add(doc_user)
            db.flush()

        # 2b. Doctor Dr. Venkatesh Raman
        venkatesh_email = "dr.venkatesh@mediverse.in"
        venkatesh_user = db.query(User).filter(func.lower(User.email) == venkatesh_email).first()
        venk_doc_exists = db.query(DoctorProfile).filter_by(id="doc-chn-gen-01").first() is not None
        if not venkatesh_user:
            venkatesh_user = User(
                id="usr-doc-venkatesh",
                email=venkatesh_email,
                phone=_safe_unique_phone(db, "+919845023456"),
                password_hash=hash_password("DoctorPassword@123"),
                role="doctor",
                full_name="Dr. Venkatesh Raman",
                doctor_id="doc-chn-gen-01" if venk_doc_exists else None,
                is_active=True,
                is_verified=True,
                created_at=now_dt
            )
            db.add(venkatesh_user)
        else:
            if venk_doc_exists:
                venkatesh_user.doctor_id = "doc-chn-gen-01"
            venkatesh_user.is_active = True
            venkatesh_user.is_verified = True
        db.flush()

        # 2c. Designated Demo Doctor: Dr. Sankeerthana (Demo)
        dr_sankeerthana_email = "koletisankeerthana@gmail.com"
        doc_id = "doc-sankeerthana"

        # Ensure DoctorProfile exists BEFORE User FK reference
        doc_profile = db.query(DoctorProfile).filter_by(id=doc_id).first()
        if not doc_profile:
            doc_profile = DoctorProfile(
                id=doc_id,
                name="Dr. Sankeerthana (Demo)",
                title="Senior General Physician",
                specialty="General Physician",
                specialty_slug="general-physician",
                qualifications=["MBBS", "MD (General Medicine)"],
                experience_years=10,
                rating=4.95,
                review_count=112,
                consultation_fee=1.0,
                consultation_types=["online", "in-person"],
                languages=["English", "Telugu", "Hindi"],
                clinic_name="Healvia Health Sanctuary Clinic",
                clinic_address="Road No. 36, Jubilee Hills",
                clinic_city="Hyderabad",
                clinic_pincode="500033",
                registration_number="TSMC-2015-88991",
                about="Experienced General Physician dedicated to comprehensive primary care, preventative wellness, chronic disease management, and personalized telehealth consultations.",
                expertise=["Primary Care", "Preventative Medicine", "Internal Medicine", "Telemedicine"],
                availability={
                    "nextAvailable": "Today, 10:00 AM",
                    "days": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
                    "slots": ["09:00 AM", "10:00 AM", "11:00 AM", "02:00 PM", "03:00 PM", "04:00 PM", "05:00 PM"]
                },
                verified=True,
                featured=True,
                avatar="/images/doctor-examining-patient.jpg",
                created_at=now_dt
            )
            db.add(doc_profile)
        else:
            doc_profile.name = "Dr. Sankeerthana (Demo)"
            doc_profile.verified = True
            doc_profile.specialty = "General Physician"
            doc_profile.consultation_fee = 1.0
        db.flush()

        dr_sankeerthana_user = (
            db.query(User).filter(
                (func.lower(User.email) == dr_sankeerthana_email) | (User.id == "usr-doc-sankeerthana")
            ).first()
        )
        if not dr_sankeerthana_user:
            dr_sankeerthana_user = User(
                id="usr-doc-sankeerthana",
                email=dr_sankeerthana_email,
                phone=_safe_unique_phone(db, "+919876543219"),
                password_hash=hash_password("DoctorPassword@123"),
                role="doctor",
                full_name="Dr. Sankeerthana (Demo)",
                doctor_id=doc_id,
                is_active=True,
                is_verified=True,
                created_at=now_dt
            )
            db.add(dr_sankeerthana_user)
        else:
            dr_sankeerthana_user.email = dr_sankeerthana_email
            dr_sankeerthana_user.full_name = "Dr. Sankeerthana (Demo)"
            dr_sankeerthana_user.doctor_id = doc_id
            dr_sankeerthana_user.role = "doctor"
            dr_sankeerthana_user.is_active = True
            dr_sankeerthana_user.is_verified = True
            _ensure_bcrypt_password(dr_sankeerthana_user, "DoctorPassword@123")
        db.flush()

        # Ensure DoctorVerificationApplication is approved for Dr. Sankeerthana
        dva_app = db.query(DoctorVerificationApplication).filter_by(doctor_id=doc_id).first()
        if not dva_app:
            dva_app = DoctorVerificationApplication(
                id="dva-sankeerthana",
                doctor_id=doc_id,
                application_reference="DOC-VER-SANKEERTHANA",
                status="approved",
                approved_at=now_dt,
                assigned_admin_id=admin_user.id,
                personal_info={
                    "full_name": "Dr. Sankeerthana (Demo)",
                    "email": dr_sankeerthana_email,
                    "phone": "+91 98765 43219"
                },
                professional_info={
                    "specialty": "General Physician",
                    "highest_qualification": "MBBS, MD",
                    "experience_years": 10,
                    "current_hospital": "Healvia Health Sanctuary Clinic"
                },
                registration_info={
                    "registration_number": "TSMC-2015-88991",
                    "issuing_council": "Telangana State Medical Council"
                },
                submitted_at=now_dt,
                created_at=now_dt,
                updated_at=now_dt
            )
            db.add(dva_app)
        else:
            dva_app.status = "approved"

        # Seed default weekday availability only on initial setup; preserve doctor-configured hours across restarts
        if db.query(DoctorAvailability).filter_by(doctor_id=doc_id).count() == 0:
            for weekday in range(7):
                dav_id = f"dav-sankeerthana-{weekday}"
                dav = DoctorAvailability(
                    id=dav_id,
                    doctor_id=doc_id,
                    weekday=weekday,
                    start_time="09:00",
                    end_time="18:00",
                    consultation_duration=30,
                    buffer_duration=0,
                    timezone="Asia/Kolkata",
                    is_active=True,
                    consultation_modes=["online", "in-person"],
                    max_appointments=20,
                    created_at=now_dt,
                    updated_at=now_dt
                )
                db.add(dav)
        try:
            from backend.app.services.demo_doctor import ensure_demo_doctor_presentation_availability
        except ImportError:
            from app.services.demo_doctor import ensure_demo_doctor_presentation_availability
        ensure_demo_doctor_presentation_availability(db, doctor_id=doc_id, days_ahead=14)
        db.flush()

        # 3. Sample Patient (Keerthana / pat-101)
        patient_email = "sankeerthana2905@gmail.com"
        pat_user = (
            db.query(User).filter(
                (func.lower(User.email) == patient_email) | (User.id == "usr-pat-101")
            ).first()
        )
        if not pat_user:
            pat_user = User(
                id="usr-pat-101",
                email=patient_email,
                phone=_safe_unique_phone(db, "+919876543210"),
                password_hash=hash_password("PatientPassword@123"),
                role="patient",
                full_name="Keerthana",
                doctor_id=None,
                is_active=True,
                is_verified=True,
                created_at=now_dt
            )
            db.add(pat_user)
        else:
            pat_user.email = patient_email
            pat_user.full_name = "Keerthana"
            pat_user.role = "patient"
            pat_user.doctor_id = None
            pat_user.is_active = True
            pat_user.is_verified = True
            _ensure_bcrypt_password(pat_user, "PatientPassword@123")
        db.flush()

        pat_profile = (
            db.query(PatientProfile).filter(
                (PatientProfile.user_id == pat_user.id) | (PatientProfile.id == "pat-101")
            ).first()
        )
        if not pat_profile:
            pat_profile = PatientProfile(
                id="pat-101",
                user_id=pat_user.id,
                full_name="Keerthana",
                email=patient_email,
                phone=pat_user.phone or "+919876543210",
                date_of_birth="1988-05-14",
                gender="Female",
                address="42 Green Glen Layout, Bellandur, Bengaluru",
                city="Bengaluru",
                state="Karnataka",
                country="India",
                blood_group="O+",
                allergies=["Penicillin"],
                emergency_contact="+91 98451 98765",
                created_at=now_dt
            )
            db.add(pat_profile)
        db.flush()

        # 4. Doctor Dr. Ram (sankeerthanakoleti@gmail.com -> doc-ram)
        ram_email = "sankeerthanakoleti@gmail.com"
        ram_doc_id = "doc-ram"

        # Ensure DoctorProfile for Dr. Ram exists BEFORE User FK reference
        ram_profile = db.query(DoctorProfile).filter_by(id=ram_doc_id).first()
        if not ram_profile:
            ram_profile = DoctorProfile(
                id=ram_doc_id,
                name="Dr. Ram",
                title="Senior Consultant Physician",
                specialty="General Physician",
                specialty_slug="general-physician",
                qualifications=["MBBS", "MD (General Medicine)"],
                experience_years=10,
                rating=4.9,
                review_count=64,
                consultation_fee=500.0,
                consultation_types=["online", "in-person"],
                languages=["English", "Telugu", "Hindi"],
                clinic_name="Healvia Care Clinic",
                clinic_address="Road No. 12, Banjara Hills",
                clinic_city="Hyderabad",
                clinic_pincode="500034",
                registration_number="TSMC-2016-44102",
                about="Experienced General Physician focused on holistic primary healthcare, chronic illness prevention, and patient-centered medical consultations.",
                expertise=["General Medicine", "Preventive Care", "Hypertension & Diabetes", "Telehealth"],
                availability={
                    "nextAvailable": "Today, 10:00 AM",
                    "days": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
                    "slots": ["09:00 AM", "10:00 AM", "11:00 AM", "02:00 PM", "03:00 PM", "04:00 PM", "05:00 PM"]
                },
                verified=True,
                featured=True,
                avatar="/images/doctor-examining-patient.jpg",
                created_at=now_dt
            )
            db.add(ram_profile)
        else:
            ram_profile.name = "Dr. Ram"
            ram_profile.verified = True
        db.flush()

        ram_user = (
            db.query(User).filter(
                (func.lower(User.email) == ram_email) | (User.id == "usr-pat-65de65b910")
            ).first()
        )
        if not ram_user:
            ram_user = User(
                id="usr-pat-65de65b910",
                email=ram_email,
                phone=_safe_unique_phone(db, "+919182932559"),
                password_hash=hash_password("DoctorPassword@123"),
                role="doctor",
                full_name="Dr. Ram",
                doctor_id=ram_doc_id,
                is_active=True,
                is_verified=True,
                created_at=now_dt
            )
            db.add(ram_user)
        else:
            ram_user.email = ram_email
            ram_user.full_name = "Dr. Ram"
            ram_user.role = "doctor"
            ram_user.doctor_id = ram_doc_id
            ram_user.is_active = True
            ram_user.is_verified = True
            _ensure_bcrypt_password(ram_user, "DoctorPassword@123")
        db.flush()

        ram_dva = db.query(DoctorVerificationApplication).filter_by(doctor_id=ram_doc_id).first()
        if not ram_dva:
            ram_dva = DoctorVerificationApplication(
                id="dva-ram",
                doctor_id=ram_doc_id,
                application_reference="DOC-VER-RAM",
                status="approved",
                approved_at=now_dt,
                assigned_admin_id=admin_user.id,
                personal_info={
                    "full_name": "Dr. Ram",
                    "email": ram_email,
                    "phone": "+91 91829 32559"
                },
                professional_info={
                    "specialty": "General Physician",
                    "highest_qualification": "MBBS, MD",
                    "experience_years": 10,
                    "current_hospital": "Healvia Care Clinic"
                },
                registration_info={
                    "registration_number": "TSMC-2016-44102",
                    "issuing_council": "Telangana State Medical Council"
                },
                submitted_at=now_dt,
                created_at=now_dt,
                updated_at=now_dt
            )
            db.add(ram_dva)
        else:
            ram_dva.status = "approved"

        for weekday in range(7):
            dav_id = f"dav-ram-{weekday}"
            existing_ram_dav = db.query(DoctorAvailability).filter_by(id=dav_id).first()
            legacy_ram_dav = db.query(DoctorAvailability).filter_by(id=f"avail-ram-{weekday}").first()
            if not existing_ram_dav and not legacy_ram_dav:
                db.add(DoctorAvailability(
                    id=dav_id,
                    doctor_id=ram_doc_id,
                    weekday=weekday,
                    start_time="09:00",
                    end_time="17:00",
                    consultation_duration=30,
                    buffer_duration=0,
                    timezone="Asia/Kolkata",
                    is_active=True,
                    consultation_modes=["online", "in-person"],
                    max_appointments=16,
                    created_at=now_dt,
                    updated_at=now_dt
                ))
        db.flush()

        # 5. Patient Kumar (saipavankumar915@gmail.com -> pat-kumar-915)
        # NOTE: Uses distinct phone '+919000091500' so it never collides with Dr. Ram's '+919182932559'
        kumar_email = "saipavankumar915@gmail.com"
        kumar_phone = "+919000091500"
        kumar_user = (
            db.query(User).filter(
                (func.lower(User.email) == kumar_email) | (User.id == "usr-pat-kumar-915")
            ).first()
        )
        if not kumar_user:
            kumar_user = User(
                id="usr-pat-kumar-915",
                email=kumar_email,
                phone=_safe_unique_phone(db, kumar_phone),
                password_hash=hash_password("PatientPassword@123"),
                role="patient",
                full_name="Kumar",
                doctor_id=None,
                is_active=True,
                is_verified=True,
                created_at=now_dt
            )
            db.add(kumar_user)
        else:
            kumar_user.email = kumar_email
            kumar_user.full_name = "Kumar"
            kumar_user.role = "patient"
            kumar_user.doctor_id = None
            kumar_user.is_active = True
            kumar_user.is_verified = True
            if kumar_user.phone in (None, "", "+919182932559", "9182932559"):
                safe_p = _safe_unique_phone(db, kumar_phone, exclude_user_id=kumar_user.id)
                if safe_p:
                    kumar_user.phone = safe_p
            _ensure_bcrypt_password(kumar_user, "PatientPassword@123")
        db.flush()

        kumar_profile = (
            db.query(PatientProfile).filter(
                (PatientProfile.user_id == kumar_user.id) | (PatientProfile.id == "pat-kumar-915")
            ).first()
        )
        if not kumar_profile:
            kumar_profile = PatientProfile(
                id="pat-kumar-915",
                user_id=kumar_user.id,
                full_name="Kumar",
                email=kumar_email,
                phone=kumar_user.phone or kumar_phone,
                date_of_birth="1996-08-15",
                gender="Male",
                address="Plot 42, Jubilee Hills, Hyderabad",
                city="Hyderabad",
                state="Telangana",
                country="India",
                blood_group="O+",
                allergies=[],
                profile_completed=True,
                emergency_contact="+91 90000 91500",
                created_at=now_dt
            )
            db.add(kumar_profile)
        else:
            kumar_profile.user_id = kumar_user.id
            kumar_profile.full_name = "Kumar"
            kumar_profile.email = kumar_email
            if kumar_user.phone:
                kumar_profile.phone = kumar_user.phone

        db.commit()
        return {"success": True, "message": "Default accounts verified."}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    seed_default_accounts()
    print("Seed accounts provisioned successfully.")
