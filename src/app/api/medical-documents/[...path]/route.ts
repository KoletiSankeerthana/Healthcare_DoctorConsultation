import { NextRequest, NextResponse } from "next/server";
import fs from "fs";
import { callDbBridge } from "@/lib/dbBridge";
import { getAuthenticatedUser } from "@/lib/server-auth";
import { getBackendApiUrl } from "@/lib/backendUrl";

export const dynamic = "force-dynamic";
export const maxDuration = 60;

const BACKEND_URL = getBackendApiUrl();
const IS_REMOTE_BACKEND = !BACKEND_URL.includes("127.0.0.1") && !BACKEND_URL.includes("localhost");

function jsonNoStore(body: any, status: number = 200) {
  return NextResponse.json(body, {
    status,
    headers: { "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0" }
  });
}

function getAuthenticatedPatient(request: NextRequest): { patientId: string; userId: string | null } | null {
  const user = getAuthenticatedUser(request);
  if (!user) return null;
  return {
    patientId: user.patient_id || user.id,
    userId: user.id
  };
}

function appendPatientIdToQuery(request: NextRequest, patientId: string): string {
  const sp = new URLSearchParams(request.nextUrl.searchParams.toString());
  if (!sp.has("patient_id")) {
    sp.set("patient_id", patientId);
  }
  const qs = sp.toString();
  return qs ? `?${qs}` : "";
}

