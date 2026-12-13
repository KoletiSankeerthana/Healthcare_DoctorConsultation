import { callDbBridge } from "@/lib/pythonBridge";
import {
  getCanonicalAppUrl,
  getLastGmailAuthError,
  getStoredOAuthTokens,
  getValidGmailAccessToken
} from "@/lib/gmailAuth";

export interface AppointmentEmailPayload {
  id: string;
  reference?: string;
  doctor_id: string;
  doctor_name: string;
  doctor_specialty: string;
  doctor_email?: string;
  doctor_phone?: string;
  doctor_avatar?: string;
  patient_id?: string;
  patient_name: string;
  patient_email: string;
  patient_phone?: string;
  date: string;
  time: string;
  start_time?: string;
  end_time?: string;
  timezone?: string;
  type?: "online" | "in-person" | string;
  fee?: number;
  clinic_name?: string;
  meeting_room_id?: string;
  meeting_link?: string;
  symptoms?: string;
}

export interface EmailDispatchResult {
  recipient_role: "patient" | "doctor" | "admin";
  recipient_email: string;
  success: boolean;
  status: "sent" | "queued" | "failed" | "duplicate";
  message_id?: string;
  error?: string;
}

/**
 * Encodes a string to RFC 4648 Base64URL without padding for the Gmail API.
 */
function base64UrlEncode(str: string): string {
  return Buffer.from(str, "utf-8")
    .toString("base64")
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/, "");
}

/**
 * Generates an RFC 5322 / MIME format email message string with Base64 encoding.
 * Ensures compatibility across all MTAs, Google Workspace, and spam evaluation systems.
 */
function createMimeMessage({
  from,
  to,
  subject,
  html,
  text
}: {
  from: string;
  to: string;
  subject: string;
  html: string;
  text: string;
}): string {
  const boundary = `__HEALVIA_BOUNDARY_${Date.now()}_${Math.random().toString(36).substring(2, 8)}__`;
  const textBase64 = Buffer.from(text, "utf-8").toString("base64").match(/.{1,76}/g)?.join("\r\n") || "";
  const htmlBase64 = Buffer.from(html, "utf-8").toString("base64").match(/.{1,76}/g)?.join("\r\n") || "";
  const dateStr = new Date().toUTCString();
  const emailDomainMatch = from.match(/@([A-Za-z0-9.-]+)/);
  const messageIdDomain = emailDomainMatch ? emailDomainMatch[1] : "gmail.com";
  const messageId = `<healvia-${Date.now()}-${Math.random().toString(36).substring(2, 10)}@${messageIdDomain}>`;

  const lines = [
    `From: ${from}`,
    `To: ${to}`,
    `Subject: =?UTF-8?B?${Buffer.from(subject, "utf-8").toString("base64")}?=`,
    `Date: ${dateStr}`,
    `Message-ID: ${messageId}`,
    `MIME-Version: 1.0`,
    `Content-Type: multipart/alternative; boundary="${boundary}"`,
    "",
    `--${boundary}`,
    "Content-Type: text/plain; charset=UTF-8",
    "Content-Transfer-Encoding: base64",
    "",
    textBase64,
    "",
    `--${boundary}`,
    "Content-Type: text/html; charset=UTF-8",
    "Content-Transfer-Encoding: base64",
    "",
    htmlBase64,
    "",
    `--${boundary}--`
  ];

  return lines.join("\r\n");
}

/**
 * Attempts transmission through live Gmail REST API if credentials exist.
 */
async function sendViaGmailApi(
  rawMime: string,
  accessToken: string
): Promise<{ success: boolean; messageId?: string; error?: string }> {
  try {
    const response = await fetch("https://gmail.googleapis.com/gmail/v1/users/me/messages/send", {
      method: "POST",
      headers: {
        Authorization: `Bearer ${accessToken}`,
        "Content-Type": "application/json"
      },
      body: JSON.stringify({ raw: base64UrlEncode(rawMime) })
    });

    if (response.ok) {
      const data = await response.json();
      return { success: true, messageId: data.id };
    }

    const errText = await response.text();
    return { success: false, error: `Gmail API responded with ${response.status}: ${errText}` };
  } catch (err: any) {
    return { success: false, error: err.message || "Failed to connect to Gmail API" };
  }
}

/**
 * Sends a single notification email with automatic retry and idempotency logging.
 */
function isPlaceholderEmail(email?: string): boolean {
  const clean = (email || "").trim().toLowerCase();
  if (!clean || !clean.includes("@")) return true;
  return clean.endsWith("@mediverse.org") || clean.endsWith("@healvia.org") || clean === "patient@example.com";
}

export async function sendNotificationEmail({
  appointmentId,
  recipientEmail,
  recipientRole,
  recipientName,
  subject,
  htmlContent,
  textContent,
  idempotencyKey
}: {
  appointmentId?: string;
  recipientEmail: string;
  recipientRole: "patient" | "doctor" | "admin";
  recipientName: string;
  subject: string;
  htmlContent: string;
  textContent: string;
  idempotencyKey: string;
}): Promise<EmailDispatchResult> {
  const cleanRecipient = (recipientEmail || "").trim();
  if (!cleanRecipient || !cleanRecipient.includes("@") || (recipientRole !== "admin" && isPlaceholderEmail(cleanRecipient))) {
    const invalidErr = `Missing or invalid ${recipientRole} recipient email address.`;
    try {
      callDbBridge("log_email", [], {
        appointment_id: appointmentId,
        recipient_email: cleanRecipient,
        recipient_role: recipientRole,
        recipient_name: recipientName,
        subject,
        body_html: htmlContent,
        body_text: textContent,
        idempotency_key: idempotencyKey,
        status: "failed",
        delivery_provider: "gmail_api",
        error_message: invalidErr,
        retry_count: 0
      });
    } catch {}
    return {
      recipient_role: recipientRole,
      recipient_email: cleanRecipient,
      success: false,
      status: "failed",
      error: invalidErr
    };
  }

  const maxRetries = 3;
  let attempt = 0;
  let lastError: string | undefined;

  const storedTokens = getStoredOAuthTokens();
  const senderEmail =
    storedTokens?.account_email ||
    process.env.GMAIL_SENDER_EMAIL ||
    process.env.GMAIL_USER ||
    "adminhealthcare4@gmail.com";
  const senderName = "Healvia Healthcare Platform";
  const fromAddress = `"${senderName}" <${senderEmail}>`;

  const mimeMessage = createMimeMessage({
    from: fromAddress,
    to: cleanRecipient,
    subject,
    html: htmlContent,
    text: textContent
  });

  // Deduplication check: Suppress sending duplicate emails if already recorded as sent
  if (idempotencyKey) {
    try {
      const logs = callDbBridge("get_email_logs", [appointmentId || ""]);
      if (Array.isArray(logs)) {
        const alreadySent = logs.find(
          (l: any) => l.idempotency_key === idempotencyKey && l.status === "sent"
        );
        if (alreadySent) {
          console.info(`[emailService] Deduplication: Email for key "${idempotencyKey}" already delivered. Suppressing duplicate.`);
          return {
            recipient_role: recipientRole,
            recipient_email: recipientEmail,
            success: true,
            status: "duplicate",
            message_id: alreadySent.id
          };
        }
      }
    } catch (_) { }
  }

  const gmailAccessToken = await getValidGmailAccessToken();

  if (!gmailAccessToken) {
    const authDetail = getLastGmailAuthError();
    const errorMsg = authDetail
      ? `Gmail OAuth unavailable (${authDetail}). Please re-authorize admin Gmail account at /api/auth/google.`
      : "Gmail API OAuth 2.0 access token is not configured or expired. Please authorize admin Gmail account at /api/auth/google.";
    console.warn(`[emailService] ${errorMsg}`);

    // Log unfulfilled delivery in audit table without simulating success
    callDbBridge("log_email", [], {
      appointment_id: appointmentId,
      recipient_email: recipientEmail,
      recipient_role: recipientRole,
      recipient_name: recipientName,
      subject,
      body_html: htmlContent,
      body_text: textContent,
      idempotency_key: idempotencyKey,
      status: "failed",
      delivery_provider: "gmail_api",
      error_message: errorMsg,
      retry_count: 0
    });

    return {
      recipient_role: recipientRole,
      recipient_email: recipientEmail,
      success: false,
      status: "failed",
      error: errorMsg
    };
  }

  while (attempt < maxRetries) {
    attempt++;
    try {
      const liveResult = await sendViaGmailApi(mimeMessage, gmailAccessToken);
      if (liveResult.success) {
        // Log confirmed dispatch to SQLite audit table
        callDbBridge("log_email", [], {
          appointment_id: appointmentId,
          recipient_email: recipientEmail,
          recipient_role: recipientRole,
          recipient_name: recipientName,
          subject,
          body_html: htmlContent,
          body_text: textContent,
          idempotency_key: idempotencyKey,
          status: "sent",
          delivery_provider: "gmail_api",
          message_id: liveResult.messageId,
          retry_count: attempt - 1
        });

        return {
          recipient_role: recipientRole,
          recipient_email: recipientEmail,
          success: true,
          status: "sent",
          message_id: liveResult.messageId
        };
      }
      lastError = liveResult.error;
    } catch (err: any) {
      lastError = err.message;
    }

    if (attempt < maxRetries) {
      // Exponential backoff
      await new Promise((r) => setTimeout(r, Math.pow(2, attempt) * 200));
    }
  }

  // Record failed delivery in audit table without throwing
  callDbBridge("log_email", [], {
    appointment_id: appointmentId,
    recipient_email: recipientEmail,
    recipient_role: recipientRole,
    recipient_name: recipientName,
    subject,
    body_html: htmlContent,
    body_text: textContent,
    idempotency_key: idempotencyKey,
    status: "failed",
    delivery_provider: "gmail_api",
    error_message: lastError,
    retry_count: attempt
  });

  return {
    recipient_role: recipientRole,
    recipient_email: recipientEmail,
    success: false,
    status: "failed",
    error: lastError
  };
}

