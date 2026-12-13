# HealthAI | AI-Powered Healthcare Diagnosis Support & Doctor Consultation Platform

<p align="center">
  <strong>An Integrated Digital Healthcare Platform for Patients, Doctors, and Healthcare Management</strong>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Project-Healthcare%20Technology-167D8D?style=for-the-badge" />
  <img src="https://img.shields.io/badge/AI-Assisted%20Healthcare-315C81?style=for-the-badge" />
  <img src="https://img.shields.io/badge/Status-Active%20Development-orange?style=for-the-badge" />
</p>

---

## Overview

**HealthAI** is a full-stack healthcare platform designed to connect patients, doctors, and administrators through an integrated digital healthcare ecosystem.

The platform brings together medical record management, document processing, AI-assisted health information, symptom assessment, doctor discovery, appointment scheduling, and consultation-related workflows.

It aims to simplify how patients organize their medical information and interact with healthcare professionals while providing doctors with structured workflows for managing appointments and authorized patient information.

A key component of HealthAI is its medical document processing pipeline, which combines OCR and PDF text extraction to convert supported medical documents into machine-readable information for further processing and review.

The platform follows a modular architecture that separates the frontend, backend services, document-processing components, and data management.

## Key Features

### 1. Role-Based Authentication and Access Management
- Separate registration and login workflows for patients and doctors.
- JWT-based authentication and protected routes.
- Password hashing and account security.
- Role-based access control.
- Password recovery and verification workflows.
- Google OAuth-related authentication integration.

### 2. Patient Profile and Medical History
- Centralized patient profile management.
- Personal and demographic information.
- Medical history and existing conditions.
- Allergy and medication records.
- Previous surgeries and emergency contact information.
- Structured patient information management.

### 3. Medical Document Management
- Upload medical documents in PDF, JPG, JPEG, and PNG formats.
- Document storage, listing, downloading, and deletion workflows.
- Medical document classification and text extraction.
- Structured information review and correction.
- Support for multiple categories of medical documents, including laboratory reports, prescriptions, discharge summaries, and written radiology reports.

### 4. OCR-Based Medical Document Extraction

HealthAI uses a hybrid document-processing approach:

| Technology | Purpose |
|---|---|
| PyMuPDF | Extracts embedded text from digital PDF documents. |
| Tesseract OCR | Recognizes text from scanned PDFs and image-based documents. |

The processing workflow includes:

1. Medical document upload.
2. File validation and document processing.
3. Digital PDF text extraction or OCR.
4. Text classification and structured field extraction.
5. Review and correction of extracted information.
6. Storage of confirmed document information.

The extraction pipeline is designed to organize information such as patient details, report dates, test names, values, units, and other available fields.

OCR output may contain recognition errors, especially in handwritten prescriptions, low-quality scans, and complex report layouts. Extracted clinical information therefore requires human verification.

### 5. AI-Assisted Health Information
- Patient-friendly explanations of medical terminology.
- AI-assisted interpretation of extracted report information.
- Retrieval-Augmented Generation (RAG) architecture.
- Context-aware information retrieval.
- Rule-based clinical assessment and safety logic.
- Support for generating relevant questions for doctor consultations.

The development architecture has included exploration/configuration of Phi-3 through Ollama for local language-model inference, alongside deterministic clinical logic and retrieval components.

### 6. Symptom Assessment
- Patient-reported symptom collection.
- Symptom duration and severity inputs.
- Additional contextual questions.
- Rule-based safety checks.
- Informational guidance and specialty suggestions.

The symptom assessment module is intended to support healthcare information workflows and does not provide a clinically validated diagnosis.

### 7. Doctor Discovery and Verification
- Doctor profile management.
- Medical qualifications and specialty information.
- Doctor credential submission.
- Administrator-based verification and approval.
- Doctor discovery and location-related functionality.
- Access to approved doctor profiles.

### 8. Dynamic Appointment Management
- Doctor-managed availability.
- Date-specific and time-specific appointment slots.
- Patient-side availability viewing.
- Appointment booking and management.
- Appointment cancellation and rescheduling workflows.
- Slot reservation and availability validation.
- Doctor-side appointment management.

