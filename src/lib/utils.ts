import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export function formatINR(amount: number): string {
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 0,
  }).format(amount);
}

export function formatDate(dateString: string): string {
  try {
    const d = new Date(dateString);
    return new Intl.DateTimeFormat("en-IN", {
      day: "numeric",
      month: "short",
      year: "numeric",
    }).format(d);
  } catch {
    return dateString;
  }
}

export function getTodayDateIST(): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());
}

function getCurrentTimeMinutesIST(): number {
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: "Asia/Kolkata",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).formatToParts(new Date());
  const h = Number(parts.find((p) => p.type === "hour")?.value ?? 0);
  const m = Number(parts.find((p) => p.type === "minute")?.value ?? 0);
  return h * 60 + m;
}

function parseSlotEndMinutes(timeStr?: string | null): number | null {
  if (!timeStr) return null;
  const endPart = timeStr.includes("-") ? timeStr.split("-").pop()?.trim() || "" : timeStr.trim();
  const m12 = endPart.match(/^(\d{1,2}):(\d{2})\s*(AM|PM)$/i);
  if (m12) {
    let h = parseInt(m12[1], 10);
    const min = parseInt(m12[2], 10);
    const ampm = m12[3].toUpperCase();
    if (ampm === "PM" && h < 12) h += 12;
    if (ampm === "AM" && h === 12) h = 0;
    return h * 60 + min;
  }
  const m24 = endPart.match(/^(\d{1,2}):(\d{2})$/);
  if (m24) {
    return parseInt(m24[1], 10) * 60 + parseInt(m24[2], 10);
  }
  return null;
}

export function isUpcomingConsultation(apt: {
  date?: string | null;
  time?: string | null;
  status?: string | null;
  paymentStatus?: string | null;
  payment_status?: string | null;
}): boolean {
  const status = (apt.status || "").toLowerCase().trim();
  if (!["upcoming", "confirmed", "in-progress"].includes(status)) return false;

  const payStatus = (apt.paymentStatus || apt.payment_status || "").toLowerCase().trim();
  if (["failed", "cancelled", "unpaid", "pending", "created", "expired"].includes(payStatus)) {
    return false;
  }

  const dateStr = (apt.date || "").trim().slice(0, 10);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(dateStr)) return false;

  const todayIst = getTodayDateIST();
  if (dateStr < todayIst) return false;
  if (dateStr > todayIst) return true;

  // Same-day consultation: remain upcoming unless slot end time has already elapsed
  const endMinutes = parseSlotEndMinutes(apt.time);
  if (endMinutes === null) return true;
  return getCurrentTimeMinutesIST() <= endMinutes;
}

export function isPastOrCompletedConsultation(apt: {
  date?: string | null;
  time?: string | null;
  status?: string | null;
  paymentStatus?: string | null;
  payment_status?: string | null;
}): boolean {
  const status = (apt.status || "").toLowerCase().trim();
  if (status === "completed") return true;
  if (status === "cancelled") return false;
  return !isUpcomingConsultation(apt) && ["upcoming", "confirmed", "in-progress"].includes(status);
}

export function getClientAuthHeaders(): Record<string, string> {
  const headers: Record<string, string> = {};
  if (typeof window !== "undefined") {
    const token =
      window.localStorage.getItem("mediverse_session_token") ||
      window.localStorage.getItem("healvia_session_token");
    if (token) {
      headers["Authorization"] = `Bearer ${token}`;
    }
  }
  return headers;
}

export function formatFileSize(bytes?: number | null): string {
  const val = typeof bytes === "number" && Number.isFinite(bytes) && bytes >= 0 ? bytes : 0;
  if (val < 1024) return `${val} B`;
  if (val < 1024 * 1024) return `${(val / 1024).toFixed(1)} KB`;
  return `${(val / (1024 * 1024)).toFixed(1)} MB`;
}

export function formatDocumentFileType(filename?: string | null, mimeType?: string | null): string {
  const ext = (filename || "").split(".").pop()?.trim().toUpperCase();
  if (ext && ext.length <= 6 && (filename || "").includes(".")) {
    return ext;
  }
  const mime = (mimeType || "").toLowerCase();
  if (mime.includes("pdf")) return "PDF";
  if (mime.includes("png")) return "PNG";
  if (mime.includes("jpeg") || mime.includes("jpg")) return "JPEG";
  if (mime.includes("webp")) return "WEBP";
  if (mime.includes("plain")) return "TXT";
  if (mime.includes("dicom")) return "DICOM";
  if (mime.includes("/")) return mime.split("/").pop()?.toUpperCase() || "FILE";
  return "FILE";
}
