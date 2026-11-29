import React from "react";
import Link from "next/link";
import Image from "next/image";
import { BRAND } from "@/lib/brand";
import { ShieldCheck, Mail, Phone, MapPin, ArrowUpRight, Building2 } from "lucide-react";

export const Footer: React.FC = () => {
  return (
    <footer className="bg-[#163B63] text-[#F5F9FC] pt-16 pb-12 border-t border-[#258FE5]/30 text-left">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        {/* Top Clinical Transparency Notice */}
        <div className="mb-12 rounded-2xl bg-[#0E2742] border border-[#258FE5]/30 p-5 sm:p-6 flex flex-col sm:flex-row items-start sm:items-center gap-4 text-xs text-[#EAF5FC]/90">
          <div className="w-10 h-10 rounded-full bg-[#258FE5]/20 text-[#20B8AD] flex items-center justify-center shrink-0 border border-[#20B8AD]/30">
            <ShieldCheck className="w-5 h-5 text-[#20B8AD]" />
          </div>
          <div className="leading-relaxed">
            <span className="font-semibold text-white">Demonstration Platform Governance: </span>
            {BRAND.demoDisclaimer} {BRAND.emergencyNote}
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-12 gap-10 pb-12 border-b border-[#258FE5]/20">
          {/* Brand Info & Legal Merchant Details */}
          <div className="lg:col-span-5 space-y-5">
            <Link href="/" className="inline-flex items-center gap-3">
              <div className="w-10 h-10 rounded-full overflow-hidden flex items-center justify-center bg-white border border-white/20 shrink-0">
                <Image
                  src={BRAND.logo}
                  alt={`${BRAND.displayName} Logo`}
                  width={40}
                  height={40}
                  className="w-full h-full object-contain"
                />
              </div>
              <div className="flex flex-col">
                <span className="text-2xl font-serif font-normal tracking-tight text-white">
                  {BRAND.displayName}
                </span>
                <span className="text-[10px] tracking-[0.16em] font-sans font-semibold text-[#20B8AD] uppercase">
                  {BRAND.tagline}
                </span>
              </div>
            </Link>

            <p className="text-sm text-[#EAF5FC]/80 leading-relaxed max-w-md font-light">
              {BRAND.fullDescription}
            </p>

            {/* Cashfree Merchant & Contact Details Card */}
            <div className="rounded-2xl bg-[#0E2742]/80 border border-[#20B8AD]/40 p-4 space-y-2.5 text-xs text-[#EAF5FC]">
              <div className="text-[10px] uppercase tracking-wider font-bold text-[#20B8AD] flex items-center gap-1.5 pb-1 border-b border-white/10">
                <Building2 className="w-3.5 h-3.5 text-[#20B8AD]" />
                <span>Merchant &amp; Operator Identification</span>
              </div>
              
              <div className="flex flex-wrap items-baseline gap-1.5">
                <span className="text-[#A5C7E5] text-[11px]">Platform Name:</span>
                <span className="font-semibold text-white">{BRAND.name}</span>
              </div>

              <div className="flex flex-wrap items-baseline gap-1.5">
                <span className="text-[#A5C7E5] text-[11px]">Legal Merchant Name:</span>
                <span className="font-bold text-white tracking-wide">{BRAND.legalMerchantName}</span>
              </div>

              <div className="flex items-center gap-2 pt-1">
                <Mail className="w-3.5 h-3.5 text-[#20B8AD] shrink-0" />
                <span className="text-[#A5C7E5] text-[11px]">Registered Email:</span>
                <a
                  href={`mailto:${BRAND.registeredEmail}`}
                  className="text-white hover:text-[#20B8AD] underline transition-colors break-all"
                >
                  {BRAND.registeredEmail}
                </a>
              </div>

              <div className="flex items-center gap-2">
                <Phone className="w-3.5 h-3.5 text-[#20B8AD] shrink-0" />
                <span className="text-[#A5C7E5] text-[11px]">Registered Phone:</span>
                <a
                  href={`tel:${BRAND.registeredPhone}`}
                  className="text-white hover:text-[#20B8AD] underline transition-colors"
                >
                  {BRAND.displayPhone} ({BRAND.registeredPhone})
                </a>
              </div>

              <div className="flex items-center gap-2 text-[11px] text-[#A5C7E5]">
                <MapPin className="w-3.5 h-3.5 text-[#20B8AD] shrink-0" />
                <span>Operating Hubs: Hyderabad • Bangalore • Chennai • Mumbai</span>
              </div>
            </div>
          </div>

          {/* Column 1: For Patients */}
          <div className="lg:col-span-2 space-y-4">
            <h4 className="text-xs font-bold text-[#20B8AD] uppercase tracking-[0.15em]">
              For Patients
            </h4>
            <ul className="space-y-2.5 text-xs sm:text-sm text-[#EAF5FC]/80 font-normal">
              <li>
                <Link href="/doctors" className="hover:text-white transition-colors">
                  Find a Doctor
                </Link>
              </li>
              <li>
                <Link href="/#specialties" className="hover:text-white transition-colors">
                  Clinical Specialties
                </Link>
              </li>
              <li>
                <Link href="/ai-assistant" className="hover:text-white transition-colors flex items-center gap-1.5">
                  <span>AI Health Navigator</span>
                  <span className="text-[9px] px-1.5 py-0.2 bg-[#258FE5] text-white rounded-full font-bold">New</span>
                </Link>
              </li>
              <li>
                <Link href="/patient/dashboard" className="hover:text-white transition-colors">
                  Patient Sanctuary
                </Link>
              </li>
              <li>
                <Link href="/register" className="hover:text-white transition-colors">
                  Create Membership
                </Link>
              </li>
            </ul>
          </div>

          {/* Column 2: For Practitioners */}
          <div className="lg:col-span-2 space-y-4">
            <h4 className="text-xs font-bold text-[#20B8AD] uppercase tracking-[0.15em]">
              For Practitioners
            </h4>
            <ul className="space-y-2.5 text-xs sm:text-sm text-[#EAF5FC]/80 font-normal">
              <li>
                <Link href="/register/doctor" className="hover:text-white transition-colors flex items-center gap-1">
                  <span>Join as Medical Doctor</span>
                  <ArrowUpRight className="w-3.5 h-3.5 text-[#20B8AD]" />
                </Link>
              </li>
              <li>
                <Link href="/doctor/dashboard" className="hover:text-white transition-colors">
                  Physician Workspace
                </Link>
              </li>
              <li>
                <Link href="/admin/dashboard" className="hover:text-white transition-colors">
                  Governance Console
                </Link>
              </li>
              <li>
                <Link href="/login" className="hover:text-white transition-colors">
                  Practitioner Login
                </Link>
              </li>
              <li>
                <Link href="/#trust" className="hover:text-white transition-colors">
                  Credential Verification
                </Link>
              </li>
            </ul>
          </div>

          {/* Column 3: Legal & Support */}
          <div className="lg:col-span-3 space-y-4">
            <h4 className="text-xs font-bold text-[#20B8AD] uppercase tracking-[0.15em]">
              Legal &amp; Support
            </h4>
            <ul className="space-y-2.5 text-xs sm:text-sm text-[#EAF5FC]/80 font-normal">
              <li>
                <Link href="/contact" className="hover:text-white transition-colors flex items-center gap-1.5 font-medium text-white">
                  <span>Contact Us &amp; Support</span>
                  <ArrowUpRight className="w-3 h-3 text-[#20B8AD]" />
                </Link>
              </li>
              <li>
                <Link href="/terms" className="hover:text-white transition-colors">
                  Terms &amp; Conditions
                </Link>
              </li>
              <li>
                <Link href="/privacy" className="hover:text-white transition-colors">
                  Privacy Policy
                </Link>
              </li>
              <li>
                <Link href="/about" className="hover:text-white transition-colors">
                  About Healvia
                </Link>
              </li>
              <li>
                <Link href="/#trust" className="hover:text-white transition-colors">
                  Data Dignity &amp; Security
                </Link>
              </li>
            </ul>
          </div>
        </div>

        {/* Bottom Bar */}
        <div className="pt-8 flex flex-col md:flex-row items-center justify-between text-xs text-[#EAF5FC]/70 gap-4">
          <div className="space-y-1 text-center md:text-left">
            <p>© {new Date().getFullYear()} {BRAND.name}. All rights reserved. {BRAND.tagline}</p>
            <p className="text-[11px] text-[#A5C7E5]">
              Operated by Legal Entity: <strong className="text-white font-semibold">{BRAND.legalMerchantName}</strong> • Email: <a href={`mailto:${BRAND.registeredEmail}`} className="text-white underline">{BRAND.registeredEmail}</a> • Phone: <a href={`tel:${BRAND.registeredPhone}`} className="text-white underline">{BRAND.registeredPhone}</a>
            </p>
          </div>
          <div className="flex flex-wrap items-center justify-center gap-3 text-xs">
            <Link href="/terms" className="hover:text-white underline transition-colors">
              Terms &amp; Conditions
            </Link>
            <span>•</span>
            <Link href="/privacy" className="hover:text-white underline transition-colors">
              Privacy Policy
            </Link>
            <span>•</span>
            <Link href="/contact" className="hover:text-white underline transition-colors">
              Contact Us
            </Link>
            <span>•</span>
            <span>256-Bit Encrypted</span>
          </div>
        </div>
      </div>
    </footer>
  );
};
