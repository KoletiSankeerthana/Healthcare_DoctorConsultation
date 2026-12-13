"""
Healvia Production Real-Time Payment Gateway Service (Cashfree Payments Integration)
Handles order creation, Cashfree payment session generation, payment status verification,
HMAC SHA256 webhook signature validation, idempotency, atomic booking completion, and refunds.
"""

import os
import sys
import uuid
import hmac
import hashlib
import base64
import json
import logging
from datetime import datetime, timedelta
from typing import Dict, Any, List, Optional, Tuple
import requests

# Add root path to sys.path
_current_dir = os.path.dirname(os.path.abspath(__file__))
_backend_dir = os.path.abspath(os.path.join(_current_dir, "..", ".."))
_root_dir = os.path.abspath(os.path.join(_backend_dir, ".."))
for _p in [_root_dir, _backend_dir]:
    if _p not in sys.path:
        sys.path.insert(0, _p)

try:
    from backend.app.config import settings
    from backend.app.db.database import SessionLocal, begin_sqlite_immediate, run_sqlite_write_with_retry, is_sqlite_locked_error
    from backend.app.db.models import (
        Payment,
        Order,
        Appointment,
        AppointmentSlotHold,
        DoctorProfile,
        DoctorVerificationApplication,
        DoctorNotification,
        PatientNotification,
        PatientProfile,
        User
    )
    from backend.app.services.scheduling_service import (
        book_appointment_atomic,
        release_slot_hold,
        get_available_slots,
    )
    from backend.app.services.email_service import (
        dispatch_payment_success_email,
        dispatch_appointment_confirmed_emails,
        dispatch_payment_failed_email,
        dispatch_refund_processed_email,
    )
except ImportError:
    from app.config import settings
    from app.db.database import SessionLocal, begin_sqlite_immediate, run_sqlite_write_with_retry, is_sqlite_locked_error
    from app.db.models import (
        Payment,
        Order,
        Appointment,
        DoctorProfile,
        DoctorVerificationApplication,
        DoctorNotification,
        PatientNotification,
        PatientProfile,
        User
    )
    from app.services.scheduling_service import (
        book_appointment_atomic,
        release_slot_hold,
        get_available_slots,
    )
    from app.services.email_service import (
        dispatch_payment_success_email,
        dispatch_appointment_confirmed_emails,
        dispatch_payment_failed_email,
        dispatch_refund_processed_email,
    )

logger = logging.getLogger("healvia.payments")
logger.setLevel(logging.INFO)
if not logger.handlers and not logging.getLogger().handlers:
    _handler = logging.StreamHandler()
    _handler.setLevel(logging.INFO)
    _handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s"))
    logger.addHandler(_handler)

# Cashfree API Endpoints
CASHFREE_SANDBOX_BASE = "https://sandbox.cashfree.com/pg"
CASHFREE_PROD_BASE = "https://api.cashfree.com/pg"


def normalize_cashfree_secret(secret: Optional[str]) -> str:
    s = (secret or "").strip()
    if s.startswith("fsk_"):
        return "c" + s
    return s


def _is_production_runtime() -> bool:
    return (
        (os.getenv("ENVIRONMENT") or "").lower().strip() == "production"
        or (os.getenv("NODE_ENV") or "").lower().strip() == "production"
        or (os.getenv("VERCEL_ENV") or "").lower().strip() == "production"
        or bool(os.getenv("RENDER_SERVICE_ID") or os.getenv("RENDER"))
    )


def get_cashfree_config(require_valid: bool = False) -> Dict[str, Any]:
    """
    Single authoritative resolver and validator for Cashfree runtime configuration.
    Never supplies hardcoded default credentials and never silently falls back to Sandbox
    when Production configuration is requested or expected.
    """
    raw_env = (os.getenv("CASHFREE_ENV") or os.getenv("CASHFREE_MODE") or "").upper().strip()
    app_id = (os.getenv("CASHFREE_APP_ID") or "").strip()
    secret_key = normalize_cashfree_secret(os.getenv("CASHFREE_SECRET_KEY") or "")
    webhook_secret = normalize_cashfree_secret(os.getenv("CASHFREE_WEBHOOK_SECRET") or "")
    api_version = (
        os.getenv("CASHFREE_API_VERSION")
        or getattr(settings, "CASHFREE_API_VERSION", "2023-08-01")
        or "2023-08-01"
    ).strip()

    is_prod_runtime = _is_production_runtime()
    error: Optional[str] = None

    if raw_env in ("PRODUCTION", "PROD"):
        target_env = "PRODUCTION"
    elif raw_env in ("SANDBOX", "TEST"):
        target_env = "SANDBOX"
    elif raw_env:
        target_env = "INVALID"
        error = f"Invalid CASHFREE_ENV value '{raw_env}'. Expected 'PRODUCTION' or 'SANDBOX'."
    elif is_prod_runtime:
        target_env = "PRODUCTION"
    elif secret_key.startswith("cfsk_ma_prod_") or (app_id and not app_id.upper().startswith("TEST")):
        target_env = "PRODUCTION"
    elif app_id.upper().startswith("TEST") or secret_key.startswith("cfsk_ma_test_"):
        target_env = "SANDBOX"
    else:
        target_env = "UNCONFIGURED"
        error = "Cashfree gateway credentials (CASHFREE_APP_ID, CASHFREE_SECRET_KEY) and CASHFREE_ENV are not configured."

    if error is None:
        if target_env == "PRODUCTION":
            if not app_id or not secret_key:
                error = "Cashfree PRODUCTION mode requires valid CASHFREE_APP_ID and CASHFREE_SECRET_KEY environment variables."
            elif app_id.upper().startswith("TEST") or app_id.upper().startswith("TEST_DUMMY"):
                error = "Configuration mismatch: Cashfree PRODUCTION mode cannot use a Sandbox/TEST CASHFREE_APP_ID."
            elif secret_key.startswith("cfsk_ma_test_") or secret_key.startswith("fsk_ma_test_"):
                error = "Configuration mismatch: Cashfree PRODUCTION mode cannot use a Sandbox test CASHFREE_SECRET_KEY."
        elif target_env == "SANDBOX":
            if is_prod_runtime and raw_env not in ("SANDBOX", "TEST"):
                error = "Production runtime requires explicit Cashfree PRODUCTION configuration."
            elif not app_id or not secret_key:
                error = "Cashfree SANDBOX mode requires valid CASHFREE_APP_ID and CASHFREE_SECRET_KEY environment variables."
            elif secret_key.startswith("cfsk_ma_prod_") or secret_key.startswith("fsk_ma_prod_"):
                error = "Configuration mismatch: Cashfree SANDBOX mode cannot use a Production CASHFREE_SECRET_KEY."
            elif not app_id.upper().startswith("TEST"):
                error = "Configuration mismatch: Cashfree SANDBOX mode cannot use a Production CASHFREE_APP_ID."

    is_prod = target_env == "PRODUCTION"
    base_url = CASHFREE_PROD_BASE if is_prod else CASHFREE_SANDBOX_BASE
    valid = error is None and bool(app_id and secret_key)

    if require_valid and not valid:
        raise ValueError(error or "Invalid Cashfree gateway configuration.")

    return {
        "environment": target_env,
        "is_production": is_prod,
        "base_url": base_url,
        "app_id": app_id,
        "secret_key": secret_key,
        "webhook_secret": webhook_secret,
        "api_version": api_version,
        "valid": valid,
        "error": error,
    }


def is_cashfree_production() -> bool:
    """Checks whether Cashfree operates in PRODUCTION mode without silent fallback."""
    return bool(get_cashfree_config(require_valid=False)["is_production"])


def get_cashfree_base_url() -> str:
    """Returns the Cashfree base URL based on configured environment (SANDBOX vs PRODUCTION)."""
    return get_cashfree_config(require_valid=False)["base_url"]


def get_cashfree_headers() -> Dict[str, str]:
    """Generates authenticated HTTP headers for Cashfree API requests; raises ValueError if misconfigured."""
    cfg = get_cashfree_config(require_valid=True)
    return {
        "x-client-id": cfg["app_id"],
        "x-client-secret": cfg["secret_key"],
        "x-api-version": cfg["api_version"],
        "Content-Type": "application/json",
    }


def _get_gateway_urls(is_prod: bool) -> Dict[str, str]:
    frontend_app_url = (
        os.getenv("NEXT_PUBLIC_APP_URL")
        or os.getenv("FRONTEND_URL")
        or "https://healthcare-doctor-consultation.vercel.app"
    ).strip().rstrip("/")
    backend_api_url = (
        os.getenv("BACKEND_API_URL")
        or "https://healthcare-doctorconsultation.onrender.com/api/v1"
    ).strip().rstrip("/")

    if is_prod:
        if not frontend_app_url.startswith("https://"):
            frontend_app_url = "https://healthcare-doctor-consultation.vercel.app"
        if not backend_api_url.startswith("https://"):
            backend_api_url = "https://healthcare-doctorconsultation.onrender.com/api/v1"

    return {
        "frontend_app_url": frontend_app_url,
        "backend_api_url": backend_api_url,
        "notify_url": f"{backend_api_url}/payments/webhook",
    }


def get_payment_diagnostics() -> Dict[str, Any]:
    """
    Returns non-sensitive runtime diagnostics for payment configuration.
    Never exposes raw secrets, secret prefixes, or full client IDs.
    """
    cfg = get_cashfree_config(require_valid=False)
    app_id = cfg["app_id"]
    sec = cfg["secret_key"]
    urls = _get_gateway_urls(cfg["is_production"])

    app_id_type = (
        "none" if not app_id
        else ("sandbox" if app_id.upper().startswith("TEST") else "production")
    )
    secret_type = (
        "none" if not sec
        else ("production" if sec.startswith("cfsk_ma_prod_") else ("sandbox" if sec.startswith("cfsk_ma_test_") else "custom"))
    )
    webhook_secret_configured = bool(sec or cfg["webhook_secret"])

    return {
        "status": "healthy" if cfg["valid"] else "misconfigured",
        "config_valid": cfg["valid"],
        "config_error": cfg["error"],
        "payment_provider": "cashfree",
        "payment_mode": get_payment_mode(),
        "cashfree_env": cfg["environment"],
        "cashfree_base_url": cfg["base_url"],
        "app_id_configured": bool(app_id),
        "app_id_type": app_id_type,
        "secret_key_configured": bool(sec),
        "secret_key_type": secret_type,
        "webhook_configured": webhook_secret_configured,
        "webhook_url": urls["notify_url"],
        "webhook_url_https": urls["notify_url"].startswith("https://"),
        "return_url_https": urls["frontend_app_url"].startswith("https://"),
        "api_version": cfg["api_version"],
        "platform_fee": get_platform_fee(),
        "gst_tax_rate": 0.0,
        "backend_deployment_version": "2026.12.01-phase3-strict",
    }


