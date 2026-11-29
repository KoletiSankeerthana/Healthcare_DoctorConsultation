"""
Comprehensive Test Suite for Real-Time Cashfree Payments Integration
Tests order creation, payment session generation, Cashfree order verification,
HMAC-SHA256 webhook signatures, idempotency, access control, atomic booking confirmation,
and authorized refunds.
"""

import pytest
import hmac
import hashlib
import base64
import json
import uuid
from datetime import datetime
from unittest.mock import patch

from backend.app.config import settings
from backend.app.db.database import SessionLocal, Base, engine, ensure_schema_migrations
from backend.app.db.models import Payment, Order, Appointment, DoctorProfile, User
from backend.app.services.payment_service import (
    create_payment_order,
    verify_and_confirm_payment,
    process_webhook_event,
    get_payment_status_by_id,
    get_user_payment_history,
    process_payment_refund,
    verify_cashfree_webhook_signature
)


@pytest.fixture(scope="module", autouse=True)
def setup_database():
    Base.metadata.create_all(bind=engine)
    ensure_schema_migrations(engine)
    db = SessionLocal()
    # Ensure test user exists
    user = db.query(User).filter_by(id="usr-test-patient-1").first()
    if not user:
        user = User(
            id="usr-test-patient-1",
            email="test.patient@healvia.org",
            password_hash="test_hash_123",
            full_name="Test Patient",
            role="patient"
        )
        db.add(user)

    other_user = db.query(User).filter_by(id="usr-test-patient-2").first()
    if not other_user:
        other_user = User(
            id="usr-test-patient-2",
            email="other.patient@healvia.org",
            password_hash="test_hash_456",
            full_name="Other Patient",
            role="patient"
        )
        db.add(other_user)

    # Ensure test doctor exists
    doc = db.query(DoctorProfile).filter_by(id="doc-chn-gen-01").first()
    if not doc:
        doc = DoctorProfile(
            id="doc-chn-gen-01",
            name="Dr. Sarah Jenkins",
            specialty="General Medicine",
            consultation_fee=750.0,
            verified=True,
            clinic_name="Healvia Medical Centre"
        )
        db.add(doc)

    # Ensure 500 INR test doctor exists
    doc500 = db.query(DoctorProfile).filter_by(id="doc-test-500").first()
    if not doc500:
        doc500 = DoctorProfile(
            id="doc-test-500",
            name="Dr. Sankeerthana",
            title="Senior Physician & Telehealth Specialist",
            specialty="General Physician",
            specialty_slug="general-physician",
            qualifications=["MBBS", "MD"],
            consultation_types=["online", "in-person"],
            languages=["English", "Telugu", "Hindi"],
            consultation_fee=500.0,
            verified=True,
            clinic_name="Healvia Central Hospital"
        )
        db.add(doc500)
    else:
        doc500.consultation_fee = 500.0
        doc500.verified = True

    db.commit()
    db.close()


def test_1_create_payment_order_with_server_calculation():
    """Scenario 1: Creates an order with server-calculated price, GST, and coupon code."""
    res = create_payment_order(
        user_id="usr-test-patient-1",
        payload={
            "service_type": "doctor_consultation",
            "doctor_id": "doc-chn-gen-01",
            "coupon_code": "WELCOME10"
        }
    )

    assert res["success"] is True
    assert "order_id" in res
    assert "cf_order_id" in res
    assert "payment_session_id" in res
    assert res["payment_session_id"] is not None
    # Doctor fee: 750 + Platform fee: 10 - 10% coupon (75) = 685.0 (0% GST)
    assert res["amount"] == 685.0
    assert res["amount_paise"] == 68500
    assert res["currency"] == "INR"
    assert res["breakdown"]["subtotal"] == 750.0
    assert res["breakdown"]["platform_fee"] == 10.0
    assert res["breakdown"]["tax_rate"] == 0.0
    assert res["breakdown"]["tax_amount"] == 0.0
    assert res["breakdown"]["discount_amount"] == 75.0
    assert res["breakdown"]["total_amount"] == 685.0

    # Verify DB records
    db = SessionLocal()
    order = db.query(Order).filter_by(id=res["order_id"]).first()
    payment = db.query(Payment).filter_by(id=res["payment_id"]).first()

    assert order is not None
    assert payment is not None
    assert order.cf_order_id == res["cf_order_id"]
    assert payment.cf_order_id == res["cf_order_id"]
    assert payment.payment_session_id == res["payment_session_id"]
    assert order.payment_status == "PENDING"
    assert payment.payment_status == "CREATED"
    db.close()


