import base64
import hashlib
import hmac
import json
import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.app.main import app  # noqa: E402
from backend.app.db.database import SessionLocal  # noqa: E402
from backend.app.db.models import (  # noqa: E402
    Appointment,
    DoctorDateAvailability,
    DoctorNotification,
    EmailNotificationLog,
    Order,
    PatientNotification,
    Payment,
)
from backend.app.services.auth_service import seed_default_accounts  # noqa: E402
from backend.app.services.payment_service import normalize_cashfree_secret  # noqa: E402
from backend.app.config import settings  # noqa: E402
import os  # noqa: E402

client = TestClient(app)


def _signed_token(user_dict: dict) -> str:
    payload = {"u": user_dict, "st": f"test-sess-{uuid.uuid4().hex[:8]}"}
    data = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8")).decode("ascii").rstrip("=")
    secret = b"mediverse-secure-auth-secret-key-2026-healvia"
    sig = base64.urlsafe_b64encode(hmac.new(secret, data.encode("utf-8"), hashlib.sha256).digest()).decode("ascii").rstrip("=")
    return f"{data}.{sig}"


def _webhook_signature(raw_body: bytes, timestamp: str) -> str:
    sec = normalize_cashfree_secret(
        getattr(settings, "CASHFREE_SECRET_KEY", None)
        or os.getenv("CASHFREE_SECRET_KEY", "")
        or os.getenv("CASHFREE_WEBHOOK_SECRET", "")
    )
    if not sec:
        sec = "synthetic_e2e_webhook_hmac_secret"
    payload = timestamp.encode("utf-8") + raw_body
    return base64.b64encode(hmac.new(sec.encode("utf-8"), payload, hashlib.sha256).digest()).decode("utf-8")


PATIENT_A = {
    "id": "usr-pat-101",
    "email": "sankeerthana2905@gmail.com",
    "full_name": "Keerthana",
    "role": "patient",
    "patient_id": "pat-101",
}
PATIENT_B = {
    "id": "usr-pat-kumar-915",
    "email": "saipavankumar915@gmail.com",
    "full_name": "Kumar",
    "role": "patient",
    "patient_id": "pat-kumar-915",
}
DOCTOR_SANKEERTHANA = {
    "id": "usr-doc-sankeerthana",
    "email": "koletisankeerthana@gmail.com",
    "full_name": "Dr. Sankeerthana (Demo)",
    "role": "doctor",
    "doctor_id": "doc-sankeerthana",
}
DOCTOR_RAM = {
    "id": "usr-doc-ram",
    "email": "sankeerthanakoleti@gmail.com",
    "full_name": "Dr. Ram",
    "role": "doctor",
    "doctor_id": "doc-ram",
}


def _cleanup_records(order_ids=(), cf_order_ids=(), apt_ids=(), avail_ids=()):
    db = SessionLocal()
    try:
        for oid in order_ids:
            db.query(EmailNotificationLog).filter(EmailNotificationLog.appointment_id == oid).delete()
            db.query(Payment).filter(Payment.order_id == oid).delete()
            db.query(Order).filter(Order.id == oid).delete()
        for coid in cf_order_ids:
            pays = db.query(Payment).filter(Payment.cf_order_id == coid).all()
            for p in pays:
                db.query(EmailNotificationLog).filter(
                    (EmailNotificationLog.idempotency_key.like(f"%{p.id}%"))
                    | (EmailNotificationLog.appointment_id == p.booking_id)
                ).delete(synchronize_session=False)
                if p.booking_id:
                    db.query(Appointment).filter(Appointment.id == p.booking_id).delete()
            db.query(Payment).filter(Payment.cf_order_id == coid).delete()
            db.query(Order).filter(Order.cf_order_id == coid).delete()
        for aid in apt_ids:
            db.query(EmailNotificationLog).filter(EmailNotificationLog.appointment_id == aid).delete()
            db.query(Appointment).filter(Appointment.id == aid).delete()
        for av_id in avail_ids:
            db.query(DoctorDateAvailability).filter(DoctorDateAvailability.id == av_id).delete()
        db.commit()
    finally:
        db.close()