### 9. Consultation and Prescription Workflows
- Consultation-related patient and doctor workflows.
- Consultation room API routes.
- Patient record review.
- Doctor consultation notes.
- Doctor-managed prescription and follow-up records.
- Consultation messaging and signaling routes.

Real-time two-way video functionality requires separate end-to-end WebRTC verification and appropriate network configuration.

### 10. Health Tracking
The platform includes health-record and tracking functionality for categories such as:

- Blood pressure
- Blood glucose
- Pulse rate
- Body temperature
- Oxygen saturation (SpO2)
- Weight and BMI

The intended tracking experience includes historical records, timelines, and visual summaries.

### 11. Payment Integration
- Cashfree payment integration workflows.
- Server-side payment order creation.
- Payment verification routes.
- Webhook handling.
- Payment and appointment status management.
- Payment-related record handling.

Payment credentials are configured through environment variables and must never be committed to source control.

### 12. Email and Location Services
- Gmail OAuth-related email integration.
- Email service workflows.
- Authentication and notification-related routes.
- Location and geocoding API routes.
- Nearby doctor discovery and practice-location components.

---

## System Architecture

HealthAI follows a modular full-stack architecture.

```text
                  HEALTHAI PLATFORM
                          |
          +---------------+---------------+
          |               |               |
       PATIENT          DOCTOR          ADMIN
          |               |               |
          +---------------+---------------+
                          |
                   FRONTEND LAYER
                 Next.js / React / TS
                          |
                          |
                 APPLICATION API LAYER
                 /                    \
        Next.js API Routes          FastAPI
                 \                    /
                          |
                 BACKEND SERVICES
                          |
       +------------------+------------------+
       |                  |                  |
 Authentication      Healthcare          Scheduling
 & Authorization     Documents           & Appointments
       |                  |                  |
       +------------------+------------------+
                          |
                  AI & DOCUMENT LAYER
                          |
          +---------------+---------------+
          |               |               |
       PyMuPDF         Tesseract       RAG / LLM
      PDF Text           OCR          Integration
                          |
                          |
                  DATA MANAGEMENT
                          |
             Relational Database
                 File Storage
                Vector Storage
                          |
                          |
               EXTERNAL INTEGRATIONS
                          |
            Cashfree / Google OAuth
               Gmail / Location APIs
```

### Document Processing Architecture

```text
Medical Document Upload
          |
          v
     File Validation
          |
          v
   Document Type Handling
          |
     +----+----+
     |         |
 Digital PDF  Scanned PDF / Image
     |         |
  PyMuPDF   Tesseract OCR
     |         |
     +----+----+
          |
          v
    Extracted Text
          |
          v
 Classification & Extraction
          |
          v
    Human Review
          |
          v
 Confirmed Information
```

---

## Technology Stack

| Category | Technologies |
|---|---|
| Frontend | Next.js, React.js, TypeScript |
| Backend | Python, FastAPI |
| Database | PostgreSQL and configured persistence components |
| Document Processing | PyMuPDF, Tesseract OCR |
| AI / LLM | Phi-3, Ollama (configured; live inference subject to verification) |
| Retrieval-Augmented Generation | RAG, ChromaDB, LlamaIndex |
| Authentication | JWT, Argon2, Google OAuth-related integration |
| Payments | Cashfree |
| Email | Gmail OAuth-related integration |
| Development Tools | Git, GitHub, VS Code, Antigravity |
| Testing | pytest, TypeScript compiler, Next.js production build |

---

## Project Structure

The repository contains separate frontend and backend application components.

```text
Healthcare_Platform/
│
├── backend/
│   ├── app/
│   │   ├── api/
│   │   │   └── v1/
│   │   ├── db/
│   │   ├── dependencies/
│   │   ├── schemas/
│   │   ├── services/
│   │   └── main.py
│   │
│   ├── tests/
│   ├── requirements.txt
│   └── ...
│
├── src/
│   ├── app/
│   │   ├── admin/
│   │   ├── api/
│   │   ├── doctor/
│   │   ├── patient/
│   │   ├── login/
│   │   └── register/
│   │
│   ├── components/
│   ├── contexts/
│   ├── lib/
│   └── types/
│
├── audit/
├── scripts/
├── package.json
├── package-lock.json
├── next.config.mjs
├── render.yaml
└── README.md
```