def _resolve_cashfree_order_payment_methods(raw_method: Optional[str]) -> Tuple[str, str]:
    """
    Maps user-selected payment method to Cashfree order_meta.payment_methods codes.
    Passing a specific code (cc, dc, upi, nb) instructs Cashfree Checkout to open directly
    onto that payment interface (card form, UPI apps/QR, or net banking bank picker).
    """
    clean = (raw_method or "").strip().lower().replace("-", "_").replace(" ", "_")
    mapping = {
        "cc": ("cc", "cc"),
        "credit_card": ("cc", "cc"),
        "credit": ("cc", "cc"),
        "dc": ("dc", "dc"),
        "debit_card": ("dc", "dc"),
        "debit": ("dc", "dc"),
        "card": ("cc,dc", "card"),
        "cards": ("cc,dc", "card"),
        "upi": ("upi", "upi"),
        "nb": ("nb", "nb"),
        "netbanking": ("nb", "nb"),
        "net_banking": ("nb", "nb"),
    }
    return mapping.get(clean, ("cc,dc,upi,nb,app,paylater", "all"))


def get_payment_mode() -> str:
    """
    Returns the currently active payment mode ('mock' or 'cashfree').
    Safety Requirement: Mock payment mode is strictly rejected in production environments.
    """
    configured_mode = os.getenv("PAYMENT_MODE", "cashfree").lower().strip()
    if _is_production_runtime():
        if configured_mode == "mock":
            logger.warning("[Security] PAYMENT_MODE=mock is strictly prohibited in production. Enforcing 'cashfree'.")
        return "cashfree"
    return configured_mode if configured_mode in ["mock", "cashfree"] else "cashfree"


def get_platform_fee() -> float:
    """
    Returns the configurable Healvia platform convenience fee.
    Default: 10.0 INR.
    Configurable via HEALVIA_PLATFORM_FEE or PLATFORM_FEE environment variables.
    Supports adjustable fee amounts such as ₹5, ₹10, or ₹15.
    """
    raw_fee = os.getenv("HEALVIA_PLATFORM_FEE", os.getenv("PLATFORM_FEE", ""))
    if raw_fee and raw_fee.strip():
        try:
            val = float(raw_fee.strip())
            if val in (5.0, 10.0, 15.0):
                return val
            if val >= 0:
                return val
            return 10.0
        except (ValueError, TypeError):
            return 10.0
    return getattr(settings, "HEALVIA_PLATFORM_FEE", 10.0)


# =============================================================================
# Cashfree Gateway API Calls & Cryptographic Verification
# =============================================================================

def create_cashfree_order_api(
    order_id: str,
    amount: float,
    currency: str = "INR",
    customer_details: Optional[Dict[str, Any]] = None,
    order_meta: Optional[Dict[str, Any]] = None,
    order_note: Optional[str] = None
) -> Dict[str, Any]:
    """
    Calls Cashfree PG API to create an order and retrieve payment_session_id.
    Endpoint: POST /orders
    """
    cfg = get_cashfree_config(require_valid=True)
    base_url = cfg["base_url"]
    headers = get_cashfree_headers()

    cust = customer_details or {}
    cust_id = str(cust.get("customer_id") or f"cust_{uuid.uuid4().hex[:8]}")[:50]
    cust_name = str(cust.get("customer_name") or "Patient")[:100]
    cust_email = str(cust.get("customer_email") or "patient@healvia.org")[:100]
    cust_phone = str(cust.get("customer_phone") or "9876543210").replace("+", "").replace(" ", "").replace("-", "")[-10:]
    if len(cust_phone) < 10:
        cust_phone = "9876543210"

    payload: Dict[str, Any] = {
        "order_id": order_id,
        "order_amount": round(float(amount), 2),
        "order_currency": currency,
        "customer_details": {
            "customer_id": cust_id,
            "customer_name": cust_name,
            "customer_email": cust_email,
            "customer_phone": cust_phone
        },
        "order_note": order_note or f"Healvia Consultation {order_id}"
    }

    if order_meta:
        payload["order_meta"] = order_meta

    try:
        resp = requests.post(
            f"{base_url}/orders",
            headers=headers,
            json=payload,
            timeout=15
        )
        if resp.status_code in (200, 201):
            data = resp.json()
            logger.info(f"[Cashfree] Order created successfully ({cfg['environment']}): {data.get('order_id')}")
            return data
        logger.error(f"[Cashfree] Order creation API failed ({resp.status_code}): {resp.text}")
        try:
            err_json = resp.json()
            raise ValueError(err_json.get("message") or f"Cashfree API Error {resp.status_code}")
        except Exception as inner_e:
            if isinstance(inner_e, ValueError):
                raise
            raise ValueError(f"Cashfree API responded with status {resp.status_code}: {resp.text}")
    except requests.RequestException as e:
        logger.error(f"[Cashfree] Network exception connecting to gateway: {e}")
        raise ValueError(f"Unable to reach Cashfree gateway: {e}")


def get_cashfree_order_api(order_id: str) -> Dict[str, Any]:
    """
    Fetches real-time order details directly from Cashfree.
    Endpoint: GET /orders/{order_id}
    """
    cfg = get_cashfree_config(require_valid=True)
    base_url = cfg["base_url"]
    headers = get_cashfree_headers()

    try:
        resp = requests.get(
            f"{base_url}/orders/{order_id}",
            headers=headers,
            timeout=10
        )
        if resp.status_code == 200:
            return resp.json()
        logger.warning(f"[Cashfree] Get order returned {resp.status_code}: {resp.text}")
    except Exception as e:
        logger.error(f"[Cashfree] Failed to query order {order_id}: {e}")

    return {"order_id": order_id, "order_status": "UNKNOWN"}


def get_cashfree_payments_api(order_id: str) -> List[Dict[str, Any]]:
    """
    Fetches payments associated with a Cashfree order.
    Endpoint: GET /orders/{order_id}/payments
    """
    cfg = get_cashfree_config(require_valid=True)
    base_url = cfg["base_url"]
    headers = get_cashfree_headers()

    try:
        resp = requests.get(
            f"{base_url}/orders/{order_id}/payments",
            headers=headers,
            timeout=10
        )
        if resp.status_code == 200:
            data = resp.json()
            if isinstance(data, list):
                return data
            return [data]
        logger.warning(f"[Cashfree] Get payments returned {resp.status_code}: {resp.text}")
    except Exception as e:
        logger.error(f"[Cashfree] Failed to query payments for order {order_id}: {e}")

    return []


def create_cashfree_refund_api(
    order_id: str,
    refund_id: str,
    amount: float,
    reason: Optional[str] = None
) -> Dict[str, Any]:
    """
    Submits a real refund request to Cashfree PG API.
    Endpoint: POST /orders/{order_id}/refunds
    """
    cfg = get_cashfree_config(require_valid=True)
    base_url = cfg["base_url"]
    headers = get_cashfree_headers()

    payload = {
        "refund_id": refund_id,
        "refund_amount": round(float(amount), 2),
        "refund_note": reason or "Patient consultation refund"
    }

    try:
        resp = requests.post(
            f"{base_url}/orders/{order_id}/refunds",
            headers=headers,
            json=payload,
            timeout=12
        )
        if resp.status_code in (200, 201):
            return resp.json()
        logger.error(f"[Cashfree] Refund API failed ({resp.status_code}): {resp.text}")
        try:
            err_json = resp.json()
            raise ValueError(err_json.get("message") or f"Cashfree refund error {resp.status_code}")
        except ValueError:
            raise
        except Exception:
            raise ValueError(f"Cashfree refund API responded with status {resp.status_code}")
    except requests.RequestException as e:
        logger.error(f"[Cashfree] Refund request failed for order {order_id}: {e}")
        raise ValueError(f"Unable to submit Cashfree refund: {e}")


