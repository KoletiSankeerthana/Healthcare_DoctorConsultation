export type ConsultationType = 'online' | 'in-person' | 'both';

export interface Doctor {
  id: string;
  name: string;
  title: string;
  avatar: string;
  specialty: string;
  specialtySlug: string;
  qualifications: string[];
  experienceYears: number;
  rating: number;
  reviewCount: number;
  consultationFee: number; // in INR
  consultationTypes: ('online' | 'in-person')[];
  languages: string[];
  clinic: {
    name: string;
    address: string;
    locality?: string;
    district?: string;
    city: string;
    state?: string;
    pincode: string;
    latitude?: number | null;
    longitude?: number | null;
  };
  latitude?: number | null;
  longitude?: number | null;
  distance_km?: number | null;
  distance_label?: string | null;
  available_today?: boolean;
  next_available_slot?: string | null;
  today_hours?: string | null;
  directions_url?: string | null;
  registrationNumber: string;
  about: string;
  expertise: string[];
  availability: {
    nextAvailable: string;
    days: string[];
    slots: string[];
  };
  verified: boolean;
  featured?: boolean;
  is_demo?: boolean;
  isDemo?: boolean;
  demo_label?: string | null;
  demoLabel?: string | null;
  within_search_radius?: boolean;
}

export interface Specialty {
  id: string;
  name: string;
  slug: string;
  description: string;
  iconName: string;
  doctorCount: number;
  commonSymptoms: string[];
}

export interface Appointment {
  id: string;
  doctorId: string;
  doctorName: string;
  doctorSpecialty: string;
  doctorAvatar: string;
  patientName: string;
  patientEmail: string;
  date: string;
  time: string;
  type: 'online' | 'in-person';
  status: 'upcoming' | 'completed' | 'cancelled' | 'in-progress';
  fee: number;
  clinicName?: string;
  meetingLink?: string;
  prescriptionAvailable?: boolean;
}

export interface Prescription {
  id: string;
  appointmentId: string;
  doctorName: string;
  doctorSpecialty: string;
  doctorRegistration: string;
  patientName: string;
  date: string;
  diagnosis: string;
  medications: {
    name: string;
    dosage: string;
    frequency: string;
    duration: string;
    instructions: string;
  }[];
  advice: string[];
  nextFollowUp?: string;
}

export interface MedicalRecord {
  id: string;
  title: string;
  date: string;
  type: 'Lab Report' | 'Prescription' | 'Clinical Notes' | 'Scan & Imaging';
  doctorOrLab: string;
  fileSize: string;
  status: 'Reviewed' | 'Pending Review';
  summary?: string;
}

export interface Testimonial {
  id: string;
  authorName: string;
  role: string;
  location: string;
  rating: number;
  comment: string;
  date: string;
  consultedFor: string;
  avatar: string;
}

export interface AIMessage {
  id: string;
  sender: 'user' | 'assistant';
  content: string;
  timestamp: string;
  category?: 'symptom-check' | 'report-analysis' | 'doctor-recommendation' | 'general';
  suggestedFollowUps?: string[];
  recommendedSpecialties?: string[];
  recommendedDoctors?: string[];
  assessmentDisclaimer?: boolean;
}

export interface SharedAppointmentDocument {
  share_id: string;
  appointment_id: string;
  appointment_reference?: string;
  doctor_id: string;
  doctor_name: string;
  doctor_specialty?: string;
  document_id: string;
  id: string;
  title: string;
  original_filename: string;
  file_type: string;
  mime_type: string;
  file_size_bytes: number;
  document_category: string;
  sub_classification?: string | null;
  issuing_facility?: string | null;
  report_date?: string | null;
  document_status: string;
  has_analysis: boolean;
  analysis_status: string;
  upload_date?: string | null;
  share_status: "pending_confirmation" | "active" | "revoked" | string;
  consent_given: boolean;
  consent_text?: string | null;
  consent_at?: string | null;
  shared_at?: string | null;
  activated_at?: string | null;
  revoked_at?: string | null;
  patient_description?: string | null;
  view_url: string;
  download_url: string;
  extracted_information?: {
    laboratory_results: {
      id: string;
      parameter_name: string;
      result_value: string;
      unit?: string | null;
      reference_range?: string | null;
      flag: string;
    }[];
    abnormal_results: {
      id: string;
      parameter_name: string;
      result_value: string;
      unit?: string | null;
      reference_range?: string | null;
      flag: string;
    }[];
    prescriptions: {
      id: string;
      medication_name: string;
      dosage?: string | null;
      frequency?: string | null;
      duration?: string | null;
      route?: string | null;
    }[];
  };
  ai_analysis_summary?: {
    simple_summary: string;
    important_findings: string[];
    report_observations: { type?: string; observation?: string; text?: string; severity?: string }[];
    what_patient_should_understand?: string | null;
    emergency_warning?: string | null;
    model_used?: string | null;
    created_at?: string | null;
    disclaimer?: string | null;
  } | null;
}