def test_2_successful_payment_verification_and_booking():
    """Scenario 2: Successful Cashfree payment verification and atomic booking confirmation."""
    import datetime
    import secrets
    # Pick a unique future date and random hour/slot to guarantee no collision with previous test runs
    future_date = datetime.date(2035, 1, 1) + datetime.timedelta(days=secrets.randbelow(3000))
    unique_date = future_date.strftime("%Y-%m-%d")
    r_hour = 9 + secrets.randbelow(8)
    r_min = secrets.choice(["00", "15", "30", "45"])
    start_time_str = f"{r_hour:02d}:{r_min}"
    end_time_str = f"{r_hour:02d}:55"
    order_res = create_payment_order(
        user_id="usr-test-patient-1",
        payload={
            "service_type": "doctor_consultation",
            "doctor_id": "doc-chn-gen-01",
            "metadata": {
                "booking_payload": {
                    "doctor_id": "doc-chn-gen-01",
                    "date": unique_date,
                    "time": f"{start_time_str} - {end_time_str}",
                    "start_time": start_time_str,
                    "end_time": end_time_str,
                    "type": "online",
                    "patient_name": "Test Patient",
                    "patient_email": "test.patient@healvia.org"
                }
            }
        }
    )

    cf_order_id = order_res["cf_order_id"]
    cf_payment_id = f"cf_test_pay_{uuid.uuid4().hex[:10]}"

    # Verify using Cashfree verification flow (with gateway mock returning PAID)
    with patch("backend.app.services.payment_service.get_cashfree_order_api") as mock_order, \
         patch("backend.app.services.payment_service.get_cashfree_payments_api") as mock_payments:
        mock_order.return_value = {"order_id": cf_order_id, "order_status": "PAID", "order_amount": order_res["amount"]}
        mock_payments.return_value = [{"cf_payment_id": cf_payment_id, "payment_status": "SUCCESS", "payment_group": "upi"}]

        verify_res = verify_and_confirm_payment(
            user_id="usr-test-patient-1",
            payload={
                "order_id": order_res["order_id"],
                "cf_order_id": cf_order_id,
                "cf_payment_id": cf_payment_id,
                "payment_method": "upi"
            }
        )

    assert verify_res["success"] is True
    assert verify_res["payment"]["payment_status"] == "SUCCESS"
    assert verify_res["payment"]["signature_verified"] is True
    assert verify_res["appointment"] is not None
    assert verify_res["appointment"]["status"] == "confirmed"


def test_3_unpaid_or_failed_order_rejection():
    """Scenario 3: Reject unconfirmed or failed Cashfree transactions."""
    order_res = create_payment_order(
        user_id="usr-test-patient-1",
        payload={"amount": 500.0}
    )

    cf_order_id = order_res["cf_order_id"]

    # Attempt to verify when Cashfree gateway reports order as FAILED
    with patch("backend.app.services.payment_service.get_cashfree_order_api") as mock_get_order:
        mock_get_order.return_value = {"order_id": cf_order_id, "order_status": "FAILED"}

        verify_res = verify_and_confirm_payment(
            user_id="usr-test-patient-1",
            payload={
                "order_id": order_res["order_id"],
                "cf_order_id": cf_order_id
            }
        )

        assert verify_res["success"] is False
        assert "FAILED" in verify_res["status"]

    # Verify payment marked FAILED in DB
    db = SessionLocal()
    payment = db.query(Payment).filter_by(id=order_res["payment_id"]).first()
    assert payment.payment_status == "FAILED"
    db.close()


def test_4_payment_verification_idempotency():
    """Scenario 4: Duplicate verification requests return identical confirmation without duplicate bookings."""
    order_res = create_payment_order(
        user_id="usr-test-patient-1",
        payload={"amount": 600.0}
    )

    cf_order_id = order_res["cf_order_id"]
    cf_payment_id = f"cf_test_pay_{uuid.uuid4().hex[:10]}"

    payload = {
        "order_id": order_res["order_id"],
        "cf_order_id": cf_order_id,
        "cf_payment_id": cf_payment_id
    }

    # First verification with gateway confirmation
    with patch("backend.app.services.payment_service.get_cashfree_order_api") as mock_order, \
         patch("backend.app.services.payment_service.get_cashfree_payments_api") as mock_payments:
        mock_order.return_value = {"order_id": cf_order_id, "order_status": "PAID", "order_amount": order_res["amount"]}
        mock_payments.return_value = [{"cf_payment_id": cf_payment_id, "payment_status": "SUCCESS"}]

        res1 = verify_and_confirm_payment("usr-test-patient-1", payload)
        assert res1["success"] is True

    # Second identical verification (idempotent, reads existing confirmed state)
    res2 = verify_and_confirm_payment("usr-test-patient-1", payload)
    assert res2["success"] is True
    assert "already confirmed" in res2["message"].lower()


