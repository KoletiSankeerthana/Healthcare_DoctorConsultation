"use client";

import React from "react";
import { Download, ExternalLink, FileText } from "lucide-react";
import { Modal } from "@/components/ui/Modal";
import { Button } from "@/components/ui/Button";
import { SharedAppointmentDocument } from "@/types";

interface ClinicalReportPreviewModalProps {
  doc: SharedAppointmentDocument | null;
  onClose: () => void;
}

export const ClinicalReportPreviewModal: React.FC<ClinicalReportPreviewModalProps> = ({
  doc,
  onClose
}) => {
  if (!doc) return null;

  const mime = (doc.mime_type || "").toLowerCase();
  const isPdf = mime.includes("pdf") || (doc.original_filename || "").toLowerCase().endsWith(".pdf");
  const isImage =
    mime.startsWith("image/") || /\.(png|jpe?g|webp|gif)$/i.test(doc.original_filename || "");

  return (
    <Modal
      isOpen={Boolean(doc)}
      onClose={onClose}
      title={doc.title || doc.original_filename}
      description={`${doc.document_category} • Uploaded ${
        doc.upload_date ? new Date(doc.upload_date).toLocaleDateString("en-IN") : "Recently"
      } • ${doc.file_type}`}
      size="xl"
      className="bg-white"
    >
      <div className="space-y-4 pt-2 text-left text-xs">
        <div className="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-[#D5E4EF]">
          <div className="text-[#526A82]">
            Original File: <strong className="text-[#163B63]">{doc.original_filename}</strong>
          </div>
          <div className="flex items-center gap-2">
            <a href={doc.view_url} target="_blank" rel="noopener noreferrer">
              <Button variant="outline" size="sm" leftIcon={<ExternalLink className="w-3.5 h-3.5" />}>
                Open in New Tab
              </Button>
            </a>
            <a href={doc.download_url} download={doc.original_filename || "medical_report"}>
              <Button variant="primary" size="sm" leftIcon={<Download className="w-3.5 h-3.5" />}>
                Download Report
              </Button>
            </a>
          </div>
        </div>

        {isImage ? (
          <div className="rounded-2xl border border-[#D5E4EF] bg-[#F5F9FC] p-3 flex items-center justify-center max-h-[65vh] overflow-auto">
            {/* Authenticated same-origin stream preserving session cookie */}
            <img
              src={doc.view_url}
              alt={doc.title || doc.original_filename}
              className="max-w-full max-h-[60vh] object-contain rounded-xl"
            />
          </div>
        ) : isPdf ? (
          <div className="rounded-2xl border border-[#D5E4EF] bg-[#F5F9FC] overflow-hidden h-[65vh]">
            <iframe
              src={doc.view_url}
              title={doc.title || "Medical Report Preview"}
              className="w-full h-full border-0"
            />
          </div>
        ) : (
          <div className="p-8 rounded-2xl border border-[#D5E4EF] bg-[#F5F9FC] text-center space-y-3">
            <FileText className="w-10 h-10 text-[#258FE5] mx-auto" />
            <p className="text-sm font-semibold text-[#163B63]">
              Inline preview is unavailable for {doc.file_type} files
            </p>
            <p className="text-xs text-[#526A82]">
              Use &ldquo;Download Report&rdquo; or &ldquo;Open in New Tab&rdquo; above to view this file.
            </p>
          </div>
        )}
      </div>
    </Modal>
  );
};