export async function GET(request: NextRequest, { params }: { params: Promise<{ path: string[] }> }) {
  const { path } = await params;
  const subpath = path.join("/");
  const authInfo = getAuthenticatedPatient(request);
  if (!authInfo) {
    return NextResponse.json(
      { error: "Authentication required to access medical documents.", authenticated: false },
      { status: 401 }
    );
  }

  const docId = path[0] || "";
  const queryWithPatient = appendPatientIdToQuery(request, authInfo.patientId);
  const targetUrl = `${BACKEND_URL}/medical-documents${subpath ? `/${subpath}` : ""}${queryWithPatient}`;
  const authHeader = request.headers.get("authorization") || "";
  const cookieHeader = request.headers.get("cookie") || "";

  // 1. Handle binary /download or plain /text directly from FastAPI first, then local disk fallback
  if (subpath.endsWith("/download")) {
    try {
      const res = await fetch(targetUrl, {
        headers: {
          ...(authHeader ? { Authorization: authHeader } : {}),
          ...(cookieHeader ? { Cookie: cookieHeader } : {})
        },
        cache: "no-store",
        signal: AbortSignal.timeout(30000)
      });
      if (res.ok) {
        const buf = await res.arrayBuffer();
        return new NextResponse(buf, {
          status: 200,
          headers: {
            "Content-Type": res.headers.get("content-type") || "application/octet-stream",
            "Content-Disposition": res.headers.get("content-disposition") || "inline"
          }
        });
      }
    } catch {
      // Fall back to local storage bridge
    }

    const downloadInfo = callDbBridge<{ file_path: string; filename: string; mime_type: string; file_size: number }>(
      "download_patient_doc_info",
      [docId, authInfo.patientId]
    );
    if (downloadInfo && downloadInfo.file_path && fs.existsSync(downloadInfo.file_path)) {
      const fileBuffer = fs.readFileSync(downloadInfo.file_path);
      const isInline = request.nextUrl.searchParams.get("inline") === "true" || request.nextUrl.searchParams.get("inline") === "1";
      return new NextResponse(fileBuffer, {
        headers: {
          "Content-Type": downloadInfo.mime_type || "application/pdf",
          "Content-Disposition": isInline
            ? "inline"
            : `attachment; filename="${downloadInfo.filename || "medical_report"}"`,
          "Content-Length": String(downloadInfo.file_size || fileBuffer.length)
        }
      });
    }

    return NextResponse.json({ error: "Original document file not found." }, { status: 404 });
  }

  if (subpath.endsWith("/text")) {
    try {
      const res = await fetch(targetUrl, {
        headers: {
          ...(authHeader ? { Authorization: authHeader } : {}),
          ...(cookieHeader ? { Cookie: cookieHeader } : {})
        },
        cache: "no-store",
        signal: AbortSignal.timeout(15000)
      });
      if (res.ok) {
        const txt = await res.text();
        return new NextResponse(txt, {
          headers: {
            "Content-Type": "text/plain; charset=utf-8",
            "Content-Disposition": res.headers.get("content-disposition") || `attachment; filename=${docId}_extracted.txt`
          }
        });
      }
    } catch {
      // Fallback below
    }

    const dbDoc = callDbBridge<any>("get_patient_doc", [docId, authInfo.patientId]);
    if (dbDoc && dbDoc.id) {
      return new NextResponse(dbDoc.raw_text || "No extracted text available.", {
        headers: {
          "Content-Type": "text/plain; charset=utf-8",
          "Content-Disposition": `attachment; filename=${dbDoc.original_filename || docId}_extracted.txt`
        }
      });
    }
    return NextResponse.json({ error: "Extracted text not found for this document." }, { status: 404 });
  }

  // 2. Forward JSON requests to FastAPI backend
  try {
    const res = await fetch(targetUrl, {
      headers: {
        "Content-Type": "application/json",
        ...(authHeader ? { Authorization: authHeader } : {}),
        ...(cookieHeader ? { Cookie: cookieHeader } : {})
      },
      cache: "no-store",
      signal: AbortSignal.timeout(25000)
    });

    if (res.ok) {
      const data = await res.json();
      return jsonNoStore(data);
    }
    if (res.status === 404) {
      const errBody = await res.json().catch(() => ({ detail: "Document not found." }));
      return jsonNoStore({ error: errBody.detail || "Document not found." }, 404);
    }
  } catch {
    // FastAPI unreachable/timed out -> fallback to local SQLite dbBridge
  }

  // 3. Authentic Local SQLite DB Bridge Fallbacks (zero hardcoded mock data)
  if (subpath === "" || subpath === "medical-documents") {
    const category = request.nextUrl.searchParams.get("category") || "";
    const search = request.nextUrl.searchParams.get("search") || "";
    const dbDocs = callDbBridge<any[]>("list_patient_docs", [authInfo.patientId, category, search]);
    if (Array.isArray(dbDocs)) {
      return jsonNoStore(dbDocs);
    }
    return jsonNoStore({ error: "Unable to load patient medical documents." }, 503);
  }

  if (path.length === 1 && !subpath.includes("/")) {
    const dbDoc = callDbBridge<any>("get_patient_doc", [docId, authInfo.patientId]);
    if (dbDoc && dbDoc.id) {
      return NextResponse.json(dbDoc);
    }
    return NextResponse.json({ error: "Medical document not found." }, { status: 404 });
  }

  if (subpath.endsWith("/status")) {
    const st = callDbBridge<any>("get_patient_doc_status", [docId, authInfo.patientId]);
    if (st) {
      return NextResponse.json(st);
    }
    return NextResponse.json({ error: "Document status unavailable." }, { status: 404 });
  }

  if (subpath.endsWith("/pages")) {
    const pages = callDbBridge<any[]>("get_patient_doc_pages", [docId, authInfo.patientId]);
    if (Array.isArray(pages)) {
      return NextResponse.json(pages);
    }
    return NextResponse.json([], { status: 200 });
  }

  if (subpath.endsWith("/analysis")) {
    const lang = request.nextUrl.searchParams.get("language") || "en";
    const ana = callDbBridge<any>("get_patient_doc_analysis", [docId, lang, authInfo.patientId]);
    if (ana && ana.id) {
      return NextResponse.json(ana);
    }
    return NextResponse.json(
      { error: "AI analysis is unavailable for this document. Please retry analysis.", retryable: true },
      { status: 503 }
    );
  }

  if (subpath.endsWith("/recommended-doctors")) {
    const rec = callDbBridge<any>("recommend_doctors_doc", [docId, authInfo.patientId]);
    if (rec) {
      return NextResponse.json(rec);
    }
    return NextResponse.json({ error: "Doctor recommendations unavailable." }, { status: 404 });
  }

  if (subpath.endsWith("/qa/sessions")) {
    const sessions = callDbBridge<any[]>("list_qa_sessions", [docId, authInfo.patientId]);
    return NextResponse.json(Array.isArray(sessions) ? sessions : []);
  }

  return NextResponse.json({ error: "Medical document endpoint unavailable." }, { status: 503 });
}