def test_5_cashfree_webhook_signature_verification_and_event():
    """Scenario 5: Webhook signature verification and event handling for Cashfree."""
    order_res = create_payment_order(
        user_id="usr-test-patient-1",
        payload={"amount": 900.0}
    )

    cf_order_id = order_res["cf_order_id"]
    cf_payment_id = f"cf_pay_{uuid.uuid4().hex[:12]}"
    event_id = f"cf_evt_{uuid.uuid4().hex[:10]}"

    event_data = {
        "event_id": event_id,
        "type": "PAYMENT_SUCCESS_WEBHOOK",
        "data": {
            "order": {
                "order_id": cf_order_id,
                "order_amount": order_res["amount"],
                "order_currency": "INR"
            },
            "payment": {
                "cf_payment_id": cf_payment_id,
                "payment_status": "SUCCESS",
                "payment_amount": order_res["amount"],
                "payment_currency": "INR",
                "payment_group": "upi"
            }
        }
    }

    raw_body = json.dumps(event_data).encode("utf-8")
    timestamp = str(int(datetime.utcnow().timestamp()))
    secret = settings.CASHFREE_SECRET_KEY

    # Generate valid Cashfree HMAC-SHA256 signature
    payload_to_sign = timestamp.encode("utf-8") + raw_body
    valid_sig = base64.b64encode(
        hmac.new(secret.encode("utf-8"), payload_to_sign, hashlib.sha256).digest()
    ).decode("utf-8")

    # 1. Test signature verification utility
    assert verify_cashfree_webhook_signature(raw_body, valid_sig, timestamp_header=timestamp) is True
    assert verify_cashfree_webhook_signature(raw_body, "invalid_sig_test", timestamp_header=timestamp) is False

    # 2. Process valid webhook
    res = process_webhook_event(raw_body, valid_sig, event_data, timestamp_header=timestamp)
    assert res["success"] is True

    # 3. Verify state transition in DB
    db = SessionLocal()
    payment = db.query(Payment).filter_by(id=order_res["payment_id"]).first()
    assert payment.payment_status == "SUCCESS"
    assert payment.signature_verified is True
    assert payment.cf_payment_id == cf_payment_id
    db.close()


def test_6_webhook_duplicate_event_idempotency():
    """Scenario 6: Handle duplicate Cashfree webhook events gracefully without state corruption."""
    event_id = f"cf_evt_dup_{uuid.uuid4().hex[:8]}"
    order_res = create_payment_order("usr-test-patient-1", {"amount": 400.0})

    event_data = {
        "event_id": event_id,
        "type": "PAYMENT_SUCCESS_WEBHOOK",
        "data": {
            "order": {
                "order_id": order_res["cf_order_id"]
            },
            "payment": {
                "cf_payment_id": f"cf_pay_{uuid.uuid4().hex[:10]}",
                "payment_status": "SUCCESS"
            }
        }
    }
    raw = json.dumps(event_data).encode("utf-8")
    timestamp = str(int(datetime.utcnow().timestamp()))
    secret = settings.CASHFREE_SECRET_KEY
    payload_to_sign = timestamp.encode("utf-8") + raw
    sig = base64.b64encode(
        hmac.new(secret.encode("utf-8"), payload_to_sign, hashlib.sha256).digest()
    ).decode("utf-8")

    # Fire 1st time
    res1 = process_webhook_event(raw, sig, event_data, timestamp_header=timestamp)
    assert res1["success"] is True

    # Fire 2nd time with exact same event ID
    res2 = process_webhook_event(raw, sig, event_data, timestamp_header=timestamp)
    assert res2["success"] is True
    assert "duplicate" in res2["message"].lower()


def test_7_user_access_control():
    """Scenario 7: Prevent Patient A from inspecting Patient B's transaction."""
    order_res = create_payment_order("usr-test-patient-1", {"amount": 750.0})
    payment_id = order_res["payment_id"]

    # Other patient attempts to access
    status_res = get_payment_status_by_id(payment_id, user_id="usr-test-patient-2")
    assert status_res["success"] is False
    assert "Access denied" in status_res["error"]

    # Owner accesses successfully
    owner_res = get_payment_status_by_id(payment_id, user_id="usr-test-patient-1")
    assert owner_res["success"] is True


