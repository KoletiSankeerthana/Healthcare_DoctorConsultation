"use client";

import React, { useState } from "react";
import Link from "next/link";
import { BRAND } from "@/lib/brand";
import {
  Mail,
  Phone,
  Building2,
  Clock,
  ShieldCheck,
  Send,
  CheckCircle2,
  AlertCircle,
  HelpCircle,
  CreditCard,
  Stethoscope,
  Headphones
} from "lucide-react";

export default function ContactPage() {
  const [formData, setFormData] = useState({
    name: "",
    email: "",
    phone: "",
    subject: "General Inquiry",
    message: ""
  });
  const [submitted, setSubmitted] = useState(false);
  const [loading, setLoading] = useState(false);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setTimeout(() => {
      setLoading(false);
      setSubmitted(true);
    }, 600);
  };

  return (
    <div className="min-h-screen bg-[#F5F9FC] text-left">
      {/* Hero Header */}
      <section className="bg-gradient-to-b from-[#123D68] to-[#164E78] text-white py-14 sm:py-20 border-b border-white/10">
        <div className="max-w-6xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="max-w-3xl space-y-4">
            <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-white/10 border border-white/20 text-xs font-semibold text-[#18B7AE]">
              <Headphones className="w-3.5 h-3.5" />
              <span>Customer Care &amp; Merchant Support</span>
            </div>
            <h1 className="text-3xl sm:text-5xl font-serif font-normal tracking-tight">
              Contact Healvia Support
            </h1>
            <p className="text-sm sm:text-base text-[#DCECF8] font-light leading-relaxed">
              Have questions about doctor consultations, appointment bookings, medical records, or payment transactions? Our dedicated support and merchant compliance desk is here to assist you.
            </p>
          </div>
        </div>
      </section>

      {/* Main Content Area */}
      <section className="max-w-6xl mx-auto px-4 sm:px-6 lg:px-8 py-12 sm:py-16">
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-8 lg:gap-12">
          
          {/* Left Column: Official Legal & Merchant KYC Details */}
          <div className="lg:col-span-5 space-y-6">
            
            {/* Primary Cashfree Merchant Identification Box */}
            <div className="bg-white rounded-3xl border-2 border-[#20B8AD] p-6 sm:p-8 shadow-sm space-y-5">
              <div className="flex items-center gap-3 pb-3 border-b border-[#E2ECE9]">
                <div className="w-10 h-10 rounded-2xl bg-[#EAF5FC] text-[#123D68] flex items-center justify-center font-bold">
                  <Building2 className="w-5 h-5 text-[#20B8AD]" />
                </div>
                <div>
                  <h2 className="text-base font-bold text-[#163B63]">
                    Merchant &amp; Legal Entity Information
                  </h2>
                  <p className="text-[11px] text-[#526A82]">
                    Verified KYC profile for platform governance &amp; payments
                  </p>
                </div>
              </div>

              <div className="space-y-4 text-xs">
                <div>
                  <span className="block text-[11px] font-semibold text-[#526A82] uppercase tracking-wider">
                    Platform / Brand Name
                  </span>
                  <span className="text-base font-serif font-bold text-[#163B63]">
                    {BRAND.name}
                  </span>
                </div>

                <div className="p-3.5 rounded-2xl bg-[#F0FDF4] border border-[#BBF7D0]">
                  <span className="block text-[11px] font-bold text-[#166534] uppercase tracking-wider">
                    Legal Merchant Name (Operator)
                  </span>
                  <span className="text-base font-bold text-[#15803D] tracking-wide">
                    {BRAND.legalMerchantName}
                  </span>
                  <p className="text-[11px] text-[#166534] mt-1">
                    Operates and manages the Healvia digital doctor consultation and telemedicine platform.
                  </p>
                </div>

                <div>
                  <span className="block text-[11px] font-semibold text-[#526A82] uppercase tracking-wider">
                    Registered Contact Email
                  </span>
                  <a
                    href={`mailto:${BRAND.registeredEmail}`}
                    className="text-sm font-semibold text-[#258FE5] hover:text-[#123D68] underline break-all flex items-center gap-1.5 mt-0.5"
                  >
                    <Mail className="w-4 h-4 text-[#20B8AD] shrink-0" />
                    <span>{BRAND.registeredEmail}</span>
                  </a>
                </div>

                <div>
                  <span className="block text-[11px] font-semibold text-[#526A82] uppercase tracking-wider">
                    Registered Contact Phone
                  </span>
                  <a
                    href={`tel:${BRAND.registeredPhone}`}
                    className="text-sm font-semibold text-[#258FE5] hover:text-[#123D68] underline flex items-center gap-1.5 mt-0.5"
                  >
                    <Phone className="w-4 h-4 text-[#20B8AD] shrink-0" />
                    <span>+91 {BRAND.registeredPhone} (Mobile: {BRAND.registeredPhone})</span>
                  </a>
                </div>

                <div className="pt-2 border-t border-[#E2ECE9] space-y-2 text-[11px] text-[#526A82]">
                  <div className="flex items-center gap-2">
                    <Clock className="w-3.5 h-3.5 text-[#20B8AD] shrink-0" />
                    <span>Support Hours: Monday – Saturday, 9:00 AM – 6:00 PM IST</span>
                  </div>
                  <div className="flex items-center gap-2">
                    <ShieldCheck className="w-3.5 h-3.5 text-[#20B8AD] shrink-0" />
                    <span>Official grievance &amp; merchant resolution desk</span>
                  </div>
                </div>
              </div>
            </div>

            {/* Support Departments Card */}
            <div className="bg-white rounded-3xl border border-[#D5E4EF] p-6 space-y-4 text-xs">
              <h3 className="font-bold text-[#163B63] text-sm flex items-center gap-2">
                <HelpCircle className="w-4 h-4 text-[#20B8AD]" />
                <span>Specialized Support Channels</span>
              </h3>

              <div className="space-y-3">
                <div className="p-3 rounded-2xl bg-[#F5F9FC] border border-[#E2ECE9]">
                  <div className="flex items-center gap-2 font-semibold text-[#163B63]">
                    <CreditCard className="w-3.5 h-3.5 text-[#258FE5]" />
                    <span>Payment &amp; Billing Inquiries</span>
                  </div>
                  <p className="text-[11px] text-[#526A82] mt-0.5">
                    For Cashfree transaction queries, refunds, or payment receipt verification, email <strong className="text-[#163B63]">{BRAND.registeredEmail}</strong> with your Order ID.
                  </p>
                </div>

                <div className="p-3 rounded-2xl bg-[#F5F9FC] border border-[#E2ECE9]">
                  <div className="flex items-center gap-2 font-semibold text-[#163B63]">
                    <Stethoscope className="w-3.5 h-3.5 text-[#20B8AD]" />
                    <span>Appointment &amp; Consultation Help</span>
                  </div>
                  <p className="text-[11px] text-[#526A82] mt-0.5">
                    Assistance with rescheduling, telemedicine room links, or doctor availability coordination.
                  </p>
                </div>
              </div>
            </div>

          </div>

          {/* Right Column: Interactive Contact Form */}
          <div className="lg:col-span-7">
            <div className="bg-white rounded-3xl border border-[#D5E4EF] p-6 sm:p-10 shadow-sm space-y-6">
              <div>
                <h2 className="text-xl sm:text-2xl font-serif text-[#163B63]">
                  Send a Direct Message
                </h2>
                <p className="text-xs sm:text-sm text-[#526A82] mt-1 font-light">
                  Please fill out the form below. Our response team will review your message and reply to your registered email address within 24 business hours.
                </p>
              </div>

              {submitted ? (
                <div className="p-6 rounded-2xl bg-[#F0FDF4] border border-[#BBF7D0] space-y-3 text-center">
                  <div className="w-12 h-12 rounded-full bg-[#DCFCE7] text-[#16A34A] mx-auto flex items-center justify-center">
                    <CheckCircle2 className="w-6 h-6" />
                  </div>
                  <h3 className="text-base font-bold text-[#15803D]">
                    Message Sent Successfully
                  </h3>
                  <p className="text-xs text-[#166534] max-w-md mx-auto leading-relaxed">
                    Thank you for reaching out to Healvia. A support representative from legal merchant <strong>{BRAND.legalMerchantName}</strong> will contact you at <strong>{formData.email}</strong> shortly.
                  </p>
                  <button
                    onClick={() => {
                      setSubmitted(false);
                      setFormData({
                        name: "",
                        email: "",
                        phone: "",
                        subject: "General Inquiry",
                        message: ""
                      });
                    }}
                    className="mt-2 text-xs font-semibold text-[#15803D] hover:underline"
                  >
                    Send another inquiry &rarr;
                  </button>
                </div>
              ) : (
                <form onSubmit={handleSubmit} className="space-y-4 text-xs">
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                    <div>
                      <label className="block text-[11px] font-semibold text-[#163B63] mb-1.5 uppercase tracking-wider">
                        Full Name *
                      </label>
                      <input
                        type="text"
                        required
                        value={formData.name}
                        onChange={(e) => setFormData({ ...formData, name: e.target.value })}
                        placeholder="Your full name"
                        className="w-full px-4 py-3 rounded-xl border border-[#D5E4EF] bg-[#F5F9FC] text-[#163B63] focus:outline-hidden focus:border-[#20B8AD] transition-colors"
                      />
                    </div>
                    <div>
                      <label className="block text-[11px] font-semibold text-[#163B63] mb-1.5 uppercase tracking-wider">
                        Email Address *
                      </label>
                      <input
                        type="email"
                        required
                        value={formData.email}
                        onChange={(e) => setFormData({ ...formData, email: e.target.value })}
                        placeholder="name@example.com"
                        className="w-full px-4 py-3 rounded-xl border border-[#D5E4EF] bg-[#F5F9FC] text-[#163B63] focus:outline-hidden focus:border-[#20B8AD] transition-colors"
                      />
                    </div>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                    <div>
                      <label className="block text-[11px] font-semibold text-[#163B63] mb-1.5 uppercase tracking-wider">
                        Phone Number
                      </label>
                      <input
                        type="tel"
                        value={formData.phone}
                        onChange={(e) => setFormData({ ...formData, phone: e.target.value })}
                        placeholder="10-digit mobile number"
                        className="w-full px-4 py-3 rounded-xl border border-[#D5E4EF] bg-[#F5F9FC] text-[#163B63] focus:outline-hidden focus:border-[#20B8AD] transition-colors"
                      />
                    </div>
                    <div>
                      <label className="block text-[11px] font-semibold text-[#163B63] mb-1.5 uppercase tracking-wider">
                        Inquiry Category *
                      </label>
                      <select
                        value={formData.subject}
                        onChange={(e) => setFormData({ ...formData, subject: e.target.value })}
                        className="w-full px-4 py-3 rounded-xl border border-[#D5E4EF] bg-[#F5F9FC] text-[#163B63] focus:outline-hidden focus:border-[#20B8AD] transition-colors"
                      >
                        <option value="General Inquiry">General Inquiry</option>
                        <option value="Appointment & Doctor Booking">Appointment &amp; Doctor Booking</option>
                        <option value="Payment & Cashfree Billing">Payment &amp; Cashfree Billing</option>
                        <option value="Doctor Onboarding & Verification">Doctor Onboarding &amp; Verification</option>
                        <option value="Merchant Governance & Compliance">Merchant Governance &amp; Compliance</option>
                      </select>
                    </div>
                  </div>

                  <div>
                    <label className="block text-[11px] font-semibold text-[#163B63] mb-1.5 uppercase tracking-wider">
                      Message *
                    </label>
                    <textarea
                      required
                      rows={5}
                      value={formData.message}
                      onChange={(e) => setFormData({ ...formData, message: e.target.value })}
                      placeholder="Please provide details of your query, including appointment or payment reference numbers if applicable..."
                      className="w-full px-4 py-3 rounded-xl border border-[#D5E4EF] bg-[#F5F9FC] text-[#163B63] focus:outline-hidden focus:border-[#20B8AD] transition-colors resize-none"
                    />
                  </div>

                  <div className="pt-2">
                    <button
                      type="submit"
                      disabled={loading}
                      className="w-full sm:w-auto px-8 py-3.5 rounded-2xl bg-[#123D68] hover:bg-[#163B63] text-white font-semibold text-xs transition-all shadow-md flex items-center justify-center gap-2 cursor-pointer disabled:opacity-50"
                    >
                      <Send className="w-4 h-4 text-[#20B8AD]" />
                      <span>{loading ? "Transmitting..." : "Submit Inquiry"}</span>
                    </button>
                  </div>
                </form>
              )}

              {/* Emergency Banner */}
              <div className="rounded-2xl bg-amber-50 border border-amber-200 p-4 text-[11px] text-amber-900 flex items-start gap-2.5">
                <AlertCircle className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
                <div className="leading-relaxed">
                  <strong>Medical Emergency Notice:</strong> Healvia is an online healthcare consultation platform. If you or someone you are assisting is experiencing an acute life-threatening medical emergency (e.g. chest pain, severe trauma, stroke symptoms), please immediately dial emergency medical services (<strong>112</strong> or <strong>108</strong> in India) or visit the nearest emergency hospital.
                </div>
              </div>
            </div>
          </div>

        </div>
      </section>
    </div>
  );
}