/**
 * Dispatches both Patient Confirmation and Doctor Notification emails.
 * Failure to send emails will never rollback or fail the confirmed appointment.
 */
export async function sendAppointmentConfirmationEmails(
  appointment: AppointmentEmailPayload
): Promise<{ patient: EmailDispatchResult; doctor: EmailDispatchResult }> {
  const appUrl = getCanonicalAppUrl();
  const refCode = appointment.reference || appointment.id;
  const isOnline = (appointment.type || "online").toLowerCase() === "online";
  const consultModeLabel = isOnline ? "Online" : "In-person";
  const patientName = appointment.patient_name || "Patient";
  const patientEmail = (appointment.patient_email || "").trim();
  const doctorName = appointment.doctor_name || "Consulting Doctor";
  const doctorSalutation = doctorName.toLowerCase().startsWith("dr") ? doctorName : `Dr. ${doctorName}`;
  const doctorSpecialty = appointment.doctor_specialty || "General Physician";
  const doctorEmail = (appointment.doctor_email || "").trim();
  const rawPayStatus = String((appointment as any).payment_status || "Paid").trim().toUpperCase();
  const paymentStatusLabel =
    rawPayStatus === "SUCCESS" || rawPayStatus === "TEST_SUCCESS" || rawPayStatus === "PAID"
      ? "Paid"
      : String((appointment as any).payment_status || "Paid");

  const roomUrl = appointment.meeting_room_id
    ? `${appUrl}/consultation/${appointment.meeting_room_id}?role=patient&name=${encodeURIComponent(patientName)}`
    : `${appUrl}/patient/dashboard`;
  const doctorRoomUrl = appointment.meeting_room_id
    ? `${appUrl}/consultation/${appointment.meeting_room_id}?role=doctor&name=${encodeURIComponent(doctorName)}`
    : `${appUrl}/doctor/dashboard`;

  // 1. Patient Confirmation Email
  const patientSubject = "Your Appointment Has Been Confirmed – HEALVIA";
  const patientHtml = `
<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <style>
    body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; background-color: #EDF5FA; margin: 0; padding: 24px; color: #163B63; }
    .card { max-width: 600px; margin: 0 auto; background: #ffffff; border-radius: 24px; border: 1px solid #D5E4EF; overflow: hidden; box-shadow: 0 4px 20px rgba(18, 61, 104, 0.08); }
    .header { background: linear-gradient(135deg, #123D68 0%, #163B63 100%); color: #ffffff; padding: 32px 28px; text-align: left; }
    .badge { display: inline-block; padding: 4px 12px; background: rgba(32, 184, 173, 0.2); border: 1px solid rgba(32, 184, 173, 0.4); color: #20B8AD; border-radius: 9999px; font-size: 11px; font-weight: 600; text-transform: uppercase; letter-spacing: 1px; }
    .content { padding: 32px 28px; line-height: 1.6; }
    .info-box { background: #F8FBFE; border: 1px solid #DCECF8; border-radius: 16px; padding: 20px; margin: 20px 0; }
    .info-row { display: flex; justify-content: space-between; padding: 8px 0; border-bottom: 1px solid #EDF5FA; font-size: 13px; }
    .info-row:last-child { border-bottom: none; }
    .btn { display: inline-block; padding: 14px 28px; background: #258FE5; color: #ffffff !important; text-decoration: none; border-radius: 9999px; font-weight: 600; font-size: 14px; margin-top: 16px; }
    .footer { padding: 20px 28px; background: #F8FBFE; border-top: 1px solid #DCECF8; font-size: 11px; color: #64748B; text-align: center; }
  </style>
</head>
<body>
  <div class="card">
    <div class="header">
      <span class="badge">Appointment Booking Confirmation</span>
      <h1 style="margin: 12px 0 4px 0; font-size: 24px; font-weight: 500;">Your Appointment Has Been Confirmed</h1>
      <p style="margin: 0; font-size: 13px; opacity: 0.85;">HEALVIA Healthcare Platform</p>
    </div>
    <div class="content">
      <p style="font-size: 15px; margin-top: 0;">Dear <strong>${patientName}</strong>,</p>
      <p style="font-size: 13px; color: #526A82;">Your appointment has been successfully booked through HEALVIA.</p>
      <p style="font-size: 13px; font-weight: 600; margin-bottom: 8px;">Here are your appointment details:</p>

      <div class="info-box">
        <div class="info-row"><span>Patient Name:</span><strong>${patientName}</strong></div>
        <div class="info-row"><span>Doctor Name:</span><strong>${doctorName}</strong></div>
        <div class="info-row"><span>Doctor Specialization:</span><span>${doctorSpecialty}</span></div>
        <div class="info-row"><span>Appointment Date:</span><strong>${appointment.date}</strong></div>
        <div class="info-row"><span>Appointment Time:</span><strong>${appointment.time} (IST)</strong></div>
        <div class="info-row"><span>Consultation Type:</span><span>${consultModeLabel}</span></div>
        <div class="info-row"><span>Appointment ID:</span><span>${appointment.id}</span></div>
        <div class="info-row"><span>Booking Reference:</span><strong style="color: #258FE5;">${refCode}</strong></div>
        <div class="info-row"><span>Payment Status:</span><strong>${paymentStatusLabel}</strong></div>
        <div class="info-row"><span>Booking Status:</span><strong style="color: #059669;">Confirmed</strong></div>
        ${appointment.clinic_name && !isOnline ? `<div class="info-row"><span>Clinic Premises:</span><span>${appointment.clinic_name}</span></div>` : ""}
      </div>

      <p style="font-size: 13px; color: #526A82;">Your appointment has been successfully scheduled with the selected doctor.<br/>Please log in to your HEALVIA account to view your appointment details.</p>

      ${isOnline
      ? `
      <div style="text-align: center; margin: 24px 0;">
        <a href="${roomUrl}" class="btn">Enter Video Consultation Room &rarr;</a>
      </div>`
      : `
      <div style="text-align: center; margin: 24px 0;">
        <a href="${appUrl}/patient/dashboard" class="btn">View Appointment Details &rarr;</a>
      </div>`
    }

      <p style="font-size: 13px; margin-top: 20px;">
        Thank you for choosing HEALVIA.<br/>
        Regards,<br/>
        <strong>HEALVIA Healthcare Team</strong>
      </p>
    </div>
    <div class="footer">
      HEALVIA Healthcare Ecosystem • Clinical Care Services
    </div>
  </div>
</body>
</html>`;

  const patientText = `HEALVIA Appointment Booking Confirmation

Dear ${patientName},

Your appointment has been successfully booked through HEALVIA.

Here are your appointment details:
Patient Name: ${patientName}
Doctor Name: ${doctorName}
Doctor Specialization: ${doctorSpecialty}
Appointment Date: ${appointment.date}
Appointment Time: ${appointment.time} (IST)
Consultation Type: ${consultModeLabel}
Appointment ID: ${appointment.id}
Booking Reference: ${refCode}
Payment Status: ${paymentStatusLabel}
Booking Status: Confirmed

Your appointment has been successfully scheduled with the selected doctor.
Please log in to your HEALVIA account to view your appointment details.
Access Link: ${isOnline ? roomUrl : `${appUrl}/patient/dashboard`}

Thank you for choosing HEALVIA.

Regards,
HEALVIA Healthcare Team`;

  // 2. Doctor Notification Email
  const doctorSubject = "New Patient Appointment Confirmed – HEALVIA";
  const doctorHtml = `
<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <style>
    body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; background-color: #EDF5FA; margin: 0; padding: 24px; color: #163B63; }
    .card { max-width: 600px; margin: 0 auto; background: #ffffff; border-radius: 24px; border: 1px solid #D5E4EF; overflow: hidden; box-shadow: 0 4px 20px rgba(18, 61, 104, 0.08); }
    .header { background: linear-gradient(135deg, #163B63 0%, #123D68 100%); color: #ffffff; padding: 32px 28px; text-align: left; }
    .badge { display: inline-block; padding: 4px 12px; background: rgba(37, 143, 229, 0.25); border: 1px solid rgba(37, 143, 229, 0.4); color: #8FD0FF; border-radius: 9999px; font-size: 11px; font-weight: 600; text-transform: uppercase; letter-spacing: 1px; }
    .content { padding: 32px 28px; line-height: 1.6; }
    .info-box { background: #F8FBFE; border: 1px solid #DCECF8; border-radius: 16px; padding: 20px; margin: 20px 0; }
    .info-row { display: flex; justify-content: space-between; padding: 8px 0; border-bottom: 1px solid #EDF5FA; font-size: 13px; }
    .info-row:last-child { border-bottom: none; }
    .btn { display: inline-block; padding: 14px 28px; background: #20B8AD; color: #ffffff !important; text-decoration: none; border-radius: 9999px; font-weight: 600; font-size: 14px; margin-top: 16px; }
    .footer { padding: 20px 28px; background: #F8FBFE; border-top: 1px solid #DCECF8; font-size: 11px; color: #64748B; text-align: center; }
  </style>
</head>
<body>
  <div class="card">
    <div class="header">
      <span class="badge">Doctor Schedule Notice</span>
      <h1 style="margin: 12px 0 4px 0; font-size: 24px; font-weight: 500;">New Patient Appointment Confirmed</h1>
      <p style="margin: 0; font-size: 13px; opacity: 0.85;">HEALVIA Practitioner Portal</p>
    </div>
    <div class="content">
      <p style="font-size: 15px; margin-top: 0;">Dear <strong>${doctorSalutation}</strong>,</p>
      <p style="font-size: 13px; color: #526A82;">A new patient appointment has been successfully booked through HEALVIA.</p>
      <p style="font-size: 13px; font-weight: 600; margin-bottom: 8px;">Appointment Details:</p>

      <div class="info-box">
        <div class="info-row"><span>Doctor Name:</span><strong>${doctorName}</strong></div>
        <div class="info-row"><span>Patient Name:</span><strong>${patientName}</strong></div>
        <div class="info-row"><span>Patient Email:</span><span>${patientEmail || "Not provided"}</span></div>
        <div class="info-row"><span>Patient Phone:</span><span>${appointment.patient_phone || "Not provided"}</span></div>
        <div class="info-row"><span>Appointment Date:</span><strong>${appointment.date}</strong></div>
        <div class="info-row"><span>Appointment Time:</span><strong>${appointment.time} (IST)</strong></div>
        <div class="info-row"><span>Consultation Type:</span><span>${consultModeLabel}</span></div>
        <div class="info-row"><span>Chief Concern:</span><span>${appointment.symptoms || "General clinical consultation"}</span></div>
        <div class="info-row"><span>Appointment ID:</span><strong>${appointment.id}</strong></div>
        <div class="info-row"><span>Booking Reference:</span><strong style="color: #258FE5;">${refCode}</strong></div>
        <div class="info-row"><span>Booking Status:</span><strong style="color: #059669;">Confirmed</strong></div>
      </div>

      <p style="font-size: 13px; color: #526A82;">Please log in to your HEALVIA Doctor Dashboard to view the appointment details and manage your schedule.</p>

      <div style="text-align: center; margin: 24px 0;">
        <a href="${isOnline ? doctorRoomUrl : `${appUrl}/doctor/dashboard`}" class="btn">
          ${isOnline ? "Open Consultation Video Room &rarr;" : "Open Doctor Dashboard &rarr;"}
        </a>
      </div>

      <p style="font-size: 13px; margin-top: 20px;">
        Thank you for being part of HEALVIA.<br/>
        Regards,<br/>
        <strong>HEALVIA Healthcare Team</strong>
      </p>
    </div>
    <div class="footer">
      HEALVIA Practitioner Portal • Automatic Schedule Coordination
    </div>
  </div>
</body>
</html>`;

  const doctorText = `HEALVIA New Patient Appointment Confirmed

Dear ${doctorSalutation},

A new patient appointment has been successfully booked through HEALVIA.

Appointment Details:
Doctor Name: ${doctorName}
Patient Name: ${patientName}
Patient Email: ${patientEmail || "Not provided"}
Patient Phone: ${appointment.patient_phone || "Not provided"}
Appointment Date: ${appointment.date}
Appointment Time: ${appointment.time} (IST)
Consultation Type: ${consultModeLabel}
Chief Concern: ${appointment.symptoms || "General clinical consultation"}
Appointment ID: ${appointment.id}
Booking Reference: ${refCode}
Booking Status: Confirmed

Please log in to your HEALVIA Doctor Dashboard to view the appointment details and manage your schedule.
Portal: ${isOnline ? doctorRoomUrl : `${appUrl}/doctor/dashboard`}

Thank you for being part of HEALVIA.

Regards,
HEALVIA Healthcare Team`;

  // Dispatch both notifications independently with distinct idempotency keys
  let patientResult: EmailDispatchResult;
  let doctorResult: EmailDispatchResult;

  try {
    patientResult = await sendNotificationEmail({
      appointmentId: appointment.id,
      recipientEmail: patientEmail,
      recipientRole: "patient",
      recipientName: patientName,
      subject: patientSubject,
      htmlContent: patientHtml,
      textContent: patientText,
      idempotencyKey: `appointment-confirmation-patient-${appointment.id}`
    });
  } catch (err: any) {
    console.error(`[emailService] Patient email dispatch error: ${err.message}`);
    patientResult = {
      recipient_role: "patient",
      recipient_email: patientEmail,
      success: false,
      status: "failed",
      error: err.message
    };
  }

  try {
    doctorResult = await sendNotificationEmail({
      appointmentId: appointment.id,
      recipientEmail: doctorEmail,
      recipientRole: "doctor",
      recipientName: doctorName,
      subject: doctorSubject,
      htmlContent: doctorHtml,
      textContent: doctorText,
      idempotencyKey: `appointment-notification-doctor-${appointment.id}`
    });
  } catch (err: any) {
    console.error(`[emailService] Doctor email dispatch error: ${err.message}`);
    doctorResult = {
      recipient_role: "doctor",
      recipient_email: doctorEmail,
      success: false,
      status: "failed",
      error: err.message
    };
  }

  return { patient: patientResult, doctor: doctorResult };
}

