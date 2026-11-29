"use client";

import React from "react";
import Link from "next/link";
import { BRAND } from "@/lib/brand";
import {
  FileText,
  ShieldCheck,
  Building2,
  Mail,
  Phone,
  AlertCircle,
  CreditCard,
  Scale,
  CalendarCheck
} from "lucide-react";

export default function TermsPage() {
  return (
    <div className="min-h-screen bg-[#F5F9FC] text-left">
      {/* Header */}
      <section className="bg-gradient-to-b from-[#123D68] to-[#164E78] text-white py-14 sm:py-20 border-b border-white/10">
        <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="space-y-4 max-w-3xl">
            <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-white/10 border border-white/20 text-xs font-semibold text-[#18B7AE]">
              <Scale className="w-3.5 h-3.5" />
              <span>Legal Governance &amp; Platform Agreement</span>
            </div>
            <h1 className="text-3xl sm:text-5xl font-serif font-normal tracking-tight">
              Terms &amp; Conditions
            </h1>
            <p className="text-sm sm:text-base text-[#DCECF8] font-light leading-relaxed">
              Last Updated: November 2026. Please read these terms carefully before accessing or booking healthcare consultations on the Healvia platform.
            </p>
          </div>
        </div>
      </section>

      {/* Main Content */}
      <section className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 py-12 sm:py-16">
        <div className="bg-white rounded-3xl border border-[#D5E4EF] p-6 sm:p-12 shadow-sm space-y-10 text-xs sm:text-sm text-[#334155] leading-relaxed">

          {/* Official Merchant / Legal Entity Identification */}
          <div className="rounded-2xl bg-[#F0FDF4] border-2 border-[#86EFAC] p-6 space-y-3">
            <div className="flex items-center gap-2.5 text-xs font-bold text-[#166534] uppercase tracking-wider">
              <Building2 className="w-4 h-4 text-[#16A34A]" />
              <span>Merchant &amp; Operator Identification</span>
            </div>
            <p className="text-xs text-[#166534] leading-relaxed">
              The digital healthcare ecosystem, web portal, telemedicine interfaces, and consultation services operating under the trade and brand name <strong>Healvia</strong> (&quot;Platform&quot;) are owned, operated, and legally administered by:
            </p>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-2 text-xs">
              <div className="bg-white p-3 rounded-xl border border-[#BBF7D0]">
                <span className="block text-[10px] uppercase font-bold text-[#526A82]">Legal Merchant Name</span>
                <span className="font-bold text-[#163B63] text-sm">{BRAND.legalMerchantName}</span>
              </div>
              <div className="bg-white p-3 rounded-xl border border-[#BBF7D0]">
                <span className="block text-[10px] uppercase font-bold text-[#526A82]">Registered Email</span>
                <a href={`mailto:${BRAND.registeredEmail}`} className="font-semibold text-[#258FE5] underline break-all">
                  {BRAND.registeredEmail}
                </a>
              </div>
              <div className="bg-white p-3 rounded-xl border border-[#BBF7D0]">
                <span className="block text-[10px] uppercase font-bold text-[#526A82]">Registered Phone</span>
                <a href={`tel:${BRAND.registeredPhone}`} className="font-semibold text-[#258FE5] underline">
                  +91 {BRAND.registeredPhone}
                </a>
              </div>
            </div>
          </div>

          {/* 1. Acceptance of Terms */}
          <div className="space-y-3">
            <h2 className="text-lg font-serif font-bold text-[#163B63] flex items-center gap-2">
              <span className="w-6 h-6 rounded-full bg-[#EAF5FC] text-[#123D68] text-xs flex items-center justify-center font-bold">1</span>
              <span>Acceptance of Agreement</span>
            </h2>
            <p>
              By accessing, browsing, registering an account, or purchasing doctor appointments on <strong>Healvia</strong> (operated by <strong>{BRAND.legalMerchantName}</strong>), you acknowledge that you have read, understood, and agreed to be bound by these Terms and Conditions and our Privacy Policy. If you do not accept these terms, you must refrain from using the platform.
            </p>
          </div>

          {/* 2. Nature of Platform & Medical Services */}
          <div className="space-y-3">
            <h2 className="text-lg font-serif font-bold text-[#163B63] flex items-center gap-2">
              <span className="w-6 h-6 rounded-full bg-[#EAF5FC] text-[#123D68] text-xs flex items-center justify-center font-bold">2</span>
              <span>Platform Role &amp; Clinical Disclaimers</span>
            </h2>
            <p>
              Healvia is a digital technology platform facilitating appointments between registered patients and council-verified medical practitioners for in-person and digital audio/video teleconsultations. Healvia also provides digital health record organization and AI-assisted health document summaries.
            </p>
            <div className="p-4 rounded-xl bg-amber-50 border border-amber-200 text-xs text-amber-900 leading-relaxed space-y-1">
              <strong>Emergency Care Limitation:</strong> Healvia is not an emergency medical service provider. In the event of a severe or life-threatening medical emergency (such as cardiac arrest, severe chest pain, major trauma, or sudden stroke symptoms), you must contact local emergency medical services (112 or 108 in India) or visit the nearest hospital emergency department immediately.
            </div>
          </div>

          {/* 3. Practitioner Credential Verification */}
          <div className="space-y-3">
            <h2 className="text-lg font-serif font-bold text-[#163B63] flex items-center gap-2">
              <span className="w-6 h-6 rounded-full bg-[#EAF5FC] text-[#123D68] text-xs flex items-center justify-center font-bold">3</span>
              <span>Doctor Verification &amp; Clinical Autonomy</span>
            </h2>
            <p>
              Every physician listed on Healvia undergoes registration review against State Medical Councils or the National Medical Commission (NMC). Independent doctors exercise complete clinical judgment regarding consultations, diagnostics, and prescriptions. <strong>{BRAND.legalMerchantName}</strong> provides the technological and scheduling infrastructure and does not influence individual clinical medical opinions.
            </p>
          </div>

          {/* 4. Appointments, Payments & Cashfree Gateway */}
          <div className="space-y-3">
            <h2 className="text-lg font-serif font-bold text-[#163B63] flex items-center gap-2">
              <span className="w-6 h-6 rounded-full bg-[#EAF5FC] text-[#123D68] text-xs flex items-center justify-center font-bold">4</span>
              <span>Consultation Fees, Billing &amp; Payment Gateway</span>
            </h2>
            <p>
              Doctor consultation fees are set transparently by practicing physicians and displayed prior to booking. Online transactions on Healvia are processed through authorized, PCI-DSS compliant payment aggregators including <strong>Cashfree Payments</strong>.
            </p>
            <ul className="list-disc pl-5 space-y-1 text-xs">
              <li>All payments are transacted in Indian Rupees (INR) unless otherwise explicitly specified.</li>
              <li>Healvia and <strong>{BRAND.legalMerchantName}</strong> do not store sensitive payment card details, PINs, or CVVs on our servers.</li>
              <li>A booking confirmation receipt with complete transaction references is issued upon successful gateway confirmation.</li>
            </ul>
          </div>

          {/* 5. Cancellation & Refund Policy */}
          <div className="space-y-3">
            <h2 className="text-lg font-serif font-bold text-[#163B63] flex items-center gap-2">
              <span className="w-6 h-6 rounded-full bg-[#EAF5FC] text-[#123D68] text-xs flex items-center justify-center font-bold">5</span>
              <span>Cancellation, Rescheduling &amp; Refunds</span>
            </h2>
            <p>
              Patients may reschedule or cancel scheduled appointments up to two (2) hours prior to the slot time via their Patient Sanctuary portal. In the event of an unavoidable cancellation initiated by a doctor, or a failed teleconsultation session resulting from technical failure, a full refund will be processed back to the original payment source within 5 to 7 banking days via Cashfree.
            </p>
          </div>

          {/* 6. User Conduct & Security */}
          <div className="space-y-3">
            <h2 className="text-lg font-serif font-bold text-[#163B63] flex items-center gap-2">
              <span className="w-6 h-6 rounded-full bg-[#EAF5FC] text-[#123D68] text-xs flex items-center justify-center font-bold">6</span>
              <span>Account Responsibility &amp; Data Security</span>
            </h2>
            <p>
              Users are responsible for maintaining the confidentiality of their authentication credentials and for all activities conducted under their account. You agree to provide accurate medical information during consultations and document uploads.
            </p>
          </div>

          {/* 7. Governing Law & Dispute Resolution */}
          <div className="space-y-3">
            <h2 className="text-lg font-serif font-bold text-[#163B63] flex items-center gap-2">
              <span className="w-6 h-6 rounded-full bg-[#EAF5FC] text-[#123D68] text-xs flex items-center justify-center font-bold">7</span>
              <span>Governing Law &amp; Jurisdiction</span>
            </h2>
            <p>
              These Terms shall be governed and construed in accordance with the laws of India. Any disputes arising in connection with the platform, bookings, or merchant obligations under legal entity <strong>{BRAND.legalMerchantName}</strong> shall be subject to the exclusive jurisdiction of the competent courts in India.
            </p>
          </div>

          {/* 8. Merchant Contact & Grievance Officer */}
          <div className="space-y-3 pt-4 border-t border-[#E2ECE9]">
            <h2 className="text-lg font-serif font-bold text-[#163B63] flex items-center gap-2">
              <span className="w-6 h-6 rounded-full bg-[#EAF5FC] text-[#123D68] text-xs flex items-center justify-center font-bold">8</span>
              <span>Legal Notice &amp; Grievance Officer</span>
            </h2>
            <p>
              For legal communications, billing disputes, or grievance redressal regarding platform operations, please contact the legal merchant desk:
            </p>
            <div className="p-4 rounded-2xl bg-[#F8FAFC] border border-[#CBD5E1] space-y-1.5 text-xs text-[#334155]">
              <div><strong>Legal Merchant Name:</strong> {BRAND.legalMerchantName}</div>
              <div><strong>Operating Brand:</strong> {BRAND.name}</div>
              <div><strong>Registered Email:</strong> <a href={`mailto:${BRAND.registeredEmail}`} className="text-[#258FE5] underline">{BRAND.registeredEmail}</a></div>
              <div><strong>Registered Phone:</strong> <a href={`tel:${BRAND.registeredPhone}`} className="text-[#258FE5] underline">+91 {BRAND.registeredPhone}</a></div>
            </div>
          </div>

        </div>
      </section>
    </div>
  );
}
