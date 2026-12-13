"""
FastAPI Payments Router (Cashfree Payments Gateway)
Provides REST endpoints for order creation, payment session generation,
server-side verification, webhook ingestion, real-time status polling,
payment history, and authorized refunds.
"""

from fastapi import APIRouter, Request, HTTPException, Depends, Header
from pydantic import BaseModel
from typing import Optional, List, Dict, Any
try:
    from backend.app.dependencies.auth import (
        resolve_authenticated_user as _resolve_authenticated_user,
        get_current_user,
        require_admin,
    )
    from backend.app.services.payment_service import (
        create_payment_order,
        verify_and_confirm_payment,
        process_webhook_event,
        get_payment_status_by_id,
        get_user_payment_history,
        process_payment_refund,
        get_payment_diagnostics,
        reconcile_payment,
        get_payment_settlement_details,
    )
except ImportError:
    from app.dependencies.auth import (
        resolve_authenticated_user as _resolve_authenticated_user,
        get_current_user,
        require_admin,
    )
    from app.services.payment_service import (
        create_payment_order,
        verify_and_confirm_payment,
        process_webhook_event,
        get_payment_status_by_id,
        get_user_payment_history,
        process_payment_refund,
        get_payment_diagnostics,
        reconcile_payment,
        get_payment_settlement_details,
    )

router = APIRouter(prefix="/payments", tags=["Payments & Cashfree Gateway"])


class CreateOrderRequest(BaseModel):
    user_id: Optional[str] = None
    service_type: Optional[str] = "doctor_consultation"
    doctor_id: Optional[str] = None
    amount: Optional[float] = None
    items: Optional[List[Dict[str, Any]]] = None
    coupon_code: Optional[str] = None
    payment_method: Optional[str] = "all"
    metadata: Optional[Dict[str, Any]] = None
    patient_name: Optional[str] = None
    patient_email: Optional[str] = None
    patient_phone: Optional[str] = None


class VerifyPaymentRequest(BaseModel):
    user_id: Optional[str] = None
    order_id: Optional[str] = None
    cf_order_id: Optional[str] = None
    cf_payment_id: Optional[str] = None
    payment_session_id: Optional[str] = None
    razorpay_order_id: Optional[str] = None
    razorpay_payment_id: Optional[str] = None
    razorpay_signature: Optional[str] = None
    payment_mode: Optional[str] = None
    payment_method: Optional[str] = "upi"
    booking_payload: Optional[Dict[str, Any]] = None


class RefundRequest(BaseModel):
    user_id: Optional[str] = None
    amount: Optional[float] = None
    reason: Optional[str] = "Patient requested refund"


@router.post("/create-order")
async def create_order_endpoint(
    req: CreateOrderRequest,
    auth_user: Dict[str, Any] = Depends(get_current_user),
):
    """Creates a Cashfree payment order strictly under the verified authenticated user."""
    user_id = auth_user["id"]
    payload = req.model_dump()
    payload["user_id"] = user_id
    payload["patient_name"] = req.patient_name or auth_user.get("full_name")
    payload["patient_email"] = req.patient_email or auth_user.get("email")
    payload["patient_phone"] = req.patient_phone or auth_user.get("phone")

    res = create_payment_order(user_id=user_id, payload=payload)
    if not res.get("success"):
        raise HTTPException(status_code=400, detail=res.get("error", "Unable to create payment order"))
    return res


@router.post("/verify")
async def verify_payment_endpoint(
    req: VerifyPaymentRequest,
    auth_user: Dict[str, Any] = Depends(get_current_user),
):
    """Cryptographically verifies payment with Cashfree and confirms associated booking for owner/admin."""
    user_id = auth_user["id"]
    try:
        res = verify_and_confirm_payment(user_id=user_id, payload=req.model_dump())
    except PermissionError as pe:
        raise HTTPException(status_code=403, detail=str(pe))
    if not res.get("success"):
        raise HTTPException(status_code=400, detail=res.get("error", "Payment verification failed"))
    return res


@router.post("/webhook")
async def webhook_endpoint(
    request: Request,
    x_webhook_signature: Optional[str] = Header(None, alias="x-webhook-signature"),
    x_webhook_timestamp: Optional[str] = Header(None, alias="x-webhook-timestamp"),
    x_razorpay_signature: Optional[str] = Header(None, alias="x-razorpay-signature")
):
    """
    Ingests official Cashfree webhook events authenticated strictly by Cashfree HMAC SHA-256 signature.
    """
    raw_body = await request.body()
    try:
        event_data = await request.json()
    except Exception:
        event_data = {}

    sig_header = x_webhook_signature or x_razorpay_signature or ""
    res = process_webhook_event(
        raw_body=raw_body,
        signature_header=sig_header,
        event_data=event_data,
        timestamp_header=x_webhook_timestamp
    )

    if not res.get("success") and res.get("status_code") == 400:
        raise HTTPException(status_code=400, detail="Invalid webhook signature")
    return res