export interface DoctorRegistrationPayload {
  doctorId?: string;
  doctorName: string;
  doctorEmail: string;
  doctorPhone?: string;
  specialty?: string;
  qualification?: string;
  registrationNumber?: string;
  council?: string;
  experienceYears?: number | string;
  hospital?: string;
  clinicDetails?: string;
  applicationReference?: string;
  submittedAt?: string;
  status?: string;
}

/**
 * Dispatches an automated administrative alert to ADMIN_NOTIFICATION_EMAIL (adminhealthcare4@gmail.com)
 * whenever a genuine new doctor registers and is successfully persisted in the database.
 */
export async function sendDoctorRegistrationNotification(
  payload: DoctorRegistrationPayload
): Promise<EmailDispatchResult> {
  const adminEmail =
    process.env.ADMIN_NOTIFICATION_EMAIL ||
    "adminhealthcare4@gmail.com";

  const appUrl = getCanonicalAppUrl();
  const refId = payload.applicationReference || payload.doctorId || `DOC-${Date.now()}`;

  // Exact subject as specified by requirements
  const subject = "New Doctor Registration – Healvia Healthcare Platform";

  const submissionTime = payload.submittedAt
    ? new Date(payload.submittedAt).toLocaleString("en-US", { timeZone: "Asia/Kolkata" })
    : new Date().toLocaleString("en-US", { timeZone: "Asia/Kolkata" });

  const statusLabel = payload.status === "approved"
    ? "Approved Practitioner"
    : "Pending Administrative Review & Credential Verification";

  const cleanDoctorName = (payload.doctorName || "Medical Practitioner").replace(/^Dr\.\s*/i, "");
  const phoneDisplay = payload.doctorPhone && payload.doctorPhone.trim() ? payload.doctorPhone.trim() : "Not provided";
  const expDisplay = payload.experienceYears ? `${payload.experienceYears} Years` : "Not specified";
  const hospitalDisplay = payload.hospital
    ? `${payload.hospital}${payload.clinicDetails ? ` • ${payload.clinicDetails}` : ""}`
    : (payload.clinicDetails || "Private Practice / Clinical Facility");

  const htmlContent = `<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>${subject}</title>
  <style>
    body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; background-color: #f1f5f9; color: #1e293b; margin: 0; padding: 24px; -webkit-font-smoothing: antialiased; }
    .card { max-width: 640px; margin: 0 auto; background: #ffffff; border-radius: 16px; overflow: hidden; border: 1px solid #cbd5e1; box-shadow: 0 10px 25px -5px rgba(15, 23, 42, 0.08); }
    .header { background: linear-gradient(135deg, #0E2742 0%, #163B63 55%, #0284c7 100%); color: #ffffff; padding: 32px 28px; text-align: left; }
    .tag { display: inline-block; background: rgba(32, 184, 173, 0.25); border: 1px solid rgba(32, 184, 173, 0.6); color: #20B8AD; font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.08em; padding: 4px 12px; border-radius: 9999px; margin-bottom: 12px; }
    .header h1 { margin: 0 0 8px 0; font-size: 24px; font-weight: 700; color: #ffffff; line-height: 1.3; }
    .header p { margin: 0; opacity: 0.9; font-size: 14px; line-height: 1.5; color: #cbd5e1; }
    .body { padding: 28px; }
    .doctor-badge { background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 12px; padding: 16px 20px; margin-bottom: 24px; }
    .doctor-name { font-size: 19px; font-weight: 700; color: #0f172a; margin: 0 0 4px 0; }
    .doctor-sub { font-size: 13px; color: #64748b; margin: 0 0 10px 0; }
    .status-pill { display: inline-block; background: #fef3c7; color: #92400e; border: 1px solid #fde68a; font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; padding: 4px 10px; border-radius: 9999px; }
    .section-title { font-size: 12px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.06em; color: #64748b; margin-bottom: 12px; border-bottom: 1px solid #f1f5f9; padding-bottom: 6px; }
    .info-table { width: 100%; border-collapse: collapse; margin-bottom: 24px; }
    .info-table td { padding: 11px 12px; font-size: 13.5px; border-bottom: 1px solid #f1f5f9; vertical-align: top; }
    .info-table td.label { font-weight: 600; color: #475569; width: 36%; background: #fafbfc; }
    .info-table td.val { color: #0f172a; font-weight: 500; }
    .cta-container { text-align: center; margin: 32px 0 12px 0; }
    .btn { display: inline-block; background: #258FE5; color: #ffffff !important; font-weight: 600; padding: 14px 32px; border-radius: 10px; text-decoration: none; font-size: 14px; box-shadow: 0 4px 12px rgba(37, 143, 229, 0.25); }
    .footer { background: #f8fafc; border-top: 1px solid #e2e8f0; padding: 20px 28px; text-align: center; font-size: 12px; color: #94a3b8; line-height: 1.6; }
  </style>
</head>
<body>
  <div class="card">
    <div class="header">
      <div style="margin-bottom: 12px;">
        <img src="${appUrl}/images/healvia-logo.png" width="44" height="44" alt="HEALVIA" style="border-radius: 50%; vertical-align: middle; background: #ffffff; padding: 2px;" />
      </div>
      <span class="tag">Clinical Governance & Compliance</span>
      <h1>New Doctor Registration</h1>
      <p>A licensed healthcare practitioner has registered and submitted credentials for administrative verification in HEALVIA.</p>
    </div>
    <div class="body">
      <div class="doctor-badge">
        <div class="doctor-name">Dr. ${cleanDoctorName}</div>
        <div class="doctor-sub">${payload.specialty || "Medical Practitioner"} &bull; ${payload.qualification || "MBBS"}</div>
        <span class="status-pill">${statusLabel}</span>
      </div>

      <div class="section-title">Practitioner Profile & Credentials</div>
      <table class="info-table">
        <tr><td class="label">Doctor's Full Name</td><td class="val"><strong>Dr. ${cleanDoctorName}</strong></td></tr>
        <tr><td class="label">Email Address</td><td class="val"><a href="mailto:${payload.doctorEmail}" style="color: #258FE5; text-decoration: none; font-weight: 600;">${payload.doctorEmail}</a></td></tr>
        <tr><td class="label">Phone Number</td><td class="val">${phoneDisplay}</td></tr>
        <tr><td class="label">Medical Specialization</td><td class="val"><strong>${payload.specialty || "General Medicine"}</strong></td></tr>
        <tr><td class="label">Qualifications</td><td class="val">${payload.qualification || "MBBS"}</td></tr>
        <tr><td class="label">Years of Experience</td><td class="val">${expDisplay}</td></tr>
        <tr><td class="label">Hospital / Clinic Details</td><td class="val">${hospitalDisplay}</td></tr>
        ${payload.registrationNumber ? `<tr><td class="label">Registration / Council</td><td class="val">${payload.registrationNumber}${payload.council ? ` (${payload.council})` : ""}</td></tr>` : ""}
        <tr><td class="label">Registration Date & Time</td><td class="val">${submissionTime} (IST)</td></tr>
        <tr><td class="label">Account Status</td><td class="val"><strong style="color: #d97706;">${statusLabel}</strong></td></tr>
        <tr><td class="label">Application Reference</td><td class="val"><code style="background: #f1f5f9; padding: 3px 8px; border-radius: 4px; font-family: monospace; font-size: 12px; color: #163B63;">${refId}</code></td></tr>
      </table>

      <div class="cta-container">
        <a href="${appUrl}/admin/dashboard" class="btn">
          Review Application in Admin Portal &rarr;
        </a>
      </div>
    </div>
    <div class="footer">
      Healvia Healthcare Platform &bull; Automated Clinical Credentialing Engine<br>
      Independent audit of physician council credentials, state registries, degree authenticity, and practice licenses.
    </div>
  </div>
</body>
</html>`;

  const textContent = `
New Doctor Registration – Healvia Healthcare Platform
======================================================

A licensed healthcare practitioner has registered and submitted credentials for administrative verification.

Practitioner Details:
- Doctor's Full Name: Dr. ${cleanDoctorName}
- Email Address: ${payload.doctorEmail}
- Phone Number: ${phoneDisplay}
- Medical Specialization: ${payload.specialty || "General Medicine"}
- Qualifications: ${payload.qualification || "MBBS"}
- Years of Experience: ${expDisplay}
- Hospital/Clinic Details: ${hospitalDisplay}
- Medical Registration No: ${payload.registrationNumber || "Pending Council Verification"}
- Medical Council: ${payload.council || "State Medical Council"}
- Registration Date & Time: ${submissionTime} (IST)
- Account/Application Status: ${statusLabel}
- Application Reference: ${refId}

Review and verify the practitioner's credentials in the administrator dashboard:
${appUrl}/admin/dashboard
`;

  return sendNotificationEmail({
    appointmentId: `reg-${refId}`,
    recipientEmail: adminEmail,
    recipientRole: "admin",
    recipientName: "System Administrator",
    subject,
    htmlContent,
    textContent,
    idempotencyKey: `doc-reg-alert-${refId}`
  });
}

