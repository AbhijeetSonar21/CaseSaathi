"use client";

import React, { useEffect, useState } from "react";
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  Copy,
  Download,
  FileText,
  Save,
  Sparkles,
  Trash2,
} from "lucide-react";
import { apiFetch, getApiBaseUrl, getStoredToken } from "@/lib/api";
import { GeneratedDocItem, LegalDocType } from "@/lib/types";

interface DraftDocumentsTabProps {
  caseId: string;
  hasConfirmedSummary: boolean;
  verifiedFactsCount: number;
  docs: GeneratedDocItem[];
  onRefresh: () => void;
}

const DOC_TYPES: Array<{
  type: LegalDocType;
  label: string;
  desc: string;
}> = [
  {
    type: "case_brief",
    label: "Case Brief",
    desc: "Structured courtroom brief covering parties, issues & relief.",
  },
  {
    type: "case_summary",
    label: "Case Summary",
    desc: "Clean executive case note for senior review or client file.",
  },
  {
    type: "consultation_notes",
    label: "Consultation Notes",
    desc: "Detailed consultation memo recording instructions & follow-ups.",
  },
  {
    type: "legal_notice",
    label: "Legal Notice Draft",
    desc: "Formal demand/statutory notice (e.g. Sec 106 TPA / cease & desist).",
  },
  {
    type: "affidavit_draft",
    label: "Affidavit Draft",
    desc: "Sworn court affidavit with deponent & verification clauses.",
  },
  {
    type: "petition_draft",
    label: "Petition / Plaint Draft",
    desc: "Formal plaint/application with cause title, jurisdiction & prayer.",
  },
  {
    type: "chronology_of_events",
    label: "Chronology of Events",
    desc: "Date-ordered legal event table for filing and hearings.",
  },
  {
    type: "preparation_notes",
    label: "Preparation Notes",
    desc: "Hearing strategy, arguments checklist & missing evidence reminders.",
  },
];