*Note: This is a high-level representation of the repository structure. Individual files and modules may change during development.*

---

## Local Installation and Setup

### Prerequisites

Install the following development tools:

- Python 3.12 or a compatible project-supported version.
- Node.js and npm.
- PostgreSQL, if using the configured PostgreSQL database.
- Tesseract OCR.
- Git.

### 1. Clone the Repository

```bash
git clone https://github.com/KoletiSankeerthana/Healthcare_DoctorConsultation.git

cd Healthcare_DoctorConsultation
```

### 2. Backend Setup

Open a terminal and navigate to the backend:

```powershell
cd backend
```

Create a virtual environment if one does not already exist:

```powershell
python -m venv .venv
```

Activate it:

```powershell
.\.venv\Scripts\activate
```

Install dependencies:

```powershell
pip install -r requirements.txt
```

Configure the required environment variables locally.

Start the backend using the configured FastAPI application entry point:

```powershell
python -m uvicorn app.main:app --reload --port 8000
```

Backend:

```text
http://localhost:8000
```

API documentation:

```text
http://localhost:8000/docs
```

### 3. Frontend Setup

Open a separate terminal from the project root:

```powershell
npm install
```

Start the development server:

```powershell
npm run dev
```

Open the local URL printed by the Next.js development server. It may use port 3000 or another available port.

---

## Environment Configuration

Create local environment files based on the project's actual configuration and required services.

Typical configuration categories include:

```env
# Database
DATABASE_URL=

# Authentication
JWT_SECRET_KEY=

# Cashfree Payment Integration
CASHFREE_APP_ID=
CASHFREE_SECRET_KEY=
CASHFREE_WEBHOOK_SECRET=
CASHFREE_ENV=sandbox

# Google OAuth
GOOGLE_CLIENT_ID=
GOOGLE_CLIENT_SECRET=

# AI Configuration
OLLAMA_BASE_URL=
OLLAMA_MODEL=phi3:latest
```

The above is an illustrative configuration template. Check the current application settings for exact variable names and required values before using it.

**Security requirements:**
- Never commit `.env` or `.env.local` files.
- Never expose secret keys in frontend code.
- Never upload database files containing personal information.
- Use placeholder values in `.env.example`.
- Use sandbox credentials for payment testing.
- Do not share private API credentials publicly.

---

## Testing and Validation

The project includes backend tests and frontend validation workflows.

### Backend Testing

```powershell
cd backend

python -m pytest tests -v
```

### Frontend TypeScript Validation

```powershell
npx tsc --noEmit
```

### Frontend Production Build

```powershell
npm run build
```

Testing should cover authentication, role-based access, patient data ownership, document upload, extraction, appointment management, payment verification and integration failure handling.

The latest development validation reported successful frontend TypeScript checking and production build. Some backend regression and server-based end-to-end tests still require resolution and repeatable verification.

---

## Security and Medical Safety

HealthAI is developed with a focus on controlled access to healthcare-related information.

Important design considerations include:

- Password hashing and authentication.
- Role-based authorization.
- Patient record ownership validation.
- Restricted medical document access.
- Server-side secret management.
- Input and file validation.
- Human review of uncertain document extraction.
- Separation of patient-provided, extracted, AI-generated and doctor-confirmed information.

**Medical Disclaimer:** HealthAI is an academic healthcare software prototype. Its AI-assisted features are intended to support health-information organization and understanding. They do not replace professional medical diagnosis, treatment, prescriptions or emergency medical care. The platform has not been established as clinically validated or certified for regulatory compliance.

---


## Repository

**GitHub:**  
https://github.com/KoletiSankeerthana/Healthcare_DoctorConsultation

**Branch:** `main`

---

## Author

**K. Sankeerthana**  
B.Tech – Final Year  
School of Computing and Data Science  
Sai University, Chennai

**Project Supervisor:** Mr. Arjun Singh

---

<p align="center">
  <strong>HealthAI</strong><br/>
  <em>Connecting Healthcare Through Intelligent Technology.</em>
</p>