/**
 * Sends a live integration test email via the actual Gmail API
 * using current OAuth 2.0 credentials and logs the delivery result.
 */
export async function sendAdminTestEmail(
  recipientEmail: string = "adminhealthcare4@gmail.com"
): Promise<EmailDispatchResult> {
  const appUrl = getCanonicalAppUrl();
  const targetEmail = recipientEmail.trim() || "adminhealthcare4@gmail.com";
  const timestamp = new Date().toLocaleString("en-US", { timeZone: "Asia/Kolkata" });
  const testBatchId = `test-${Date.now().toString(36).toUpperCase()}`;
  const subject = `[Healvia Verification] Live Gmail OAuth 2.0 API Test (${timestamp} IST)`;

  const htmlContent = `<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>Healvia Gmail API Test</title>
  <style>
    body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; background: #f0fdf4; color: #1e293b; margin: 0; padding: 24px; }
    .card { max-width: 600px; margin: 0 auto; background: #ffffff; border-radius: 16px; overflow: hidden; border: 1px solid #bbf7d0; box-shadow: 0 10px 25px -5px rgba(22, 163, 74, 0.1); }
    .header { background: linear-gradient(135deg, #16a34a, #0f766e); color: white; padding: 28px 24px; text-align: left; }
    .header h1 { margin: 0 0 6px 0; font-size: 22px; font-weight: 700; }
    .badge { display: inline-block; background: rgba(255,255,255,0.25); color: #fff; font-size: 12px; font-weight: 600; padding: 4px 12px; border-radius: 9999px; }
    .content { padding: 28px 24px; }
    .status-box { background: #f0fdf4; border: 1px solid #86efac; border-radius: 10px; padding: 16px; margin: 16px 0; color: #166534; font-size: 14px; }
    .info-table { width: 100%; border-collapse: collapse; margin: 20px 0; }
    .info-table td { padding: 10px 12px; font-size: 14px; border-bottom: 1px solid #f1f5f9; }
    .info-table td.label { font-weight: 600; color: #64748b; width: 38%; }
    .info-table td.val { color: #0f172a; font-weight: 500; }
    .footer { background: #f8fafc; border-top: 1px solid #e2e8f0; padding: 16px 24px; text-align: center; font-size: 12px; color: #94a3b8; }
  </style>
</head>
<body>
  <div class="card">
    <div class="header">
      <div style="margin-bottom: 10px;">
        <img src="${appUrl}/images/healvia-logo.png" width="40" height="40" alt="HEALVIA" style="border-radius: 50%; vertical-align: middle; background: #ffffff; padding: 2px;" />
      </div>
      <span class="badge">&check; Live OAuth 2.0 Dispatch</span>
      <h1>Gmail API Integration Active</h1>
      <p style="margin: 6px 0 0; opacity: 0.9; font-size: 14px;">Automated test transmission from Healvia Healthcare Platform.</p>
    </div>
    <div class="content">
      <div class="status-box">
        &check; <strong>Live Delivery Verified:</strong> This message was transmitted directly through Google's REST API using your authorized OAuth 2.0 credentials.
      </div>
      <table class="info-table">
        <tr><td class="label">Recipient Address</td><td class="val"><strong>${targetEmail}</strong></td></tr>
        <tr><td class="label">Test Batch ID</td><td class="val"><code>${testBatchId}</code></td></tr>
        <tr><td class="label">Authentication Provider</td><td class="val">Google Cloud OAuth 2.0 (Gmail API)</td></tr>
        <tr><td class="label">OAuth Scope</td><td class="val"><code>https://www.googleapis.com/auth/gmail.send</code></td></tr>
        <tr><td class="label">Dispatched At</td><td class="val">${timestamp} (IST)</td></tr>
        <tr><td class="label">Delivery Mode</td><td class="val"><strong style="color: #16a34a;">Real Gmail REST API (No Simulation)</strong></td></tr>
      </table>
    </div>
    <div class="footer">
      Healvia Healthcare Platform • Clinical Governance & Communications System
    </div>
  </div>
</body>
</html>`;

  const textContent = `
Healvia Healthcare Platform - Gmail API Live Test
=================================================
This test email confirms that your Gmail OAuth 2.0 integration is active and operating correctly.

- Recipient: ${targetEmail}
- Test Batch ID: ${testBatchId}
- Provider: Google Cloud OAuth 2.0 (Gmail API)
- Dispatched At: ${timestamp} (IST)
- Mode: Real Gmail REST API (No simulated delivery)
`;

  return sendNotificationEmail({
    appointmentId: testBatchId,
    recipientEmail: targetEmail,
    recipientRole: "admin",
    recipientName: "System Administrator",
    subject,
    htmlContent,
    textContent,
    idempotencyKey: `test-email-${testBatchId}`
  });
}