export default function DraftDocumentsTab({
  caseId,
  hasConfirmedSummary,
  verifiedFactsCount,
  docs,
  onRefresh,
}: DraftDocumentsTabProps) {
  const [selectedType, setSelectedType] = useState<LegalDocType>("legal_notice");
  const [instructions, setInstructions] = useState("");
  const [generating, setGenerating] = useState(false);
  const [selectedDocId, setSelectedDocId] = useState<string | null>(
    docs[0]?.id || null
  );
  const [editTitle, setEditTitle] = useState("");
  const [editContent, setEditContent] = useState("");
  const [saving, setSaving] = useState(false);
  const [exportingFormat, setExportingFormat] = useState<string | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const selectedDoc =
    docs.find((d) => d.id === selectedDocId) || docs[0] || null;

  useEffect(() => {
    if (selectedDoc) {
      setEditTitle(selectedDoc.title);
      setEditContent(selectedDoc.content);
    } else {
      setEditTitle("");
      setEditContent("");
    }
  }, [selectedDoc]);

  const canDraft = hasConfirmedSummary || verifiedFactsCount > 0;

  const handleGenerate = async () => {
    setGenerating(true);
    setError(null);
    setNotice(null);
    try {
      const created = await apiFetch<GeneratedDocItem>(
        `/api/cases/${caseId}/legal-docs/generate`,
        {
          method: "POST",
          body: JSON.stringify({
            doc_type: selectedType,
            custom_instructions: instructions.trim() || null,
          }),
        }
      );
      setSelectedDocId(created.id);
      setInstructions("");
      setNotice("Legal draft generated. Review placeholders before finalizing.");
      onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to generate draft");
    } finally {
      setGenerating(false);
    }
  };

  const handleSave = async (nextStatus?: "draft" | "finalized") => {
    if (!selectedDoc) return;
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      await apiFetch<GeneratedDocItem>(`/api/legal-docs/${selectedDoc.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          title: editTitle,
          content: editContent,
          status: nextStatus ?? selectedDoc.status,
        }),
      });
      setNotice(
        nextStatus === "finalized"
          ? "Draft marked Finalized and recorded in Audit Trail."
          : "Draft edits saved."
      );
      onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save draft");
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (docId: string) => {
    if (!window.confirm("Delete this drafted legal document?")) return;
    setError(null);
    try {
      await apiFetch(`/api/legal-docs/${docId}`, { method: "DELETE" });
      if (selectedDocId === docId) {
        setSelectedDocId(null);
      }
      onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete draft");
    }
  };

  const handleCopy = async () => {
    if (!selectedDoc) return;
    await navigator.clipboard.writeText(`${editTitle}\n\n${editContent}`);
    setCopiedId(selectedDoc.id);
    setTimeout(() => setCopiedId(null), 2000);
  };

  const handleDownload = async (format: "pdf" | "doc" | "txt") => {
    if (!selectedDoc) return;
    setExportingFormat(format);
    setError(null);
    try {
      const token = getStoredToken();
      const res = await fetch(
        `${getApiBaseUrl()}/api/legal-docs/${selectedDoc.id}/export?format=${format}`,
        {
          headers: token ? { Authorization: `Bearer ${token}` } : {},
        }
      );
      if (!res.ok) {
        throw new Error(`Export failed (${res.status})`);
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      const slug =
        editTitle
          .replace(/[^A-Za-z0-9_-]+/g, "_")
          .replace(/^_+|_+$/g, "")
          .slice(0, 50) || "legal_draft";
      a.download = `${slug}.${format}`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to export document");
    } finally {
      setExportingFormat(null);
    }
  };

  return (
    <div className="space-y-5">
      {/* Step 5 Generator Header */}
      <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
          <div>
            <span className="rounded-full bg-navy-900 px-3 py-1 text-[11px] font-bold text-amber-300">
              Step 5 • Draft Legal Documents
            </span>
            <h3 className="mt-2 text-lg font-bold text-slate-900">
              Generate Legal Drafts from Verified Case Record
            </h3>
            <p className="text-xs text-slate-600">
              Drafts use strictly the advocate-confirmed summary, 12-part Case
              Snapshot, and verified facts—flagging missing details cleanly as
              placeholders.
            </p>
          </div>
          <span className="rounded-full bg-amber-100 px-3 py-1 text-xs font-bold text-amber-950">
            AI-assisted: advocate to verify
          </span>
        </div>

        {!canDraft && (
          <div className="mb-4 flex items-center gap-2 rounded-xl border border-amber-300 bg-amber-50 px-4 py-3 text-xs font-semibold text-amber-950">
            <AlertTriangle className="h-4 w-4 shrink-0 text-amber-700" />
            <span>
              Confirm a Consultation Case Summary or verify at least one fact before
              drafting formal legal documents.
            </span>
          </div>
        )}

        <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
          {DOC_TYPES.map((dt) => (
            <button
              key={dt.type}
              type="button"
              onClick={() => setSelectedType(dt.type)}
              className={`rounded-xl border-2 p-3 text-left transition ${
                selectedType === dt.type
                  ? "border-navy-900 bg-slate-50 shadow-sm"
                  : "border-slate-200 bg-white hover:border-slate-300"
              }`}
            >
              <div className="text-xs font-extrabold text-slate-900">
                {dt.label}
              </div>
              <div className="mt-1 text-[11px] leading-snug text-slate-600">
                {dt.desc}
              </div>
            </button>
          ))}
        </div>

        <div className="mt-4 flex flex-wrap items-center gap-3">
          <input
            type="text"
            placeholder="Optional instructions (e.g., Demand removal within 15 days + Rs. 1,00,000 damages)"
            value={instructions}
            onChange={(e) => setInstructions(e.target.value)}
            className="min-w-[260px] flex-1 rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm"
          />
          <button
            type="button"
            disabled={generating || !canDraft}
            onClick={handleGenerate}
            className="inline-flex min-h-[44px] items-center gap-2 rounded-xl bg-navy-900 px-5 py-2 text-sm font-bold text-white hover:bg-navy-800 disabled:opacity-50"
          >
            <Sparkles className="h-4 w-4 text-amber-400" />
            {generating ? "Drafting Document..." : "Generate Legal Draft"}
          </button>
        </div>

        {error && (
          <div className="mt-3 rounded-xl border border-red-200 bg-red-50 px-4 py-2 text-xs font-semibold text-red-700">
            {error}
          </div>
        )}
        {notice && (
          <div className="mt-3 flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2 text-xs font-bold text-emerald-900">
            <CheckCircle2 className="h-4 w-4 shrink-0" />
            <span>{notice}</span>
          </div>
        )}
      </div>

      {/* Saved Drafts & Review Editor */}
      {docs.length === 0 ? (
        <div className="rounded-2xl border border-slate-200 bg-white p-10 text-center text-sm text-slate-500">
          No legal drafts created for this case yet. Select a template above and
          click <strong>Generate Legal Draft</strong>.
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
          {/* Sidebar list of drafts */}
          <div className="space-y-2.5 lg:col-span-4">
            {docs.map((d) => {
              const active = selectedDoc?.id === d.id;
              return (
                <div
                  key={d.id}
                  onClick={() => setSelectedDocId(d.id)}
                  className={`cursor-pointer rounded-2xl border p-4 transition ${
                    active
                      ? "border-navy-900 bg-navy-900/5 shadow-sm"
                      : "border-slate-200 bg-white hover:bg-slate-50"
                  }`}
                >
                  <div className="mb-1.5 flex items-center justify-between gap-2">
                    <span className="rounded bg-slate-200 px-2 py-0.5 text-[10px] font-bold uppercase text-slate-800">
                      {d.doc_type.replaceAll("_", " ")}
                    </span>
                    <div className="flex items-center gap-1.5">
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-bold uppercase ${
                          d.status === "finalized"
                            ? "bg-emerald-600 text-white"
                            : "bg-amber-100 text-amber-900"
                        }`}
                      >
                        {d.status}
                      </span>
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          handleDelete(d.id);
                        }}
                        title="Delete draft"
                        className="rounded p-1 text-slate-400 hover:bg-red-50 hover:text-red-600"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>
                  <div className="flex items-start gap-2">
                    <FileText className="mt-0.5 h-4 w-4 shrink-0 text-navy-900" />
                    <div className="text-xs font-bold leading-snug text-slate-900">
                      {d.title}
                    </div>
                  </div>
                </div>
              );
            })}
          </div>

          {/* Editor & Export Pane */}
          {selectedDoc && (
            <div className="space-y-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm lg:col-span-8">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-3">
                <div className="flex items-center gap-2">
                  <span
                    className={`rounded-full px-2.5 py-0.5 text-[11px] font-bold uppercase ${
                      selectedDoc.status === "finalized"
                        ? "bg-emerald-600 text-white"
                        : "bg-amber-100 text-amber-900"
                    }`}
                  >
                    {selectedDoc.status}
                  </span>
                  <span className="text-xs font-semibold text-slate-500">
                    {selectedDoc.ai_label}
                  </span>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={handleCopy}
                    className="inline-flex min-h-[36px] items-center gap-1 rounded-xl border border-slate-300 px-3 py-1 text-xs font-bold text-slate-700 hover:bg-slate-50"
                  >
                    {copiedId === selectedDoc.id ? (
                      <Check className="h-3.5 w-3.5 text-emerald-700" />
                    ) : (
                      <Copy className="h-3.5 w-3.5" />
                    )}
                    {copiedId === selectedDoc.id ? "Copied" : "Copy Text"}
                  </button>
                  <button
                    type="button"
                    disabled={!!exportingFormat}
                    onClick={() => handleDownload("pdf")}
                    className="inline-flex min-h-[36px] items-center gap-1 rounded-xl border border-navy-900 bg-navy-900 px-3 py-1 text-xs font-bold text-white hover:bg-navy-800 disabled:opacity-50"
                  >
                    <Download className="h-3.5 w-3.5 text-amber-400" />
                    {exportingFormat === "pdf" ? "Exporting..." : "Download PDF"}
                  </button>
                  <button
                    type="button"
                    disabled={!!exportingFormat}
                    onClick={() => handleDownload("doc")}
                    className="inline-flex min-h-[36px] items-center gap-1 rounded-xl border border-slate-300 bg-white px-3 py-1 text-xs font-bold text-slate-800 hover:bg-slate-50 disabled:opacity-50"
                  >
                    <Download className="h-3.5 w-3.5" />
                    Word (.doc)
                  </button>
                  <button
                    type="button"
                    disabled={!!exportingFormat}
                    onClick={() => handleDownload("txt")}
                    className="inline-flex min-h-[36px] items-center gap-1 rounded-xl border border-slate-300 bg-white px-3 py-1 text-xs font-bold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                  >
                    .TXT
                  </button>
                </div>
              </div>

              {selectedDoc.missing_placeholders.length > 0 && (
                <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-950">
                  <div className="mb-1 flex items-center gap-1.5 font-bold">
                    <AlertTriangle className="h-3.5 w-3.5 text-amber-700" />
                    Details to Verify / Fill Before Filing:
                  </div>
                  <ul className="list-disc space-y-0.5 pl-5">
                    {selectedDoc.missing_placeholders.map((m, idx) => (
                      <li key={idx}>{m}</li>
                    ))}
                  </ul>
                </div>
              )}

              <div>
                <label className="mb-1 block text-xs font-bold uppercase text-slate-600">
                  Document Title
                </label>
                <input
                  type="text"
                  value={editTitle}
                  onChange={(e) => setEditTitle(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 px-3.5 py-2 text-sm font-bold text-slate-900"
                />
              </div>

              <div>
                <label className="mb-1 block text-xs font-bold uppercase text-slate-600">
                  Formatted Legal Draft Content (Editable)
                </label>
                <textarea
                  rows={18}
                  value={editContent}
                  onChange={(e) => setEditContent(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 p-4 font-mono text-xs leading-relaxed text-slate-900 focus:border-navy-900 focus:outline-none"
                />
              </div>

              <div className="flex flex-wrap items-center justify-end gap-2 border-t border-slate-200 pt-3">
                <button
                  type="button"
                  disabled={saving || !editTitle.trim() || !editContent.trim()}
                  onClick={() => handleSave()}
                  className="inline-flex min-h-[42px] items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-4 py-2 text-xs font-bold text-slate-800 hover:bg-slate-50 disabled:opacity-50"
                >
                  <Save className="h-4 w-4 text-navy-900" />
                  {saving ? "Saving..." : "Save Edits"}
                </button>
                {selectedDoc.status !== "finalized" ? (
                  <button
                    type="button"
                    disabled={saving || !editTitle.trim() || !editContent.trim()}
                    onClick={() => handleSave("finalized")}
                    className="inline-flex min-h-[42px] items-center gap-1.5 rounded-xl bg-emerald-700 px-4 py-2 text-xs font-bold text-white hover:bg-emerald-800 disabled:opacity-50"
                  >
                    <CheckCircle2 className="h-4 w-4" />
                    Approve &amp; Finalize Draft
                  </button>
                ) : (
                  <button
                    type="button"
                    disabled={saving}
                    onClick={() => handleSave("draft")}
                    className="inline-flex min-h-[42px] items-center gap-1.5 rounded-xl border border-amber-400 bg-amber-50 px-4 py-2 text-xs font-bold text-amber-950 hover:bg-amber-100 disabled:opacity-50"
                  >
                    Reopen as Draft
                  </button>
                )}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
