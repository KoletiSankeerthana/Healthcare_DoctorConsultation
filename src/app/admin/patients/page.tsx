"use client";

import React, { useState, useEffect, useCallback } from "react";
import Image from "next/image";
import Link from "next/link";
import { BRAND } from "@/lib/brand";
import { useAuth } from "@/contexts/AuthContext";
import { Modal } from "@/components/ui/Modal";
import { Button } from "@/components/ui/Button";
import {
  Users,
  UserCheck,
  Search,
  Filter,
  CheckCircle2,
  AlertCircle,
  Eye,
  Mail,
  Phone,
  MapPin,
  Calendar,
  Heart,
  ShieldCheck,
  RotateCw,
  Power,
  PowerOff,
  UserX,
  Building2,
  Loader2,
  FileText
} from "lucide-react";

interface PatientItem {
  id: string;
  user_id?: string;
  full_name: string;
  email: string;
  phone: string;
  gender: string;
  date_of_birth?: string;
  blood_group?: string;
  city: string;
  state: string;
  locality?: string;
  street_address?: string;
  emergency_contact?: string;
  emergency_contact_phone?: string;
  profile_completed: boolean;
  is_active: boolean;
  created_at?: string;
  updated_at?: string;
}

export default function PatientManagementPage() {
  const { user, isAuthenticated, isLoading: authLoading } = useAuth();

  const [patients, setPatients] = useState<PatientItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [selectedPatient, setSelectedPatient] = useState<PatientItem | null>(null);
  const [actionProcessing, setActionProcessing] = useState(false);
  const [feedback, setFeedback] = useState<{ type: "success" | "error"; text: string } | null>(null);

  const fetchPatients = useCallback(async () => {
    setLoading(true);
    try {
      const token = typeof window !== "undefined" ? localStorage.getItem("mediverse_session_token") : null;
      const res = await fetch(`/api/admin/patients?search=${encodeURIComponent(search)}&status_filter=${encodeURIComponent(statusFilter)}`, {
        headers: {
          ...(token ? { Authorization: `Bearer ${token}` } : {})
        },
        credentials: "include"
      });

      if (res.ok) {
        const data = await res.json();
        setPatients(data.patients || []);
      } else if (res.status === 401 || res.status === 403) {
        setFeedback({ type: "error", text: "Administrator privileges required to view Patient Management." });
      } else {
        setFeedback({ type: "error", text: "Failed to load patient records from backend." });
      }
    } catch (err: any) {
      console.error("[PatientManagement] Error fetching patients:", err);
      setFeedback({ type: "error", text: "Network error loading patient records." });
    } finally {
      setLoading(false);
    }
  }, [search, statusFilter]);

  useEffect(() => {
    if (!authLoading) {
      fetchPatients();
    }
  }, [authLoading, fetchPatients]);

  const handleToggleActive = async (pat: PatientItem) => {
    setActionProcessing(true);
    setFeedback(null);
    try {
      const token = localStorage.getItem("mediverse_session_token");
      const nextActive = !pat.is_active;
      const res = await fetch("/api/admin/patients", {
        method: "PATCH",
        headers: {
          "Content-Type": "application/json",
          ...(token ? { Authorization: `Bearer ${token}` } : {})
        },
        credentials: "include",
        body: JSON.stringify({
          patient_id: pat.id,
          user_id: pat.user_id,
          is_active: nextActive
        })
      });

      if (res.ok) {
        setFeedback({
          type: "success",
          text: `Patient ${pat.full_name} account has been ${nextActive ? "activated" : "deactivated"}.`
        });
        await fetchPatients();
        if (selectedPatient && selectedPatient.id === pat.id) {
          setSelectedPatient({ ...selectedPatient, is_active: nextActive });
        }
      } else {
        const err = await res.json();
        setFeedback({ type: "error", text: err.error || "Failed to update patient status." });
      }
    } catch (e: any) {
      setFeedback({ type: "error", text: e.message || "Error updating patient." });
    } finally {
      setActionProcessing(false);
    }
  };

  // Metrics
  const totalCount = patients.length;
  const completedCount = patients.filter((p) => p.profile_completed).length;
  const activeCount = patients.filter((p) => p.is_active).length;
  const uniqueCities = Array.from(new Set(patients.map((p) => p.city).filter(Boolean))).length;

  return (
    <div className="min-h-screen bg-[#F5F9FC] py-8 sm:py-12 text-left">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 space-y-8">

        {/* Top Header & Sub-Navigation */}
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
              Patient Management &amp; Accounts
            </h1>
            <p className="text-xs sm:text-sm text-[#526A82] font-light">
              Audit registered patient profiles, track medical profile completion, and manage account authorization.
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
              className="px-4 py-2 rounded-xl text-xs font-semibold text-[#526A82] hover:text-[#163B63] hover:bg-white transition-all"
            >
              Doctor Management
            </Link>
            <Link
              href="/admin/patients"
              className="px-4 py-2 rounded-xl text-xs font-semibold bg-[#123D68] text-white shadow-xs"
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
              <span>TOTAL REGISTERED</span>
              <Users className="w-4 h-4 text-[#258FE5]" />
            </div>
            <div className="text-2xl sm:text-3xl font-serif text-[#163B63] font-bold">
              {totalCount}
            </div>
            <p className="text-[11px] text-[#526A82]">Patients on platform</p>
          </div>

          <div className="bg-white p-5 rounded-3xl border border-[#D5E4EF] shadow-2xs space-y-2">
            <div className="flex items-center justify-between text-xs font-bold text-[#526A82]">
              <span>ACTIVE ACCOUNTS</span>
              <UserCheck className="w-4 h-4 text-[#16A34A]" />
            </div>
            <div className="text-2xl sm:text-3xl font-serif text-[#15803D] font-bold">
              {activeCount}
            </div>
            <p className="text-[11px] text-[#526A82]">Authorized to book appointments</p>
          </div>

          <div className="bg-white p-5 rounded-3xl border border-[#D5E4EF] shadow-2xs space-y-2">
            <div className="flex items-center justify-between text-xs font-bold text-[#526A82]">
              <span>COMPLETED PROFILES</span>
              <ShieldCheck className="w-4 h-4 text-[#20B8AD]" />
            </div>
            <div className="text-2xl sm:text-3xl font-serif text-[#163B63] font-bold">
              {completedCount}
            </div>
            <p className="text-[11px] text-[#526A82]">Full medical data recorded</p>
          </div>

          <div className="bg-white p-5 rounded-3xl border border-[#D5E4EF] shadow-2xs space-y-2">
            <div className="flex items-center justify-between text-xs font-bold text-[#526A82]">
              <span>GEOGRAPHIC COVERAGE</span>
              <MapPin className="w-4 h-4 text-purple-600" />
            </div>
            <div className="text-2xl sm:text-3xl font-serif text-purple-800 font-bold">
              {uniqueCities}
            </div>
            <p className="text-[11px] text-[#526A82]">Cities represented</p>
          </div>
        </div>

        {/* Filter and Search Bar */}
        <div className="bg-white rounded-3xl border border-[#D5E4EF] p-5 shadow-2xs flex flex-col md:flex-row items-stretch md:items-center justify-between gap-4">
          <div className="relative flex-1">
            <Search className="w-4 h-4 text-[#526A82] absolute left-3.5 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              placeholder="Search by patient name, email, phone, city, or ID..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="w-full pl-10 pr-4 py-2.5 rounded-2xl border border-[#D5E4EF] bg-[#F5F9FC] text-xs text-[#163B63] focus:outline-hidden focus:border-[#20B8AD]"
            />
          </div>

          {/* Status Filters */}
          <div className="flex flex-wrap items-center gap-1.5 text-xs">
            <span className="text-[11px] font-semibold text-[#526A82] mr-1 hidden sm:inline">Filter:</span>
            {[
              { id: "all", label: "All Patients" },
              { id: "completed", label: "Profile Completed" },
              { id: "incomplete", label: "Incomplete" }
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
              onClick={fetchPatients}
              className="p-2 rounded-xl bg-[#F5F9FC] text-[#526A82] hover:text-[#163B63] hover:bg-[#EAF5FC] ml-1"
              title="Refresh Directory"
            >
              <RotateCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
            </button>
          </div>
        </div>

        {/* Patients Table */}
        <div className="bg-white rounded-3xl border border-[#D5E4EF] shadow-xs overflow-hidden">
          {loading ? (
            <div className="py-20 flex flex-col items-center justify-center gap-3 text-[#526A82]">
              <Loader2 className="w-8 h-8 animate-spin text-[#20B8AD]" />
              <span className="text-xs font-semibold">Loading real-time patient records...</span>
            </div>
          ) : patients.length === 0 ? (
            <div className="py-16 text-center text-[#526A82] space-y-2">
              <Users className="w-10 h-10 mx-auto text-[#D5E4EF]" />
              <p className="text-sm font-semibold text-[#163B63]">No patient records matched.</p>
              <p className="text-xs">Try adjusting your search criteria.</p>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-[#F5F9FC] text-[#526A82] border-b border-[#D5E4EF] uppercase tracking-wider text-[10px]">
                  <tr>
                    <th className="py-3.5 px-4 font-bold">Patient Details</th>
                    <th className="py-3.5 px-4 font-bold">Contact Info</th>
                    <th className="py-3.5 px-4 font-bold">Location</th>
                    <th className="py-3.5 px-4 font-bold">Demographics</th>
                    <th className="py-3.5 px-4 font-bold">Health Profile</th>
                    <th className="py-3.5 px-4 font-bold">Account Access</th>
                    <th className="py-3.5 px-4 font-bold text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#F1F5F9]">
                  {patients.map((pat) => (
                    <tr key={pat.id} className="hover:bg-[#F8FAFC] transition-colors">
                      {/* Name & ID */}
                      <td className="py-4 px-4">
                        <div className="font-semibold text-[#163B63] text-sm">
                          {pat.full_name}
                        </div>
                        <div className="font-mono text-[10px] text-[#526A82]">
                          ID: {pat.id}
                        </div>
                      </td>

                      {/* Contact */}
                      <td className="py-4 px-4">
                        <div className="text-[#163B63] font-medium truncate max-w-[180px]">
                          {pat.email}
                        </div>
                        <div className="text-[11px] text-[#526A82]">
                          {pat.phone}
                        </div>
                      </td>

                      {/* Location */}
                      <td className="py-4 px-4">
                        <span className="font-semibold text-[#163B63]">{pat.city || "Chennai"}</span>
                        <div className="text-[11px] text-[#526A82] truncate max-w-[150px]">
                          {pat.locality || pat.state || "Tamil Nadu"}
                        </div>
                      </td>

                      {/* Demographics */}
                      <td className="py-4 px-4">
                        <div className="text-[#163B63] font-medium">
                          {pat.gender} {pat.date_of_birth ? `• DOB: ${pat.date_of_birth}` : ""}
                        </div>
                        <div className="text-[11px] font-semibold text-[#258FE5]">
                          Blood Group: {pat.blood_group || "N/A"}
                        </div>
                      </td>

                      {/* Profile Status */}
                      <td className="py-4 px-4">
                        {pat.profile_completed ? (
                          <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-[#F0FDF4] text-[#15803D] border border-[#BBF7D0]">
                            <CheckCircle2 className="w-3 h-3 text-[#16A34A]" />
                            Completed
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-amber-50 text-amber-800 border border-amber-200">
                            Incomplete
                          </span>
                        )}
                      </td>

                      {/* Account Status */}
                      <td className="py-4 px-4">
                        <button
                          onClick={() => handleToggleActive(pat)}
                          disabled={actionProcessing}
                          className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-lg text-[11px] font-semibold transition-colors cursor-pointer ${
                            pat.is_active
                              ? "bg-emerald-50 text-emerald-800 hover:bg-emerald-100 border border-emerald-200"
                              : "bg-gray-100 text-gray-600 hover:bg-gray-200 border border-gray-300"
                          }`}
                          title="Click to toggle account access"
                        >
                          {pat.is_active ? <Power className="w-3 h-3 text-emerald-600" /> : <PowerOff className="w-3 h-3 text-gray-400" />}
                          <span>{pat.is_active ? "Active" : "Disabled"}</span>
                        </button>
                      </td>

                      {/* Action Buttons */}
                      <td className="py-4 px-4 text-right">
                        <button
                          onClick={() => setSelectedPatient(pat)}
                          className="px-2.5 py-1.5 rounded-xl bg-[#EAF5FC] text-[#123D68] hover:bg-[#123D68] hover:text-white font-semibold text-xs transition-colors inline-flex items-center gap-1"
                        >
                          <Eye className="w-3 h-3" />
                          <span>View Profile</span>
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

      </div>

      {/* Patient Detail Modal */}
      {selectedPatient && (
        <Modal
          isOpen={Boolean(selectedPatient)}
          onClose={() => setSelectedPatient(null)}
          title={`Patient Record: ${selectedPatient.full_name}`}
        >
          <div className="space-y-6 text-xs text-[#334155]">
            {/* Header Card */}
            <div className="p-4 rounded-2xl bg-[#F5F9FC] border border-[#D5E4EF] flex items-start justify-between gap-4">
              <div>
                <h3 className="text-base font-bold text-[#163B63]">
                  {selectedPatient.full_name}
                </h3>
                <p className="font-mono text-[11px] text-[#526A82]">Patient ID: {selectedPatient.id}</p>
                {selectedPatient.user_id && (
                  <p className="font-mono text-[10px] text-[#94A3B8]">User ID: {selectedPatient.user_id}</p>
                )}
              </div>

              <div className="text-right">
                <span className={`px-2.5 py-1 rounded-full text-xs font-bold inline-block ${
                  selectedPatient.is_active ? "bg-emerald-50 text-emerald-800 border border-emerald-200" : "bg-gray-100 text-gray-600 border border-gray-300"
                }`}>
                  {selectedPatient.is_active ? "Account Active" : "Account Suspended"}
                </span>
              </div>
            </div>

            {/* Profile Grid */}
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div className="p-3.5 rounded-xl border border-[#E2ECE9] space-y-1">
                <span className="text-[10px] font-bold uppercase text-[#526A82] block">Contact Email</span>
                <span className="text-xs font-semibold text-[#258FE5]">{selectedPatient.email}</span>
              </div>

              <div className="p-3.5 rounded-xl border border-[#E2ECE9] space-y-1">
                <span className="text-[10px] font-bold uppercase text-[#526A82] block">Contact Phone</span>
                <span className="text-xs font-semibold text-[#163B63]">{selectedPatient.phone}</span>
              </div>

              <div className="p-3.5 rounded-xl border border-[#E2ECE9] space-y-1">
                <span className="text-[10px] font-bold uppercase text-[#526A82] block">Gender &amp; Date of Birth</span>
                <span className="text-xs text-[#163B63]">
                  {selectedPatient.gender} {selectedPatient.date_of_birth ? `(${selectedPatient.date_of_birth})` : ""}
                </span>
              </div>

              <div className="p-3.5 rounded-xl border border-[#E2ECE9] space-y-1">
                <span className="text-[10px] font-bold uppercase text-[#526A82] block">Blood Group</span>
                <span className="text-xs font-bold text-[#163B63]">{selectedPatient.blood_group || "Not recorded"}</span>
              </div>

              <div className="p-3.5 rounded-xl border border-[#E2ECE9] space-y-1 sm:col-span-2">
                <span className="text-[10px] font-bold uppercase text-[#526A82] block">Residential Address</span>
                <span className="text-xs text-[#163B63]">
                  {selectedPatient.street_address || selectedPatient.locality || selectedPatient.city || "Chennai, Tamil Nadu"}
                </span>
              </div>

              <div className="p-3.5 rounded-xl border border-[#E2ECE9] space-y-1 sm:col-span-2">
                <span className="text-[10px] font-bold uppercase text-[#526A82] block">Emergency Contact</span>
                <span className="text-xs text-[#163B63]">
                  {selectedPatient.emergency_contact || "No emergency contact designated"} 
                  {selectedPatient.emergency_contact_phone ? ` (${selectedPatient.emergency_contact_phone})` : ""}
                </span>
              </div>
            </div>

            {/* Action Bar */}
            <div className="pt-4 border-t border-[#E2ECE9] flex items-center justify-between gap-3">
              <span className="text-xs text-[#526A82]">
                Registered: {selectedPatient.created_at ? new Date(selectedPatient.created_at).toLocaleDateString() : "Recent"}
              </span>

              <Button
                variant={selectedPatient.is_active ? "outline" : "primary"}
                size="sm"
                onClick={() => handleToggleActive(selectedPatient)}
                disabled={actionProcessing}
                className="text-xs"
              >
                {selectedPatient.is_active ? "Suspend Patient Account" : "Re-activate Patient Account"}
              </Button>
            </div>
          </div>
        </Modal>
      )}

    </div>
  );
}