def _create_test_availability(target_date: str) -> str:
    doc_headers = {"Authorization": f"Bearer {_signed_token(DOCTOR_SANKEERTHANA)}"}
    db = SessionLocal()
    try:
        db.query(DoctorDateAvailability).filter_by(
            doctor_id="doc-sankeerthana", availability_date=target_date
        ).delete()
        db.commit()
    finally:
        db.close()

    res = client.post(
        "/api/v1/doctors/doc-sankeerthana/date-availability",
        headers=doc_headers,
        json={
            "date": target_date,
            "start_time": "09:00",
            "end_time": "11:00",
            "appointment_duration": 30,
            "buffer_duration": 0,
            "consultation_modes": ["online", "in-person"],
        },
    )
    assert res.status_code in (200, 201), res.text
    return res.json()["availability"]["id"]


def _fake_cf_create_order(order_id, amount, currency="INR", customer_details=None, order_meta=None, order_note=None):
    return {
        "order_id": order_id,
        "cf_order_id": f"cf_{uuid.uuid4().hex[:10]}",
        "order_amount": amount,
        "order_currency": currency,
        "payment_session_id": f"session_test_{uuid.uuid4().hex[:16]}",
        "order_status": "ACTIVE",
    }


def _mock_email_sender(sent_log: list):
    def _fake_send(
        *,
        appointment_id,
        recipient_email,
        recipient_role,
        recipient_name,
        subject,
        html_content,
        text_content,
        idempotency_key,
    ):
        db = SessionLocal()
        try:
            existing = db.query(EmailNotificationLog).filter_by(idempotency_key=idempotency_key, status="sent").first()
            if existing:
                return {"recipient_role": recipient_role, "recipient_email": recipient_email, "success": True, "status": "duplicate"}
            item = EmailNotificationLog(
                id=f"eml-{uuid.uuid4().hex[:12]}",
                appointment_id=appointment_id,
                recipient_email=recipient_email,
                recipient_role=recipient_role,
                recipient_name=recipient_name,
                subject=subject,
                body_html=html_content,
                body_text=text_content,
                idempotency_key=idempotency_key,
                status="sent",
                delivery_provider="gmail_api",
                retry_count=0,
                sent_at=datetime.utcnow(),
            )
            db.add(item)
            db.commit()
            sent_log.append({
                "recipient_role": recipient_role,
                "recipient_email": recipient_email,
                "subject": subject,
                "idempotency_key": idempotency_key,
            })
            return {"recipient_role": recipient_role, "recipient_email": recipient_email, "success": True, "status": "sent"}
        finally:
            db.close()

    return _fake_send


