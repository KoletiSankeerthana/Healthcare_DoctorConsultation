"use client";

import React, { useState, useEffect, useCallback } from "react";
import Image from "next/image";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { BRAND } from "@/lib/brand";
import { formatINR } from "@/lib/utils";
import { useAuth } from "@/contexts/AuthContext";
import { Modal } from "@/components/ui/Modal";
import { Button } from "@/components/ui/Button";
import {
  Stethoscope,
  ShieldCheck,
  CheckCircle2,
  XCircle,
  AlertCircle,
  Clock,
  Search,
  Filter,
  Users,
  Eye,
  FileCheck2,
  Building,
  RotateCw,
  ArrowRight,
  ChevronRight,
  Mail,
  Phone,
  Power,
  PowerOff,
  UserCheck,
  BadgeCheck,
  ExternalLink,
  ShieldAlert,
  Loader2
} from "lucide-react";

interface DoctorItem {
  id: string;
  name: string;
  title: string;
  specialty: string;
  registration_number: string;
  experience_years: number;
  consultation_fee: number;
  rating: number;
  review_count: number;
  clinic_name: string;
  clinic_city: string;
  verified: boolean;
  email: string;
  phone: string;
  is_active: boolean;
  user_id?: string;
  application_id?: string;
  application_status: string;
  application_reference?: string;
  created_at?: string;
}