def verify_cashfree_webhook_signature(
    raw_body: bytes,
    signature_header: str,
    timestamp_header: Optional[str] = None
) -> bool:
    """
    Verifies Cashfree webhook signature using HMAC SHA-256.
    Cashfree algorithm:
      HMAC-SHA256(secret_key, timestamp + raw_body) -> Base64
    Requires valid configured Cashfree Secret / Webhook Secret (no hardcoded fallback).
    """
    if not signature_header or not raw_body:
        return False

    cfg = get_cashfree_config(require_valid=False)
    candidate_secrets = [s for s in [cfg.get("webhook_secret", ""), cfg.get("secret_key", "")] if s]
    if not candidate_secrets:
        logger.error("[Cashfree Webhook] Cannot verify signature: Cashfree secret key is not configured.")
        return False

    sig = signature_header.strip()
    for secret_key in candidate_secrets:
        # Check 1: timestamp + raw_body base64 (Standard Cashfree v2022/v2023)
        if timestamp_header:
            try:
                ts_bytes = timestamp_header.strip().encode("utf-8")
                payload = ts_bytes + raw_body
                expected_b64 = base64.b64encode(
                    hmac.new(secret_key.encode("utf-8"), payload, hashlib.sha256).digest()
                ).decode("utf-8")
                if hmac.compare_digest(expected_b64, sig):
                    return True
            except Exception:
                pass

        # Check 2: raw_body base64
        try:
            expected_raw_b64 = base64.b64encode(
                hmac.new(secret_key.encode("utf-8"), raw_body, hashlib.sha256).digest()
            ).decode("utf-8")
            if hmac.compare_digest(expected_raw_b64, sig):
                return True
        except Exception:
            pass

        # Check 3: hex digest fallback
        try:
            expected_hex = hmac.new(secret_key.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
            if hmac.compare_digest(expected_hex, sig):
                return True
        except Exception:
            pass

    return False


# =============================================================================
# Database Payment Operations
# =============================================================================

def create_payment_order(
    user_id: str,
    payload: Dict[str, Any]
) -> Dict[str, Any]:
    """
    Calculates amounts on the server from trusted database records,
    creates an internal Order and Payment record, generates a Cashfree Order
    with payment_session_id, and returns checkout parameters.
    """
    db = SessionLocal()
    try:
        service_type = payload.get("service_type", "doctor_consultation")
        doctor_id = payload.get("doctor_id")
        items = payload.get("items") or []
        metadata = payload.get("metadata") or {}

        # 1. Server-Side Price Calculation from trusted DB record
        unit_price = 0.0
        service_name = "Medical Service"
        service_description = "Healvia Healthcare Consultation"

        if service_type == "doctor_consultation" and doctor_id:
            doc = db.query(DoctorProfile).filter_by(id=doctor_id, verified=True).first()
            if not doc:
                raise ValueError("The requested practitioner does not exist or is unverified.")
            try:
                from backend.app.services.demo_doctor import (
                    get_authoritative_consultation_fee,
                    get_authoritative_doctor_name,
                )
            except ImportError:
                from app.services.demo_doctor import (
                    get_authoritative_consultation_fee,
                    get_authoritative_doctor_name,
                )
            unit_price = get_authoritative_consultation_fee(doc)
            canonical_doc_name = get_authoritative_doctor_name(doc)
            service_name = f"Consultation with {canonical_doc_name}"
            service_description = f"{doc.specialty} • {doc.clinic_name or 'Healvia Medical Sanctuary'}"
            if isinstance(metadata, dict):
                metadata["doctor_name"] = canonical_doc_name
                if isinstance(metadata.get("booking_payload"), dict):
                    metadata["booking_payload"]["consultation_amount"] = unit_price
            items = [{
                "id": doc.id,
                "name": service_name,
                "description": service_description,
                "unit_price": unit_price,
                "quantity": 1,
                "subtotal": unit_price
            }]
            # Validate target slot before charging patient when booking_payload is provided
            bp_check = metadata.get("booking_payload") if isinstance(metadata, dict) else None
            if isinstance(bp_check, dict) and bp_check.get("date") and bp_check.get("start_time"):
                slots_info = get_available_slots(
                    doctor_id=doctor_id,
                    target_date_str=bp_check["date"],
                    consult_mode=bp_check.get("type", "all"),
                )
                req_start = str(bp_check["start_time"]).strip()
                matching = [s for s in (slots_info.get("slots") or []) if s.get("start_time") == req_start]
                if not slots_info.get("available") or not matching:
                    # Also check if held by this exact patient (under user_id or PatientProfile.id)
                    pat_profile_pre = db.query(PatientProfile).filter(
                        (PatientProfile.user_id == user_id) | (PatientProfile.id == user_id)
                    ).first()
                    candidate_patient_ids = [
                        pid for pid in {
                            user_id,
                            bp_check.get("patient_id"),
                            pat_profile_pre.id if pat_profile_pre else None,
                        } if pid
                    ]
                    own_hold_query = db.query(AppointmentSlotHold).filter(
                        AppointmentSlotHold.doctor_id == doctor_id,
                        AppointmentSlotHold.patient_id.in_(candidate_patient_ids),
                        AppointmentSlotHold.date == bp_check["date"],
                        AppointmentSlotHold.start_time == req_start,
                        AppointmentSlotHold.status == "held",
                        AppointmentSlotHold.expires_at > datetime.utcnow()
                    )
                    if bp_check.get("hold_id"):
                        own_hold = own_hold_query.filter(
                            AppointmentSlotHold.id == str(bp_check["hold_id"])
                        ).first() or own_hold_query.first()
                    else:
                        own_hold = own_hold_query.first()
                    if not own_hold:
                        raise ValueError(slots_info.get("reason") or "Selected consultation slot is no longer available. Please choose another slot.")
        elif items:
            calculated_subtotal = 0.0
            for itm in items:
                u_p = float(itm.get("unit_price", 0))
                qty = int(itm.get("quantity", 1))
                itm["subtotal"] = round(u_p * qty, 2)
                calculated_subtotal += itm["subtotal"]
            unit_price = calculated_subtotal
        else:
            unit_price = float(payload.get("amount", 800.0))
            items = [{
                "name": "General Medical Consultation",
                "unit_price": unit_price,
                "quantity": 1,
                "subtotal": unit_price
            }]

        subtotal = round(sum(i.get("subtotal", i.get("unit_price", 0)) for i in items), 2)

        # Taxes: Automatic 18% GST calculation removed per policy (0% tax)
        tax_rate = 0.0
        tax_amount = 0.0

        # Platform Convenience Fee: Configurable (default Rs 10, supports 5, 10, 15)
        platform_fee = get_platform_fee()

        # Discounts: Optional validated promo code discount
        discount_code = (payload.get("coupon_code") or "").strip().upper()
        discount_amount = 0.0
        if discount_code in ("HEALVIA10", "WELCOME10", "MEDIVERSE10"):
            discount_amount = round(subtotal * 0.10, 2) # 10% discount
        elif discount_code in ("HEALTHFIRST", "FIRSTFREE"):
            discount_amount = min(subtotal, 100.0) # Flat Rs 100 off

        # Total Payable Amount: Doctor Subtotal + Platform Fee - Discounts
        total_amount = round(max(subtotal + platform_fee - discount_amount, 1.0), 2)
        amount_paise = int(round(total_amount * 100))

        # 2. Generate Unique Order Identifiers
        today_str = datetime.utcnow().strftime("%Y%m%d")
        order_ref = f"ORD-{today_str}-{uuid.uuid4().hex[:6].upper()}"
        # Cashfree order_id max 50 chars alphanumeric, hyphen, underscore
        cf_order_id = f"cf_ord_{uuid.uuid4().hex[:16]}"

        # 3. Determine Payment Mode & Validate Cashfree Configuration up front (no silent downgrade)
        payment_mode = get_payment_mode()
        cf_cfg = get_cashfree_config(require_valid=(payment_mode != "mock"))

        # Resolve Patient Profile ID for consistent ownership across dashboards
        pat_profile = db.query(PatientProfile).filter(
            (PatientProfile.user_id == user_id) | (PatientProfile.id == user_id)
        ).first()
        resolved_patient_id = pat_profile.id if pat_profile else user_id

        # 4. Create Internal Order Record
        if metadata is None:
            metadata = {}
        metadata["subtotal"] = subtotal
        metadata["platform_fee"] = platform_fee
        metadata["total_amount"] = total_amount
        metadata["consultation_amount"] = subtotal
        metadata["patient_id"] = resolved_patient_id
        if isinstance(metadata.get("booking_payload"), dict):
            metadata["booking_payload"]["patient_id"] = metadata["booking_payload"].get("patient_id") or resolved_patient_id
            metadata["booking_payload"]["consultation_amount"] = subtotal
            metadata["booking_payload"]["platform_fee"] = platform_fee
            metadata["booking_payload"]["total_amount"] = total_amount

        order = Order(
            id=f"ord-{uuid.uuid4().hex[:12]}",
            order_reference=order_ref,
            user_id=user_id,
            booking_id=metadata.get("booking_id"),
            payment_mode=payment_mode,
            service_type=service_type,
            items=items,
            subtotal=subtotal,
            tax_rate=tax_rate,
            tax_amount=tax_amount,
            discount_amount=discount_amount,
            total_amount=total_amount,
            currency="INR",
            payment_status="PENDING",
            order_status="created",
            cf_order_id=cf_order_id,
            razorpay_order_id=cf_order_id, # for backwards compatibility
            metadata_json=metadata,
            created_at=datetime.utcnow()
        )
        db.add(order)
        db.flush()

        # 5. Fetch Patient / Customer Details
        user = db.query(User).filter_by(id=user_id).first()
        customer_name = payload.get("patient_name") or (user.full_name if user else "Valued Patient")
        customer_email = payload.get("patient_email") or (user.email if user else "patient@healvia.org")
        customer_phone = payload.get("patient_phone") or (user.phone if user else "9876543210")

        customer_details = {
            "customer_id": user_id,
            "customer_name": customer_name,
            "customer_email": customer_email,
            "customer_phone": customer_phone
        }

        # Return and webhook notification URLs (HTTPS enforced in Cashfree Production)
        gateway_urls = _get_gateway_urls(cf_cfg["is_production"])
        frontend_app_url = gateway_urls["frontend_app_url"]
        notify_url = gateway_urls["notify_url"]

        cf_payment_methods, normalized_payment_method = _resolve_cashfree_order_payment_methods(
            payload.get("payment_method") or (metadata.get("payment_method") if isinstance(metadata, dict) else None)
        )
        order_meta = {
            "return_url": f"{frontend_app_url}/payment/success?order_id={cf_order_id}",
            "notify_url": notify_url,
            "payment_methods": cf_payment_methods
        }

        notes = {
            "order_id": order.id,
            "order_reference": order_ref,
            "user_id": user_id,
            "service_type": service_type,
            "payment_mode": payment_mode,
            "selected_payment_method": normalized_payment_method,
            "subtotal": subtotal,
            "platform_fee": platform_fee,
            "total_amount": total_amount
        }
        if doctor_id:
            notes["doctor_id"] = doctor_id

        # 6. Generate Cashfree Order or Mock Mode Session
        payment_session_id = None
        if payment_mode == "mock":
            payment_session_id = f"session_mock_{uuid.uuid4().hex}"
        else:
            cf_order_res = create_cashfree_order_api(
                order_id=cf_order_id,
                amount=total_amount,
                currency="INR",
                customer_details=customer_details,
                order_meta=order_meta,
                order_note=f"Healvia Consultation {order_ref} (Fee: Rs {subtotal} + Platform: Rs {platform_fee})"
            )
            payment_session_id = cf_order_res.get("payment_session_id")
            if not payment_session_id:
                raise ValueError("Cashfree failed to return a valid payment_session_id.")

        # 7. Create Payment Record
        payment = Payment(
            id=f"pay-{uuid.uuid4().hex[:12]}",
            user_id=user_id,
            order_id=order.id,
            booking_id=metadata.get("booking_id"),
            payment_mode=payment_mode,
            cf_order_id=cf_order_id,
            payment_session_id=payment_session_id,
            razorpay_order_id=cf_order_id, # for backwards compatibility
            amount=total_amount,
            amount_paise=amount_paise,
            currency="INR",
            payment_method="mock" if payment_mode == "mock" else normalized_payment_method,
            payment_status="CREATED",
            signature_verified=False,
            webhook_event_ids=[],
            notes=notes,
            created_at=datetime.utcnow()
        )
        db.add(payment)
        db.flush()

        # Link payment back to order
        order.payment_id = payment.id
        order.payment_session_id = payment_session_id

        _commit_with_retry(db)

        cashfree_env = "production" if cf_cfg["is_production"] else "sandbox"

        logger.info(
            "[Cashfree Order] env=%s api_host=%s sdk_mode=%s credentials_present=%s order_id=%s cf_order_id=%s session_created=%s",
            cf_cfg["environment"],
            cf_cfg["base_url"],
            cashfree_env,
            bool(cf_cfg.get("app_id") and cf_cfg.get("secret_key")),
            order.id,
            cf_order_id,
            bool(payment_session_id),
        )

        return {
            "success": True,
            "payment_mode": payment_mode,
            "is_mock": (payment_mode == "mock"),
            "order_id": order.id,
            "order_reference": order.order_reference,
            "payment_id": payment.id,
            "cf_order_id": cf_order_id,
            "payment_session_id": payment_session_id,
            # Backwards compatibility fields
            "razorpay_order_id": cf_order_id,
            "key_id": "cashfree_active",
            "amount": total_amount,
            "amount_paise": amount_paise,
            "currency": "INR",
            "cashfree_environment": cashfree_env,
            "selected_payment_method": normalized_payment_method,
            "allowed_payment_methods": cf_payment_methods,
            "message": "Test Mode – No real payment will be processed." if payment_mode == "mock" else "Cashfree payment order initialized.",
            "breakdown": {
                "items": items,
                "subtotal": subtotal,
                "platform_fee": platform_fee,
                "tax_rate": tax_rate,
                "tax_amount": tax_amount,
                "discount_amount": discount_amount,
                "total_amount": total_amount
            },
            "customer_details": customer_details,
            "service_type": service_type
        }
    except Exception as e:
        db.rollback()
        logger.error(f"Failed to create payment order: {e}", exc_info=True)
        return {"success": False, "error": str(e)}
    finally:
        db.close()


def _is_placeholder_email(email_addr: Optional[str]) -> bool:
    clean = (email_addr or "").strip().lower()
    if not clean or "@" not in clean:
        return True
    return clean.endswith("@mediverse.org") or clean.endswith("@healvia.org") or clean == "patient@example.com"


def _build_appointment_summary(db, apt: Appointment) -> Dict[str, Any]:
    """Serializes Appointment consistently with linked doctor email & payment breakdown."""
    doc_user = db.query(User).filter_by(doctor_id=apt.doctor_id).first()
    doc_email = doc_user.email.strip() if doc_user and doc_user.email and not _is_placeholder_email(doc_user.email) else ""
    if not doc_email and apt.doctor_id:
        try:
            app_row = (
                db.query(DoctorVerificationApplication)
                .filter_by(doctor_id=apt.doctor_id)
                .order_by(DoctorVerificationApplication.created_at.desc())
                .first()
            )
            if app_row and isinstance(app_row.personal_info, dict):
                cand = (app_row.personal_info.get("email") or "").strip()
                if cand and not _is_placeholder_email(cand):
                    doc_email = cand
        except Exception:
            pass
    doc_phone = doc_user.phone if doc_user else "+91 98401 23456"
    shared_count = 0
    try:
        try:
            from backend.app.db.models import AppointmentDocumentShare
            from backend.app.dependencies.auth import is_appointment_confirmed_for_sharing
        except ImportError:
            from app.db.models import AppointmentDocumentShare
            from app.dependencies.auth import is_appointment_confirmed_for_sharing
        if is_appointment_confirmed_for_sharing(db, apt):
            shared_count = (
                db.query(AppointmentDocumentShare)
                .filter(
                    AppointmentDocumentShare.appointment_id == apt.id,
                    AppointmentDocumentShare.status == "active",
                    AppointmentDocumentShare.consent_given == True,
                    AppointmentDocumentShare.revoked_at.is_(None),
                )
                .count()
            )
    except Exception:
        shared_count = 0
    return {
        "id": apt.id,
        "appointment_id": apt.id,
        "reference": apt.appointment_reference,
        "appointment_reference": apt.appointment_reference,
        "doctor_id": apt.doctor_id,
        "doctor_name": apt.doctor_name,
        "doctor_specialty": apt.doctor_specialty,
        "doctor_avatar": apt.doctor_avatar,
        "doctor_email": doc_email,
        "doctor_phone": doc_phone,
        "patient_id": apt.patient_id,
        "patient_name": apt.patient_name,
        "patient_email": apt.patient_email,
        "patient_phone": apt.patient_phone,
        "date": apt.date,
        "time": apt.time,
        "start_time": apt.start_time,
        "end_time": apt.end_time,
        "type": apt.type,
        "status": apt.status,
        "appointment_status": apt.status,
        "fee": apt.total_amount if apt.total_amount is not None else apt.fee,
        "consultation_amount": apt.consultation_amount,
        "platform_fee": apt.platform_fee,
        "total_amount": apt.total_amount if apt.total_amount is not None else apt.fee,
        "order_id": apt.order_id,
        "cf_order_id": apt.cf_order_id,
        "payment_id": apt.payment_id,
        "payment_reference": apt.payment_reference,
        "payment_status": apt.payment_status,
        "clinic_name": apt.clinic_name,
        "meeting_room_id": apt.meeting_room_id,
        "meeting_link": apt.meeting_link,
        "symptoms": apt.symptoms,
        "notes": apt.notes,
        "shared_documents_count": shared_count,
        "booking_timestamp": apt.booking_timestamp.isoformat() if apt.booking_timestamp else (apt.created_at.isoformat() if apt.created_at else None),
    }


def _resolve_patient_contact(db, user_id: str, order: Optional[Order], booking_payload: Optional[Dict[str, Any]]) -> Dict[str, str]:
    bp = booking_payload if isinstance(booking_payload, dict) else {}
    u = db.query(User).filter_by(id=user_id).first() if user_id else None
    pat = db.query(PatientProfile).filter((PatientProfile.user_id == user_id) | (PatientProfile.id == user_id)).first() if user_id else None
    meta = (order.metadata_json or {}) if order and isinstance(order.metadata_json, dict) else {}
    bp_email = (bp.get("patient_email") or "").strip()
    pat_email = (pat.email if pat and pat.email else "").strip()
    u_email = (u.email if u and u.email else "").strip()
    resolved_email = (
        (bp_email if not _is_placeholder_email(bp_email) else "")
        or (u_email if not _is_placeholder_email(u_email) else "")
        or (pat_email if not _is_placeholder_email(pat_email) else "")
        or bp_email
        or pat_email
        or u_email
        or ""
    )
    return {
        "patient_id": bp.get("patient_id") or meta.get("patient_id") or (pat.id if pat else user_id) or "",
        "patient_name": bp.get("patient_name") or (pat.full_name if pat else None) or (u.full_name if u else "Patient"),
        "patient_email": resolved_email,
        "patient_phone": bp.get("patient_phone") or (pat.phone if pat else None) or (u.phone if u else "+91 98401 23456"),
    }


def _commit_with_retry(db) -> None:
    """Commits the current SQLAlchemy session with bounded retry on transient SQLite lock errors."""
    run_sqlite_write_with_retry(db.commit)


def _finalize_verified_payment_and_booking(
    db,
    payment: Payment,
    order: Order,
    *,
    resolved_payment_id: str,
    payment_method: str,
    gateway_amount: Optional[Any] = None,
    gateway_currency: Optional[str] = None,
    payment_completion_time: Optional[str] = None,
    bank_reference: Optional[str] = None,
    booking_payload_override: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Shared atomic finalization & reconciliation engine for Cashfree payments:
      1. Strictly verifies amount & currency against expected Order total.
      2. Persists Payment=SUCCESS & Order=confirmed BEFORE booking attempt so paid funds are NEVER rolled back.
      3. Creates Appointment idempotently (no duplicates) OR marks REQUIRES_RECONCILIATION safely.
      4. Dispatches strictly separated emails AFTER DB commit (PAYMENT_SUCCESS -> Patient ONLY;
         APPOINTMENT_CONFIRMED -> Patient + Doctor).
    """
    # 1. Amount & Currency Verification
    def _fail_mismatch(err_msg: str) -> Dict[str, Any]:
        logger.error(f"[Payment Verification] {err_msg}")
        payment.payment_status = "FAILED"
        payment.failure_reason = err_msg
        payment.reconciliation_status = "REQUIRES_MANUAL_RESOLUTION"
        payment.reconciliation_reason = err_msg
        payment.updated_at = datetime.utcnow()
        order.payment_status = "FAILED"
        order.updated_at = datetime.utcnow()
        _commit_with_retry(db)
        return {"success": False, "status": "FAILED", "error": err_msg}

    if gateway_currency and str(gateway_currency).upper() != (order.currency or "INR").upper():
        return _fail_mismatch(f"Payment currency mismatch: gateway reported {gateway_currency}, expected {order.currency}.")

    if gateway_amount is not None:
        try:
            g_val = float(gateway_amount)
        except (ValueError, TypeError):
            return _fail_mismatch(f"Invalid gateway amount format reported: {gateway_amount}.")
        if abs(g_val - float(order.total_amount)) > 0.01:
            return _fail_mismatch(f"Payment amount mismatch: gateway reported Rs {g_val}, expected Rs {order.total_amount}.")

    # 2. Persist Verified Payment FIRST (never lose paid funds even if booking fails!)
    was_reconciling = payment.reconciliation_status in ("PENDING", "REQUIRES_MANUAL_RESOLUTION")
    payment.cf_payment_id = str(resolved_payment_id)
    payment.razorpay_payment_id = str(resolved_payment_id)
    if payment_method:
        payment.payment_method = payment_method
    payment.payment_status = "SUCCESS"
    payment.signature_verified = True
    if bank_reference:
        payment.bank_reference = str(bank_reference)
    if payment_completion_time:
        payment.payment_completion_time = str(payment_completion_time)
    payment.updated_at = datetime.utcnow()

    order.payment_status = "SUCCESS"
    if order.order_status not in ("confirmed", "REQUIRES_RECONCILIATION"):
        order.order_status = "confirmed"
    order.updated_at = datetime.utcnow()
    _commit_with_retry(db)
    db.refresh(payment)
    db.refresh(order)

    meta = order.metadata_json if isinstance(order.metadata_json, dict) else {}
    target_bp = dict(booking_payload_override or meta.get("booking_payload") or {})
    contact = _resolve_patient_contact(db, payment.user_id, order, target_bp)
    doctor_name = meta.get("doctor_name") or (
        order.items[0].get("name", "").replace("Consultation with ", "") if order.items else "Consulting Doctor"
    )

    # 3. Check existing linked Appointment (strict idempotency: no duplicate appointments)
    apt = None
    if payment.booking_id:
        apt = db.query(Appointment).filter_by(id=payment.booking_id).first()
    if not apt:
        apt = db.query(Appointment).filter(
            (Appointment.payment_id == payment.id) |
            (Appointment.cf_order_id == (payment.cf_order_id or "")) |
            (Appointment.payment_reference == (payment.cf_payment_id or ""))
        ).first()

    apt_dict = None
    reconciliation_required = False
    reconciliation_error = None

    if apt:
        # Ensure linkage columns are synced
        changed = False
        if not apt.payment_id:
            apt.payment_id = payment.id
            changed = True
        if not apt.order_id:
            apt.order_id = order.id
            changed = True
        if not apt.cf_order_id:
            apt.cf_order_id = payment.cf_order_id
            changed = True
        if apt.consultation_amount is None:
            apt.consultation_amount = float(order.subtotal or 0.0)
            apt.platform_fee = float(meta.get("platform_fee", 10.0))
            apt.total_amount = float(order.total_amount or payment.amount)
            changed = True
        if payment.booking_id != apt.id:
            payment.booking_id = apt.id
            order.booking_id = apt.id
            changed = True
        if (apt.status or "").lower() in ("pending", "payment_pending", "created"):
            apt.status = "confirmed"
            changed = True
        if (apt.payment_status or "").upper() not in ("SUCCESS", "TEST_SUCCESS", "PAID"):
            apt.payment_status = "SUCCESS"
            changed = True
        if changed:
            _commit_with_retry(db)

        # Promote any pending medical document shares held until verified confirmation
        try:
            try:
                from backend.app.services.document_sharing_service import (
                    activate_pending_shares_for_appointment,
                    dispatch_document_shared_notifications,
                )
            except ImportError:
                from app.services.document_sharing_service import (
                    activate_pending_shares_for_appointment,
                    dispatch_document_shared_notifications,
                )
            promoted = activate_pending_shares_for_appointment(db, apt)
            if promoted:
                _commit_with_retry(db)
                dispatch_document_shared_notifications(apt, promoted, notify_patient=False)
        except Exception as e_share:
            logger.warning(f"[Document Sharing] Non-fatal share activation warning: {e_share}")

        apt_dict = _build_appointment_summary(db, apt)
    elif target_bp and target_bp.get("doctor_id") and target_bp.get("date"):
        target_bp["order_id"] = order.id
        target_bp["cf_order_id"] = payment.cf_order_id
        target_bp["payment_id"] = payment.id
        target_bp["payment_reference"] = payment.cf_payment_id or payment.cf_order_id
        target_bp["payment_status"] = "SUCCESS"
        target_bp["status"] = "confirmed"
        target_bp["patient_id"] = contact["patient_id"]
        target_bp["patient_name"] = contact["patient_name"]
        target_bp["patient_email"] = contact["patient_email"]
        target_bp["patient_phone"] = contact["patient_phone"]
        target_bp["consultation_amount"] = float(order.subtotal or 0.0)
        target_bp["platform_fee"] = float(meta.get("platform_fee", 10.0))
        target_bp["total_amount"] = float(order.total_amount or payment.amount)
        target_bp["fee"] = float(order.total_amount or payment.amount)

        try:
            target_bp["user_id"] = payment.user_id
            booking_res = book_appointment_atomic(target_bp)
            if booking_res.get("success") and booking_res.get("appointment"):
                apt_dict = booking_res["appointment"]
                apt_id = apt_dict.get("id")
                payment.booking_id = apt_id
                order.booking_id = apt_id
                order.order_status = "confirmed"
                payment.reconciliation_status = "RECOVERED" if was_reconciling else "NONE"
                payment.reconciliation_reason = None
                _commit_with_retry(db)
            else:
                reconciliation_required = True
                reconciliation_error = booking_res.get("error") or "Slot could not be reserved atomically after payment."
        except Exception as book_err:
            reconciliation_required = True
            reconciliation_error = str(book_err)

        if reconciliation_required:
            logger.error(f"[Payment Reconciliation] Payment {payment.id} succeeded, booking requires reconciliation: {reconciliation_error}")
            payment.reconciliation_status = "REQUIRES_MANUAL_RESOLUTION"
            payment.reconciliation_reason = reconciliation_error
            payment.updated_at = datetime.utcnow()
            order.order_status = "REQUIRES_RECONCILIATION"
            order.updated_at = datetime.utcnow()
            # Record in-app patient notification so patient is informed honestly (no false confirmation!)
            try:
                db.add(PatientNotification(
                    id=f"pn-{uuid.uuid4().hex[:12]}",
                    patient_id=contact["patient_id"],
                    title="Payment Received – Booking Reconciliation Required",
                    message=(
                        f"Your payment of INR {order.total_amount:.2f} (Ref: {payment.cf_payment_id}) succeeded, "
                        f"but the slot could not be confirmed automatically ({reconciliation_error}). "
                        f"Our system flagged this for safe reconciliation or refund."
                    ),
                    type="warning",
                    action_url="/patient/payments",
                    created_at=datetime.utcnow(),
                ))
            except Exception:
                pass
            _commit_with_retry(db)

    # 4. Event-Separated Email Dispatch (strictly post-commit, idempotent via EmailNotificationLog)
    email_results: Dict[str, Any] = {}
    payment_dict = payment.to_dict()
    order_dict = order.to_dict()

    # Event A: PAYMENT_SUCCESS -> Patient ONLY (Receipt / Acknowledgement)
    if contact.get("patient_email"):
        try:
            email_results["payment_receipt_patient"] = dispatch_payment_success_email(
                payment=payment_dict,
                order=order_dict,
                patient_name=contact["patient_name"],
                patient_email=contact["patient_email"],
                doctor_name=(apt_dict.get("doctor_name") if apt_dict else doctor_name),
                appointment_reference=(apt_dict.get("appointment_reference") if apt_dict else order.order_reference),
                appointment_id=(apt_dict.get("id") if apt_dict else order.id),
            )
        except Exception as e_pay:
            logger.warning(f"[Email] Non-fatal PAYMENT_SUCCESS dispatch issue: {e_pay}")

    # Event B: APPOINTMENT_CONFIRMED -> Patient + Doctor (strictly ONLY if DB Appointment exists & confirmed!)
    if apt_dict and not reconciliation_required:
        try:
            conf_emails = dispatch_appointment_confirmed_emails(apt_dict)
            email_results["appointment_confirmation"] = conf_emails
        except Exception as e_apt:
            logger.warning(f"[Email] Non-fatal APPOINTMENT_CONFIRMED dispatch issue: {e_apt}")

    db.refresh(payment)
    db.refresh(order)

    if reconciliation_required:
        return {
            "success": True,
            "payment_verified": True,
            "reconciliation_required": True,
            "status": "REQUIRES_RECONCILIATION",
            "message": (
                "Payment was verified as SUCCESS, but automatic appointment booking failed. "
                "Payment is preserved and flagged for safe reconciliation or refund."
            ),
            "reconciliation_error": reconciliation_error,
            "payment": payment.to_dict(),
            "order": order.to_dict(),
            "appointment": None,
            "email_results": email_results,
        }

    return {
        "success": True,
        "payment_verified": True,
        "reconciliation_required": False,
        "status": "SUCCESS",
        "message": "Payment successfully verified with Cashfree and appointment confirmed.",
        "payment": payment.to_dict(),
        "order": order.to_dict(),
        "appointment": apt_dict,
        "email_results": email_results,
    }


def verify_and_confirm_payment(
    user_id: str,
    payload: Dict[str, Any]
) -> Dict[str, Any]:
    """
    Verifies payment with Cashfree (or validates Mock Mode).
    Upon verified successful payment:
      1. Updates Payment to 'SUCCESS' and records verification timestamp.
      2. Updates Order to 'confirmed' and 'SUCCESS'.
      3. Atomically confirms associated healthcare appointment slot.
      4. Dispatches doctor notification alerts.
    """
    db = SessionLocal()
    try:
        order_id = payload.get("order_id")
        cf_order_id = payload.get("cf_order_id") or payload.get("razorpay_order_id")
        cf_payment_id = payload.get("cf_payment_id") or payload.get("razorpay_payment_id")
        payment_method = payload.get("payment_method", "upi")
        booking_payload = payload.get("booking_payload")

        # 1. Fetch Payment & Order
        payment = None
        if cf_order_id:
            payment = db.query(Payment).filter(
                (Payment.cf_order_id == cf_order_id) |
                (Payment.razorpay_order_id == cf_order_id)
            ).first()
        if not payment and order_id:
            payment = db.query(Payment).filter(
                (Payment.order_id == order_id) |
                (Payment.id == order_id)
            ).first()

        if not payment:
            raise ValueError("Payment record associated with this order was not found.")

        if not user_id:
            raise PermissionError("Authentication required to verify this payment.")
        caller = db.query(User).filter_by(id=user_id).first()
        if payment.user_id != user_id and (not caller or (caller.role or "").lower() != "admin"):
            raise PermissionError("Forbidden: Unauthorized to verify this payment.")

        order = db.query(Order).filter_by(id=payment.order_id).first()
        if not order:
            raise ValueError("Associated order record not found.")

        server_payment_mode = get_payment_mode()
        is_mock_request = (
            payload.get("payment_mode") == "mock"
            or payment.payment_mode == "mock"
            or (order and order.payment_mode == "mock")
            or (cf_payment_id and str(cf_payment_id).startswith("TEST-PAY-"))
        )

        # -------------------------------------------------------------------------
        # Branch A: Dummy / Test Mock Payment Mode
        # -------------------------------------------------------------------------
        if is_mock_request:
            if server_payment_mode != "mock":
                raise ValueError("Mock payment execution is strictly prohibited when server is in cashfree mode or in production.")

            dummy_txn_id = payload.get("dummy_transaction_id") or cf_payment_id
            if not dummy_txn_id or not str(dummy_txn_id).startswith("TEST-PAY-"):
                dummy_txn_id = f"TEST-PAY-{uuid.uuid4().hex[:8].upper()}"

            # Idempotency Check
            if payment.payment_status in ("test_success", "SUCCESS") and payment.booking_id:
                apt = db.query(Appointment).filter_by(id=payment.booking_id).first()
                apt_details = _build_appointment_summary(db, apt) if apt else None
                mock_emails: Dict[str, Any] = {}
                meta = order.metadata_json if isinstance(order.metadata_json, dict) else {}
                contact = _resolve_patient_contact(db, payment.user_id, order, meta.get("booking_payload"))
                if contact.get("patient_email"):
                    try:
                        mock_emails["payment_receipt_patient"] = dispatch_payment_success_email(
                            payment=payment.to_dict(),
                            order=order.to_dict(),
                            patient_name=contact["patient_name"],
                            patient_email=contact["patient_email"],
                            doctor_name=(apt_details.get("doctor_name") if apt_details else meta.get("doctor_name", "Consulting Doctor")),
                            appointment_reference=(apt_details.get("appointment_reference") if apt_details else order.order_reference),
                            appointment_id=(apt_details.get("id") if apt_details else order.id),
                        )
                    except Exception as e_pay:
                        logger.warning(f"[Email] Non-fatal mock PAYMENT_SUCCESS dispatch issue: {e_pay}")
                if apt_details:
                    try:
                        mock_emails["appointment_confirmation"] = dispatch_appointment_confirmed_emails(apt_details)
                    except Exception as e_apt:
                        logger.warning(f"[Email] Non-fatal mock APPOINTMENT_CONFIRMED dispatch issue: {e_apt}")
                return {
                    "success": True,
                    "payment_mode": "mock",
                    "is_mock": True,
                    "transaction_id": dummy_txn_id,
                    "message": "Payment already confirmed and verified (Test Mode).",
                    "payment": payment.to_dict(),
                    "order": order.to_dict(),
                    "appointment": apt_details,
                    "email_results": mock_emails,
                }

            payment.payment_mode = "mock"
            payment.payment_status = "test_success"
            payment.cf_payment_id = dummy_txn_id
            payment.razorpay_payment_id = dummy_txn_id
            payment.payment_method = payment_method or "mock"
            payment.signature_verified = True
            payment.updated_at = datetime.utcnow()

            order.payment_mode = "mock"
            order.payment_status = "test_success"
            order.order_status = "confirmed"
            order.updated_at = datetime.utcnow()

            # Atomically confirm appointment
            appointment_result = None
            target_booking_payload = booking_payload or (order.metadata_json.get("booking_payload") if order.metadata_json else None)
            if target_booking_payload:
                target_booking_payload = dict(target_booking_payload)
                target_booking_payload["user_id"] = payment.user_id
                target_booking_payload["order_id"] = order.id
                target_booking_payload["payment_id"] = payment.id
                target_booking_payload["payment_reference"] = dummy_txn_id
                target_booking_payload["payment_status"] = "test_success"
                target_booking_payload["fee"] = order.total_amount
                booking_res = book_appointment_atomic(target_booking_payload)
                if booking_res.get("success"):
                    apt_info = booking_res.get("appointment", {})
                    payment.booking_id = apt_info.get("id")
                    order.booking_id = apt_info.get("id")
                    appointment_result = apt_info
                else:
                    raise ValueError(booking_res.get("error", "Failed to atomically reserve appointment slot."))

            _commit_with_retry(db)
            db.refresh(payment)
            db.refresh(order)

            mock_emails: Dict[str, Any] = {}
            meta = order.metadata_json if isinstance(order.metadata_json, dict) else {}
            contact = _resolve_patient_contact(db, payment.user_id, order, target_booking_payload)
            doc_name_mock = (
                (appointment_result.get("doctor_name") if appointment_result else None)
                or meta.get("doctor_name")
                or "Consulting Doctor"
            )
            if contact.get("patient_email"):
                try:
                    mock_emails["payment_receipt_patient"] = dispatch_payment_success_email(
                        payment=payment.to_dict(),
                        order=order.to_dict(),
                        patient_name=contact["patient_name"],
                        patient_email=contact["patient_email"],
                        doctor_name=doc_name_mock,
                        appointment_reference=(
                            appointment_result.get("appointment_reference") if appointment_result else order.order_reference
                        ),
                        appointment_id=(appointment_result.get("id") if appointment_result else order.id),
                    )
                except Exception as e_pay:
                    logger.warning(f"[Email] Non-fatal mock PAYMENT_SUCCESS dispatch issue: {e_pay}")
            if appointment_result:
                try:
                    mock_emails["appointment_confirmation"] = dispatch_appointment_confirmed_emails(appointment_result)
                except Exception as e_apt:
                    logger.warning(f"[Email] Non-fatal mock APPOINTMENT_CONFIRMED dispatch issue: {e_apt}")

            return {
                "success": True,
                "payment_mode": "mock",
                "is_mock": True,
                "transaction_id": dummy_txn_id,
                "message": "Test Mode payment successfully simulated and appointment confirmed.",
                "payment": payment.to_dict(),
                "order": order.to_dict(),
                "appointment": appointment_result,
                "email_results": mock_emails,
            }

        # -------------------------------------------------------------------------
        # Branch B: Cashfree Gateway Verification
        # -------------------------------------------------------------------------
        # Idempotency Check: If already confirmed WITH linked Appointment, return immediately (still idempotently ensures emails)
        if payment.payment_status == "SUCCESS" and payment.signature_verified and payment.booking_id:
            return _finalize_verified_payment_and_booking(
                db,
                payment,
                order,
                resolved_payment_id=payment.cf_payment_id or cf_payment_id or payment.id,
                payment_method=payment.payment_method or payment_method,
                gateway_amount=order.total_amount,
                gateway_currency=order.currency,
                payment_completion_time=payment.payment_completion_time,
                bank_reference=payment.bank_reference,
                booking_payload_override=booking_payload,
            )

        active_cf_order_id = payment.cf_order_id or cf_order_id
        if not active_cf_order_id:
            raise ValueError("No Cashfree order_id found for verification.")

        # 2. Server-side verification with Cashfree APIs
        is_verified_paid = (payment.payment_status == "SUCCESS" and payment.signature_verified)
        resolved_payment_id = payment.cf_payment_id or cf_payment_id or f"cf_pay_{uuid.uuid4().hex[:12]}"
        gateway_amount = order.total_amount if is_verified_paid else None
        gateway_currency = order.currency if is_verified_paid else None
        completion_time = payment.payment_completion_time
        bank_ref = payment.bank_reference

        cf_order_data = get_cashfree_order_api(active_cf_order_id)
        order_status = (cf_order_data.get("order_status") or "").upper()

        if order_status == "PAID":
            is_verified_paid = True
            if cf_order_data.get("order_amount") is not None:
                gateway_amount = cf_order_data.get("order_amount")
            if cf_order_data.get("order_currency"):
                gateway_currency = cf_order_data.get("order_currency")

            payments_list = get_cashfree_payments_api(active_cf_order_id)
            if payments_list:
                for p in payments_list:
                    if (p.get("payment_status") or "").upper() == "SUCCESS":
                        resolved_payment_id = str(p.get("cf_payment_id") or p.get("payment_id") or resolved_payment_id)
                        payment_method = p.get("payment_group") or payment_method
                        completion_time = p.get("payment_completion_time") or p.get("payment_time") or completion_time
                        bank_ref = p.get("bank_reference") or bank_ref
                        if p.get("payment_amount") is not None:
                            gateway_amount = p.get("payment_amount")
                        if p.get("payment_currency"):
                            gateway_currency = p.get("payment_currency")
                        break

        verify_cfg = get_cashfree_config(require_valid=False)
        logger.info(
            "[Cashfree Verify] env=%s api_host=%s cf_order_id=%s gateway_status=%s verified=%s",
            verify_cfg["environment"],
            verify_cfg["base_url"],
            active_cf_order_id,
            order_status or "UNKNOWN",
            is_verified_paid,
        )

        if not is_verified_paid:
            if order_status in ("EXPIRED", "TERMINATED", "FAILED"):
                payment.payment_status = "FAILED"
                payment.failure_reason = f"Cashfree order status is {order_status}."
                payment.updated_at = datetime.utcnow()
                order.payment_status = "FAILED"
                order.updated_at = datetime.utcnow()
                _commit_with_retry(db)

                # Release held slot if hold_id exists
                meta = order.metadata_json if isinstance(order.metadata_json, dict) else {}
                bp = booking_payload or meta.get("booking_payload") or {}
                hold_id = bp.get("hold_id")
                if hold_id:
                    try:
                        release_slot_hold(hold_id)
                    except Exception:
                        pass

                contact = _resolve_patient_contact(db, payment.user_id, order, bp)
                doc_name = meta.get("doctor_name") or "Consulting Doctor"
                if contact.get("patient_email"):
                    try:
                        dispatch_payment_failed_email(
                            payment=payment.to_dict(),
                            order=order.to_dict(),
                            patient_name=contact["patient_name"],
                            patient_email=contact["patient_email"],
                            doctor_name=doc_name,
                            reason=payment.failure_reason,
                        )
                    except Exception:
                        pass

                return {
                    "success": False,
                    "error": f"Payment was not completed. Gateway order status: {order_status}",
                    "status": "FAILED"
                }

            return {
                "success": False,
                "error": "Payment has not yet been confirmed by Cashfree. Please wait a moment or retry.",
                "status": "PENDING"
            }

        # 3. Verified PAID: finalize Payment, Order, Appointment (or Reconciliation flag), & Event Emails
        final_res = _finalize_verified_payment_and_booking(
            db,
            payment,
            order,
            resolved_payment_id=resolved_payment_id,
            payment_method=payment_method,
            gateway_amount=gateway_amount,
            gateway_currency=gateway_currency,
            payment_completion_time=completion_time,
            bank_reference=bank_ref,
            booking_payload_override=booking_payload,
        )
        logger.info(f"[Cashfree] Payment verification outcome: {payment.id}, order={active_cf_order_id}, apt={payment.booking_id}, status={final_res.get('status')}")
        return final_res
    except Exception as e:
        db.rollback()
        logger.error(f"Error verifying Cashfree payment: {e}", exc_info=True)
        return {"success": False, "error": str(e)}
    finally:
        db.close()


def process_webhook_event(
    raw_body: bytes,
    signature_header: str,
    event_data: Dict[str, Any],
    timestamp_header: Optional[str] = None
) -> Dict[str, Any]:
    """
    Handles asynchronous Cashfree webhook events with signature validation,
    deterministic idempotency, amount/currency enforcement, reconciliation,
    and strictly separated email notifications.
    """
    # 1. Signature Verification
    if not verify_cashfree_webhook_signature(raw_body, signature_header, timestamp_header):
        logger.warning("[Cashfree Webhook] Signature verification failed.")
        return {"success": False, "error": "Invalid webhook signature", "status_code": 400}

    # 2. Extract Event Data cleanly
    data = event_data.get("data", {}) if isinstance(event_data, dict) else {}
    order_entity = data.get("order", {}) or {}
    payment_entity = data.get("payment", {}) or {}
    refund_entity = data.get("refund", {}) or {}

    event_type = event_data.get("type") or event_data.get("event") or ""
    cf_order_id = (
        order_entity.get("order_id")
        or refund_entity.get("order_id")
        or event_data.get("order_id")
    )
    cf_payment_id = (
        payment_entity.get("cf_payment_id")
        or payment_entity.get("payment_id")
        or refund_entity.get("cf_payment_id")
    )
    event_time = event_data.get("event_time") or payment_entity.get("payment_time") or ""

    # Deterministic idempotency key even if Cashfree webhook omits top-level event_id
    event_id = event_data.get("event_id") or (
        f"{event_type}:{cf_order_id or 'none'}:{cf_payment_id or refund_entity.get('cf_refund_id') or 'none'}:{event_time}"
    )

    if not cf_order_id and not cf_payment_id:
        return {"success": True, "message": "Ignored webhook without valid order or payment identifiers"}

    db = SessionLocal()
    try:
        payment = None
        if cf_order_id:
            payment = db.query(Payment).filter(
                (Payment.cf_order_id == cf_order_id) |
                (Payment.razorpay_order_id == cf_order_id)
            ).first()
        if not payment and cf_payment_id:
            payment = db.query(Payment).filter(
                (Payment.cf_payment_id == str(cf_payment_id)) |
                (Payment.razorpay_payment_id == str(cf_payment_id))
            ).first()

        if not payment:
            return {"success": True, "message": "Payment not tracked in local database"}

        # Idempotency Check: deduplicate processed webhook event IDs
        processed_events = list(payment.webhook_event_ids or [])
        if event_id in processed_events:
            return {
                "success": True,
                "duplicate": True,
                "message": "Duplicate webhook event skipped",
                "payment": payment.to_dict(),
                "booking_id": payment.booking_id,
            }

        processed_events.append(event_id)
        payment.webhook_event_ids = processed_events

        order = db.query(Order).filter_by(id=payment.order_id).first()
        if not order:
            _commit_with_retry(db)
            return {"success": True, "message": "Order missing for webhook payment"}

        # 3. State Machine Transitions based on Event Type
        if event_type in ("PAYMENT_SUCCESS_WEBHOOK", "payment.captured", "order.paid"):
            webhook_amount = payment_entity.get("payment_amount") or order_entity.get("order_amount")
            webhook_currency = payment_entity.get("payment_currency") or order_entity.get("order_currency")
            pay_method = payment_entity.get("payment_group") or payment.payment_method or "upi"
            comp_time = payment_entity.get("payment_completion_time") or payment_entity.get("payment_time") or event_time
            bank_ref = payment_entity.get("bank_reference")

            res = _finalize_verified_payment_and_booking(
                db,
                payment,
                order,
                resolved_payment_id=str(cf_payment_id or payment.cf_payment_id or cf_order_id),
                payment_method=pay_method,
                gateway_amount=webhook_amount,
                gateway_currency=webhook_currency,
                payment_completion_time=comp_time,
                bank_reference=bank_ref,
            )
            return {
                **res,
                "message": f"Cashfree webhook {event_type} handled successfully",
            }

        elif event_type in ("PAYMENT_FAILED_WEBHOOK", "PAYMENT_USER_DROPPED_WEBHOOK", "payment.failed"):
            payment.payment_status = "FAILED"
            payment.failure_reason = payment_entity.get("payment_message") or "Payment declined or cancelled at Cashfree"
            payment.updated_at = datetime.utcnow()
            order.payment_status = "FAILED"
            order.updated_at = datetime.utcnow()
            _commit_with_retry(db)

            meta = order.metadata_json if isinstance(order.metadata_json, dict) else {}
            bp = meta.get("booking_payload") or {}
            if bp.get("hold_id"):
                try:
                    release_slot_hold(bp["hold_id"])
                except Exception:
                    pass

            contact = _resolve_patient_contact(db, payment.user_id, order, bp)
            doc_name = meta.get("doctor_name") or "Consulting Doctor"
            if contact.get("patient_email"):
                try:
                    dispatch_payment_failed_email(
                        payment=payment.to_dict(),
                        order=order.to_dict(),
                        patient_name=contact["patient_name"],
                        patient_email=contact["patient_email"],
                        doctor_name=doc_name,
                        reason=payment.failure_reason,
                    )
                except Exception:
                    pass

            return {"success": True, "message": f"Cashfree webhook {event_type} handled successfully"}

        elif event_type in ("REFUND_STATUS_WEBHOOK", "refund.processed", "refund.created"):
            refund_status = (refund_entity.get("refund_status") or "").upper()
            if refund_status == "SUCCESS" or event_type == "refund.processed":
                payment.payment_status = "REFUNDED"
                payment.refund_status = "processed"
                payment.refund_amount = float(refund_entity.get("refund_amount") or payment.amount)
                payment.cf_refund_id = str(refund_entity.get("cf_refund_id") or refund_entity.get("refund_id") or payment.cf_refund_id or "")
                payment.refund_id = payment.cf_refund_id
                order.payment_status = "REFUNDED"
                order.order_status = "cancelled"
                if payment.booking_id:
                    apt = db.query(Appointment).filter_by(id=payment.booking_id).first()
                    if apt:
                        apt.status = "cancelled"
                        apt.payment_status = "refunded"
                        apt.cancellation_reason = "Payment refunded via Cashfree"
                payment.updated_at = datetime.utcnow()
                order.updated_at = datetime.utcnow()
                _commit_with_retry(db)

                meta = order.metadata_json if isinstance(order.metadata_json, dict) else {}
                contact = _resolve_patient_contact(db, payment.user_id, order, meta.get("booking_payload"))
                if contact.get("patient_email"):
                    try:
                        dispatch_refund_processed_email(
                            payment=payment.to_dict(),
                            order=order.to_dict(),
                            patient_name=contact["patient_name"],
                            patient_email=contact["patient_email"],
                            refund_amount=payment.refund_amount,
                            refund_id=payment.cf_refund_id or "REFUND",
                            reason="Refund settled via Cashfree",
                        )
                    except Exception:
                        pass
            else:
                if refund_status:
                    status_map = {
                        "PENDING": "pending",
                        "ONHOLD": "onhold",
                        "FAILED": "failed",
                        "CANCELLED": "cancelled",
                    }
                    payment.refund_status = status_map.get(refund_status, refund_status.lower())
                if refund_entity.get("refund_amount") is not None and payment.refund_amount is None:
                    payment.refund_amount = float(refund_entity.get("refund_amount"))
                cf_ref_id = str(refund_entity.get("cf_refund_id") or refund_entity.get("refund_id") or "")
                if cf_ref_id and not payment.cf_refund_id:
                    payment.cf_refund_id = cf_ref_id
                    payment.refund_id = cf_ref_id
                payment.updated_at = datetime.utcnow()
                _commit_with_retry(db)

        else:
            payment.updated_at = datetime.utcnow()
            _commit_with_retry(db)

        return {"success": True, "message": f"Cashfree webhook {event_type} handled successfully"}
    except Exception as e:
        db.rollback()
        logger.error(f"Error processing Cashfree webhook: {e}", exc_info=True)
        return {"success": False, "error": str(e), "status_code": 503 if is_sqlite_locked_error(e) else 500}
    finally:
        db.close()


def get_payment_status_by_id(
    payment_id: str,
    user_id: Optional[str] = None
) -> Dict[str, Any]:
    """
    Returns real-time payment status. Enforces user access control.
    If payment is CREATED/PENDING or SUCCESS-without-booking, queries Cashfree and
    runs full verification/reconciliation so redirect returns never leave orphan payments.
    """
    db = SessionLocal()
    try:
        payment = db.query(Payment).filter(
            (Payment.id == payment_id) |
            (Payment.cf_order_id == payment_id) |
            (Payment.razorpay_order_id == payment_id) |
            (Payment.order_id == payment_id)
        ).first()

        if not payment:
            return {"success": False, "error": "Payment record not found."}

        # Strict access control: patients only view own payments; doctors only view payments for their appointments; admin views all
        if not user_id:
            return {"success": False, "status_code": 401, "error": "Authentication required to view this transaction."}
        if payment.user_id != user_id:
            user = db.query(User).filter_by(id=user_id).first()
            u_role = (user.role or "").lower() if user else ""
            doctor_authorized = False
            if u_role == "doctor" and user.doctor_id and payment.booking_id:
                apt_rel = db.query(Appointment).filter_by(id=payment.booking_id).first()
                if apt_rel and apt_rel.doctor_id == user.doctor_id:
                    doctor_authorized = True
            if u_role != "admin" and not doctor_authorized:
                return {"success": False, "status_code": 403, "error": "Access denied: Unauthorized to view this transaction."}

        order = db.query(Order).filter_by(id=payment.order_id).first()

        # Reconcile automatically when CREATED/PENDING (Cashfree shows PAID) OR when SUCCESS lacks an Appointment
        needs_cf_check = (
            payment.payment_mode == "cashfree"
            and payment.cf_order_id
            and (
                payment.payment_status in ("CREATED", "PENDING")
                or (payment.payment_status == "SUCCESS" and not payment.booking_id and payment.reconciliation_status != "REQUIRES_MANUAL_RESOLUTION")
            )
        )
        if needs_cf_check and order:
            try:
                cf_data = get_cashfree_order_api(payment.cf_order_id)
                cf_status = (cf_data.get("order_status") or "").upper()
                if cf_status == "PAID":
                    payments_list = get_cashfree_payments_api(payment.cf_order_id)
                    cf_pay_id = payment.cf_payment_id or payment.cf_order_id
                    pay_method = payment.payment_method or "upi"
                    comp_time = payment.payment_completion_time
                    bank_ref = payment.bank_reference
                    gw_amt = cf_data.get("order_amount")
                    gw_curr = cf_data.get("order_currency")
                    for p_item in (payments_list or []):
                        if (p_item.get("payment_status") or "").upper() == "SUCCESS":
                            cf_pay_id = str(p_item.get("cf_payment_id") or p_item.get("payment_id") or cf_pay_id)
                            pay_method = p_item.get("payment_group") or pay_method
                            comp_time = p_item.get("payment_completion_time") or p_item.get("payment_time") or comp_time
                            bank_ref = p_item.get("bank_reference") or bank_ref
                            if p_item.get("payment_amount") is not None:
                                gw_amt = p_item.get("payment_amount")
                            if p_item.get("payment_currency"):
                                gw_curr = p_item.get("payment_currency")
                            break
                    _finalize_verified_payment_and_booking(
                        db,
                        payment,
                        order,
                        resolved_payment_id=cf_pay_id,
                        payment_method=pay_method,
                        gateway_amount=gw_amt,
                        gateway_currency=gw_curr,
                        payment_completion_time=comp_time,
                        bank_reference=bank_ref,
                    )
                    db.refresh(payment)
                    db.refresh(order)
            except Exception as sync_err:
                logger.warning(f"[Payment Status] Background Cashfree sync failed: {sync_err}")

        appointment_data = None
        email_results: Dict[str, Any] = {}
        if payment.booking_id:
            apt = db.query(Appointment).filter_by(id=payment.booking_id).first()
            if apt:
                appointment_data = _build_appointment_summary(db, apt)
                if (
                    (payment.payment_status or "").upper() in ("SUCCESS", "TEST_SUCCESS", "PAID")
                    and payment.reconciliation_status != "REQUIRES_MANUAL_RESOLUTION"
                    and (apt.status or "").lower() in ("confirmed", "upcoming", "completed")
                ):
                    try:
                        email_results["appointment_confirmation"] = dispatch_appointment_confirmed_emails(appointment_data)
                    except Exception as e_status_mail:
                        logger.warning(f"[Payment Status] Non-fatal email ensure warning: {e_status_mail}")

        return {
            "success": True,
            "payment": payment.to_dict(),
            "order": order.to_dict() if order else None,
            "appointment": appointment_data,
            "email_results": email_results or None,
            "reconciliation_required": bool(payment.reconciliation_status == "REQUIRES_MANUAL_RESOLUTION" or (order and order.order_status == "REQUIRES_RECONCILIATION")),
            "status": payment.payment_status
        }
    finally:
        db.close()


def get_user_payment_history(
    user_id: str,
    role: str = "patient"
) -> List[Dict[str, Any]]:
    """
    Returns verified payment history records for the user.
    """
    db = SessionLocal()
    try:
        query = db.query(Payment)
        if role != "admin":
            query = query.filter(Payment.user_id == user_id)

        payments = query.order_by(Payment.created_at.desc()).all()
        history = []

        for p in payments:
            order = db.query(Order).filter_by(id=p.order_id).first()
            apt = db.query(Appointment).filter_by(id=p.booking_id).first() if p.booking_id else None

            active_order_id = p.cf_order_id or p.razorpay_order_id or p.order_id
            active_payment_id = p.cf_payment_id or p.razorpay_payment_id or p.id
            active_refund_id = p.cf_refund_id or p.refund_id

            history.append({
                "payment_id": p.id,
                "order_id": p.order_id,
                "order_reference": order.order_reference if order else "N/A",
                "cf_order_id": active_order_id,
                "cf_payment_id": active_payment_id,
                "payment_session_id": p.payment_session_id,
                "razorpay_order_id": active_order_id,
                "razorpay_payment_id": active_payment_id,
                "amount": p.amount,
                "currency": p.currency,
                "payment_method": p.payment_method,
                "payment_status": p.payment_status,
                "payment_mode": p.payment_mode or "cashfree",
                "signature_verified": p.signature_verified,
                "service_name": order.items[0].get("name", "Medical Service") if (order and order.items) else "Telehealth Consultation",
                "doctor_id": apt.doctor_id if apt else (order.metadata_json.get("doctor_id") if order and isinstance(order.metadata_json, dict) else None),
                "doctor_name": apt.doctor_name if apt else (order.metadata_json.get("doctor_name") if order and order.metadata_json else None),
                "consultation_amount": float(
                    apt.consultation_amount if (apt and apt.consultation_amount is not None)
                    else (order.subtotal if (order and order.subtotal is not None) else p.amount)
                ),
                "platform_fee": float(
                    apt.platform_fee if (apt and apt.platform_fee is not None)
                    else (
                        order.metadata_json.get("platform_fee", 10.0)
                        if (order and isinstance(order.metadata_json, dict))
                        else 0.0
                    )
                ),
                "is_demo": (
                    (apt.doctor_id == "doc-sankeerthana")
                    if apt
                    else ((order.metadata_json.get("doctor_id") == "doc-sankeerthana") if (order and isinstance(order.metadata_json, dict)) else False)
                ),
                "date": p.created_at.strftime("%d %b %Y, %I:%M %p") if p.created_at else "",
                "created_at": p.created_at.isoformat() if p.created_at else "",
                "booking_id": p.booking_id,
                "refund_amount": p.refund_amount,
                "refund_status": p.refund_status,
                "cf_refund_id": active_refund_id
            })

        return history
    finally:
        db.close()


def process_payment_refund(
    payment_id: str,
    user_id: str,
    amount: Optional[float] = None,
    reason: Optional[str] = None
) -> Dict[str, Any]:
    """
    Processes authorized refund through Cashfree and updates records.
    Enforces appointment cancellation policies and prevents duplicate refunds.
    """
    db = SessionLocal()
    try:
        payment = db.query(Payment).filter(
            (Payment.id == payment_id) |
            (Payment.cf_order_id == payment_id) |
            (Payment.order_id == payment_id)
        ).first()

        if not payment:
            return {"success": False, "error": "Payment record not found."}

        # Authorization check
        if not user_id:
            return {"success": False, "status_code": 401, "error": "Authentication required."}
        user = db.query(User).filter_by(id=user_id).first()
        if not user or ((user.role or "").lower() != "admin" and payment.user_id != user_id):
            return {"success": False, "status_code": 403, "error": "Unauthorized to refund this payment."}

        # Prevent duplicate refunds
        if payment.refund_status in ("processed", "SUCCESS") or payment.payment_status == "REFUNDED":
            return {"success": False, "error": "A refund has already been processed for this transaction."}

        if payment.payment_status not in ("SUCCESS", "test_success"):
            return {"success": False, "error": f"Cannot refund a payment with status '{payment.payment_status}'."}

        refund_amount = round(float(amount or payment.amount), 2)
        if refund_amount > payment.amount:
            return {"success": False, "error": "Refund amount cannot exceed the original transaction amount."}

        refund_reference = f"rfnd_{uuid.uuid4().hex[:12]}"
        cf_refund_data = {}

        # If Cashfree mode, initiate gateway refund
        if payment.payment_mode == "cashfree" and payment.cf_order_id:
            cf_refund_data = create_cashfree_refund_api(
                order_id=payment.cf_order_id,
                refund_id=refund_reference,
                amount=refund_amount,
                reason=reason or "Patient consultation cancellation"
            )

        resolved_refund_id = cf_refund_data.get("cf_refund_id") or cf_refund_data.get("refund_id") or refund_reference

        # Update Payment Record
        payment.payment_status = "REFUNDED"
        payment.refund_status = "processed"
        payment.refund_amount = refund_amount
        payment.cf_refund_id = resolved_refund_id
        payment.refund_id = resolved_refund_id
        payment.updated_at = datetime.utcnow()

        # Update Order Record
        order = db.query(Order).filter_by(id=payment.order_id).first()
        if order:
            order.payment_status = "REFUNDED"
            order.order_status = "cancelled"
            order.updated_at = datetime.utcnow()

        # Update Appointment Record if exists
        if payment.booking_id:
            apt = db.query(Appointment).filter_by(id=payment.booking_id).first()
            if apt:
                apt.status = "cancelled"
                apt.payment_status = "refunded"
                apt.cancellation_reason = reason or "Payment refunded to patient"

        db.commit()

        # Dispatch REFUND_PROCESSED email -> Patient ONLY
        try:
            meta = (order.metadata_json if order and isinstance(order.metadata_json, dict) else {})
            contact = _resolve_patient_contact(db, payment.user_id, order, meta.get("booking_payload"))
            if contact.get("patient_email"):
                dispatch_refund_processed_email(
                    payment=payment.to_dict(),
                    order=order.to_dict() if order else {},
                    patient_name=contact["patient_name"],
                    patient_email=contact["patient_email"],
                    refund_amount=refund_amount,
                    refund_id=resolved_refund_id,
                    reason=reason or "Patient consultation cancellation",
                )
        except Exception:
            pass

        logger.info(f"[Cashfree] Refund processed: payment={payment.id}, refund_id={resolved_refund_id}, amount={refund_amount}")
        return {
            "success": True,
            "message": "Refund processed successfully through Cashfree.",
            "refund_id": resolved_refund_id,
            "cf_refund_id": resolved_refund_id,
            "refund_amount": refund_amount,
            "payment_status": payment.payment_status
        }
    except Exception as e:
        db.rollback()
        logger.error(f"Refund error: {e}", exc_info=True)
        return {"success": False, "error": str(e)}
    finally:
        db.close()


def reconcile_payment(
    payment_or_order_id: str,
    user_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Safe reconciliation workflow for any paid Cashfree order missing an Appointment
    or stuck in CREATED/PENDING/REQUIRES_RECONCILIATION.
    Never double-charges and never creates duplicate appointments.
    """
    db = SessionLocal()
    try:
        payment = db.query(Payment).filter(
            (Payment.id == payment_or_order_id)
            | (Payment.cf_order_id == payment_or_order_id)
            | (Payment.razorpay_order_id == payment_or_order_id)
            | (Payment.order_id == payment_or_order_id)
            | (Payment.cf_payment_id == payment_or_order_id)
        ).first()
        if not payment:
            return {"success": False, "error": "Payment record not found."}

        if not user_id:
            return {"success": False, "status_code": 401, "error": "Authentication required."}
        if payment.user_id != user_id:
            u = db.query(User).filter_by(id=user_id).first()
            if not u or (u.role or "").lower() != "admin":
                return {"success": False, "status_code": 403, "error": "Unauthorized reconciliation attempt."}

        order = db.query(Order).filter_by(id=payment.order_id).first()
        if not order:
            return {"success": False, "error": "Associated order record not found."}

        cf_order_id = payment.cf_order_id or payment.razorpay_order_id
        gw_amt = order.total_amount
        gw_curr = order.currency
        cf_pay_id = payment.cf_payment_id or cf_order_id
        pay_method = payment.payment_method or "upi"
        comp_time = payment.payment_completion_time
        bank_ref = payment.bank_reference

        if payment.payment_mode == "cashfree" and cf_order_id:
            cf_order = get_cashfree_order_api(cf_order_id)
            cf_status = (cf_order.get("order_status") or "").upper()
            if cf_status != "PAID" and payment.payment_status != "SUCCESS":
                return {
                    "success": False,
                    "status": cf_status or payment.payment_status,
                    "error": f"Cashfree gateway does not report PAID for order {cf_order_id} (status: {cf_status or payment.payment_status}).",
                }
            if cf_order.get("order_amount") is not None:
                gw_amt = cf_order.get("order_amount")
            if cf_order.get("order_currency"):
                gw_curr = cf_order.get("order_currency")
            for p_item in (get_cashfree_payments_api(cf_order_id) or []):
                if (p_item.get("payment_status") or "").upper() == "SUCCESS":
                    cf_pay_id = str(p_item.get("cf_payment_id") or p_item.get("payment_id") or cf_pay_id)
                    pay_method = p_item.get("payment_group") or pay_method
                    comp_time = p_item.get("payment_completion_time") or p_item.get("payment_time") or comp_time
                    bank_ref = p_item.get("bank_reference") or bank_ref
                    break

        return _finalize_verified_payment_and_booking(
            db,
            payment,
            order,
            resolved_payment_id=str(cf_pay_id),
            payment_method=pay_method,
            gateway_amount=gw_amt,
            gateway_currency=gw_curr,
            payment_completion_time=comp_time,
            bank_reference=bank_ref,
        )
    finally:
        db.close()


def get_payment_settlement_details(payment_id: str, user_id: Optional[str] = None) -> Dict[str, Any]:
    """
    Retrieves non-sensitive Cashfree settlement/recon details for a verified payment.
    Note: Exact merchant payout bank account details are managed strictly in Cashfree Merchant Dashboard.
    """
    db = SessionLocal()
    try:
        payment = db.query(Payment).filter(
            (Payment.id == payment_id)
            | (Payment.cf_order_id == payment_id)
            | (Payment.order_id == payment_id)
        ).first()
        if not payment:
            return {"success": False, "error": "Payment record not found."}

        if not user_id:
            return {"success": False, "status_code": 401, "error": "Authentication required."}
        if payment.user_id != user_id:
            u = db.query(User).filter_by(id=user_id).first()
            if not u or (u.role or "").lower() != "admin":
                return {"success": False, "status_code": 403, "error": "Access denied."}

        base_url = get_cashfree_base_url()
        headers = get_cashfree_headers()
        recon_match = None
        if payment.payment_mode == "cashfree" and payment.cf_order_id:
            try:
                start_dt = (payment.created_at - timedelta(days=1)).strftime("%Y-%m-%dT00:00:00Z") if payment.created_at else "2026-11-29T00:00:00Z"
                end_dt = (datetime.utcnow() + timedelta(days=1)).strftime("%Y-%m-%dT23:59:59Z")
                resp = requests.post(
                    f"{base_url}/recon",
                    headers=headers,
                    json={"pagination": {"limit": 50}, "filters": {"start_date": start_dt, "end_date": end_dt}},
                    timeout=12,
                )
                if resp.ok:
                    for item in (resp.json().get("data") or []):
                        if item.get("order_id") == payment.cf_order_id:
                            recon_match = item
                            break
            except Exception as exc:
                logger.warning(f"[Settlement] Recon lookup failed cleanly: {exc}")

        settled = bool(recon_match and recon_match.get("settlement_utr"))
        return {
            "success": True,
            "payment_id": payment.id,
            "cf_order_id": payment.cf_order_id,
            "cf_payment_id": payment.cf_payment_id,
            "cashfree_env": "PRODUCTION" if is_cashfree_production() else "SANDBOX",
            "settlement_status": "SETTLED" if settled else "PENDING_SETTLEMENT",
            "settlement_amount": recon_match.get("amount_settled") if recon_match else payment.amount,
            "settlement_utr": recon_match.get("settlement_utr") if recon_match else None,
            "settlement_date": recon_match.get("settlement_date") if recon_match else None,
            "bank_reference": payment.bank_reference or (recon_match.get("payment_utr") if recon_match else None),
            "note": (
                "Cashfree settles captured funds directly to the merchant bank account registered and approved "
                "in your Cashfree Merchant Dashboard according to Cashfree's settlement cycle (not directly to a personal phone number). "
                "View exact bank settlement & payout UTR status in Cashfree Merchant Dashboard -> Settlements."
            ),
        }
    finally:
        db.close()