export async function POST(request: NextRequest, { params }: { params: Promise<{ path: string[] }> }) {
  const authInfo = getAuthenticatedPatient(request);
  if (!authInfo) {
    return NextResponse.json(
      { error: "Authentication required to upload or process medical documents.", authenticated: false },
      { status: 401 }
    );
  }

  const { path } = await params;
  const subpath = path.join("/");
  const docId = path[0] || "";
  const queryWithPatient = appendPatientIdToQuery(request, authInfo.patientId);
  const targetUrl = `${BACKEND_URL}/medical-documents/${subpath}${subpath === "upload" ? "" : queryWithPatient}`;
  const authHeader = request.headers.get("authorization") || "";
  const cookieHeader = request.headers.get("cookie") || "";

  try {
    const contentType = request.headers.get("content-type") || "";

    if (contentType.includes("multipart/form-data")) {
      const formData = await request.formData();
      if (!formData.has("patient_id")) {
        formData.append("patient_id", authInfo.patientId);
      }

      const files: File[] = [];
      const formFiles = formData.getAll("files");
      const formSingleFiles = formData.getAll("file");
      for (const item of [...formFiles, ...formSingleFiles]) {
        if (item && typeof (item as any).arrayBuffer === "function") {
          files.push(item as File);
        }
      }

      const category = (formData.get("category") as string) || undefined;
      const title = (formData.get("title") as string) || undefined;
      const facility = (formData.get("facility") as string) || undefined;

      // Buffer files once so retries or local fallback can reuse clean multipart payloads
      const bufferedFiles = await Promise.all(
        files.map(async (file) => ({
          name: file.name,
          type: file.type || "application/octet-stream",
          buffer: Buffer.from(await file.arrayBuffer())
        }))
      );

      let lastRemoteError: { status: number; message: string } | null = null;
      const maxAttempts = IS_REMOTE_BACKEND ? 2 : 1;

      for (let attempt = 1; attempt <= maxAttempts; attempt++) {
        try {
          const forwardForm = new FormData();
          forwardForm.append("patient_id", authInfo.patientId);
          if (category) forwardForm.append("category", category);
          if (title) forwardForm.append("title", title);
          if (facility) forwardForm.append("facility", facility);
          for (const bf of bufferedFiles) {
            forwardForm.append("files", new Blob([bf.buffer], { type: bf.type }), bf.name);
          }

          const res = await fetch(targetUrl, {
            method: "POST",
            headers: {
              ...(authHeader ? { Authorization: authHeader } : {}),
              ...(cookieHeader ? { Cookie: cookieHeader } : {})
            },
            body: forwardForm,
            signal: AbortSignal.timeout(55000)
          });

          if (res.ok) {
            return jsonNoStore(await res.json());
          }

          const errJson = await res.json().catch(() => ({}));
          const errMessage = errJson.detail || errJson.error || `Upload server returned status ${res.status}`;
          lastRemoteError = { status: res.status, message: errMessage };

          if (res.status >= 400 && res.status < 500) {
            return jsonNoStore({ error: errMessage }, res.status);
          }

          // Transient 502/503/504 (Render cold-start or deploy restart): brief wait and retry
          if ((res.status === 502 || res.status === 503 || res.status === 504) && attempt < maxAttempts) {
            await new Promise((r) => setTimeout(r, 2500));
            continue;
          }
          break;
        } catch (err: any) {
          lastRemoteError = {
            status: 503,
            message: err?.name === "TimeoutError"
              ? "Document upload timed out while waking up the analysis server. Please retry."
              : (err?.message || "Unable to reach document analysis server.")
          };
          if (IS_REMOTE_BACKEND && attempt < maxAttempts) {
            await new Promise((r) => setTimeout(r, 2000));
            continue;
          }
          break;
        }
      }

      if (!IS_REMOTE_BACKEND && bufferedFiles.length > 0) {
        const savedDocs = [];
        for (const bf of bufferedFiles) {
          const savedDoc = callDbBridge("upload_patient_doc", [], {
            patient_id: authInfo.patientId,
            filename: bf.name,
            file_base64: bf.buffer.toString("base64"),
            category,
            title: bufferedFiles.length === 1 ? title : bf.name.replace(/\.[^/.]+$/, "").replace(/_/g, " "),
            user_id: authInfo.userId,
            facility
          });

          if (savedDoc && savedDoc.id) {
            savedDocs.push(savedDoc);
          }
        }

        if (savedDocs.length > 0) {
          return jsonNoStore(savedDocs);
        }
      }

      return jsonNoStore(
        {
          error: lastRemoteError?.message || "Failed to upload or analyze the document. Please try again.",
          retryable: true
        },
        lastRemoteError?.status || 503
      );
    }

    // JSON POST actions: /analyze, /qa, /corrections, /compare
    const body = await request.json().catch(() => ({}));
    try {
      const res = await fetch(targetUrl, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(authHeader ? { Authorization: authHeader } : {}),
          ...(cookieHeader ? { Cookie: cookieHeader } : {})
        },
        body: JSON.stringify(body),
        signal: AbortSignal.timeout(45000)
      });
      if (res.ok) {
        return NextResponse.json(await res.json());
      }
      if (res.status >= 400 && res.status < 500) {
        const errJson = await res.json().catch(() => ({}));
        return NextResponse.json(
          { error: errJson.detail || errJson.error || "Request failed." },
          { status: res.status }
        );
      }
    } catch {
      // Fallback to local dbBridge for supported actions
    }

    if (subpath.endsWith("/analyze")) {
      const reanalyzed = callDbBridge<any>("analyze_patient_doc", [docId, authInfo.patientId]);
      if (reanalyzed && reanalyzed.id) {
        return NextResponse.json(reanalyzed);
      }
      return NextResponse.json(
        { error: "AI analysis could not be completed. Original document is preserved — please retry.", retryable: true },
        { status: 503 }
      );
    }

    if (subpath.endsWith("/qa/sessions")) {
      const saved = callDbBridge<any>("save_qa_session", [], {
        document_id: docId,
        session_id: body?.session_id || undefined,
        title: body?.title || undefined,
        messages: body?.messages || [],
        patient_id: authInfo.patientId
      });
      if (saved && saved.id) {
        return NextResponse.json(saved);
      }
      return NextResponse.json(
        { error: "Unable to save chat session right now. Please retry.", retryable: true },
        { status: 503 }
      );
    }

    if (subpath.endsWith("/qa")) {
      const qa = callDbBridge<any>("qa_patient_doc", [], {
        document_id: docId,
        question: body?.question || "",
        conversation_history: body?.conversation_history || [],
        patient_id: authInfo.patientId
      });
      if (qa && qa.answer) {
        return NextResponse.json(qa);
      }
      return NextResponse.json(
        { error: "Unable to query document right now. Please retry.", retryable: true },
        { status: 503 }
      );
    }

    return NextResponse.json(
      { error: "Medical document service temporarily unavailable. Please retry.", retryable: true },
      { status: 503 }
    );
  } catch (err: any) {
    return NextResponse.json(
      { error: err?.message || "Unexpected error handling medical document request.", retryable: true },
      { status: 500 }
    );
  }
}

