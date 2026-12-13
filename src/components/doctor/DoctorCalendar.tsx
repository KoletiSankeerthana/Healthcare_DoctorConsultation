"use client";

import React, { useState, useEffect, useRef, useCallback } from "react";
import FullCalendar from "@fullcalendar/react";
import dayGridPlugin from "@fullcalendar/daygrid";
import timeGridPlugin from "@fullcalendar/timegrid";
import interactionPlugin, { DateClickArg } from "@fullcalendar/interaction";
import { DateSelectArg, EventClickArg, EventDropArg } from "@fullcalendar/core";
import { EventResizeDoneArg } from "@fullcalendar/interaction";
import { Modal } from "@/components/ui/Modal";
import { Button } from "@/components/ui/Button";
import {
  Calendar as CalendarIcon,
  Clock,
  Plus,
  Trash2,
  Edit3,
  Ban,
  CheckCircle2,
  AlertCircle,
  Loader2,
  Video,
  Building2,
  User,
  Mail,
  Phone,
  ShieldAlert,
  X,
  Sparkles,
  Info
} from "lucide-react";

export interface DateAvailabilityItem {
  id: string;
  doctor_id: string;
  availability_date: string;
  start_time: string;
  end_time: string;
  appointment_duration: number;
  buffer_duration: number;
  availability_status: string;
  consultation_modes: string[];
  notes?: string;
}

export interface BlockedPeriodItem {
  id: string;
  doctor_id: string;
  date: string;
  override_type: string;
  start_time?: string;
  end_time?: string;
  is_all_day: boolean;
  reason?: string;
}

export interface CalendarAppointmentItem {
  id: string;
  appointment_reference?: string;
  patient_name: string;
  patient_email?: string;
  patient_phone?: string;
  date: string;
  time: string;
  start_time?: string;
  end_time?: string;
  type: string;
  status: string;
  payment_status?: string;
  fee?: number;
  symptoms?: string;
  meeting_link?: string;
}

interface DoctorCalendarProps {
  doctorId: string;
  doctorName?: string;
  onDataUpdated?: (data: {
    availabilities: DateAvailabilityItem[];
    blocked_periods: BlockedPeriodItem[];
    appointments: CalendarAppointmentItem[];
  }) => void;
}

const DURATION_OPTIONS = [15, 20, 30, 45, 60];

function toIsoDate(d: Date): string {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

function formatTime24h(d: Date): string {
  const h = String(d.getHours()).padStart(2, "0");
  const m = String(d.getMinutes()).padStart(2, "0");
  return `${h}:${m}`;
}

function formatTime12h(hhmm?: string): string {
  if (!hhmm) return "";
  const [hStr, mStr] = hhmm.split(":");
  const h = parseInt(hStr, 10);
  const m = parseInt(mStr, 10);
  if (isNaN(h) || isNaN(m)) return hhmm;
  const suffix = h >= 12 ? "PM" : "AM";
  const h12 = h % 12 === 0 ? 12 : h % 12;
  return `${h12}:${String(m).padStart(2, "0")} ${suffix}`;
}

function getAuthHeaders(): Record<string, string> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (typeof window !== "undefined") {
    const token = localStorage.getItem("mediverse_session_token");
    if (token) headers["Authorization"] = `Bearer ${token}`;
  }
  return headers;
}