export interface DoctorApprovalPayload {
  applicationId: string;
  doctorName: string;
  doctorEmail: string;
  applicationReference: string;
  specialty?: string;
  decisionId?: string;
  approvedAt?: string;
}

/**
 * Dispatches an automated approval notification to the approved doctor's registered email address.
 * Triggered strictly after database status confirms 'approved'.
 */
export async function sendDoctorApprovalNotification(
  payload: DoctorApprovalPayload
): Promise<EmailDispatchResult> {
  const appUrl = getCanonicalAppUrl();
  const cleanDoctorName = (payload.doctorName || "Doctor").replace(/^Dr\.\s*/i, "");
  const subject = "Congratulations! Your Doctor Registration Has Been Approved – Healvia";
  const approvalDate = payload.approvedAt
    ? new Date(payload.approvedAt).toLocaleString("en-US", { timeZone: "Asia/Kolkata" })
    : new Date().toLocaleString("en-US", { timeZone: "Asia/Kolkata" });
  const decisionKey = payload.decisionId || "approved";

  const htmlContent = `<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>${subject}</title>
  <style>
    body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; background-color: #f1f5f9; color: #1e293b; margin: 0; padding: 24px; -webkit-font-smoothing: antialiased; }
    .card { max-width: 640px; margin: 0 auto; background: #ffffff; border-radius: 16px; overflow: hidden; border: 1px solid #cbd5e1; box-shadow: 0 10px 25px -5px rgba(15, 23, 42, 0.08); }
    .header { background: linear-gradient(135deg, #065f46 0%, #0f766e 50%, #0284c7 100%); color: #ffffff; padding: 32px 28px; text-align: left; }
    .tag { display: inline-block; background: rgba(255, 255, 255, 0.2); border: 1px solid rgba(255, 255, 255, 0.4); color: #ffffff; font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.08em; padding: 4px 12px; border-radius: 9999px; margin-bottom: 12px; }
    .header h1 { margin: 0 0 8px 0; font-size: 24px; font-weight: 700; color: #ffffff; line-height: 1.3; }
    .header p { margin: 0; opacity: 0.95; font-size: 14px; line-height: 1.5; color: #e2e8f0; }
    .body { padding: 28px; }
    .congrats-banner { background: #f0fdf4; border: 1px solid #86efac; border-radius: 12px; padding: 18px 20px; margin-bottom: 24px; }
    .congrats-title { font-size: 17px; font-weight: 700; color: #166534; margin: 0 0 4px 0; }
    .congrats-text { font-size: 13.5px; color: #15803d; line-height: 1.5; margin: 0; }
    .section-title { font-size: 12px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.06em; color: #64748b; margin-bottom: 12px; border-bottom: 1px solid #f1f5f9; padding-bottom: 6px; }
    .info-table { width: 100%; border-collapse: collapse; margin-bottom: 24px; }
    .info-table td { padding: 11px 12px; font-size: 13.5px; border-bottom: 1px solid #f1f5f9; vertical-align: top; }
    .info-table td.label { font-weight: 600; color: #475569; width: 36%; background: #fafbfc; }
    .info-table td.val { color: #0f172a; font-weight: 500; }
    .steps-box { background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 12px; padding: 20px; margin-bottom: 24px; }
    .step-item { display: flex; align-items: flex-start; gap: 12px; margin-bottom: 12px; }
    .step-num { width: 22px; height: 22px; border-radius: 50%; background: #258FE5; color: white; display: inline-flex; align-items: center; justify-content: center; font-size: 11px; font-weight: 700; shrink-0; }
    .step-desc { font-size: 13px; color: #334155; line-height: 1.4; }
    .cta-container { text-align: center; margin: 28px 0 12px 0; }
    .btn { display: inline-block; background: #059669; color: #ffffff !important; font-weight: 600; padding: 14px 34px; border-radius: 10px; text-decoration: none; font-size: 14px; box-shadow: 0 4px 14px rgba(5, 150, 105, 0.3); }
    .footer { background: #f8fafc; border-top: 1px solid #e2e8f0; padding: 20px 28px; text-align: center; font-size: 12px; color: #94a3b8; line-height: 1.6; }
  </style>
</head>
<body>
  <div class="card">
    <div class="header">
      <div style="margin-bottom: 12px;">
        <img src="${appUrl}/images/healvia-logo.png" width="44" height="44" alt="HEALVIA" style="border-radius: 50%; vertical-align: middle; background: #ffffff; padding: 2px;" />
      </div>
      <span class="tag">&check; Accreditation Verified</span>
      <h1>Credential Verification Approved</h1>
      <p>Congratulations, Dr. ${cleanDoctorName}! Your clinical accreditation has been verified and your practitioner account is fully active.</p>
    </div>
    <div class="body">
      <div class="congrats-banner">
        <div class="congrats-title">Welcome to the Healvia Practitioner Network!</div>
        <p class="congrats-text">Our administrative audit committee has reviewed and officially approved your medical council registration and practicing qualifications.</p>
      </div>

      <div class="section-title">Approved Practitioner Information</div>
      <table class="info-table">
        <tr><td class="label">Physician Name</td><td class="val"><strong>Dr. ${cleanDoctorName}</strong></td></tr>
        <tr><td class="label">Registered Email</td><td class="val"><strong>${payload.doctorEmail}</strong></td></tr>
        <tr><td class="label">Specialization</td><td class="val">${payload.specialty || "Specialist Physician"}</td></tr>
        <tr><td class="label">Reference ID</td><td class="val"><code style="background: #f1f5f9; padding: 3px 8px; border-radius: 4px; font-family: monospace; font-size: 12px; color: #163B63;">${payload.applicationReference}</code></td></tr>
        <tr><td class="label">Approval Date</td><td class="val">${approvalDate} (IST)</td></tr>
        <tr><td class="label">Verification Status</td><td class="val"><strong style="color: #059669;">APPROVED &bull; Active in Directory</strong></td></tr>
      </table>

      <div class="section-title">Available Next Steps in Healvia</div>
      <div class="steps-box">
        <div class="step-item">
          <div class="step-num">1</div>
          <div class="step-desc"><strong>Sign In:</strong> Log into the doctor workspace using your registered email and password.</div>
        </div>
        <div class="step-item">
          <div class="step-num">2</div>
          <div class="step-desc"><strong>Availability Management:</strong> Access your doctor dashboard to configure your working days, consultation duration, and start/end hours.</div>
        </div>
        <div class="step-item">
          <div class="step-num">3</div>
          <div class="step-desc"><strong>Accept Consultations:</strong> Begin conducting online video consultations and receiving appointment bookings directly from patients.</div>
        </div>
      </div>

      <div class="cta-container">
        <a href="${appUrl}/login?role=doctor" class="btn">
          Sign In to Doctor Dashboard &rarr;
        </a>
      </div>
    </div>
    <div class="footer">
      Healvia Healthcare Platform &bull; Clinical Governance & Practitioner Portal<br>
      Automated credential approval confirmation. For assistance, reach out to sankeerthanakoleti@gmail.com (Phone: 9182932559).
    </div>
  </div>
</body>
</html>`;

  const textContent = `
Congratulations! Your Doctor Registration Has Been Approved – Healvia
=====================================================================

Dear Dr. ${cleanDoctorName},

Congratulations! Your medical credential verification has been approved by the administrative committee. Your practitioner account is now active in the Healvia healthcare platform.

Approved Account Summary:
- Physician: Dr. ${cleanDoctorName}
- Registered Email: ${payload.doctorEmail}
- Specialty: ${payload.specialty || "Specialist"}
- Registration Reference: ${payload.applicationReference}
- Approval Date: ${approvalDate} (IST)
- Status: APPROVED (Active)

Next Steps:
1. Log in to the Doctor Workspace: ${appUrl}/login?role=doctor
2. Open your Doctor Dashboard to configure your working schedule and slot duration in Availability Management.
3. Accept patient appointments and conduct secure telemedicine consultations.

Access Doctor Portal:
${appUrl}/login?role=doctor
`;

  return sendNotificationEmail({
    appointmentId: `decision-${payload.applicationId}`,
    recipientEmail: payload.doctorEmail,
    recipientRole: "doctor",
    recipientName: `Dr. ${cleanDoctorName}`,
    subject,
    htmlContent,
    textContent,
    idempotencyKey: `doc-decision-${payload.applicationId}-approve-${decisionKey}`
  });
}

