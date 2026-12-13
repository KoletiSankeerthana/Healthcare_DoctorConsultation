import { NextRequest } from "next/server";
import {
  handleMedicalDocumentsGet,
  handleMedicalDocumentsPost
} from "@/lib/medicalDocumentsProxy";

export const dynamic = "force-dynamic";
export const maxDuration = 60;

export async function GET(request: NextRequest) {
  return handleMedicalDocumentsGet(request, []);
}

export async function POST(request: NextRequest) {
  return handleMedicalDocumentsPost(request, ["upload"]);
}
