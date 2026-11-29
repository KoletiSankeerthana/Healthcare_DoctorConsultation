# -*- coding: utf-8 -*-
"""
Script to ensure only three target doctors are active and verified.
Creates missing doctors, deactivates others while preserving historical data.
"""
import sys
import uuid
from pathlib import Path
import sqlite3

# DB path (relative to project root)
DB_PATH = Path('backend/healthcare_records.db')

TARGET_DOCTORS = [
    {
        "email": "sankeerthanakoelti@gmail.com",
        "name": "Dr. Sankeerthana",
        "password": "DoctorPassword@123"
    },
    {
        "email": "koletisankeerthana@gmail.com",
        "name": "Dr. Arjun",
        "password": "DoctorPassword@123"
    },
    {
        "email": "sankeerthana2952005@gmail.com",
        "name": "Dr. Rahul",
        "password": "DoctorPassword@123"
    }
]

def hash_password(pw: str) -> str:
    """Hash password using existing backend utility, fallback to SHA256 base64."""
    try:
        from backend.app.services.auth_service import hash_password as hp
        return hp(pw)
    except Exception:
        import hashlib, base64
        return base64.b64encode(hashlib.sha256(pw.encode()).digest()).decode()

def ensure_doctor(conn, doc):
    cur = conn.cursor()
    # Does a user with this email already exist?
    cur.execute("SELECT id, doctor_id FROM users WHERE email = ?", (doc["email"],))
    row = cur.fetchone()
    if not row:
        # Create doctor profile first – generate UUID for primary key
        doctor_uuid = str(uuid.uuid4())
        cur.execute(
            "INSERT INTO doctor_profiles (id, name, title, specialty, specialty_slug, qualifications, consultation_types, languages, verified) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (doctor_uuid, doc["name"], "Doctor", "General", "general", "[]", '["online","in-person"]', '[]', 1)
        )
        # Create user entry linking to doctor profile
        pwd_hash = hash_password(doc["password"])
        cur.execute(
            "INSERT INTO users (id, email, password_hash, role, is_active, doctor_id, full_name) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (str(uuid.uuid4()), doc["email"], pwd_hash, 'doctor', 1, doctor_uuid, doc["name"]))
        # Insert an approved verification application
        cur.execute(
            "INSERT INTO doctor_verification_applications (id, doctor_id, application_reference, status, personal_info, professional_info, registration_info, submitted_at) VALUES (?, ?, ?, ?, ?, ?, ?, datetime('now'))",
            (str(uuid.uuid4()), doctor_uuid, str(uuid.uuid4()), 'approved', '{}', '{}', '{}')
        )
        print(f"Created doctor {doc['name']} ({doc['email']})")
    else:
        user_id, doctor_id = row
        # Ensure a doctor profile exists
        if doctor_id:
            cur.execute(
                "UPDATE doctor_profiles SET verified = 1, name = ? WHERE id = ?",
                (doc["name"], doctor_id)
            )
        else:
            # Create missing profile and link it
            doctor_uuid = str(uuid.uuid4())
            cur.execute(
                "INSERT INTO doctor_profiles (id, name, verified) VALUES (?, ?, ?)",
                (doctor_uuid, doc["name"], 1)
            )
            cur.execute(
                "UPDATE users SET doctor_id = ? WHERE id = ?", (doctor_uuid, user_id)
            )
            doctor_id = doctor_uuid
        # Ensure verification application is approved
        cur.execute(
            "SELECT id FROM doctor_verification_applications WHERE doctor_id = ?", (doctor_id,)
        )
        app = cur.fetchone()
        if app:
            cur.execute(
                "UPDATE doctor_verification_applications SET status = 'approved' WHERE id = ?", (app[0],)
            )
        else:
            cur.execute(
                "INSERT INTO doctor_verification_applications (id, doctor_id, status, submitted_at) VALUES (?, ?, 'approved', datetime('now'))",
                (str(uuid.uuid4()), doctor_id)
            )
        # Ensure user is active and role is doctor
        cur.execute(
            "UPDATE users SET is_active = 1, role = 'doctor' WHERE id = ?", (user_id,)
        )

def deactivate_others(conn):
    cur = conn.cursor()
    placeholders = ','.join('?' for _ in TARGET_DOCTORS)
    target_emails = [d['email'] for d in TARGET_DOCTORS]
    cur.execute(f"SELECT id, doctor_id FROM users WHERE role='doctor' AND email NOT IN ({placeholders})", target_emails)
    rows = cur.fetchall()
    if rows:
        user_ids = [r[0] for r in rows]
        doctor_ids = [r[1] for r in rows if r[1]]
        # Deactivate user accounts
        cur.execute(f"UPDATE users SET is_active = 0 WHERE id IN ({','.join('?' for _ in user_ids)})", user_ids)
        # Mark their doctor profiles as not verified
        if doctor_ids:
            cur.execute(f"UPDATE doctor_profiles SET verified = 0 WHERE id IN ({','.join('?' for _ in doctor_ids)})", doctor_ids)
        print(f"Deactivated {len(user_ids)} non‑target doctors")

def main():
    if not DB_PATH.exists():
        print(f"Database not found at {DB_PATH}", file=sys.stderr)
        sys.exit(1)
    conn = sqlite3.connect(DB_PATH)
    try:
        for doc in TARGET_DOCTORS:
            ensure_doctor(conn, doc)
        deactivate_others(conn)
        conn.commit()
    finally:
        conn.close()

if __name__ == "__main__":
    main()
