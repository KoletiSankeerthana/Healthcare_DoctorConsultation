import { NextRequest } from "next/server";
import {
  handleMedicalDocumentsDelete,
  handleMedicalDocumentsGet,
  handleMedicalDocumentsPost
} from "@/lib/medicalDocumentsProxy";

export const dynamic = "force-dynamic";
export const maxDuration = 60;

export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ path: string[] }> }
) {
  const { path } = await params;
  return handleMedicalDocumentsGet(request, path || []);
}

export async function POST(
  request: NextRequest,
  { params }: { params: Promise<{ path: string[] }> }
) {
  const { path } = await params;
  return handleMedicalDocumentsPost(request, path || []);
}

export async function DELETE(
  request: NextRequest,
  { params }: { params: Promise<{ path: string[] }> }
) {
  const { path } = await params;
  return handleMedicalDocumentsDelete(request, path || []);
}