export default function DoctorManagementPage() {
  const router = useRouter();
  const { user, isAuthenticated, isLoading: authLoading } = useAuth();

  const [doctors, setDoctors] = useState<DoctorItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [selectedDoctor, setSelectedDoctor] = useState<DoctorItem | null>(null);
  const [actionProcessing, setActionProcessing] = useState(false);
  const [feedback, setFeedback] = useState<{ type: "success" | "error"; text: string } | null>(null);

  // Rejection modal
  const [isRejectModalOpen, setIsRejectModalOpen] = useState(false);
  const [rejectReason, setRejectReason] = useState("");

  const fetchDoctors = useCallback(async () => {
    setLoading(true);
    try {
      const token = typeof window !== "undefined" ? localStorage.getItem("mediverse_session_token") : null;
      const res = await fetch(`/api/admin/doctors?search=${encodeURIComponent(search)}&status_filter=${encodeURIComponent(statusFilter)}`, {
        headers: {
          ...(token ? { Authorization: `Bearer ${token}` } : {})
        },
        credentials: "include"
      });

      if (res.ok) {
        const data = await res.json();
        setDoctors(data.doctors || []);
      } else if (res.status === 401 || res.status === 403) {
        setFeedback({ type: "error", text: "Administrator privileges required to view Doctor Management." });
      } else {
        setFeedback({ type: "error", text: "Failed to load doctor directory from backend." });
      }
    } catch (err: any) {
      console.error("[DoctorManagement] Error fetching doctors:", err);
      setFeedback({ type: "error", text: "Network error loading doctor records." });
    } finally {
      setLoading(false);
    }
  }, [search, statusFilter]);

  useEffect(() => {
    if (!authLoading) {
      if (!isAuthenticated || user?.role !== "admin") {
        // Allow brief render or prompt login
      }
      fetchDoctors();
    }
  }, [authLoading, isAuthenticated, user, fetchDoctors]);

  const handleToggleActive = async (doc: DoctorItem) => {
    setActionProcessing(true);
    setFeedback(null);
    try {
      const token = localStorage.getItem("mediverse_session_token");
      const nextActive = !doc.is_active;
      const res = await fetch("/api/admin/doctors", {
        method: "PATCH",
        headers: {
          "Content-Type": "application/json",
          ...(token ? { Authorization: `Bearer ${token}` } : {})
        },
        credentials: "include",
        body: JSON.stringify({
          doctor_id: doc.id,
          is_active: nextActive
        })
      });

      if (res.ok) {
        setFeedback({
          type: "success",
          text: `Doctor ${doc.name} account ${nextActive ? "activated" : "deactivated"} successfully.`
        });
        await fetchDoctors();
        if (selectedDoctor && selectedDoctor.id === doc.id) {
          setSelectedDoctor({ ...selectedDoctor, is_active: nextActive });
        }
      } else {
        const err = await res.json();
        setFeedback({ type: "error", text: err.error || "Failed to update doctor status." });
      }
    } catch (e: any) {
      setFeedback({ type: "error", text: e.message || "Error updating doctor." });
    } finally {
      setActionProcessing(false);
    }
  };

  const handleApproveApplication = async (doc: DoctorItem) => {
    setActionProcessing(true);
    setFeedback(null);
    try {
      const token = localStorage.getItem("mediverse_session_token");
      let res;
      if (doc.application_id) {
        res = await fetch(`/api/doctor-verification/admin/applications/${doc.application_id}/decision`, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            ...(token ? { Authorization: `Bearer ${token}` } : {})
          },
          credentials: "include",
          body: JSON.stringify({
            action: "approve",
            admin_id: user?.id || "admin-gov-1"
          })
        });
      } else {
        res = await fetch("/api/admin/doctors", {
          method: "PATCH",
          headers: {
            "Content-Type": "application/json",
            ...(token ? { Authorization: `Bearer ${token}` } : {})
          },
          credentials: "include",
          body: JSON.stringify({
            doctor_id: doc.id,
            verified: true,
            is_active: true,
            application_status: "approved"
          })
        });
      }

      if (res.ok) {
        setFeedback({ type: "success", text: `Dr. ${doc.name} has been approved and verified.` });
        setIsRejectModalOpen(false);
        setSelectedDoctor(null);
        await fetchDoctors();
      } else {
        const data = await res.json();
        setFeedback({ type: "error", text: data.error || "Approval action failed." });
      }
    } catch (e: any) {
      setFeedback({ type: "error", text: e.message || "Failed to approve doctor." });
    } finally {
      setActionProcessing(false);
    }
  };

  const handleRejectApplication = async () => {
    if (!selectedDoctor) return;
    setActionProcessing(true);
    setFeedback(null);
    try {
      const token = localStorage.getItem("mediverse_session_token");
      let res;
      if (selectedDoctor.application_id) {
        res = await fetch(`/api/doctor-verification/admin/applications/${selectedDoctor.application_id}/decision`, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            ...(token ? { Authorization: `Bearer ${token}` } : {})
          },
          credentials: "include",
          body: JSON.stringify({
            action: "reject",
            reason_category: "unverifiable_credentials",
            justification: rejectReason || "Credentials could not be verified against the state medical council.",
            admin_id: user?.id || "admin-gov-1"
          })
        });
      } else {
        res = await fetch("/api/admin/doctors", {
          method: "PATCH",
          headers: {
            "Content-Type": "application/json",
            ...(token ? { Authorization: `Bearer ${token}` } : {})
          },
          credentials: "include",
          body: JSON.stringify({
            doctor_id: selectedDoctor.id,
            verified: false,
            application_status: "rejected"
          })
        });
      }

      if (res.ok) {
        setFeedback({ type: "success", text: `Application for Dr. ${selectedDoctor.name} has been marked as rejected.` });
        setIsRejectModalOpen(false);
        setSelectedDoctor(null);
        await fetchDoctors();
      } else {
        const data = await res.json();
        setFeedback({ type: "error", text: data.error || "Rejection action failed." });
      }
    } catch (e: any) {
      setFeedback({ type: "error", text: e.message || "Failed to reject application." });
    } finally {
      setActionProcessing(false);
    }
  };

  // Metrics
  const totalCount = doctors.length;
  const verifiedCount = doctors.filter((d) => d.verified).length;
  const pendingCount = doctors.filter((d) => d.application_status === "pending_review" || d.application_status === "under_review").length;
  const inactiveCount = doctors.filter((d) => !d.is_active).length;

  return (
    <div className="min-h-screen bg-[#F5F9FC] py-8 sm:py-12 text-left">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 space-y-8">
        
        {/* Navigation Tabs Header */}
        <div className="bg-white rounded-3xl border border-[#D5E4EF] p-6 sm:p-8 shadow-xs flex flex-col md:flex-row md:items-center justify-between gap-6">
          <div className="space-y-1.5">
            <div className="flex items-center gap-2">
              <span className="text-xs font-semibold uppercase tracking-[0.2em] text-[#20B8AD]">
                Admin Operations Console
              </span>
              <span className="text-[10px] px-2.5 py-0.5 rounded-full bg-[#123D68] text-white font-semibold">
                Super Admin
              </span>
            </div>
            <h1 className="text-2xl sm:text-3xl font-serif text-[#163B63]">
              Doctor Management &amp; Directory
            </h1>
            <p className="text-xs sm:text-sm text-[#526A82] font-light">
              Manage all registered medical practitioners, audit verification credentials, and control platform access.
            </p>
          </div>

          {/* Quick Sub-Navigation Pills */}
          <div className="flex flex-wrap items-center gap-2 bg-[#F5F9FC] p-1.5 rounded-2xl border border-[#E2ECE9]">
            <Link
              href="/admin/dashboard"
              className="px-4 py-2 rounded-xl text-xs font-semibold text-[#526A82] hover:text-[#163B63] hover:bg-white transition-all"
            >
              Overview &amp; Verification
            </Link>
            <Link
              href="/admin/doctors"
              className="px-4 py-2 rounded-xl text-xs font-semibold bg-[#123D68] text-white shadow-xs"
            >
              Doctor Management
            </Link>
            <Link
              href="/admin/patients"
              className="px-4 py-2 rounded-xl text-xs font-semibold text-[#526A82] hover:text-[#163B63] hover:bg-white transition-all"
            >
              Patient Management
            </Link>
          </div>
        </div>

        {/* Feedback Alert */}
        {feedback && (
          <div
            className={`p-4 rounded-2xl text-xs font-medium flex items-center justify-between border ${
              feedback.type === "success"
                ? "bg-[#F0FDF4] border-[#BBF7D0] text-[#15803D]"
                : "bg-rose-50 border-rose-200 text-rose-800"
            }`}
          >
            <div className="flex items-center gap-2">
              {feedback.type === "success" ? (
                <CheckCircle2 className="w-4 h-4 text-[#16A34A] shrink-0" />
              ) : (
                <AlertCircle className="w-4 h-4 text-rose-600 shrink-0" />
              )}
              <span>{feedback.text}</span>
            </div>
            <button onClick={() => setFeedback(null)} className="text-xs underline opacity-80 hover:opacity-100">
              Dismiss
            </button>
          </div>
        )}

        {/* Real-time Metric Cards */}
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4 sm:gap-6">
          <div className="bg-white p-5 rounded-3xl border border-[#D5E4EF] shadow-2xs space-y-2">
            <div className="flex items-center justify-between text-xs font-bold text-[#526A82]">
              <span>TOTAL DOCTORS</span>
              <Stethoscope className="w-4 h-4 text-[#258FE5]" />
            </div>
            <div className="text-2xl sm:text-3xl font-serif text-[#163B63] font-bold">
              {totalCount}
            </div>
            <p className="text-[11px] text-[#526A82]">Registered in database</p>
          </div>

          <div className="bg-white p-5 rounded-3xl border border-[#D5E4EF] shadow-2xs space-y-2">
            <div className="flex items-center justify-between text-xs font-bold text-[#526A82]">
              <span>VERIFIED DOCTORS</span>
              <ShieldCheck className="w-4 h-4 text-[#16A34A]" />
            </div>
            <div className="text-2xl sm:text-3xl font-serif text-[#15803D] font-bold">
              {verifiedCount}
            </div>
            <p className="text-[11px] text-[#526A82]">Council accredited</p>
          </div>

          <div className="bg-white p-5 rounded-3xl border border-[#D5E4EF] shadow-2xs space-y-2">
            <div className="flex items-center justify-between text-xs font-bold text-[#526A82]">
              <span>PENDING APPROVAL</span>
              <Clock className="w-4 h-4 text-amber-500" />
            </div>
            <div className="text-2xl sm:text-3xl font-serif text-amber-700 font-bold">
              {pendingCount}
            </div>
            <p className="text-[11px] text-[#526A82]">Awaiting compliance review</p>
          </div>

          <div className="bg-white p-5 rounded-3xl border border-[#D5E4EF] shadow-2xs space-y-2">
            <div className="flex items-center justify-between text-xs font-bold text-[#526A82]">
              <span>INACTIVE / OFF-PLATFORM</span>
              <PowerOff className="w-4 h-4 text-rose-500" />
            </div>
            <div className="text-2xl sm:text-3xl font-serif text-rose-700 font-bold">
              {inactiveCount}
            </div>
            <p className="text-[11px] text-[#526A82]">Suspended or disabled</p>
          </div>
        </div>

        {/* Filter and Search Bar */}
        <div className="bg-white rounded-3xl border border-[#D5E4EF] p-5 shadow-2xs flex flex-col md:flex-row items-stretch md:items-center justify-between gap-4">
          <div className="relative flex-1">
            <Search className="w-4 h-4 text-[#526A82] absolute left-3.5 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              placeholder="Search by doctor name, registration number, specialty, or city..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="w-full pl-10 pr-4 py-2.5 rounded-2xl border border-[#D5E4EF] bg-[#F5F9FC] text-xs text-[#163B63] focus:outline-hidden focus:border-[#20B8AD]"
            />
          </div>

          {/* Status Filters */}
          <div className="flex flex-wrap items-center gap-1.5 text-xs">
            <span className="text-[11px] font-semibold text-[#526A82] mr-1 hidden sm:inline">Filter:</span>
            {[
              { id: "all", label: "All Doctors" },
              { id: "verified", label: "Verified Only" },
              { id: "pending_review", label: "Pending" },
              { id: "unverified", label: "Unverified" }
            ].map((f) => (
              <button
                key={f.id}
                onClick={() => setStatusFilter(f.id)}
                className={`px-3 py-1.5 rounded-xl font-medium transition-all ${
                  statusFilter === f.id
                    ? "bg-[#123D68] text-white shadow-xs"
                    : "bg-[#F5F9FC] text-[#526A82] hover:bg-[#EAF5FC]"
                }`}
              >
                {f.label}
              </button>
            ))}
            <button
              onClick={fetchDoctors}
              className="p-2 rounded-xl bg-[#F5F9FC] text-[#526A82] hover:text-[#163B63] hover:bg-[#EAF5FC] ml-1"
              title="Refresh Directory"
            >
              <RotateCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
            </button>
          </div>
        </div>

        {/* Doctor Directory Table */}
        <div className="bg-white rounded-3xl border border-[#D5E4EF] shadow-xs overflow-hidden">
          {loading ? (
            <div className="py-20 flex flex-col items-center justify-center gap-3 text-[#526A82]">
              <Loader2 className="w-8 h-8 animate-spin text-[#20B8AD]" />
              <span className="text-xs font-semibold">Loading real-time doctor records...</span>
            </div>
          ) : doctors.length === 0 ? (
            <div className="py-16 text-center text-[#526A82] space-y-2">
              <Stethoscope className="w-10 h-10 mx-auto text-[#D5E4EF]" />
              <p className="text-sm font-semibold text-[#163B63]">No doctors matched your criteria.</p>
              <p className="text-xs">Try adjusting your search terms or filter selection.</p>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-[#F5F9FC] text-[#526A82] border-b border-[#D5E4EF] uppercase tracking-wider text-[10px]">
                  <tr>
                    <th className="py-3.5 px-4 font-bold">Doctor Profile</th>
                    <th className="py-3.5 px-4 font-bold">Specialty &amp; Clinic</th>
                    <th className="py-3.5 px-4 font-bold">Registration Council #</th>
                    <th className="py-3.5 px-4 font-bold">Fee &amp; Rating</th>
                    <th className="py-3.5 px-4 font-bold">Verification Status</th>
                    <th className="py-3.5 px-4 font-bold">Account Access</th>
                    <th className="py-3.5 px-4 font-bold text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#F1F5F9]">
                  {doctors.map((doc) => (
                    <tr key={doc.id} className="hover:bg-[#F8FAFC] transition-colors">
                      {/* Name & Contact */}
                      <td className="py-4 px-4">
                        <div className="font-semibold text-[#163B63] text-sm flex items-center gap-1.5">
                          <span>{doc.name}</span>
                          {doc.verified && (
                            <span title="Verified Practitioner">
                              <BadgeCheck className="w-4 h-4 text-[#16A34A] shrink-0" />
                            </span>
                          )}
                        </div>
                        <div className="text-[11px] text-[#526A82] truncate max-w-[200px]">
                          {doc.email || "No registered email"}
                        </div>
                        <div className="text-[10px] text-[#94A3B8]">
                          {doc.phone || "No phone recorded"}
                        </div>
                      </td>

                      {/* Specialty & Location */}
                      <td className="py-4 px-4">
                        <span className="font-semibold text-[#163B63]">{doc.specialty}</span>
                        <div className="text-[11px] text-[#526A82] truncate max-w-[220px]">
                          {doc.clinic_name}
                        </div>
                        <div className="text-[10px] text-[#258FE5]">{doc.clinic_city || "Chennai"}</div>
                      </td>

                      {/* Council Reg # */}
                      <td className="py-4 px-4">
                        <span className="font-mono text-xs font-semibold text-[#163B63] bg-[#F1F5F9] px-2 py-0.5 rounded-md">
                          {doc.registration_number || "Pending"}
                        </span>
                        <div className="text-[10px] text-[#526A82] mt-0.5">
                          {doc.experience_years ? `${doc.experience_years} yrs clinical exp` : "Experience unlisted"}
                        </div>
                      </td>

                      {/* Fee & Rating */}
                      <td className="py-4 px-4">
                        <div className="font-semibold text-[#163B63]">
                          {formatINR(doc.consultation_fee || 500)}
                        </div>
                        <div className="text-[10px] text-amber-700 flex items-center gap-1">
                          <span>★ {doc.rating ? doc.rating.toFixed(1) : "4.8"}</span>
                          <span className="text-[#94A3B8]">({doc.review_count || 0})</span>
                        </div>
                      </td>

                      {/* Verification Status */}
                      <td className="py-4 px-4">
                        {doc.verified ? (
                          <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-[#F0FDF4] text-[#15803D] border border-[#BBF7D0]">
                            <CheckCircle2 className="w-3 h-3 text-[#16A34A]" />
                            Verified
                          </span>
                        ) : doc.application_status === "pending_review" ? (
                          <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-amber-50 text-amber-800 border border-amber-200">
                            <Clock className="w-3 h-3 text-amber-600" />
                            Pending Review
                          </span>
                        ) : doc.application_status === "rejected" ? (
                          <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-rose-50 text-rose-800 border border-rose-200">
                            <XCircle className="w-3 h-3 text-rose-600" />
                            Rejected
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-gray-100 text-gray-700">
                            Unverified
                          </span>
                        )}
                      </td>

                      {/* Account Status */}
                      <td className="py-4 px-4">
                        <button
                          onClick={() => handleToggleActive(doc)}
                          disabled={actionProcessing}
                          className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-lg text-[11px] font-semibold transition-colors cursor-pointer ${
                            doc.is_active
                              ? "bg-emerald-50 text-emerald-800 hover:bg-emerald-100 border border-emerald-200"
                              : "bg-gray-100 text-gray-600 hover:bg-gray-200 border border-gray-300"
                          }`}
                          title="Click to toggle active status"
                        >
                          {doc.is_active ? <Power className="w-3 h-3 text-emerald-600" /> : <PowerOff className="w-3 h-3 text-gray-400" />}
                          <span>{doc.is_active ? "Active" : "Disabled"}</span>
                        </button>
                      </td>

                      {/* Action Buttons */}
                      <td className="py-4 px-4 text-right">
                        <div className="flex items-center justify-end gap-1.5">
                          <button
                            onClick={() => setSelectedDoctor(doc)}
                            className="px-2.5 py-1.5 rounded-xl bg-[#EAF5FC] text-[#123D68] hover:bg-[#123D68] hover:text-white font-semibold text-xs transition-colors flex items-center gap-1"
                          >
                            <Eye className="w-3 h-3" />
                            <span>Details</span>
                          </button>

                          {!doc.verified && (
                            <button
                              onClick={() => handleApproveApplication(doc)}
                              disabled={actionProcessing}
                              className="px-2.5 py-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white font-semibold text-xs transition-colors shadow-2xs"
                              title="Directly verify and approve doctor"
                            >
                              Approve
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

      </div>

      {/* Doctor Detail Modal */}
      {selectedDoctor && (
        <Modal
          isOpen={Boolean(selectedDoctor)}
          onClose={() => setSelectedDoctor(null)}
          title={`Doctor Profile: ${selectedDoctor.name}`}
        >
          <div className="space-y-6 text-xs text-[#334155]">
            {/* Header Card */}
            <div className="p-4 rounded-2xl bg-[#F5F9FC] border border-[#D5E4EF] flex items-start justify-between gap-4">
              <div>
                <h3 className="text-base font-bold text-[#163B63] flex items-center gap-2">
                  <span>{selectedDoctor.name}</span>
                  {selectedDoctor.verified && <BadgeCheck className="w-4 h-4 text-[#16A34A]" />}
                </h3>
                <p className="text-xs text-[#526A82] font-medium">{selectedDoctor.title}</p>
                <p className="text-[11px] text-[#20B8AD] font-semibold mt-0.5">{selectedDoctor.specialty}</p>
              </div>

              <div className="text-right">
                <span className="text-[10px] uppercase font-bold text-[#526A82] block">Consultation Fee</span>
                <span className="text-lg font-bold text-[#163B63]">{formatINR(selectedDoctor.consultation_fee || 500)}</span>
              </div>
            </div>

            {/* Information Grid */}
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div className="p-3.5 rounded-xl border border-[#E2ECE9] space-y-1">
                <span className="text-[10px] font-bold uppercase text-[#526A82] block">Registration Number</span>
                <span className="font-mono text-xs font-bold text-[#163B63]">{selectedDoctor.registration_number || "N/A"}</span>
              </div>

              <div className="p-3.5 rounded-xl border border-[#E2ECE9] space-y-1">
                <span className="text-[10px] font-bold uppercase text-[#526A82] block">Clinical Experience</span>
                <span className="text-xs font-semibold text-[#163B63]">{selectedDoctor.experience_years || 5} Years</span>
              </div>

              <div className="p-3.5 rounded-xl border border-[#E2ECE9] space-y-1">
                <span className="text-[10px] font-bold uppercase text-[#526A82] block">Contact Email</span>
                <span className="text-xs text-[#258FE5] underline">{selectedDoctor.email || "Unspecified"}</span>
              </div>

              <div className="p-3.5 rounded-xl border border-[#E2ECE9] space-y-1">
                <span className="text-[10px] font-bold uppercase text-[#526A82] block">Phone Contact</span>
                <span className="text-xs font-semibold text-[#163B63]">{selectedDoctor.phone || "Unspecified"}</span>
              </div>

              <div className="p-3.5 rounded-xl border border-[#E2ECE9] space-y-1 sm:col-span-2">
                <span className="text-[10px] font-bold uppercase text-[#526A82] block">Clinic &amp; Practice Address</span>
                <span className="text-xs text-[#163B63]">
                  {selectedDoctor.clinic_name} • {selectedDoctor.clinic_city}
                </span>
              </div>
            </div>

            {/* Verification & Action Bar */}
            <div className="pt-4 border-t border-[#E2ECE9] flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2">
                <span className="text-xs text-[#526A82]">Account Status:</span>
                <span className={`px-2 py-0.5 rounded-md font-bold text-[11px] ${
                  selectedDoctor.is_active ? "bg-emerald-50 text-emerald-800" : "bg-gray-100 text-gray-600"
                }`}>
                  {selectedDoctor.is_active ? "Active" : "Disabled"}
                </span>
              </div>

              <div className="flex items-center gap-2">
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => handleToggleActive(selectedDoctor)}
                  disabled={actionProcessing}
                  className="text-xs"
                >
                  {selectedDoctor.is_active ? "Deactivate Account" : "Activate Account"}
                </Button>

                {!selectedDoctor.verified ? (
                  <>
                    <Button
                      size="sm"
                      onClick={() => setIsRejectModalOpen(true)}
                      disabled={actionProcessing}
                      className="bg-rose-600 hover:bg-rose-700 text-white text-xs"
                    >
                      Reject
                    </Button>
                    <Button
                      size="sm"
                      onClick={() => handleApproveApplication(selectedDoctor)}
                      disabled={actionProcessing}
                      className="bg-emerald-600 hover:bg-emerald-700 text-white text-xs"
                    >
                      Approve &amp; Verify
                    </Button>
                  </>
                ) : (
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => {
                      setSelectedDoctor(null);
                      router.push(`/doctors/${selectedDoctor.id}`);
                    }}
                    className="text-xs flex items-center gap-1.5"
                  >
                    <span>View Public Profile</span>
                    <ExternalLink className="w-3.5 h-3.5" />
                  </Button>
                )}
              </div>
            </div>
          </div>
        </Modal>
      )}

      {/* Reject Justification Modal */}
      {isRejectModalOpen && selectedDoctor && (
        <Modal
          isOpen={isRejectModalOpen}
          onClose={() => setIsRejectModalOpen(false)}
          title={`Reject Verification: ${selectedDoctor.name}`}
        >
          <div className="space-y-4 text-xs">
            <p className="text-[#526A82]">
              Please specify the statutory justification for withholding council verification. This notification will be transmitted to the doctor&apos;s registered email.
            </p>
            <textarea
              rows={4}
              value={rejectReason}
              onChange={(e) => setRejectReason(e.target.value)}
              placeholder="e.g. Medical registration certificate could not be validated against the State Medical Council registry."
              className="w-full p-3 rounded-xl border border-[#D5E4EF] bg-[#F5F9FC] text-xs text-[#163B63] focus:outline-hidden focus:border-rose-500"
            />
            <div className="flex justify-end gap-2 pt-2">
              <Button variant="outline" size="sm" onClick={() => setIsRejectModalOpen(false)}>
                Cancel
              </Button>
              <Button
                size="sm"
                onClick={handleRejectApplication}
                disabled={actionProcessing}
                className="bg-rose-600 hover:bg-rose-700 text-white"
              >
                Confirm Rejection
              </Button>
            </div>
          </div>
        </Modal>
      )}
    </div>
  );
}