def test_8_authorized_refund_flow():
    """Scenario 8: Process authorized refund and transition order to CANCELLED/REFUNDED."""
    # First create and complete payment
    order_res = create_payment_order("usr-test-patient-1", {"amount": 500.0})
    cf_order_id = order_res["cf_order_id"]
    cf_payment_id = f"cf_test_pay_{uuid.uuid4().hex[:10]}"

    with patch("backend.app.services.payment_service.get_cashfree_order_api") as mock_order, \
         patch("backend.app.services.payment_service.get_cashfree_payments_api") as mock_payments:
        mock_order.return_value = {"order_id": cf_order_id, "order_status": "PAID", "order_amount": order_res["amount"]}
        mock_payments.return_value = [{"cf_payment_id": cf_payment_id, "payment_status": "SUCCESS"}]

        verify_and_confirm_payment("usr-test-patient-1", {
            "order_id": order_res["order_id"],
            "cf_order_id": cf_order_id,
            "cf_payment_id": cf_payment_id
        })

    # Initiate refund via Cashfree refund flow
    refund_res = process_payment_refund(
        payment_id=order_res["payment_id"],
        user_id="usr-test-patient-1",
        reason="Patient schedule conflict"
    )

    assert refund_res["success"] is True
    assert refund_res["payment_status"] == "REFUNDED"
    assert refund_res["refund_id"] is not None

    # Verify DB status
    db = SessionLocal()
    p = db.query(Payment).filter_by(id=order_res["payment_id"]).first()
    o = db.query(Order).filter_by(id=order_res["order_id"]).first()
    assert p.payment_status == "REFUNDED"
    assert o.payment_status == "REFUNDED"
    assert o.order_status == "cancelled"
    db.close()


def test_9_payment_history_query():
    """Scenario 9: Fetches user's verified payment history list."""
    history = get_user_payment_history(user_id="usr-test-patient-1", role="patient")
    assert isinstance(history, list)
    assert len(history) > 0
    item = history[0]
    assert "order_reference" in item
    assert "amount" in item
    assert "payment_status" in item
    assert "date" in item


def test_10_unverified_payment_does_not_confirm_appointment():
    """Scenario 10: Unverified or active/pending order status strictly rejects confirmation."""
    order_res = create_payment_order(
        user_id="usr-test-patient-1",
        payload={
            "service_type": "doctor_consultation",
            "doctor_id": "doc-chn-gen-01",
            "metadata": {
                "booking_payload": {
                    "doctor_id": "doc-chn-gen-01",
                    "date": "2029-12-01",
                    "time": "11:00 - 11:30",
                    "start_time": "11:00",
                    "end_time": "11:30",
                    "type": "online"
                }
            }
        }
    )

    cf_order_id = order_res["cf_order_id"]

    # When Cashfree reports order is still ACTIVE (unpaid)
    with patch("backend.app.services.payment_service.get_cashfree_order_api") as mock_order:
        mock_order.return_value = {"order_id": cf_order_id, "order_status": "ACTIVE"}

        res = verify_and_confirm_payment(
            user_id="usr-test-patient-1",
            payload={
                "order_id": order_res["order_id"],
                "cf_order_id": cf_order_id
            }
        )

        assert res["success"] is False
        assert res["status"] == "PENDING"
        assert "not yet been confirmed" in res["error"].lower()

    # Verify no appointment was created or confirmed in DB
    db = SessionLocal()
    order = db.query(Order).filter_by(id=order_res["order_id"]).first()
    assert order.booking_id is None
    assert order.payment_status == "PENDING"
    db.close()


def test_11_expired_order_transitions_to_failed():
    """Scenario 11: Expired order transitions payment and order records to FAILED."""
    order_res = create_payment_order("usr-test-patient-1", {"amount": 750.0})
    cf_order_id = order_res["cf_order_id"]

    with patch("backend.app.services.payment_service.get_cashfree_order_api") as mock_order:
        mock_order.return_value = {"order_id": cf_order_id, "order_status": "EXPIRED"}

        res = verify_and_confirm_payment(
            user_id="usr-test-patient-1",
            payload={
                "order_id": order_res["order_id"],
                "cf_order_id": cf_order_id
            }
        )

        assert res["success"] is False
        assert res["status"] == "FAILED"

    db = SessionLocal()
    payment = db.query(Payment).filter_by(id=order_res["payment_id"]).first()
    assert payment.payment_status == "FAILED"
    db.close()