export async function DELETE(request: NextRequest, { params }: { params: Promise<{ path: string[] }> }) {
  const authInfo = getAuthenticatedPatient(request);
  if (!authInfo) {
    return NextResponse.json(
      { error: "Authentication required to delete medical documents.", authenticated: false },
      { status: 401 }
    );
  }

  const { path } = await params;
  const docId = path[0];
  const subpath = path.join("/");
  const authHeader = request.headers.get("authorization") || "";
  const cookieHeader = request.headers.get("cookie") || "";

  if (path.length === 4 && path[1] === "qa" && path[2] === "sessions") {
    const sessionId = path[3];
    try {
      const res = await fetch(
        `${BACKEND_URL}/medical-documents/${docId}/qa/sessions/${sessionId}?patient_id=${encodeURIComponent(authInfo.patientId)}`,
        {
          method: "DELETE",
          headers: {
            ...(authHeader ? { Authorization: authHeader } : {}),
            ...(cookieHeader ? { Cookie: cookieHeader } : {})
          },
          signal: AbortSignal.timeout(15000)
        }
      );
      if (res.ok) {
        return NextResponse.json(await res.json());
      }
    } catch {
      // Fallback to local dbBridge
    }

    try {
      const del = callDbBridge("delete_qa_session", [docId, sessionId, authInfo.patientId]);
      return NextResponse.json(del || { success: true, deleted_id: sessionId });
    } catch {
      return NextResponse.json({ error: "Failed to delete saved chat session." }, { status: 500 });
    }
  }

  try {
    const res = await fetch(`${BACKEND_URL}/medical-documents/${docId}?patient_id=${encodeURIComponent(authInfo.patientId)}`, {
      method: "DELETE",
      headers: {
        ...(authHeader ? { Authorization: authHeader } : {}),
        ...(cookieHeader ? { Cookie: cookieHeader } : {})
      },
      signal: AbortSignal.timeout(15000)
    });
    if (res.ok) {
      return NextResponse.json(await res.json());
    }
  } catch {
    // Fallback to local dbBridge
  }

  try {
    const result = callDbBridge("delete_patient_doc", [docId, authInfo.patientId]);
    if (!result || result.error) {
      return NextResponse.json(
        { error: result?.error || "Failed to delete medical document." },
        { status: 400 }
      );
    }
    return NextResponse.json(result);
  } catch (err: any) {
    return NextResponse.json({ error: err.message || "Failed to delete document" }, { status: 500 });
  }
}
