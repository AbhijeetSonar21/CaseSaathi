"use client";

import React, { useState } from "react";
import { Download, FileText, Upload } from "lucide-react";
import { apiFetch, getApiBaseUrl, getStoredToken } from "@/lib/api";
import { DocumentItem } from "@/lib/types";

interface DocumentsTabProps {
  caseId: string;
  documents: DocumentItem[];
  onUploaded: () => void;
}

export default function DocumentsTab({
  caseId,
  documents,
  onUploaded,
}: DocumentsTabProps) {
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploading(true);
    setError(null);
    try {
      const formData = new FormData();
      formData.append("file", file);
      await apiFetch(`/api/cases/${caseId}/documents`, {
        method: "POST",
        body: formData,
      });
      onUploaded();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setUploading(false);
      e.target.value = "";
    }
  };

  const handleDownload = async (doc: DocumentItem) => {
    const token = getStoredToken();
    const res = await fetch(
      `${getApiBaseUrl()}/api/documents/${doc.id}/download`,
      { headers: token ? { Authorization: `Bearer ${token}` } : {} }
    );
    if (!res.ok) return;
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = doc.filename;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="space-y-5">
      <div className="rounded-2xl border-2 border-dashed border-slate-300 bg-white p-6 text-center shadow-sm">
        <Upload className="mx-auto mb-2 h-8 w-8 text-navy-900" />
        <h3 className="text-base font-bold text-slate-900">
          Upload Case Documents (PDF / Scanned Images / Text)
        </h3>
        <p className="mt-1 text-xs text-slate-600">
          PDFs are extracted via pypdf (with OCR fallback for images) and indexed
          for grounded Case Q&amp;A.
        </p>

        {error && (
          <div className="mx-auto mt-3 max-w-md rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700">
            {error}
          </div>
        )}

        <label className="mt-4 inline-flex min-h-[44px] cursor-pointer items-center gap-2 rounded-xl bg-navy-900 px-5 py-2.5 text-sm font-bold text-white hover:bg-navy-800">
          <Upload className="h-4 w-4 text-amber-400" />
          {uploading ? "Uploading & Indexing..." : "Select File to Upload"}
          <input
            type="file"
            accept=".pdf,.png,.jpg,.jpeg,.txt,.md"
            onChange={handleFileUpload}
            disabled={uploading}
            className="hidden"
          />
        </label>
      </div>

      <div className="space-y-3">
        {documents.length === 0 ? (
          <div className="rounded-2xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
            No documents uploaded to this case yet.
          </div>
        ) : (
          documents.map((d) => (
            <div
              key={d.id}
              className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2.5">
                  <FileText className="h-5 w-5 text-navy-900" />
                  <div>
                    <div className="text-sm font-bold text-slate-900">
                      {d.filename}
                    </div>
                    <div className="text-xs text-slate-500">
                      {(d.file_size / 1024).toFixed(1)} KB • {d.chunks_count} Q&amp;A
                      chunks indexed
                    </div>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => handleDownload(d)}
                  className="inline-flex min-h-[38px] items-center gap-1.5 rounded-xl border border-slate-300 px-3 py-1.5 text-xs font-bold text-slate-800 hover:bg-slate-100"
                >
                  <Download className="h-3.5 w-3.5" />
                  Download
                </button>
              </div>
              {d.extracted_text_preview && (
                <p className="mt-3 rounded-xl bg-slate-50 p-3 text-xs leading-relaxed text-slate-700">
                  {d.extracted_text_preview}
                </p>
              )}
            </div>
          ))
        )}
      </div>
    </div>
  );
}