def test_1_successful_payment_dashboards_visibility_and_email_separation():
    seed_default_accounts()
    target_date = (datetime.utcnow() + timedelta(days=14)).strftime("%Y-%m-%d")
    avail_id = _create_test_availability(target_date)
    sent_emails = []
    cf_order_id = None
    apt_id = None
    pat_headers = {"Authorization": f"Bearer {_signed_token(PATIENT_A)}"}
    doc_headers = {"Authorization": f"Bearer {_signed_token(DOCTOR_SANKEERTHANA)}"}
    pat_b_headers = {"Authorization": f"Bearer {_signed_token(PATIENT_B)}"}
    doc_ram_headers = {"Authorization": f"Bearer {_signed_token(DOCTOR_RAM)}"}

    try:
        with (
            patch("backend.app.services.payment_service.create_cashfree_order_api", side_effect=_fake_cf_create_order),
            patch("backend.app.services.payment_service.get_cashfree_order_api") as m_ord,
            patch("backend.app.services.payment_service.get_cashfree_payments_api") as m_pays,
            patch("backend.app.services.email_service.send_notification_email", side_effect=_mock_email_sender(sent_emails)),
        ):
            # Spoofed client amount=999 must be ignored; Dr. Sankeerthana fee=1 + platform=10 => 11.0
            res_create = client.post(
                "/api/v1/payments/create-order",
                headers=pat_headers,
                json={
                    "service_type": "doctor_consultation",
                    "doctor_id": "doc-sankeerthana",
                    "amount": 999.0,
                    "metadata": {
                        "doctor_name": "Dr. Sankeerthana",
                        "booking_payload": {
                            "doctor_id": "doc-sankeerthana",
                            "date": target_date,
                            "time": "09:00 AM - 09:30 AM",
                            "start_time": "09:00",
                            "end_time": "09:30",
                            "type": "online",
                            "symptoms": "Follow-up consultation",
                        },
                    },
                },
            )
            assert res_create.status_code == 200, res_create.text
            order_data = res_create.json()
            assert order_data["amount"] == 11.0
            assert order_data["breakdown"]["subtotal"] == 1.0
            assert order_data["breakdown"]["platform_fee"] == 10.0
            cf_order_id = order_data["cf_order_id"]

            m_ord.return_value = {"order_id": cf_order_id, "order_status": "PAID", "order_amount": 11.0, "order_currency": "INR"}
            m_pays.return_value = [{
                "cf_payment_id": "9998887771",
                "payment_status": "SUCCESS",
                "payment_amount": 11.0,
                "payment_currency": "INR",
                "payment_group": "upi",
                "bank_reference": "UTR123456",
                "payment_completion_time": "2026-12-01T12:40:31+05:30",
            }]

            res_verify = client.post(
                "/api/v1/payments/verify",
                headers=pat_headers,
                json={"order_id": order_data["order_id"], "cf_order_id": cf_order_id},
            )
            assert res_verify.status_code == 200, res_verify.text
            vjson = res_verify.json()
            assert vjson["success"] is True
            assert vjson["payment"]["payment_status"] == "SUCCESS"
            assert vjson["payment"]["cf_payment_id"] == "9998887771"
            assert vjson["appointment"] is not None
            apt_id = vjson["appointment"]["id"]
            assert vjson["appointment"]["consultation_amount"] == 1.0
            assert vjson["appointment"]["platform_fee"] == 10.0
            assert vjson["appointment"]["total_amount"] == 11.0
            assert vjson["appointment"]["cf_order_id"] == cf_order_id

            # Patient & Doctor dashboards MUST retrieve the EXACT SAME confirmed appointment (no 404 from /{doctor_id}!)
            r_pat_apts = client.get("/api/v1/appointments?status=all", headers=pat_headers)
            assert r_pat_apts.status_code == 200, r_pat_apts.text
            assert any(a["id"] == apt_id and a["payment_status"] == "SUCCESS" for a in r_pat_apts.json())

            r_doc_apts = client.get("/api/v1/appointments?role=doctor&doctor_id=doc-sankeerthana&status=all", headers=doc_headers)
            assert r_doc_apts.status_code == 200, r_doc_apts.text
            assert any(a["id"] == apt_id and a["patient_name"] == "Keerthana" for a in r_doc_apts.json())

            # TEST 6 (Isolation): Patient B & Doctor Ram must NOT see Patient A / Dr. Sankeerthana's appointment!
            r_pat_b_apts = client.get("/api/v1/appointments?role=patient&patient_id=pat-101&status=all", headers=pat_b_headers)
            assert r_pat_b_apts.status_code == 200
            assert all(a["id"] != apt_id for a in r_pat_b_apts.json())

            r_doc_ram_apts = client.get("/api/v1/appointments?role=doctor&doctor_id=doc-sankeerthana&status=all", headers=doc_ram_headers)
            assert r_doc_ram_apts.status_code == 200
            assert all(a["id"] != apt_id for a in r_doc_ram_apts.json())

            # Notifications endpoint must NOT return 404 Doctor not found
            r_notifs = client.get("/api/v1/notifications?role=doctor&doctor_id=doc-sankeerthana", headers=doc_headers)
            assert r_notifs.status_code == 200

            # Booked slot 09:00 must now disappear from available slots, while 09:30, 10:00, 10:30 stay available
            r_slots = client.get(f"/api/v1/doctors/doc-sankeerthana/availability?date={target_date}&mode=online")
            assert r_slots.status_code == 200
            slot_starts = [s["start_time"] for s in r_slots.json().get("slots", [])]
            assert "09:00" not in slot_starts
            assert "09:30" in slot_starts

            # Email separation checks:
            # 1) Patient gets PAYMENT_SUCCESS receipt AND APPOINTMENT_CONFIRMED
            # 2) Doctor gets ONLY APPOINTMENT_CONFIRMED (New Appointment Booked), NEVER Payment Receipt!
            patient_emails = [e for e in sent_emails if e["recipient_role"] == "patient"]
            doctor_emails = [e for e in sent_emails if e["recipient_role"] == "doctor"]
            assert any("Payment Receipt" in e["subject"] for e in patient_emails)
            assert any("Appointment Booking Confirmation" in e["subject"] for e in patient_emails)
            assert len(doctor_emails) == 1
            assert doctor_emails[0]["recipient_email"] == "koletisankeerthana@gmail.com"
            assert "New Appointment Booked" in doctor_emails[0]["subject"]
            assert "Payment Receipt" not in doctor_emails[0]["subject"]
    finally:
        _cleanup_records(cf_order_ids=(cf_order_id,) if cf_order_id else (), apt_ids=(apt_id,) if apt_id else (), avail_ids=(avail_id,))


