"""
FastAPI Authentication Router
Provides endpoints for login, registration, session validation,
and OTP-based password recovery.
"""

from typing import Optional, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, Header, Request, status, Body
from fastapi.responses import JSONResponse
from pydantic import BaseModel, EmailStr

try:
    from backend.app.services.auth_service import (
        register_patient,
        register_doctor_account,
        login_user,
        get_user_by_session,
        logout_user,
        request_password_reset_otp,
        verify_password_reset_otp,
        reset_password_with_token,
        change_user_password
    )
except ImportError:
    from app.services.auth_service import (
        register_patient,
        register_doctor_account,
        login_user,
        get_user_by_session,
        logout_user,
        request_password_reset_otp,
        verify_password_reset_otp,
        reset_password_with_token,
        change_user_password
    )

router = APIRouter(prefix="/auth", tags=["Authentication"])


class LoginRequest(BaseModel):
    identifier: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    username: Optional[str] = None
    password: str
    expected_role: Optional[str] = None


class ForgotPasswordRequest(BaseModel):
    email: str
    role: Optional[str] = "patient"


class VerifyOtpRequest(BaseModel):
    email: str
    otp: str
    role: Optional[str] = "patient"


class ResetPasswordRequest(BaseModel):
    reset_token: str
    new_password: str


class ChangePasswordRequest(BaseModel):
    user_id: Optional[str] = None
    identifier: Optional[str] = None
    current_password: str
    new_password: str


@router.post("/register")
def api_register(payload: Dict[str, Any] = Body(...)):
    """Registers a new patient or doctor account."""
    try:
        role = (payload.get("role") or "patient").lower()
        if role == "admin":
            raise HTTPException(
                status_code=403,
                detail="System administrator accounts cannot be registered publicly."
            )
        if role == "doctor":
            res = register_doctor_account(payload)
        else:
            res = register_patient(payload)

        if not res.get("success"):
            raise HTTPException(status_code=400, detail=res.get("error", "Registration failed."))
        return res
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Registration failed: {str(e)}")


@router.post("/login")
def api_login(payload: LoginRequest):
    """Authenticates patient or doctor credentials with strict error handling."""
    ident = payload.identifier or payload.email or payload.phone or payload.username
    if not ident or not ident.strip():
        raise HTTPException(
            status_code=400,
            detail="Please provide your registered email address or mobile number."
        )

    try:
        res = login_user(
            identifier=ident.strip(),
            password=payload.password,
            expected_role=payload.expected_role
        )
        if not res.get("success"):
            raise HTTPException(
                status_code=401,
                detail=res.get("error", "Invalid credentials. Please verify your email/phone and password.")
            )
        return res
    except ValueError as ve:
        msg = str(ve)
        if "deactivated" in msg.lower():
            raise HTTPException(status_code=403, detail=msg)
        raise HTTPException(status_code=401, detail=msg)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Authentication server error: {str(e)}")


@router.get("/me")
def api_get_current_user(token: Optional[str] = None, authorization: Optional[str] = Header(None)):
    """Validates session token and returns current user profile."""
    session_token = token
    if not session_token and authorization:
        session_token = authorization.replace("Bearer ", "").strip()
    if not session_token:
        return JSONResponse(status_code=401, content={"authenticated": False, "user": None})

    user = get_user_by_session(session_token)
    if not user:
        return JSONResponse(status_code=401, content={"authenticated": False, "user": None})
    return {"authenticated": True, "user": user}


@router.post("/logout")
def api_logout(token: Optional[str] = None, authorization: Optional[str] = Header(None)):
    """Revokes active session."""
    session_token = token
    if not session_token and authorization:
        session_token = authorization.replace("Bearer ", "").strip()
    if session_token:
        logout_user(session_token)
    return {"success": True, "message": "Logged out successfully."}


@router.post("/forgot-password")
def api_forgot_password(payload: ForgotPasswordRequest):
    """Generates a 6-digit OTP for password reset."""
    clean_email = payload.email.strip().lower()
    clean_role = (payload.role or "patient").strip().lower()
    res = request_password_reset_otp(email=clean_email, role=clean_role)
    if not res.get("success"):
        raise HTTPException(status_code=404, detail=res.get("error", "Account not found."))
    return res


@router.post("/verify-otp")
def api_verify_otp(payload: VerifyOtpRequest):
    """Validates 6-digit OTP and generates single-use reset token."""
    clean_email = payload.email.strip().lower()
    clean_role = (payload.role or "patient").strip().lower()
    clean_otp = payload.otp.strip()
    res = verify_password_reset_otp(email=clean_email, role=clean_role, otp=clean_otp)
    if not res.get("success"):
        raise HTTPException(status_code=400, detail=res.get("error", "Invalid verification code."))
    return res


@router.post("/reset-password")
def api_reset_password(payload: ResetPasswordRequest):
    """Updates password using single-use reset token."""
    res = reset_password_with_token(reset_token=payload.reset_token.strip(), new_password=payload.new_password)
    if not res.get("success"):
        raise HTTPException(status_code=400, detail=res.get("error", "Failed to reset password."))
    return res


try:
    from backend.app.dependencies.auth import get_current_user
except ImportError:
    from app.dependencies.auth import get_current_user

@router.post("/change-password")
def api_change_password(
    payload: ChangePasswordRequest,
    current_user: Dict[str, Any] = Depends(get_current_user)
):
    """Updates password for the authenticated user after verifying current password."""
    role = (current_user.get("role") or "").lower()
    target_ident = (payload.user_id or payload.identifier or "").strip()
    caller_idents = {
        (current_user.get("id") or "").strip(),
        (current_user.get("email") or "").strip().lower(),
        (current_user.get("phone") or "").strip(),
    }
    if target_ident and role != "admin" and target_ident.lower() not in caller_idents and target_ident not in caller_idents:
        raise HTTPException(status_code=403, detail="Forbidden: You can only change your own password.")

    ident = target_ident if (target_ident and role == "admin") else current_user["id"]
    res = change_user_password(
        identifier=ident,
        current_password=payload.current_password,
        new_password=payload.new_password
    )
    if not res.get("success"):
        raise HTTPException(status_code=400, detail=res.get("error", "Password change failed."))
    return res