@router.get("/{payment_id}/status")
async def get_status_endpoint(
    payment_id: str,
    auth_user: Dict[str, Any] = Depends(get_current_user),
):
    """Returns real-time status of the specified payment record strictly for owner/assigned doctor/admin."""
    res = get_payment_status_by_id(payment_id=payment_id, user_id=auth_user["id"])
    if not res.get("success"):
        raise HTTPException(
            status_code=res.get("status_code") or 404,
            detail=res.get("error", "Payment not found"),
        )
    return res


@router.get("/history")
async def get_history_endpoint(
    user_id: Optional[str] = None,
    auth_user: Dict[str, Any] = Depends(get_current_user),
):
    """Retrieves verified payment history strictly scoped to the authenticated user (or admin)."""
    role = (auth_user.get("role") or "patient").lower()
    if role == "admin" and user_id:
        return get_user_payment_history(user_id=user_id, role="patient")
    return get_user_payment_history(user_id=auth_user["id"], role=role)


@router.post("/{payment_id}/refund")
async def refund_endpoint(
    payment_id: str,
    req: RefundRequest,
    auth_user: Dict[str, Any] = Depends(get_current_user),
):
    """Initiates an authorized payment refund through Cashfree for payment owner or admin."""
    res = process_payment_refund(
        payment_id=payment_id,
        user_id=auth_user["id"],
        amount=req.amount,
        reason=req.reason
    )
    if not res.get("success"):
        raise HTTPException(
            status_code=res.get("status_code") or 400,
            detail=res.get("error", "Failed to process refund"),
        )
    return res


@router.get("/mode")
async def payment_mode_endpoint():
    """
    Public non-sensitive endpoint returning only active payment mode and target Cashfree environment
    ('production' | 'sandbox') so frontend checkout matches backend without exposing credentials.
    """
    from backend.app.services.payment_service import get_cashfree_config, get_payment_mode  # type: ignore

    try:
        mode = get_payment_mode()
        cfg = get_cashfree_config(require_valid=False)
        env = cfg["environment"].lower() if cfg["environment"] in ("PRODUCTION", "SANDBOX") else "unconfigured"
        return {
            "payment_mode": mode,
            "is_mock": mode == "mock",
            "cashfree_env": env,
            "configured": cfg["valid"],
            **({"error": cfg["error"]} if cfg["error"] else {}),
        }
    except ImportError:
        from app.services.payment_service import get_cashfree_config, get_payment_mode  # type: ignore

        mode = get_payment_mode()
        cfg = get_cashfree_config(require_valid=False)
        env = cfg["environment"].lower() if cfg["environment"] in ("PRODUCTION", "SANDBOX") else "unconfigured"
        return {
            "payment_mode": mode,
            "is_mock": mode == "mock",
            "cashfree_env": env,
            "configured": cfg["valid"],
            **({"error": cfg["error"]} if cfg["error"] else {}),
        }


@router.get("/diagnostics")
async def diagnostics_endpoint(
    auth_user: Dict[str, Any] = Depends(require_admin),
):
    """Admin-only non-sensitive runtime diagnostics of the active payment gateway configuration."""
    return get_payment_diagnostics()


class ReconcileRequest(BaseModel):
    payment_or_order_id: str
    user_id: Optional[str] = None


@router.post("/reconcile")
async def reconcile_payment_endpoint(
    req: ReconcileRequest,
    auth_user: Dict[str, Any] = Depends(get_current_user),
):
    """Safely reconciles a paid Cashfree order belonging to caller or managed by admin."""
    role = (auth_user.get("role") or "patient").lower()
    eff_user = (req.user_id if (role == "admin" and req.user_id) else auth_user["id"])
    res = reconcile_payment(payment_or_order_id=req.payment_or_order_id, user_id=eff_user)
    if not res.get("success") and not res.get("reconciliation_required"):
        raise HTTPException(
            status_code=res.get("status_code") or 400,
            detail=res.get("error", "Reconciliation failed"),
        )
    return res


@router.get("/{payment_id}/settlement")
async def settlement_endpoint(
    payment_id: str,
    auth_user: Dict[str, Any] = Depends(get_current_user),
):
    """Returns non-sensitive Cashfree settlement/recon status strictly for owner or admin."""
    res = get_payment_settlement_details(payment_id=payment_id, user_id=auth_user["id"])
    if not res.get("success"):
        raise HTTPException(
            status_code=res.get("status_code") or 404,
            detail=res.get("error", "Settlement info not found"),
        )
    return res