def test_2_and_3_failed_and_pending_payment_never_confirm_appointment():
    seed_default_accounts()
    target_date = (datetime.utcnow() + timedelta(days=15)).strftime("%Y-%m-%d")
    avail_id = _create_test_availability(target_date)
    sent_emails = []
    cf_order_id = None
    pat_headers = {"Authorization": f"Bearer {_signed_token(PATIENT_A)}"}

    try:
        with (
            patch("backend.app.services.payment_service.create_cashfree_order_api", side_effect=_fake_cf_create_order),
            patch("backend.app.services.payment_service.get_cashfree_order_api") as m_ord,
            patch("backend.app.services.email_service.send_notification_email", side_effect=_mock_email_sender(sent_emails)),
        ):
            res_create = client.post(
                "/api/v1/payments/create-order",
                headers=pat_headers,
                json={
                    "service_type": "doctor_consultation",
                    "doctor_id": "doc-sankeerthana",
                    "metadata": {
                        "doctor_name": "Dr. Sankeerthana",
                        "booking_payload": {
                            "doctor_id": "doc-sankeerthana",
                            "date": target_date,
                            "time": "09:30 AM - 10:00 AM",
                            "start_time": "09:30",
                            "end_time": "10:00",
                            "type": "online",
                        },
                    },
                },
            )
            cf_order_id = res_create.json()["cf_order_id"]

            # TEST 3: Pending payment -> NOT confirmed
            m_ord.return_value = {"order_id": cf_order_id, "order_status": "ACTIVE"}
            r_pending = client.post(
                "/api/v1/payments/verify",
                headers=pat_headers,
                json={"cf_order_id": cf_order_id},
            )
            assert r_pending.status_code == 400
            r_status_p = client.get(f"/api/v1/payments/{cf_order_id}/status", headers=pat_headers)
            assert r_status_p.json()["status"] == "CREATED"
            assert r_status_p.json()["appointment"] is None

            # TEST 2: Failed webhook -> FAILED, patient-only email, zero doctor emails, zero appointment
            wh_body = json.dumps({
                "type": "PAYMENT_FAILED_WEBHOOK",
                "event_time": "2026-12-01T12:41:00+05:30",
                "data": {
                    "order": {"order_id": cf_order_id, "order_amount": 11.0},
                    "payment": {"cf_payment_id": "7770001", "payment_message": "Debit declined"},
                },
            }).encode("utf-8")
            ts = "1764573060"
            r_wh_fail = client.post(
                "/api/v1/payments/webhook",
                content=wh_body,
                headers={"x-webhook-signature": _webhook_signature(wh_body, ts), "x-webhook-timestamp": ts},
            )
            assert r_wh_fail.status_code == 200
            r_status_f = client.get(f"/api/v1/payments/{cf_order_id}/status", headers=pat_headers)
            assert r_status_f.json()["status"] == "FAILED"
            assert r_status_f.json()["appointment"] is None
            assert len([e for e in sent_emails if e["recipient_role"] == "doctor"]) == 0
            assert any("Payment Failed" in e["subject"] for e in sent_emails if e["recipient_role"] == "patient")
    finally:
        _cleanup_records(cf_order_ids=(cf_order_id,) if cf_order_id else (), avail_ids=(avail_id,))