export interface DoctorRejectionPayload {
  applicationId: string;
  doctorName: string;
  doctorEmail: string;
  applicationReference: string;
  rejectionReason: string;
  specialty?: string;
  decisionId?: string;
  rejectedAt?: string;
}

/**
 * Dispatches an automated rejection notification to the doctor's registered email address.
 * Triggered strictly after database status confirms 'rejected'.
 */
export async function sendDoctorRejectionNotification(
  payload: DoctorRejectionPayload
): Promise<EmailDispatchResult> {
  const appUrl = getCanonicalAppUrl();
  const cleanDoctorName = (payload.doctorName || "Doctor").replace(/^Dr\.\s*/i, "");
  const subject = "Update Regarding Your Doctor Registration – Healvia";
  const decisionDate = payload.rejectedAt
    ? new Date(payload.rejectedAt).toLocaleString("en-US", { timeZone: "Asia/Kolkata" })
    : new Date().toLocaleString("en-US", { timeZone: "Asia/Kolkata" });
  const decisionKey = payload.decisionId || "rejected";

  const htmlContent = `<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>${subject}</title>
  <style>
    body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; background-color: #f1f5f9; color: #1e293b; margin: 0; padding: 24px; -webkit-font-smoothing: antialiased; }
    .card { max-width: 640px; margin: 0 auto; background: #ffffff; border-radius: 16px; overflow: hidden; border: 1px solid #cbd5e1; box-shadow: 0 10px 25px -5px rgba(15, 23, 42, 0.08); }
    .header { background: linear-gradient(135deg, #1e293b 0%, #334155 50%, #475569 100%); color: #ffffff; padding: 32px 28px; text-align: left; }
    .tag { display: inline-block; background: rgba(239, 68, 68, 0.2); border: 1px solid rgba(239, 68, 68, 0.5); color: #fca5a5; font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.08em; padding: 4px 12px; border-radius: 9999px; margin-bottom: 12px; }
    .header h1 { margin: 0 0 8px 0; font-size: 24px; font-weight: 700; color: #ffffff; line-height: 1.3; }
    .header p { margin: 0; opacity: 0.9; font-size: 14px; line-height: 1.5; color: #cbd5e1; }
    .body { padding: 28px; }
    .rejection-box { background: #fef2f2; border: 1px solid #fecaca; border-radius: 12px; padding: 18px 20px; margin-bottom: 24px; }
    .rejection-title { font-size: 14px; font-weight: 700; color: #991b1b; margin: 0 0 6px 0; text-transform: uppercase; letter-spacing: 0.05em; }
    .rejection-reason { font-size: 14px; color: #b91c1c; font-weight: 500; line-height: 1.5; margin: 0; background: #ffffff; padding: 12px 14px; border-radius: 8px; border: 1px solid #fee2e2; }
    .section-title { font-size: 12px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.06em; color: #64748b; margin-bottom: 12px; border-bottom: 1px solid #f1f5f9; padding-bottom: 6px; }
    .info-table { width: 100%; border-collapse: collapse; margin-bottom: 24px; }
    .info-table td { padding: 11px 12px; font-size: 13.5px; border-bottom: 1px solid #f1f5f9; vertical-align: top; }
    .info-table td.label { font-weight: 600; color: #475569; width: 36%; background: #fafbfc; }
    .info-table td.val { color: #0f172a; font-weight: 500; }
    .guidance-box { background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 12px; padding: 18px 20px; margin-bottom: 24px; font-size: 13px; color: #334155; line-height: 1.6; }
    .cta-container { text-align: center; margin: 28px 0 12px 0; }
    .btn { display: inline-block; background: #258FE5; color: #ffffff !important; font-weight: 600; padding: 14px 34px; border-radius: 10px; text-decoration: none; font-size: 14px; box-shadow: 0 4px 14px rgba(37, 143, 229, 0.25); }
    .footer { background: #f8fafc; border-top: 1px solid #e2e8f0; padding: 20px 28px; text-align: center; font-size: 12px; color: #94a3b8; line-height: 1.6; }
  </style>
</head>
<body>
  <div class="card">
    <div class="header">
      <div style="margin-bottom: 12px;">
        <img src="${appUrl}/images/healvia-logo.png" width="44" height="44" alt="HEALVIA" style="border-radius: 50%; vertical-align: middle; background: #ffffff; padding: 2px;" />
      </div>
      <span class="tag">Application Status Notice</span>
      <h1>Credential Verification Update</h1>
      <p>Official notification regarding your practitioner registration with Healvia Healthcare Platform.</p>
    </div>
    <div class="body">
      <p style="font-size: 15px; color: #1e293b; line-height: 1.6; margin-top: 0;">
        Dear <strong>Dr. ${cleanDoctorName}</strong>,
      </p>
      <p style="font-size: 13.5px; color: #475569; line-height: 1.6;">
        Thank you for your interest in joining the Healvia clinical network. Following our regulatory credentialing review, we regret to inform you that your registration application could not be approved at this time.
      </p>

      <div class="rejection-box">
        <div class="rejection-title">Reason for Decision:</div>
        <div class="rejection-reason">${payload.rejectionReason}</div>
      </div>

      <div class="section-title">Application Record</div>
      <table class="info-table">
        <tr><td class="label">Physician Name</td><td class="val">Dr. ${cleanDoctorName}</td></tr>
        <tr><td class="label">Registered Email</td><td class="val"><strong>${payload.doctorEmail}</strong></td></tr>
        <tr><td class="label">Specialization</td><td class="val">${payload.specialty || "Specialist"}</td></tr>
        <tr><td class="label">Reference ID</td><td class="val"><code style="background: #f1f5f9; padding: 3px 8px; border-radius: 4px; font-family: monospace; font-size: 12px; color: #163B63;">${payload.applicationReference}</code></td></tr>
        <tr><td class="label">Decision Date</td><td class="val">${decisionDate} (IST)</td></tr>
        <tr><td class="label">Status</td><td class="val"><strong style="color: #dc2626;">Not Approved</strong></td></tr>
      </table>

      <div class="section-title">Next Steps & Reapplication</div>
      <div class="guidance-box">
        Please review the reason stated above. If the rejection was due to missing, expired, or unreadable documentation, you are encouraged to update your documents or reapply with verified credentials. For clarification or dispute resolution, our administrative compliance team is available at <a href="mailto:sankeerthanakoleti@gmail.com" style="color: #258FE5; font-weight: 600;">sankeerthanakoleti@gmail.com</a> (Phone: 9182932559).
      </div>

      <div class="cta-container">
        <a href="${appUrl}/login?role=doctor" class="btn">
          Visit Practitioner Portal &rarr;
        </a>
      </div>
    </div>
    <div class="footer">
      Healvia Healthcare Platform &bull; Clinical Governance & Compliance<br>
      Statutory review record. If you have questions regarding council guidelines, contact sankeerthanakoleti@gmail.com (Phone: 9182932559).
    </div>
  </div>
</body>
</html>`;

  const textContent = `
Update Regarding Your Doctor Registration – Healvia
===================================================

Dear Dr. ${cleanDoctorName},

Thank you for your application to join the Healvia clinical network. Following administrative review, we regret to inform you that your registration could not be approved at this time.

Decision Details:
- Physician: Dr. ${cleanDoctorName}
- Registered Email: ${payload.doctorEmail}
- Application Reference: ${payload.applicationReference}
- Decision Date: ${decisionDate} (IST)
- Status: Not Approved

Reason for Rejection:
${payload.rejectionReason}

Guidance:
Please review the reason specified above. You may address the highlighted issue and reapply with corrected documentation, or reach out to our compliance team at sankeerthanakoleti@gmail.com (Phone: 9182932559).

Practitioner Portal:
${appUrl}/login?role=doctor
`;

  return sendNotificationEmail({
    appointmentId: `decision-${payload.applicationId}`,
    recipientEmail: payload.doctorEmail,
    recipientRole: "doctor",
    recipientName: `Dr. ${cleanDoctorName}`,
    subject,
    htmlContent,
    textContent,
    idempotencyKey: `doc-decision-${payload.applicationId}-reject-${decisionKey}`
  });
}