def test_12_pricing_calculation_500_consultation_plus_10_platform_equals_510():
    """
    Scenario 12: Verify transparent pricing without 18% GST:
    Doctor consultation fee: Rs 500
    Platform convenience fee: Rs 10
    Final payable amount: Rs 510
    Cashfree order amount: Rs 510
    """
    import os
    with patch.dict(os.environ, {"HEALVIA_PLATFORM_FEE": "10.0"}):
        order_res = create_payment_order(
            user_id="usr-test-patient-1",
            payload={
                "service_type": "doctor_consultation",
                "doctor_id": "doc-test-500"
            }
        )

        assert order_res["success"] is True
        assert order_res["amount"] == 510.0
        assert order_res["amount_paise"] == 51000
        assert order_res["currency"] == "INR"

        breakdown = order_res["breakdown"]
        assert breakdown["subtotal"] == 500.0
        assert breakdown["platform_fee"] == 10.0
        assert breakdown["tax_rate"] == 0.0
        assert breakdown["tax_amount"] == 0.0
        assert breakdown["discount_amount"] == 0.0
        assert breakdown["total_amount"] == 510.0

        # Verify DB order record matches exactly
        db = SessionLocal()
        order = db.query(Order).filter_by(id=order_res["order_id"]).first()
        assert order is not None
        assert order.subtotal == 500.0
        assert order.tax_rate == 0.0
        assert order.tax_amount == 0.0
        assert order.total_amount == 510.0
        assert order.metadata_json.get("platform_fee") == 10.0
        db.close()


def test_13_configurable_platform_fees_5_10_15():
    """
    Scenario 13: Verify platform fee is dynamically configurable to Rs 5, Rs 10, or Rs 15.
    Preserves doctor-specific fee (Rs 500) and adds configured fee.
    """
    import os

    # Tier A: Rs 5 platform fee
    with patch.dict(os.environ, {"HEALVIA_PLATFORM_FEE": "5.0"}):
        res5 = create_payment_order("usr-test-patient-1", {"doctor_id": "doc-test-500"})
        assert res5["amount"] == 505.0
        assert res5["breakdown"]["platform_fee"] == 5.0
        assert res5["breakdown"]["total_amount"] == 505.0

    # Tier B: Rs 10 platform fee (default)
    with patch.dict(os.environ, {"HEALVIA_PLATFORM_FEE": "10.0"}):
        res10 = create_payment_order("usr-test-patient-1", {"doctor_id": "doc-test-500"})
        assert res10["amount"] == 510.0
        assert res10["breakdown"]["platform_fee"] == 10.0
        assert res10["breakdown"]["total_amount"] == 510.0

    # Tier C: Rs 15 platform fee
    with patch.dict(os.environ, {"HEALVIA_PLATFORM_FEE": "15.0"}):
        res15 = create_payment_order("usr-test-patient-1", {"doctor_id": "doc-test-500"})
        assert res15["amount"] == 515.0
        assert res15["breakdown"]["platform_fee"] == 15.0
        assert res15["breakdown"]["total_amount"] == 515.0


def test_14_payment_verification_fails_on_amount_mismatch():
    """
    Scenario 14: Payment verification must fail if Cashfree reported amount
    does not match the expected server-calculated order amount.
    """
    order_res = create_payment_order(
        user_id="usr-test-patient-1",
        payload={"doctor_id": "doc-test-500"}
    )
    # Expected amount is 510.0
    assert order_res["amount"] == 510.0
    cf_order_id = order_res["cf_order_id"]
    cf_payment_id = f"cf_test_pay_{uuid.uuid4().hex[:10]}"

    with patch("backend.app.services.payment_service.get_cashfree_order_api") as mock_order:
        # Gateway returns 500.0 (mismatch by 10 INR)
        mock_order.return_value = {
            "order_id": cf_order_id,
            "order_status": "PAID",
            "order_amount": 500.0
        }

        res = verify_and_confirm_payment(
            user_id="usr-test-patient-1",
            payload={
                "order_id": order_res["order_id"],
                "cf_order_id": cf_order_id,
                "cf_payment_id": cf_payment_id
            }
        )

        assert res["success"] is False
        assert res["status"] == "FAILED"
        assert "mismatch" in res["error"].lower()

    # Verify order and payment were marked as FAILED in database
    db = SessionLocal()
    order = db.query(Order).filter_by(id=order_res["order_id"]).first()
    payment = db.query(Payment).filter_by(id=order_res["payment_id"]).first()
    assert order.payment_status == "FAILED"
    assert payment.payment_status == "FAILED"
    db.close()