def test_4_and_5_browser_closed_webhook_and_duplicate_webhook_idempotency():
    seed_default_accounts()
    target_date = (datetime.utcnow() + timedelta(days=16)).strftime("%Y-%m-%d")
    avail_id = _create_test_availability(target_date)
    sent_emails = []
    cf_order_id = None
    pat_headers = {"Authorization": f"Bearer {_signed_token(PATIENT_B)}"}

    try:
        with (
            patch("backend.app.services.payment_service.create_cashfree_order_api", side_effect=_fake_cf_create_order),
            patch("backend.app.services.email_service.send_notification_email", side_effect=_mock_email_sender(sent_emails)),
        ):
            res_create = client.post(
                "/api/v1/payments/create-order",
                headers=pat_headers,
                json={
                    "service_type": "doctor_consultation",
                    "doctor_id": "doc-sankeerthana",
                    "metadata": {
                        "doctor_name": "Dr. Sankeerthana",
                        "booking_payload": {
                            "doctor_id": "doc-sankeerthana",
                            "date": target_date,
                            "time": "10:00 AM - 10:30 AM",
                            "start_time": "10:00",
                            "end_time": "10:30",
                            "type": "in-person",
                        },
                    },
                },
            )
            cf_order_id = res_create.json()["cf_order_id"]

            # TEST 5: Browser never calls /verify; Cashfree webhook (WITHOUT top-level event_id!) delivers success
            wh_body = json.dumps({
                "type": "PAYMENT_SUCCESS_WEBHOOK",
                "event_time": "2026-12-01T12:42:00+05:30",
                "data": {
                    "order": {"order_id": cf_order_id, "order_amount": 11.0, "order_currency": "INR"},
                    "payment": {"cf_payment_id": "888777666", "payment_amount": 11.0, "payment_currency": "INR", "payment_group": "upi"},
                },
            }).encode("utf-8")
            ts = "1764573120"
            sig = _webhook_signature(wh_body, ts)

            r_wh1 = client.post("/api/v1/payments/webhook", content=wh_body, headers={"x-webhook-signature": sig, "x-webhook-timestamp": ts})
            assert r_wh1.status_code == 200
            assert r_wh1.json()["appointment"] is not None
            apt_id = r_wh1.json()["appointment"]["id"]

            # TEST 4: Duplicate webhook retry -> skipped cleanly, same 1 appointment, no duplicate emails!
            r_wh2 = client.post("/api/v1/payments/webhook", content=wh_body, headers={"x-webhook-signature": sig, "x-webhook-timestamp": ts})
            assert r_wh2.status_code == 200
            assert r_wh2.json().get("duplicate") is True

            db = SessionLocal()
            try:
                assert db.query(Appointment).filter_by(cf_order_id=cf_order_id).count() == 1
            finally:
                db.close()

            assert len(sent_emails) == 3  # 1 payment receipt (patient) + 1 confirmation (patient) + 1 schedule notice (doctor)
            # Kumar sees it in his dashboard
            r_kumar_apts = client.get("/api/v1/appointments?status=all", headers=pat_headers)
            assert any(a["id"] == apt_id for a in r_kumar_apts.json())
    finally:
        _cleanup_records(cf_order_ids=(cf_order_id,) if cf_order_id else (), avail_ids=(avail_id,))