export interface PasswordResetOtpPayload {
  email: string;
  recipientName?: string;
  role?: string;
  otp: string;
  expiresInMinutes?: number;
}

/**
 * Sends a cryptographically secure 6-digit OTP verification email for password recovery
 * via Google Cloud Gmail OAuth 2.0 API.
 */
export async function sendPasswordResetOtpEmail(
  payload: PasswordResetOtpPayload
): Promise<EmailDispatchResult> {
  const appUrl = getCanonicalAppUrl();
  const roleLabel = (payload.role || "account").toLowerCase();
  const capitalizedRole = roleLabel.charAt(0).toUpperCase() + roleLabel.slice(1);
  const cleanName = payload.recipientName || (payload.role === "doctor" ? "Doctor" : "Valued Member");
  const expiresMin = payload.expiresInMinutes || 10;
  const subject = "Password Reset Verification Code – Healvia";

  const htmlContent = `<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>${subject}</title>
  <style>
    body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; background-color: #EDF5FA; margin: 0; padding: 24px; color: #163B63; }
    .card { max-width: 580px; margin: 0 auto; background: #ffffff; border-radius: 24px; border: 1px solid #D5E4EF; overflow: hidden; box-shadow: 0 4px 20px rgba(18, 61, 104, 0.08); }
    .header { background: linear-gradient(135deg, #123D68 0%, #163B63 100%); color: #ffffff; padding: 32px 28px; text-align: left; }
    .badge { display: inline-block; padding: 4px 12px; background: rgba(32, 184, 173, 0.2); border: 1px solid rgba(32, 184, 173, 0.4); color: #20B8AD; border-radius: 9999px; font-size: 11px; font-weight: 600; text-transform: uppercase; letter-spacing: 1px; }
    .content { padding: 32px 28px; line-height: 1.6; }
    .otp-box { background: #F8FBFE; border: 2px dashed #258FE5; border-radius: 16px; padding: 24px; text-align: center; margin: 24px 0; }
    .otp-code { font-family: 'JetBrains Mono', Courier, monospace; font-size: 36px; font-weight: 800; letter-spacing: 8px; color: #163B63; padding: 8px 0; }
    .footer { padding: 20px 28px; background: #F8FBFE; border-top: 1px solid #DCECF8; font-size: 11px; color: #64748B; text-align: center; }
  </style>
</head>
<body>
  <div class="card">
    <div class="header">
      <div style="margin-bottom: 12px;">
        <img src="${appUrl}/images/healvia-logo.png" width="44" height="44" alt="HEALVIA" style="border-radius: 50%; vertical-align: middle; background: #ffffff; padding: 2px;" />
      </div>
      <span class="badge">Security & Authentication</span>
      <h1 style="margin: 12px 0 4px 0; font-size: 24px; font-weight: 500;">Password Reset Request</h1>
      <p style="margin: 0; font-size: 13px; opacity: 0.85;">Verification code for your Healvia ${capitalizedRole} Account</p>
    </div>
    <div class="content">
      <p style="font-size: 15px; margin-top: 0;">Dear <strong>${cleanName}</strong>,</p>
      <p style="font-size: 13.5px; color: #526A82;">
        We received a request to reset the password for your Healvia <strong>${capitalizedRole}</strong> account associated with <strong>${payload.email}</strong>.
      </p>

      <div class="otp-box">
        <div style="font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 1.5px; color: #526A82; margin-bottom: 6px;">
          Your 6-Digit Verification Code
        </div>
        <div class="otp-code">${payload.otp}</div>
        <div style="font-size: 11px; color: #94A3B8; margin-top: 6px;">
          Valid for ${expiresMin} minutes • Do not share this code with anyone
        </div>
      </div>

      <p style="font-size: 13px; color: #526A82;">
        Enter this verification code in the Healvia password recovery portal to choose a new password.
      </p>

      <div style="background: #F1F7FC; border-radius: 12px; padding: 14px 16px; margin-top: 20px; font-size: 12px; color: #475569;">
        <strong>Security Notice:</strong> If you did not request a password reset, you can safely ignore this email. Your password will remain unchanged and your account is secure.
      </div>

      <p style="font-size: 12px; color: #64748B; margin-top: 24px;">
        For assistance, contact Healvia support at <a href="mailto:sankeerthanakoleti@gmail.com" style="color: #258FE5; font-weight: 600; text-decoration: none;">sankeerthanakoleti@gmail.com</a> (Phone: 9182932559).
      </p>
    </div>
    <div class="footer">
      Healvia Healthcare Ecosystem &bull; Account Security &bull; Confidential & Encrypted
    </div>
  </div>
</body>
</html>`;

  const textContent = `
Password Reset Verification Code – Healvia
==========================================

Dear ${cleanName},

We received a request to reset the password for your Healvia ${capitalizedRole} account (${payload.email}).

Your 6-Digit Verification Code:
${payload.otp}

This code is valid for ${expiresMin} minutes.

Security Notice: If you did not request this verification code, please disregard this message. Your account remains completely secure.

Healvia Healthcare Platform
Support: sankeerthanakoleti@gmail.com | Phone: 9182932559
`;

  return sendNotificationEmail({
    appointmentId: `reset-otp-${Date.now()}`,
    recipientEmail: payload.email,
    recipientRole: (payload.role as any) || "patient",
    recipientName: cleanName,
    subject,
    htmlContent,
    textContent,
    idempotencyKey: `pwd-reset-otp-${payload.email}-${Date.now().toString(36)}`
  });
}