export const DoctorCalendar: React.FC<DoctorCalendarProps> = ({
  doctorId,
  doctorName = "Doctor",
  onDataUpdated
}) => {
  const calendarRef = useRef<any>(null);
  const onDataUpdatedRef = useRef(onDataUpdated);
  useEffect(() => {
    onDataUpdatedRef.current = onDataUpdated;
  }, [onDataUpdated]);
  const todayIso = toIsoDate(new Date());

  const [loading, setLoading] = useState(true);
  const [availabilities, setAvailabilities] = useState<DateAvailabilityItem[]>([]);
  const [blockedPeriods, setBlockedPeriods] = useState<BlockedPeriodItem[]>([]);
  const [appointments, setAppointments] = useState<CalendarAppointmentItem[]>([]);
  const [feedback, setFeedback] = useState<{ type: "success" | "error"; text: string } | null>(null);

  // Modal: Weekday Recurring Schedule Generator
  const [isWeekdayModalOpen, setIsWeekdayModalOpen] = useState(false);
  const [weekdayWeeksAhead, setWeekdayWeeksAhead] = useState<number>(4);
  const [weekdayRules, setWeekdayRules] = useState<
    { weekday: number; label: string; is_active: boolean; start_time: string; end_time: string; appointment_duration: number; consultation_modes: string[] }[]
  >([
    { weekday: 0, label: "Monday", is_active: true, start_time: "09:00", end_time: "13:00", appointment_duration: 30, consultation_modes: ["online", "in-person"] },
    { weekday: 1, label: "Tuesday", is_active: true, start_time: "09:00", end_time: "13:00", appointment_duration: 30, consultation_modes: ["online", "in-person"] },
    { weekday: 2, label: "Wednesday", is_active: true, start_time: "14:00", end_time: "18:00", appointment_duration: 30, consultation_modes: ["online", "in-person"] },
    { weekday: 3, label: "Thursday", is_active: true, start_time: "09:00", end_time: "13:00", appointment_duration: 30, consultation_modes: ["online", "in-person"] },
    { weekday: 4, label: "Friday", is_active: true, start_time: "09:00", end_time: "13:00", appointment_duration: 30, consultation_modes: ["online", "in-person"] },
    { weekday: 5, label: "Saturday", is_active: false, start_time: "10:00", end_time: "13:00", appointment_duration: 30, consultation_modes: ["online", "in-person"] },
    { weekday: 6, label: "Sunday", is_active: false, start_time: "10:00", end_time: "13:00", appointment_duration: 30, consultation_modes: ["online"] }
  ]);

  // Modal: Create or Edit Availability
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [editingItem, setEditingItem] = useState<DateAvailabilityItem | null>(null);
  const [formDate, setFormDate] = useState(todayIso);
  const [formStartTime, setFormStartTime] = useState("09:00");
  const [formEndTime, setFormEndTime] = useState("12:00");
  const [formDuration, setFormDuration] = useState<number>(30);
  const [formBuffer, setFormBuffer] = useState<number>(0);
  const [formModes, setFormModes] = useState<string[]>(["online", "in-person"]);
  const [formNotes, setFormNotes] = useState("");
  const [formSubmitting, setFormSubmitting] = useState(false);
  const [conflictWarning, setConflictWarning] = useState<{
    message: string;
    affected: CalendarAppointmentItem[];
  } | null>(null);

  // Modal: Block Date / Range
  const [isBlockModalOpen, setIsBlockModalOpen] = useState(false);
  const [blockDate, setBlockDate] = useState(todayIso);
  const [blockAllDay, setBlockAllDay] = useState(true);
  const [blockStartTime, setBlockStartTime] = useState("13:00");
  const [blockEndTime, setBlockEndTime] = useState("15:00");
  const [blockReason, setBlockReason] = useState("Unavailable / Personal");
  const [blockConflict, setBlockConflict] = useState<{
    message: string;
    affected: CalendarAppointmentItem[];
  } | null>(null);

  // Modal: View Appointment
  const [activeAppointment, setActiveAppointment] = useState<CalendarAppointmentItem | null>(null);

  const loadCalendar = useCallback(async (notifyParent: boolean = false) => {
    if (!doctorId) return;
    setLoading(true);
    try {
      const res = await fetch(`/api/doctors/${encodeURIComponent(doctorId)}/calendar`, {
        headers: getAuthHeaders(),
        credentials: "include",
        cache: "no-store"
      });
      if (res.ok) {
        const data = await res.json();
        const avs = data.availabilities || [];
        const blks = data.blocked_periods || [];
        const apts = data.appointments || [];
        setAvailabilities(avs);
        setBlockedPeriods(blks);
        setAppointments(apts);
        if (notifyParent) {
          onDataUpdatedRef.current?.({ availabilities: avs, blocked_periods: blks, appointments: apts });
        }
      } else {
        const errData = await res.json().catch(() => ({}));
        setFeedback({
          type: "error",
          text: errData.error || `Unable to load saved availability (HTTP ${res.status}). Please refresh or log in again.`
        });
      }
    } catch (err: any) {
      console.error("[DoctorCalendar] Error loading data:", err);
      setFeedback({
        type: "error",
        text: err?.message || "Network error while loading your saved availability calendar."
      });
    } finally {
      setLoading(false);
    }
  }, [doctorId]);

  useEffect(() => {
    setAvailabilities([]);
    setBlockedPeriods([]);
    setAppointments([]);
    setFeedback(null);
    loadCalendar(false);
  }, [loadCalendar]);

  // Convert all items to FullCalendar event format
  const calendarEvents = [
    // 1. Available Time Blocks (Editable, Draggable, Resizable)
    ...availabilities
      .filter((a) => a.availability_status === "available")
      .map((a) => ({
        id: `avail-${a.id}`,
        title: a.notes?.trim() ? a.notes : `Available (${a.appointment_duration}m slots)`,
        start: `${a.availability_date}T${a.start_time}:00`,
        end: `${a.availability_date}T${a.end_time}:00`,
        editable: true,
        durationEditable: true,
        backgroundColor: "#10B981", // Emerald 500
        borderColor: "#059669",
        textColor: "#FFFFFF",
        classNames: ["cursor-pointer", "shadow-sm", "hover:opacity-90"],
        extendedProps: {
          type: "availability",
          raw: a
        }
      })),

    // 2. Blocked / Unavailable Periods
    ...blockedPeriods.map((b) => ({
      id: `block-${b.id}`,
      title: `🚫 ${b.reason || "Unavailable"}`,
      start: b.is_all_day ? b.date : `${b.date}T${b.start_time || "00:00"}:00`,
      end: b.is_all_day ? b.date : `${b.date}T${b.end_time || "23:59"}:00`,
      allDay: b.is_all_day,
      editable: false,
      backgroundColor: "#EF4444", // Rose 500
      borderColor: "#DC2626",
      textColor: "#FFFFFF",
      classNames: ["cursor-pointer"],
      extendedProps: {
        type: "block",
        raw: b
      }
    })),

    // 3. Appointments
    ...appointments.map((apt) => {
      const isConfirmed = apt.status === "confirmed";
      const isCancelled = apt.status === "cancelled";
      const startTime = apt.start_time || "10:00";
      const endTime = apt.end_time || "10:30";

      return {
        id: `apt-${apt.id}`,
        title: `👤 ${apt.patient_name} (${apt.type})`,
        start: `${apt.date}T${startTime}:00`,
        end: `${apt.date}T${endTime}:00`,
        editable: false,
        backgroundColor: isCancelled ? "#94A3B8" : isConfirmed ? "#2563EB" : "#F59E0B",
        borderColor: isCancelled ? "#64748B" : isConfirmed ? "#1D4ED8" : "#D97706",
        textColor: "#FFFFFF",
        classNames: ["cursor-pointer", "font-medium"],
        extendedProps: {
          type: "appointment",
          raw: apt
        }
      };
    })
  ];

  // 1. Date selection / click handler -> Create availability
  const handleDateSelect = (selectInfo: DateSelectArg) => {
    const start = selectInfo.start;
    const end = selectInfo.end;
    const dateStr = toIsoDate(start);

    if (dateStr < todayIso) {
      setFeedback({ type: "error", text: "Cannot create availability in the past." });
      return;
    }

    setEditingItem(null);
    setFormDate(dateStr);
    setFormStartTime(formatTime24h(start));
    // If clicked on month view (end time would be next day or midnight), set 1-hour window
    const durationMin = (end.getTime() - start.getTime()) / 60000;
    if (durationMin <= 0 || durationMin > 720) {
      setFormStartTime("09:00");
      setFormEndTime("12:00");
    } else {
      setFormEndTime(formatTime24h(end));
    }

    setFormDuration(30);
    setFormBuffer(0);
    setFormModes(["online", "in-person"]);
    setFormNotes("");
    setConflictWarning(null);
    setIsModalOpen(true);
  };

  const handleDateClick = (arg: DateClickArg) => {
    const dateStr = arg.dateStr.split("T")[0];
    if (dateStr < todayIso) {
      setFeedback({ type: "error", text: "Cannot create availability in the past." });
      return;
    }
    setEditingItem(null);
    setFormDate(dateStr);
    setFormStartTime(arg.date.getHours() ? formatTime24h(arg.date) : "09:00");
    const endH = arg.date.getHours() ? Math.min(23, arg.date.getHours() + 1) : 12;
    setFormEndTime(`${String(endH).padStart(2, "0")}:00`);
    setFormDuration(30);
    setFormBuffer(0);
    setFormModes(["online", "in-person"]);
    setFormNotes("");
    setConflictWarning(null);
    setIsModalOpen(true);
  };

  // 2. Click existing event -> Edit or view
  const handleEventClick = (clickInfo: EventClickArg) => {
    const eventType = clickInfo.event.extendedProps.type;
    const raw = clickInfo.event.extendedProps.raw;

    if (eventType === "availability") {
      setEditingItem(raw as DateAvailabilityItem);
      setFormDate(raw.availability_date);
      setFormStartTime(raw.start_time);
      setFormEndTime(raw.end_time);
      setFormDuration(raw.appointment_duration || 30);
      setFormBuffer(raw.buffer_duration || 0);
      setFormModes(raw.consultation_modes || ["online", "in-person"]);
      setFormNotes(raw.notes || "");
      setConflictWarning(null);
      setIsModalOpen(true);
    } else if (eventType === "appointment") {
      setActiveAppointment(raw as CalendarAppointmentItem);
    } else if (eventType === "block") {
      if (confirm(`Remove unavailable block for ${raw.date}?`)) {
        handleUnblock(raw.id);
      }
    }
  };

  // 3. Drag existing availability block to another date/time
  const handleEventDrop = async (dropInfo: EventDropArg) => {
    const raw = dropInfo.event.extendedProps.raw as DateAvailabilityItem;
    const newStart = dropInfo.event.start;
    const newEnd = dropInfo.event.end;

    if (!newStart || !newEnd) {
      dropInfo.revert();
      return;
    }

    const newDate = toIsoDate(newStart);
    if (newDate < todayIso) {
      setFeedback({ type: "error", text: "Cannot move availability to a past date." });
      dropInfo.revert();
      return;
    }

    try {
      const res = await fetch(`/api/doctors/${encodeURIComponent(doctorId)}/calendar`, {
        method: "PUT",
        headers: getAuthHeaders(),
        credentials: "include",
        body: JSON.stringify({
          availability_id: raw.id,
          date: newDate,
          start_time: formatTime24h(newStart),
          end_time: formatTime24h(newEnd),
          appointment_duration: raw.appointment_duration,
          consultation_modes: raw.consultation_modes
        })
      });
      const data = await res.json();
      if (!res.ok || !data.success) {
        setFeedback({ type: "error", text: data.error || "Could not move availability." });
        dropInfo.revert();
        return;
      }
      setFeedback({
        type: "success",
        text: `Availability rescheduled to ${newDate} (${formatTime12h(formatTime24h(newStart))} – ${formatTime12h(formatTime24h(newEnd))}).`
      });
      await loadCalendar(true);
    } catch (err: any) {
      setFeedback({ type: "error", text: err.message || "Failed to update availability position." });
      dropInfo.revert();
    }
  };

  // 4. Resize availability block to change its duration
  const handleEventResize = async (resizeInfo: EventResizeDoneArg) => {
    const raw = resizeInfo.event.extendedProps.raw as DateAvailabilityItem;
    const newStart = resizeInfo.event.start;
    const newEnd = resizeInfo.event.end;

    if (!newStart || !newEnd) {
      resizeInfo.revert();
      return;
    }

    try {
      const res = await fetch(`/api/doctors/${encodeURIComponent(doctorId)}/calendar`, {
        method: "PUT",
        headers: getAuthHeaders(),
        credentials: "include",
        body: JSON.stringify({
          availability_id: raw.id,
          start_time: formatTime24h(newStart),
          end_time: formatTime24h(newEnd),
          appointment_duration: raw.appointment_duration,
          consultation_modes: raw.consultation_modes
        })
      });
      const data = await res.json();
      if (!res.ok || !data.success) {
        setFeedback({ type: "error", text: data.error || "Could not resize availability." });
        resizeInfo.revert();
        return;
      }
      setFeedback({
        type: "success",
        text: `Availability duration updated (${formatTime12h(formatTime24h(newStart))} – ${formatTime12h(formatTime24h(newEnd))}).`
      });
      await loadCalendar(true);
    } catch (err: any) {
      setFeedback({ type: "error", text: err.message || "Failed to resize availability." });
      resizeInfo.revert();
    }
  };

  // Save Availability (Create or Update)
  const handleSaveAvailability = async (notifyPatients = false) => {
    setFormSubmitting(true);
    setFeedback(null);
    setConflictWarning(null);
    try {
      const url = `/api/doctors/${encodeURIComponent(doctorId)}/calendar`;
      const method = editingItem ? "PUT" : "POST";
      const payload = editingItem
        ? {
            availability_id: editingItem.id,
            availability_date: formDate,
            start_time: formStartTime,
            end_time: formEndTime,
            appointment_duration: formDuration,
            buffer_duration: formBuffer,
            consultation_modes: formModes,
            notes: formNotes,
            notify_patients: notifyPatients
          }
        : {
            action: "create",
            availability_date: formDate,
            start_time: formStartTime,
            end_time: formEndTime,
            appointment_duration: formDuration,
            buffer_duration: formBuffer,
            consultation_modes: formModes,
            notes: formNotes
          };

      const res = await fetch(url, {
        method,
        headers: getAuthHeaders(),
        credentials: "include",
        body: JSON.stringify(payload)
      });
      const data = await res.json();

      if (res.status === 409 && data.conflict) {
        setConflictWarning({
          message: data.error,
          affected: data.affected_appointments || []
        });
        return;
      }

      if (!res.ok || !data.success) {
        setFeedback({ type: "error", text: data.error || "Failed to save availability." });
        return;
      }

      setFeedback({
        type: "success",
        text: editingItem
          ? `Availability updated for ${formDate}.`
          : `Added availability for ${formDate} (${formatTime12h(formStartTime)} – ${formatTime12h(formEndTime)}).`
      });
      setIsModalOpen(false);
      await loadCalendar(true);
    } catch (err: any) {
      setFeedback({ type: "error", text: err.message || "Error saving availability." });
    } finally {
      setFormSubmitting(false);
    }
  };

  // Delete Availability
  const handleDeleteAvailability = async () => {
    if (!editingItem) return;
    if (!confirm(`Delete availability on ${editingItem.availability_date} (${formatTime12h(editingItem.start_time)} – ${formatTime12h(editingItem.end_time)})?`)) {
      return;
    }
    setFormSubmitting(true);
    try {
      const res = await fetch(
        `/api/doctors/${encodeURIComponent(doctorId)}/calendar?availability_id=${encodeURIComponent(editingItem.id)}`,
        {
          method: "DELETE",
          headers: getAuthHeaders(),
          credentials: "include"
        }
      );
      const data = await res.json();
      if (!res.ok || !data.success) {
        setFeedback({ type: "error", text: data.error || "Cannot remove availability." });
        return;
      }
      setFeedback({
        type: "success",
        text: `Availability deleted for ${editingItem.availability_date}.`
      });
      setIsModalOpen(false);
      await loadCalendar(true);
    } catch (err: any) {
      setFeedback({ type: "error", text: err.message || "Failed to delete availability." });
    } finally {
      setFormSubmitting(false);
    }
  };

  // Block Date / Range
  const handleBlockDate = async (notifyPatients = false) => {
    setFormSubmitting(true);
    setBlockConflict(null);
    setFeedback(null);
    try {
      const res = await fetch(`/api/doctors/${encodeURIComponent(doctorId)}/calendar`, {
        method: "POST",
        headers: getAuthHeaders(),
        credentials: "include",
        body: JSON.stringify({
          action: "block",
          date: blockDate,
          is_all_day: blockAllDay,
          start_time: blockAllDay ? undefined : blockStartTime,
          end_time: blockAllDay ? undefined : blockEndTime,
          reason: blockReason,
          notify_patients: notifyPatients
        })
      });
      const data = await res.json();

      if (res.status === 409 && data.conflict) {
        setBlockConflict({
          message: data.error,
          affected: data.affected_appointments || []
        });
        return;
      }

      if (!res.ok || !data.success) {
        setFeedback({ type: "error", text: data.error || "Failed to block date." });
        return;
      }

      setFeedback({
        type: "success",
        text: `Marked ${blockDate} as unavailable (${blockAllDay ? "All Day" : `${formatTime12h(blockStartTime)}–${formatTime12h(blockEndTime)}`}).`
      });
      setIsBlockModalOpen(false);
      await loadCalendar(true);
    } catch (err: any) {
      setFeedback({ type: "error", text: err.message || "Error blocking date." });
    } finally {
      setFormSubmitting(false);
    }
  };

  const handleUnblock = async (overrideId: string) => {
    try {
      const res = await fetch(
        `/api/doctors/${encodeURIComponent(doctorId)}/calendar?override_id=${encodeURIComponent(overrideId)}`,
        {
          method: "DELETE",
          headers: getAuthHeaders(),
          credentials: "include"
        }
      );
      if (res.ok) {
        setFeedback({ type: "success", text: "Unavailable block removed." });
        await loadCalendar(true);
      }
    } catch (err: any) {
      setFeedback({ type: "error", text: err.message || "Failed to unblock." });
    }
  };

  const toggleMode = (m: string) => {
    setFormModes((prev) =>
      prev.includes(m) ? (prev.length > 1 ? prev.filter((x) => x !== m) : prev) : [...prev, m]
    );
  };

  const handleApplyWeekdaySchedule = async () => {
    setFormSubmitting(true);
    setFeedback(null);
    try {
      const activeRules = weekdayRules.filter((r) => r.is_active);
      if (activeRules.length === 0) {
        setFeedback({ type: "error", text: "Enable at least one weekday before applying schedule." });
        return;
      }
      const res = await fetch(`/api/doctors/${encodeURIComponent(doctorId)}/calendar`, {
        method: "POST",
        headers: getAuthHeaders(),
        credentials: "include",
        body: JSON.stringify({
          action: "weekday_schedule",
          start_date: todayIso,
          weeks_ahead: weekdayWeeksAhead,
          weekday_schedules: activeRules
        })
      });
      const data = await res.json();
      if (!res.ok || !data.success) {
        setFeedback({ type: "error", text: data.error || "Failed to apply weekday schedule." });
        return;
      }
      setFeedback({
        type: "success",
        text: `Saved ${data.created_count || 0} availability period(s) across ${weekdayWeeksAhead} weeks in database.${data.skipped_count ? ` (${data.skipped_count} existing overlapping range(s) kept intact.)` : ""}`
      });
      setIsWeekdayModalOpen(false);
      await loadCalendar(true);
    } catch (err: any) {
      setFeedback({ type: "error", text: err.message || "Error saving weekday schedule." });
    } finally {
      setFormSubmitting(false);
    }
  };

  const handleJumpToDate = (dateStr: string) => {
    try {
      calendarRef.current?.getApi()?.gotoDate(dateStr);
    } catch (e) {}
  };

  const upcomingSavedAvailabilities = availabilities
    .filter((a) => a.availability_status === "available" && a.availability_date >= todayIso)
    .sort((a, b) => (a.availability_date + a.start_time).localeCompare(b.availability_date + b.start_time));

  return (
    <div className="space-y-6">
      {/* Top Banner & Quick Controls */}
      <div className="bg-white rounded-3xl border border-[#E2ECE9] p-5 sm:p-6 shadow-sm flex flex-col md:flex-row md:items-center md:justify-between gap-4">
        <div>
          <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-[#20B8AD] mb-1">
            <Sparkles className="w-4 h-4" />
            <span>Interactive Availability Calendar</span>
          </div>
          <h2 className="text-xl font-bold text-[#163B63]">
            {doctorName}&apos;s Master Consultation Schedule
          </h2>
          <p className="text-xs text-[#526A82] mt-0.5">
            Click, drag or create availability blocks freely on any date. Patients only book what you explicitly configure.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <Button
            onClick={() => {
              setEditingItem(null);
              setFormDate(todayIso);
              setFormStartTime("09:00");
              setFormEndTime("12:00");
              setFormDuration(30);
              setFormBuffer(0);
              setFormModes(["online", "in-person"]);
              setFormNotes("");
              setConflictWarning(null);
              setIsModalOpen(true);
            }}
            className="bg-[#163B63] hover:bg-[#0F2A47] text-white rounded-xl px-4 py-2.5 text-xs font-semibold flex items-center gap-1.5 shadow-xs"
          >
            <Plus className="w-4 h-4" />
            Add Availability
          </Button>

          <Button
            variant="outline"
            onClick={() => setIsWeekdayModalOpen(true)}
            className="border-[#258FE5]/40 text-[#163B63] hover:bg-[#EAF5FC] rounded-xl px-3.5 py-2.5 text-xs font-semibold flex items-center gap-1.5"
          >
            <CalendarIcon className="w-3.5 h-3.5 text-[#258FE5]" />
            Weekday Schedule
          </Button>

          <Button
            variant="outline"
            onClick={() => {
              setBlockDate(todayIso);
              setBlockAllDay(true);
              setBlockStartTime("13:00");
              setBlockEndTime("15:00");
              setBlockReason("Unavailable / Out of Clinic");
              setBlockConflict(null);
              setIsBlockModalOpen(true);
            }}
            className="border-rose-200 text-rose-700 hover:bg-rose-50 rounded-xl px-3.5 py-2.5 text-xs font-semibold flex items-center gap-1.5"
          >
            <Ban className="w-3.5 h-3.5" />
            Block Date / Range
          </Button>
        </div>
      </div>

      {/* Feedback Toast Banner */}
      {feedback && (
        <div
          className={`rounded-2xl p-4 flex items-start justify-between gap-3 border text-xs font-medium animate-fadeIn ${
            feedback.type === "success"
              ? "bg-emerald-50 border-emerald-200 text-emerald-800"
              : "bg-rose-50 border-rose-200 text-rose-800"
          }`}
        >
          <div className="flex items-start gap-2.5">
            {feedback.type === "success" ? (
              <CheckCircle2 className="w-4 h-4 mt-0.5 shrink-0 text-emerald-600" />
            ) : (
              <AlertCircle className="w-4 h-4 mt-0.5 shrink-0 text-rose-600" />
            )}
            <span>{feedback.text}</span>
          </div>
          <button onClick={() => setFeedback(null)} className="opacity-60 hover:opacity-100">
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      {/* Calendar Card */}
      <div className="bg-white rounded-3xl border border-[#E2ECE9] p-4 sm:p-6 shadow-sm space-y-4">
        {/* Color Legend */}
        <div className="flex flex-wrap items-center justify-between gap-3 pb-3 border-b border-[#F1F5F4] text-[11px] font-medium text-[#526A82]">
          <div className="flex flex-wrap items-center gap-4">
            <span className="flex items-center gap-1.5">
              <span className="w-3 h-3 rounded-md bg-[#10B981]" />
              <strong className="text-[#163B63]">Green:</strong> Configured Availability (Draggable &amp; Resizable)
            </span>
            <span className="flex items-center gap-1.5">
              <span className="w-3 h-3 rounded-md bg-[#2563EB]" />
              <strong className="text-[#163B63]">Blue:</strong> Confirmed Appointment
            </span>
            <span className="flex items-center gap-1.5">
              <span className="w-3 h-3 rounded-md bg-[#EF4444]" />
              <strong className="text-[#163B63]">Red:</strong> Blocked Date / Unavailable
            </span>
            <span className="flex items-center gap-1.5">
              <span className="w-3 h-3 rounded-md bg-[#94A3B8]" />
              <strong className="text-[#163B63]">Grey:</strong> Cancelled
            </span>
          </div>

          <div className="text-[11px] text-[#20B8AD] flex items-center gap-1">
            <Info className="w-3.5 h-3.5" />
            <span>Click any slot to add availability, or drag to adjust</span>
          </div>
        </div>

        {/* FullCalendar Interactive Container */}
        <div className="calendar-wrapper relative min-h-[650px]">
          {loading && (
            <div className="absolute inset-0 bg-white/70 z-20 flex flex-col items-center justify-center text-[#526A82] gap-2">
              <Loader2 className="w-8 h-8 animate-spin text-[#20B8AD]" />
              <span className="text-xs font-semibold">Synchronizing calendar...</span>
            </div>
          )}

          <FullCalendar
            ref={calendarRef}
            plugins={[dayGridPlugin, timeGridPlugin, interactionPlugin]}
            initialView="timeGridWeek"
            headerToolbar={{
              left: "prevYear,prev,today,next,nextYear",
              center: "title",
              right: "dayGridMonth,timeGridWeek,timeGridDay"
            }}
            initialDate={todayIso}
            slotMinTime="06:00:00"
            slotMaxTime="23:00:00"
            slotDuration="00:30:00"
            allDaySlot={true}
            nowIndicator={true}
            selectable={true}
            selectMirror={true}
            dayMaxEvents={true}
            weekends={true}
            events={calendarEvents}
            select={handleDateSelect}
            dateClick={handleDateClick}
            eventClick={handleEventClick}
            eventDrop={handleEventDrop}
            eventResize={handleEventResize}
            height="auto"
            expandRows={true}
            stickyHeaderDates={true}
          />
        </div>
      </div>

      {/* Modal: Add or Edit Availability */}
      <Modal
        isOpen={isModalOpen}
        onClose={() => setIsModalOpen(false)}
        title={editingItem ? "Edit Date Availability Event" : "Create Availability Event"}
      >
        <div className="space-y-4">
          {conflictWarning && (
            <div className="p-3.5 rounded-xl bg-amber-50 border border-amber-200 space-y-2">
              <div className="flex items-start gap-2 text-xs font-semibold text-amber-900">
                <ShieldAlert className="w-4 h-4 shrink-0 mt-0.5 text-amber-600" />
                <span>{conflictWarning.message}</span>
              </div>
              <ul className="text-[11px] text-amber-800 space-y-1 pl-6 list-disc">
                {conflictWarning.affected.map((a) => (
                  <li key={a.id}>
                    {a.patient_name} — {a.time} ({a.status})
                  </li>
                ))}
              </ul>
              <Button
                onClick={() => handleSaveAvailability(true)}
                disabled={formSubmitting}
                className="w-full bg-amber-600 hover:bg-amber-700 text-white text-xs py-2 rounded-xl"
              >
                Confirm Update &amp; Notify Affected Patients
              </Button>
            </div>
          )}

          <div>
            <label className="block text-xs font-semibold text-[#163B63] mb-1">Date</label>
            <input
              type="date"
              min={todayIso}
              value={formDate}
              onChange={(e) => setFormDate(e.target.value)}
              className="w-full px-3 py-2 rounded-xl border border-[#DCE8E5] text-sm text-[#163B63]"
            />
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-semibold text-[#163B63] mb-1">Start Time</label>
              <input
                type="time"
                value={formStartTime}
                onChange={(e) => setFormStartTime(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-[#DCE8E5] text-sm text-[#163B63]"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-[#163B63] mb-1">End Time</label>
              <input
                type="time"
                value={formEndTime}
                onChange={(e) => setFormEndTime(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-[#DCE8E5] text-sm text-[#163B63]"
              />
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-semibold text-[#163B63] mb-1.5">
                Appointment Duration
              </label>
              <select
                value={formDuration}
                onChange={(e) => setFormDuration(parseInt(e.target.value, 10))}
                className="w-full px-3 py-2 rounded-xl border border-[#DCE8E5] text-xs font-semibold text-[#163B63]"
              >
                {DURATION_OPTIONS.map((dur) => (
                  <option key={dur} value={dur}>
                    {dur} Minutes
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="block text-xs font-semibold text-[#163B63] mb-1.5">
                Buffer Time
              </label>
              <select
                value={formBuffer}
                onChange={(e) => setFormBuffer(parseInt(e.target.value, 10))}
                className="w-full px-3 py-2 rounded-xl border border-[#DCE8E5] text-xs font-semibold text-[#163B63]"
              >
                <option value={0}>No buffer</option>
                <option value={5}>5 Minutes</option>
                <option value={10}>10 Minutes</option>
                <option value={15}>15 Minutes</option>
              </select>
            </div>
          </div>

          <div>
            <label className="block text-xs font-semibold text-[#163B63] mb-1.5">
              Consultation Modes
            </label>
            <div className="flex gap-2">
              <button
                type="button"
                onClick={() => toggleMode("online")}
                className={`flex-1 py-2 px-3 rounded-xl text-xs font-semibold border flex items-center justify-center gap-1.5 ${
                  formModes.includes("online")
                    ? "bg-[#E6F7F6] text-[#117A72] border-[#20B8AD]"
                    : "bg-white text-[#526A82] border-[#DCE8E5]"
                }`}
              >
                <Video className="w-3.5 h-3.5" /> Video Telehealth
              </button>
              <button
                type="button"
                onClick={() => toggleMode("in-person")}
                className={`flex-1 py-2 px-3 rounded-xl text-xs font-semibold border flex items-center justify-center gap-1.5 ${
                  formModes.includes("in-person")
                    ? "bg-[#E6F7F6] text-[#117A72] border-[#20B8AD]"
                    : "bg-white text-[#526A82] border-[#DCE8E5]"
                }`}
              >
                <Building2 className="w-3.5 h-3.5" /> In-Clinic
              </button>
            </div>
          </div>

          <div>
            <label className="block text-xs font-semibold text-[#163B63] mb-1">
              Event Title / Notes (Optional)
            </label>
            <input
              type="text"
              placeholder="e.g. Morning Clinic, Evening Telehealth"
              value={formNotes}
              onChange={(e) => setFormNotes(e.target.value)}
              className="w-full px-3 py-2 rounded-xl border border-[#DCE8E5] text-sm text-[#163B63]"
            />
          </div>

          <div className="flex items-center justify-between pt-3 border-t border-[#F1F5F4]">
            {editingItem ? (
              <Button
                type="button"
                variant="outline"
                onClick={handleDeleteAvailability}
                disabled={formSubmitting}
                className="border-rose-200 text-rose-600 hover:bg-rose-50 rounded-xl text-xs flex items-center gap-1.5"
              >
                <Trash2 className="w-3.5 h-3.5" />
                Delete Event
              </Button>
            ) : (
              <div />
            )}

            <div className="flex gap-2">
              <Button
                variant="outline"
                onClick={() => setIsModalOpen(false)}
                className="rounded-xl text-xs"
              >
                Cancel
              </Button>
              <Button
                onClick={() => handleSaveAvailability(false)}
                disabled={formSubmitting}
                className="bg-[#163B63] hover:bg-[#0F2A47] text-white rounded-xl text-xs px-5 font-semibold"
              >
                {formSubmitting ? "Saving..." : editingItem ? "Update Event" : "Create Event"}
              </Button>
            </div>
          </div>
        </div>
      </Modal>

      {/* Modal: Block Date or Range */}
      <Modal
        isOpen={isBlockModalOpen}
        onClose={() => setIsBlockModalOpen(false)}
        title="Mark Date or Time Range Unavailable"
      >
        <div className="space-y-4">
          {blockConflict && (
            <div className="p-3.5 rounded-xl bg-amber-50 border border-amber-200 space-y-2">
              <div className="flex items-start gap-2 text-xs font-semibold text-amber-900">
                <ShieldAlert className="w-4 h-4 shrink-0 mt-0.5 text-amber-600" />
                <span>{blockConflict.message}</span>
              </div>
              <ul className="text-[11px] text-amber-800 space-y-1 pl-6 list-disc">
                {blockConflict.affected.map((a) => (
                  <li key={a.id}>
                    {a.patient_name} — {a.time} ({a.status})
                  </li>
                ))}
              </ul>
              <Button
                onClick={() => handleBlockDate(true)}
                disabled={formSubmitting}
                className="w-full bg-amber-600 hover:bg-amber-700 text-white text-xs py-2 rounded-xl"
              >
                Block &amp; Notify Affected Patients
              </Button>
            </div>
          )}

          <div>
            <label className="block text-xs font-semibold text-[#163B63] mb-1">Date</label>
            <input
              type="date"
              min={todayIso}
              value={blockDate}
              onChange={(e) => setBlockDate(e.target.value)}
              className="w-full px-3 py-2 rounded-xl border border-[#DCE8E5] text-sm text-[#163B63]"
            />
          </div>

          <label className="flex items-center gap-2 text-xs font-semibold text-[#163B63] cursor-pointer">
            <input
              type="checkbox"
              checked={blockAllDay}
              onChange={(e) => setBlockAllDay(e.target.checked)}
              className="rounded border-[#DCE8E5]"
            />
            Block entire day (All Day Unavailable)
          </label>

          {!blockAllDay && (
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-semibold text-[#163B63] mb-1">Start Time</label>
                <input
                  type="time"
                  value={blockStartTime}
                  onChange={(e) => setBlockStartTime(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-[#DCE8E5] text-sm text-[#163B63]"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-[#163B63] mb-1">End Time</label>
                <input
                  type="time"
                  value={blockEndTime}
                  onChange={(e) => setBlockEndTime(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-[#DCE8E5] text-sm text-[#163B63]"
                />
              </div>
            </div>
          )}

          <div>
            <label className="block text-xs font-semibold text-[#163B63] mb-1">Reason</label>
            <input
              type="text"
              value={blockReason}
              onChange={(e) => setBlockReason(e.target.value)}
              placeholder="e.g. Conference, Hospital Rounds, Leave"
              className="w-full px-3 py-2 rounded-xl border border-[#DCE8E5] text-sm text-[#163B63]"
            />
          </div>

          <div className="flex justify-end gap-2 pt-2 border-t border-[#F1F5F4]">
            <Button
              variant="outline"
              onClick={() => setIsBlockModalOpen(false)}
              className="rounded-xl text-xs"
            >
              Cancel
            </Button>
            <Button
              onClick={() => handleBlockDate(false)}
              disabled={formSubmitting}
              className="bg-rose-600 hover:bg-rose-700 text-white rounded-xl text-xs px-5"
            >
              {formSubmitting ? "Blocking..." : "Confirm Block"}
            </Button>
          </div>
        </div>
      </Modal>

      {/* Saved Upcoming Availability & Blocked Periods Directory (Persisted in SQLite) */}
      <div className="bg-white rounded-3xl border border-[#E2ECE9] p-5 sm:p-6 shadow-sm space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 pb-3 border-b border-[#F1F5F4]">
          <div>
            <h3 className="text-sm font-bold text-[#163B63]">
              Saved Upcoming Availability Windows ({upcomingSavedAvailabilities.length})
            </h3>
            <p className="text-[11px] text-[#526A82]">
              Permanently stored in database across logout, login, and navigation. Click any entry to jump on calendar or edit.
            </p>
          </div>
          {blockedPeriods.length > 0 && (
            <span className="text-[11px] font-semibold text-rose-700 bg-rose-50 px-3 py-1 rounded-full border border-rose-200">
              {blockedPeriods.length} Blocked Period(s)
            </span>
          )}
        </div>

        {upcomingSavedAvailabilities.length === 0 ? (
          <div className="p-6 rounded-2xl bg-[#F8FBFA] border border-dashed border-[#DCE8E5] text-center text-xs text-[#526A82]">
            No upcoming availability saved yet. Click <strong>Add Availability</strong> or <strong>Weekday Schedule</strong> above to publish bookable slots.
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
            {upcomingSavedAvailabilities.map((item) => (
              <div
                key={item.id}
                className="p-3.5 rounded-2xl border border-[#DCE8E5] bg-[#F8FBFA] flex items-start justify-between gap-2 hover:bg-white hover:border-[#20B8AD]/50 transition-all"
              >
                <div className="space-y-1 text-xs min-w-0">
                  <div className="font-bold text-[#163B63] flex items-center gap-1.5">
                    <CalendarIcon className="w-3.5 h-3.5 text-[#10B981] shrink-0" />
                    <span>{item.availability_date}</span>
                  </div>
                  <div className="text-[#244C3B] font-semibold">
                    {formatTime12h(item.start_time)} – {formatTime12h(item.end_time)}
                  </div>
                  <div className="text-[10px] text-[#526A82]">
                    {item.appointment_duration}m slots • {(item.consultation_modes || ["online", "in-person"]).join(", ")}
                  </div>
                </div>
                <div className="flex items-center gap-1 shrink-0">
                  <button
                    type="button"
                    onClick={() => handleJumpToDate(item.availability_date)}
                    title="Jump to date on calendar"
                    className="p-1.5 rounded-lg text-[#258FE5] hover:bg-[#EAF5FC]"
                  >
                    <CalendarIcon className="w-3.5 h-3.5" />
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setEditingItem(item);
                      setFormDate(item.availability_date);
                      setFormStartTime(item.start_time);
                      setFormEndTime(item.end_time);
                      setFormDuration(item.appointment_duration || 30);
                      setFormBuffer(item.buffer_duration || 0);
                      setFormModes(item.consultation_modes || ["online", "in-person"]);
                      setFormNotes(item.notes || "");
                      setConflictWarning(null);
                      setIsModalOpen(true);
                    }}
                    title="Edit availability"
                    className="p-1.5 rounded-lg text-[#163B63] hover:bg-[#EAF5FC]"
                  >
                    <Edit3 className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Modal: Apply Weekday Recurring Schedule */}
      <Modal
        isOpen={isWeekdayModalOpen}
        onClose={() => setIsWeekdayModalOpen(false)}
        title="Configure Weekly Schedule by Weekday"
      >
        <div className="space-y-4 text-xs">
          <p className="text-[#526A82]">
            Set different consultation hours per weekday and generate persistent availability dates directly in the database.
          </p>

          <div>
            <label className="block font-semibold text-[#163B63] mb-1">Apply for upcoming duration</label>
            <select
              value={weekdayWeeksAhead}
              onChange={(e) => setWeekdayWeeksAhead(parseInt(e.target.value, 10))}
              className="w-full px-3 py-2 rounded-xl border border-[#DCE8E5] text-[#163B63] font-semibold"
            >
              <option value={2}>Next 2 Weeks</option>
              <option value={4}>Next 4 Weeks (1 Month)</option>
              <option value={8}>Next 8 Weeks (2 Months)</option>
              <option value={12}>Next 12 Weeks (3 Months)</option>
            </select>
          </div>

          <div className="space-y-2 max-h-72 overflow-y-auto pr-1">
            {weekdayRules.map((rule, idx) => (
              <div
                key={rule.weekday}
                className={`p-2.5 rounded-xl border flex flex-wrap items-center justify-between gap-2 ${
                  rule.is_active ? "bg-white border-[#DCE8E5]" : "bg-slate-50 border-dashed border-slate-200 opacity-75"
                }`}
              >
                <label className="flex items-center gap-2 font-semibold text-[#163B63] min-w-[95px] cursor-pointer">
                  <input
                    type="checkbox"
                    checked={rule.is_active}
                    onChange={(e) => {
                      const next = [...weekdayRules];
                      next[idx] = { ...rule, is_active: e.target.checked };
                      setWeekdayRules(next);
                    }}
                  />
                  <span>{rule.label}</span>
                </label>

                {rule.is_active && (
                  <div className="flex items-center gap-1.5 flex-wrap">
                    <input
                      type="time"
                      value={rule.start_time}
                      onChange={(e) => {
                        const next = [...weekdayRules];
                        next[idx] = { ...rule, start_time: e.target.value };
                        setWeekdayRules(next);
                      }}
                      className="px-2 py-1 rounded-lg border border-[#DCE8E5]"
                    />
                    <span>to</span>
                    <input
                      type="time"
                      value={rule.end_time}
                      onChange={(e) => {
                        const next = [...weekdayRules];
                        next[idx] = { ...rule, end_time: e.target.value };
                        setWeekdayRules(next);
                      }}
                      className="px-2 py-1 rounded-lg border border-[#DCE8E5]"
                    />
                    <select
                      value={rule.appointment_duration}
                      onChange={(e) => {
                        const next = [...weekdayRules];
                        next[idx] = { ...rule, appointment_duration: parseInt(e.target.value, 10) };
                        setWeekdayRules(next);
                      }}
                      className="px-2 py-1 rounded-lg border border-[#DCE8E5]"
                    >
                      {DURATION_OPTIONS.map((d) => (
                        <option key={d} value={d}>{d}m</option>
                      ))}
                    </select>
                  </div>
                )}
              </div>
            ))}
          </div>

          <div className="flex justify-end gap-2 pt-2 border-t border-[#F1F5F4]">
            <Button variant="outline" onClick={() => setIsWeekdayModalOpen(false)} className="rounded-xl text-xs">
              Cancel
            </Button>
            <Button
              onClick={handleApplyWeekdaySchedule}
              disabled={formSubmitting}
              className="bg-[#163B63] hover:bg-[#0F2A47] text-white rounded-xl text-xs px-5 font-semibold"
            >
              {formSubmitting ? "Saving..." : "Save Weekday Schedule"}
            </Button>
          </div>
        </div>
      </Modal>

      {/* Modal: View Appointment Details */}
      <Modal
        isOpen={Boolean(activeAppointment)}
        onClose={() => setActiveAppointment(null)}
        title="Consultation Details"
      >
        {activeAppointment && (
          <div className="space-y-4 text-xs">
            <div className="flex items-center justify-between p-3.5 rounded-2xl bg-[#F8FBFA] border border-[#E2ECE9]">
              <div>
                <div className="text-[10px] text-[#526A82] uppercase tracking-wider font-semibold">
                  Reference
                </div>
                <div className="font-bold text-[#163B63] text-sm">
                  {activeAppointment.appointment_reference || activeAppointment.id}
                </div>
              </div>
              <span className="px-3 py-1 rounded-full bg-blue-100 text-blue-800 font-bold uppercase text-[10px]">
                {activeAppointment.status}
              </span>
            </div>

            <div className="p-3.5 rounded-2xl border border-[#E2ECE9] space-y-2">
              <div className="flex items-center gap-2 text-[#163B63] font-bold text-sm">
                <User className="w-4 h-4 text-[#20B8AD]" />
                <span>{activeAppointment.patient_name}</span>
              </div>
              {activeAppointment.patient_email && (
                <div className="flex items-center gap-2 text-[#526A82]">
                  <Mail className="w-3.5 h-3.5" />
                  <span>{activeAppointment.patient_email}</span>
                </div>
              )}
              {activeAppointment.patient_phone && (
                <div className="flex items-center gap-2 text-[#526A82]">
                  <Phone className="w-3.5 h-3.5" />
                  <span>{activeAppointment.patient_phone}</span>
                </div>
              )}
              <div className="flex items-center gap-2 text-[#526A82]">
                <Clock className="w-3.5 h-3.5" />
                <span>
                  {activeAppointment.date} • {activeAppointment.time} ({activeAppointment.type})
                </span>
              </div>
            </div>

            {activeAppointment.symptoms && (
              <div className="p-3.5 rounded-2xl bg-[#F8FBFA] border border-[#E2ECE9]">
                <div className="font-bold text-[#163B63] mb-1">Chief Symptoms / Reason</div>
                <p className="text-[#526A82]">{activeAppointment.symptoms}</p>
              </div>
            )}

            <div className="flex justify-end gap-2 pt-2">
              {activeAppointment.meeting_link && activeAppointment.status !== "cancelled" && (
                <a
                  href={activeAppointment.meeting_link}
                  className="px-4 py-2 rounded-xl bg-[#20B8AD] hover:bg-[#199E94] text-white font-bold inline-flex items-center gap-1.5"
                >
                  <Video className="w-3.5 h-3.5" />
                  Join Telehealth Room
                </a>
              )}
              <Button
                variant="outline"
                onClick={() => setActiveAppointment(null)}
                className="rounded-xl text-xs"
              >
                Close
              </Button>
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
};