def test_7_failed_appointment_persistence_flags_reconciliation_and_recovers_safely():
    seed_default_accounts()
    target_date = (datetime.utcnow() + timedelta(days=17)).strftime("%Y-%m-%d")
    avail_id = _create_test_availability(target_date)
    sent_emails = []
    cf_order_id = None
    pat_headers = {"Authorization": f"Bearer {_signed_token(PATIENT_A)}"}

    try:
        with (
            patch("backend.app.services.payment_service.create_cashfree_order_api", side_effect=_fake_cf_create_order),
            patch("backend.app.services.payment_service.get_cashfree_order_api") as m_ord,
            patch("backend.app.services.payment_service.get_cashfree_payments_api") as m_pays,
            patch("backend.app.services.email_service.send_notification_email", side_effect=_mock_email_sender(sent_emails)),
        ):
            res_create = client.post(
                "/api/v1/payments/create-order",
                headers=pat_headers,
                json={
                    "service_type": "doctor_consultation",
                    "doctor_id": "doc-sankeerthana",
                    "metadata": {
                        "doctor_name": "Dr. Sankeerthana",
                        "booking_payload": {
                            "doctor_id": "doc-sankeerthana",
                            "date": target_date,
                            "time": "10:30 AM - 11:00 AM",
                            "start_time": "10:30",
                            "end_time": "11:00",
                            "type": "online",
                        },
                    },
                },
            )
            cf_order_id = res_create.json()["cf_order_id"]
            m_ord.return_value = {"order_id": cf_order_id, "order_status": "PAID", "order_amount": 11.0, "order_currency": "INR"}
            m_pays.return_value = [{"cf_payment_id": "999000111", "payment_status": "SUCCESS", "payment_amount": 11.0, "payment_currency": "INR", "payment_group": "upi"}]

            # Simulate transient DB/booking failure after payment confirmed PAID
            with patch("backend.app.services.payment_service.book_appointment_atomic", side_effect=RuntimeError("Transient DB lock")):
                r_v = client.post("/api/v1/payments/verify", headers=pat_headers, json={"cf_order_id": cf_order_id})
                assert r_v.status_code == 200
                vdata = r_v.json()
                assert vdata["payment_verified"] is True
                assert vdata["reconciliation_required"] is True
                assert vdata["status"] == "REQUIRES_RECONCILIATION"
                assert vdata["payment"]["payment_status"] == "SUCCESS"
                assert vdata["payment"]["reconciliation_status"] == "REQUIRES_MANUAL_RESOLUTION"
                assert vdata["appointment"] is None
                # Patient receipt sent, NO false doctor/patient appointment confirmation yet!
                assert len([e for e in sent_emails if e["recipient_role"] == "doctor"]) == 0
                assert any("Payment Receipt" in e["subject"] for e in sent_emails if e["recipient_role"] == "patient")

            # Now recover via safe reconciliation endpoint (zero re-charge, recovers booking & sends confirmation!)
            r_rec = client.post("/api/v1/payments/reconcile", headers=pat_headers, json={"payment_or_order_id": cf_order_id})
            assert r_rec.status_code == 200, r_rec.text
            rdata = r_rec.json()
            assert rdata["reconciliation_required"] is False
            assert rdata["status"] == "SUCCESS"
            assert rdata["payment"]["reconciliation_status"] == "RECOVERED"
            assert rdata["appointment"] is not None
            assert len([e for e in sent_emails if e["recipient_role"] == "doctor"]) == 1
    finally:
        _cleanup_records(cf_order_ids=(cf_order_id,) if cf_order_id else (), avail_ids=(avail_id,))