export interface PaymentReceiptPayload {
  paymentId: string;
  orderId: string;
  orderReference: string;
  cfOrderId?: string;
  cfPaymentId?: string;
  amount: number;
  consultationAmount?: number;
  platformFee?: number;
  currency?: string;
  paymentDate?: string;
  patientName: string;
  patientEmail: string;
  doctorName: string;
  appointmentReference?: string;
  appointmentId?: string;
}

/**
 * EVENT: PAYMENT_SUCCESS -> Patient ONLY payment acknowledgement & receipt.
 * Never dispatched to doctors.
 */
export async function sendPaymentReceiptEmail(payload: PaymentReceiptPayload): Promise<EmailDispatchResult> {
  const appUrl = getCanonicalAppUrl();
  const subtotal = payload.consultationAmount ?? Math.max(payload.amount - (payload.platformFee ?? 10), 0);
  const platformFee = payload.platformFee ?? 10;
  const paidAt = payload.paymentDate || new Date().toLocaleString("en-IN", { timeZone: "Asia/Kolkata" });
  const ref = payload.appointmentReference || payload.orderReference;
  const payRef = payload.cfPaymentId || payload.paymentId;

  const subject = "Payment Receipt & Acknowledgement – Healvia";
  const htmlContent = `<!DOCTYPE html>
<html><body style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Arial,sans-serif;background:#EDF5FA;padding:24px;color:#163B63;">
<div style="max-width:600px;margin:0 auto;background:#fff;border-radius:20px;border:1px solid #D5E4EF;overflow:hidden;">
  <div style="background:linear-gradient(135deg,#123D68,#163B63);color:#fff;padding:28px;">
    <span style="display:inline-block;padding:4px 12px;background:rgba(32,184,173,0.2);color:#20B8AD;border-radius:999px;font-size:11px;font-weight:700;text-transform:uppercase;">Payment Receipt</span>
    <h1 style="margin:10px 0 4px;font-size:22px;">Payment Acknowledgement – Healvia</h1>
    <p style="margin:0;font-size:13px;opacity:0.85;">Verified Cashfree Transaction Receipt</p>
  </div>
  <div style="padding:28px;font-size:13.5px;line-height:1.6;">
    <p>Dear <strong>${payload.patientName}</strong>,</p>
    <p>We have received and verified your payment of <strong>INR ${Number(payload.amount).toFixed(2)}</strong>.</p>
    <div style="background:#F8FBFE;border:1px solid #DCECF8;border-radius:14px;padding:16px;margin:18px 0;">
      <div><strong>Patient Name:</strong> ${payload.patientName}</div>
      <div><strong>Doctor:</strong> ${payload.doctorName}</div>
      <div><strong>Consultation Fee:</strong> INR ${Number(subtotal).toFixed(2)}</div>
      <div><strong>Platform Fee:</strong> INR ${Number(platformFee).toFixed(2)}</div>
      <div><strong>Total Paid:</strong> INR ${Number(payload.amount).toFixed(2)} (${payload.currency || "INR"})</div>
      <div><strong>Payment Status:</strong> SUCCESS</div>
      <div><strong>Payment Reference:</strong> ${payRef}</div>
      <div><strong>Order ID:</strong> ${payload.cfOrderId || payload.orderId} (${payload.orderReference})</div>
      <div><strong>Appointment Reference:</strong> ${ref}</div>
      <div><strong>Payment Date:</strong> ${paidAt}</div>
    </div>
    <p><a href="${appUrl}/patient/payments" style="display:inline-block;padding:12px 24px;background:#258FE5;color:#fff;text-decoration:none;border-radius:999px;font-weight:600;">View Payment History &rarr;</a></p>
  </div>
</div></body></html>`;

  const textContent = `Healvia Payment Receipt & Acknowledgement\n\nDear ${payload.patientName},\nPayment verified with Cashfree:\n- Total Paid: INR ${Number(payload.amount).toFixed(2)} (Consultation: INR ${Number(subtotal).toFixed(2)} + Platform Fee: INR ${Number(platformFee).toFixed(2)})\n- Payment Reference: ${payRef}\n- Order ID: ${payload.cfOrderId || payload.orderId} (${payload.orderReference})\n- Payment Date: ${paidAt}\n- Doctor: ${payload.doctorName}\n- Appointment Ref: ${ref}\n- Status: SUCCESS\n`;

  return sendNotificationEmail({
    appointmentId: payload.appointmentId || payload.orderId || payload.paymentId,
    recipientEmail: payload.patientEmail,
    recipientRole: "patient",
    recipientName: payload.patientName,
    subject,
    htmlContent,
    textContent,
    idempotencyKey: `payment-success-patient-${payload.paymentId}`
  });
}
