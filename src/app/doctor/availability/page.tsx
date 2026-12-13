import { redirect } from "next/navigation";

export const dynamic = "force-dynamic";

export default function DoctorAvailabilityRedirectPage() {
  redirect("/doctor/dashboard?tab=calendar");
}
