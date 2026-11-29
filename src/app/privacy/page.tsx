"use client";

import React from "react";
import Link from "next/link";
import { BRAND } from "@/lib/brand";
import {
  ShieldCheck,
  Lock,
  Building2,
  Mail,
  Phone,
  FileText,
  Eye,
  Server,
  UserCheck
} from "lucide-react";

export default function PrivacyPolicyPage() {
  return (
    <div className="min-h-screen bg-[#F5F9FC] text-left">
      {/* Header */}
      <section className="bg-gradient-to-b from-[#123D68] to-[#164E78] text-white py-14 sm:py-20 border-b border-white/10">
        <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="space-y-4 max-w-3xl">
            <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-white/10 border border-white/20 text-xs font-semibold text-[#18B7AE]">
              <Lock className="w-3.5 h-3.5" />
              <span>Data Protection &amp; Confidentiality Protocol</span>
            </div>
            <h1 className="text-3xl sm:text-5xl font-serif font-normal tracking-tight">
              Privacy Policy
            </h1>
            <p className="text-sm sm:text-base text-[#DCECF8] font-light leading-relaxed">
              Effective Date: November 2026. How Healvia, operated by KOLETI SANKEERTHANA, protects and safeguards your personal and medical information.
            </p>
          </div>
        </div>
      </section>

      {/* Main Content */}
      <section className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 py-12 sm:py-16">
        <div className="bg-white rounded-3xl border border-[#D5E4EF] p-6 sm:p-12 shadow-sm space-y-10 text-xs sm:text-sm text-[#334155] leading-relaxed">

          {/* Official Merchant & Data Fiduciary Identification */}
          <div className="rounded-2xl bg-[#F0FDF4] border-2 border-[#86EFAC] p-6 space-y-3">
            <div className="flex items-center gap-2.5 text-xs font-bold text-[#166534] uppercase tracking-wider">
              <Building2 className="w-4 h-4 text-[#16A34A]" />
              <span>Data Fiduciary &amp; Legal Merchant Identification</span>
            </div>
            <p className="text-xs text-[#166534] leading-relaxed">
              This Privacy Policy explains how personal, diagnostic, and transactional data collected on the <strong>Healvia</strong> platform is processed by the legal operating merchant:
            </p>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-2 text-xs">
              <div className="bg-white p-3 rounded-xl border border-[#BBF7D0]">
                <span className="block text-[10px] uppercase font-bold text-[#526A82]">Legal Merchant Name</span>
                <span className="font-bold text-[#163B63] text-sm">{BRAND.legalMerchantName}</span>
              </div>
              <div className="bg-white p-3 rounded-xl border border-[#BBF7D0]">
                <span className="block text-[10px] uppercase font-bold text-[#526A82]">Registered Contact Email</span>
                <a href={`mailto:${BRAND.registeredEmail}`} className="font-semibold text-[#258FE5] underline break-all">
                  {BRAND.registeredEmail}
                </a>
              </div>
              <div className="bg-white p-3 rounded-xl border border-[#BBF7D0]">
                <span className="block text-[10px] uppercase font-bold text-[#526A82]">Registered Contact Phone</span>
                <a href={`tel:${BRAND.registeredPhone}`} className="font-semibold text-[#258FE5] underline">
                  +91 {BRAND.registeredPhone}
                </a>
              </div>
            </div>
          </div>

          {/* 1. Introduction & Scope */}
          <div className="space-y-3">
            <h2 className="text-lg font-serif font-bold text-[#163B63] flex items-center gap-2">
              <span className="w-6 h-6 rounded-full bg-[#EAF5FC] text-[#123D68] text-xs flex items-center justify-center font-bold">1</span>
              <span>Commitment to Clinical Data Privacy</span>
            </h2>
            <p>
              At <strong>Healvia</strong>, operated by <strong>{BRAND.legalMerchantName}</strong>, we treat health data with the highest degree of medical confidentiality and security. This policy outlines our collection, storage, processing, and disclosure practices in compliance with applicable Indian information technology and digital personal data protection laws.
            </p>
          </div>

          {/* 2. Information We Collect */}
          <div className="space-y-3">
            <h2 className="text-lg font-serif font-bold text-[#163B63] flex items-center gap-2">
              <span className="w-6 h-6 rounded-full bg-[#EAF5FC] text-[#123D68] text-xs flex items-center justify-center font-bold">2</span>
              <span>Information We Collect</span>
            </h2>
            <p>To provide personalized healthcare scheduling and records services, we collect:</p>
            <ul className="list-disc pl-5 space-y-1.5 text-xs">
              <li><strong>Personal Identifiers:</strong> Name, phone number, email address, age, gender, and appointment contact details.</li>
              <li><strong>Medical &amp; Diagnostic Records:</strong> Laboratory reports, blood test results, clinical prescriptions, and symptom histories uploaded voluntarily into the Patient Sanctuary.</li>
              <li><strong>Physician Verification Records:</strong> For doctors, council registration certificates, degrees, clinical specializations, and state council registration numbers verified for practicing credentials.</li>
              <li><strong>Payment Transaction Data:</strong> Payment order identifiers, transaction amounts, and gateway status codes processed via Cashfree.</li>
            </ul>
          </div>

          {/* 3. Payment Processing & PCI-DSS Compliance */}
          <div className="space-y-3">
            <h2 className="text-lg font-serif font-bold text-[#163B63] flex items-center gap-2">
              <span className="w-6 h-6 rounded-full bg-[#EAF5FC] text-[#123D68] text-xs flex items-center justify-center font-bold">3</span>
              <span>Payment Information &amp; Cashfree Gateway</span>
            </h2>
            <p>
              All online consultation payments on Healvia are processed through certified, PCI-DSS compliant payment gateways, primarily <strong>Cashfree Payments</strong>.
            </p>
            <div className="p-4 rounded-2xl bg-[#F8FAFC] border border-[#CBD5E1] text-xs text-[#334155] leading-relaxed space-y-1">
              <strong>Zero Card Data Retention:</strong> Neither Healvia nor <strong>{BRAND.legalMerchantName}</strong> captures, stores, or processes your credit/debit card numbers, CVVs, netbanking passwords, or UPI PINs. Transactions occur over encrypted end-to-end SSL/TLS tunnels directly between your browser and Cashfree.
            </div>
          </div>

          {/* 4. How We Use Healthcare Data */}
          <div className="space-y-3">
            <h2 className="text-lg font-serif font-bold text-[#163B63] flex items-center gap-2">
              <span className="w-6 h-6 rounded-full bg-[#EAF5FC] text-[#123D68] text-xs flex items-center justify-center font-bold">4</span>
              <span>Permitted Use of Data</span>
            </h2>
            <p>Your data is utilized strictly for legitimate clinical, operational, and merchant purposes:</p>
            <ul className="list-disc pl-5 space-y-1 text-xs">
              <li>Scheduling, managing, and confirming consultations with your chosen doctors.</li>
              <li>Structuring diagnostic reports through our AI Document Intelligence system for patient comprehension.</li>
              <li>Verifying practitioner licenses with state medical councils for patient safety.</li>
              <li>Transmitting transactional notifications, payment confirmations, and appointment reminders.</li>
              <li>Complying with statutory accounting and tax regulations under Indian law.</li>
            </ul>
            <p className="text-xs font-semibold text-[#163B63] pt-1">
              We never sell, rent, or monetize personal healthcare information to third-party pharmaceutical companies or advertising brokers.
            </p>
          </div>

          {/* 5. Data Security & Encryption */}
          <div className="space-y-3">
            <h2 className="text-lg font-serif font-bold text-[#163B63] flex items-center gap-2">
              <span className="w-6 h-6 rounded-full bg-[#EAF5FC] text-[#123D68] text-xs flex items-center justify-center font-bold">5</span>
              <span>Encryption &amp; Storage Protocols</span>
            </h2>
            <p>
              Diagnostic records, lab summaries, and medical profiles are secured using industry-standard AES-256 encryption at rest and TLS 1.3 cryptographic protocols during transit. Access to medical records is restricted exclusively to authorized account holders and the specific medical doctors you choose to consult with.
            </p>
          </div>

          {/* 6. User Rights & Data Deletion */}
          <div className="space-y-3">
            <h2 className="text-lg font-serif font-bold text-[#163B63] flex items-center gap-2">
              <span className="w-6 h-6 rounded-full bg-[#EAF5FC] text-[#123D68] text-xs flex items-center justify-center font-bold">6</span>
              <span>User Rights &amp; Control</span>
            </h2>
            <p>
              Patients retain complete ownership of their health information. You may access, download, rectify, or request deletion of your uploaded health records at any time by contacting the merchant compliance team.
            </p>
          </div>

          {/* 7. Data Protection & Grievance Officer */}
          <div className="space-y-3 pt-4 border-t border-[#E2ECE9]">
            <h2 className="text-lg font-serif font-bold text-[#163B63] flex items-center gap-2">
              <span className="w-6 h-6 rounded-full bg-[#EAF5FC] text-[#123D68] text-xs flex items-center justify-center font-bold">7</span>
              <span>Grievance Officer &amp; Merchant Contact</span>
            </h2>
            <p>
              In accordance with the Information Technology Act and the rules made thereunder, the contact details of the Grievance Officer and legal merchant are provided below:
            </p>
            <div className="p-4 rounded-2xl bg-[#F8FAFC] border border-[#CBD5E1] space-y-1.5 text-xs text-[#334155]">
              <div><strong>Grievance Officer / Legal Merchant:</strong> {BRAND.legalMerchantName}</div>
              <div><strong>Operating Platform:</strong> {BRAND.name}</div>
              <div><strong>Email:</strong> <a href={`mailto:${BRAND.registeredEmail}`} className="text-[#258FE5] underline">{BRAND.registeredEmail}</a></div>
              <div><strong>Phone:</strong> <a href={`tel:${BRAND.registeredPhone}`} className="text-[#258FE5] underline">+91 {BRAND.registeredPhone}</a></div>
              <div><strong>Response Window:</strong> Queries will be acknowledged within 48 hours and resolved within 30 days.</div>
            </div>
          </div>

        </div>
      </section>
    </div>
  );
}
