"use client";

import React, { useState } from "react";
import {
  AlertTriangle,
  Check,
  Edit3,
  MessageSquareQuote,
  ShieldCheck,
  Trash2,
  X,
} from "lucide-react";
import { apiFetch, formatTimeMMSS } from "@/lib/api";
import { CaseFactItem } from "@/lib/types";
import VoiceDictateButton from "@/components/VoiceDictateButton";

interface VerificationSplitViewProps {
  facts: CaseFactItem[];
  caseLanguage?: string;
  onFactUpdated: (updated?: CaseFactItem) => void;
}

const CATEGORY_ORDER: Array<CaseFactItem["category"]> = [
  "claim",
  "opposing_claim",
  "fact",
  "party",
  "evidence",
];

const CATEGORY_LABELS: Record<CaseFactItem["category"], string> = {
  party: "Parties",
  fact: "Key Facts",
  claim: "Claims & Relief Sought",
  opposing_claim: "Opposing Claims",
  evidence: "Evidence & Documents",
};

export default function VerificationSplitView({
  facts,
  caseLanguage,
  onFactUpdated,
}: VerificationSplitViewProps) {
  const [selectedFactId, setSelectedFactId] = useState<string | null>(
    facts[0]?.id || null
  );
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editText, setEditText] = useState<string>("");
  const [busyId, setBusyId] = useState<string | null>(null);
  const [statusFilter, setStatusFilter] = useState<
    "all" | "unverified" | "verified" | "rejected"
  >("all");
  const [latestOnly, setLatestOnly] = useState(false);
  const [cleaningNoise, setCleaningNoise] = useState(false);
  const [bulkApproving, setBulkApproving] = useState(false);

  const latestBriefId = facts.find((f) => f.brief_id)?.brief_id || null;

  const filteredFacts = facts.filter((f) => {
    if (statusFilter !== "all" && f.verification_status !== statusFilter) {
      return false;
    }
    if (latestOnly && latestBriefId && f.brief_id !== latestBriefId) {
      return false;
    }
    return true;
  });

  const hasNoiseFacts = facts.some(
    (f) =>
      f.verification_status === "unverified" &&
      (f.statement.trim().toLowerCase() === "(no speech detected)" ||
        f.statement.trim().split(/\s+/).length < 5)
  );

  const handleClearNoise = async () => {
    const caseId = facts[0]?.case_id;
    if (!caseId) return;
    setCleaningNoise(true);
    try {
      await apiFetch(`/api/cases/${caseId}/facts/clear-noise`, {
        method: "DELETE",
      });
      onFactUpdated();
    } finally {
      setCleaningNoise(false);
    }
  };

  const handleBulkApproveAll = async () => {
    const caseId = facts[0]?.case_id;
    if (!caseId) return;
    setBulkApproving(true);
    try {
      await apiFetch(`/api/cases/${caseId}/facts/bulk-verify`, {
        method: "POST",
        body: JSON.stringify({ action: "approve_all_unverified" }),
      });
      onFactUpdated();
    } finally {
      setBulkApproving(false);
    }
  };

  const selectedFact =
    facts.find((f) => f.id === selectedFactId) || filteredFacts[0] || null;

  const handleAction = async (
    fact: CaseFactItem,
    action: "approve" | "edit_approve" | "reject",
    editedStatement?: string
  ) => {
    setBusyId(fact.id);
    try {
      const updated = await apiFetch<CaseFactItem>(`/api/facts/${fact.id}/verify`, {
        method: "POST",
        body: JSON.stringify({
          action,
          edited_statement: editedStatement,
        }),
      });
      setEditingId(null);
      onFactUpdated(updated);
    } finally {
      setBusyId(null);
    }
  };

  const unverifiedCount = facts.filter(
    (f) => f.verification_status === "unverified"
  ).length;
  const verifiedCount = facts.filter(
    (f) => f.verification_status === "verified"
  ).length;

  return (
    <div className="space-y-4">
      {/* Banner & Filter Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-amber-300 bg-amber-50 px-4 py-3">
        <div className="flex items-center gap-2.5 text-sm font-semibold text-amber-950">
          <ShieldCheck className="h-5 w-5 text-amber-700" />
          <span>
            AI-assisted: advocate to verify — Only approved facts populate the
            Timeline & Client Updates.
          </span>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          {(["all", "unverified", "verified", "rejected"] as const).map((tab) => (
            <button
              key={tab}
              onClick={() => setStatusFilter(tab)}
              className={`min-h-[36px] rounded-lg px-3 py-1 text-xs font-semibold capitalize transition ${
                statusFilter === tab
                  ? "bg-navy-900 text-white"
                  : "border border-amber-300 bg-white text-slate-700 hover:bg-amber-100"
              }`}
            >
              {tab}
              {tab === "unverified" ? ` (${unverifiedCount})` : ""}
              {tab === "verified" ? ` (${verifiedCount})` : ""}
            </button>
          ))}
          {latestBriefId && (
            <button
              type="button"
              onClick={() => setLatestOnly((v) => !v)}
              className={`min-h-[36px] rounded-lg px-3 py-1 text-xs font-semibold transition ${
                latestOnly
                  ? "bg-amber-600 text-white"
                  : "border border-amber-300 bg-white text-slate-700 hover:bg-amber-100"
              }`}
            >
              {latestOnly ? "Latest Extraction Only" : "Show Latest Only"}
            </button>
          )}
          {hasNoiseFacts && (
            <button
              type="button"
              disabled={cleaningNoise}
              onClick={handleClearNoise}
              className="inline-flex min-h-[36px] items-center gap-1 rounded-lg border border-red-300 bg-white px-3 py-1 text-xs font-semibold text-red-700 hover:bg-red-50 disabled:opacity-50"
            >
              <Trash2 className="h-3.5 w-3.5" />
              {cleaningNoise ? "Clearing..." : "Clear Old Noise"}
            </button>
          )}
          {unverifiedCount > 0 && (
            <button
              type="button"
              disabled={bulkApproving}
              onClick={handleBulkApproveAll}
              className="inline-flex min-h-[36px] items-center gap-1 rounded-lg bg-emerald-700 px-3 py-1 text-xs font-bold text-white hover:bg-emerald-800 disabled:opacity-50"
            >
              <Check className="h-3.5 w-3.5" />
              {bulkApproving
                ? "Approving..."
                : `Approve All (${unverifiedCount})`}
            </button>
          )}
        </div>
      </div>

      {/* Split View */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        {/* Left/Top: Categorized Facts */}
        <div className="space-y-5 lg:col-span-7">
          {filteredFacts.length === 0 ? (
            <div className="rounded-2xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
              No facts match the selected filter.
            </div>
          ) : (
            CATEGORY_ORDER.map((cat) => {
              const catFacts = filteredFacts.filter((f) => f.category === cat);
              if (catFacts.length === 0) return null;
              return (
                <div
                  key={cat}
                  className="rounded-2xl border border-slate-200 bg-white shadow-sm"
                >
                  <div className="border-b border-slate-200 bg-slate-100 px-4 py-2.5 text-xs font-bold uppercase tracking-wider text-slate-700 rounded-t-2xl">
                    {CATEGORY_LABELS[cat]} ({catFacts.length})
                  </div>
                  <div className="divide-y divide-slate-100">
                    {catFacts.map((fact) => {
                      const isSelected = selectedFact?.id === fact.id;
                      const isEditing = editingId === fact.id;

                      return (
                        <div
                          key={fact.id}
                          onClick={() => setSelectedFactId(fact.id)}
                          className={`cursor-pointer p-4 transition ${
                            isSelected
                              ? "border-l-4 border-l-amber-500 bg-amber-50/40"
                              : "hover:bg-slate-50"
                          }`}
                        >
                          <div className="mb-2 flex flex-wrap items-center gap-2">
                            <span className="rounded-md bg-slate-200 px-2 py-0.5 text-[11px] font-bold text-slate-800">
                              {fact.source_segment_id} •{" "}
                              {formatTimeMMSS(fact.start_time)}–
                              {formatTimeMMSS(fact.end_time)}
                            </span>

                            <span
                              className={`rounded-md px-2 py-0.5 text-[11px] font-semibold uppercase ${
                                fact.confidence === "high"
                                  ? "bg-emerald-100 text-emerald-800"
                                  : fact.confidence === "medium"
                                  ? "bg-amber-100 text-amber-800"
                                  : "bg-red-100 text-red-800"
                              }`}
                            >
                              {fact.confidence} conf
                            </span>

                            {fact.source_basis && (
                              <span
                                className={`rounded-md px-2 py-0.5 text-[11px] font-bold ${
                                  fact.source_basis === "explicitly_mentioned"
                                    ? "bg-sky-100 text-sky-900"
                                    : fact.source_basis === "ai_inferred"
                                    ? "bg-violet-100 text-violet-900"
                                    : "bg-rose-100 text-rose-900"
                                }`}
                              >
                                {fact.source_basis === "explicitly_mentioned"
                                  ? "Explicitly Mentioned"
                                  : fact.source_basis === "ai_inferred"
                                  ? "AI-Inferred"
                                  : "Needs Confirmation"}
                              </span>
                            )}

                            {fact.needs_verification &&
                              fact.verification_status === "unverified" && (
                                <span className="inline-flex items-center gap-1 rounded-md bg-amber-100 px-2 py-0.5 text-[11px] font-bold text-amber-900">
                                  <AlertTriangle className="h-3 w-3" />
                                  Verify Name/Date/Amount
                                </span>
                              )}

                            <span
                              className={`ml-auto rounded-full px-2.5 py-0.5 text-[11px] font-bold uppercase ${
                                fact.verification_status === "verified"
                                  ? "bg-emerald-600 text-white"
                                  : fact.verification_status === "rejected"
                                  ? "bg-red-600 text-white"
                                  : "bg-slate-200 text-slate-700"
                              }`}
                            >
                              {fact.verification_status}
                            </span>
                          </div>

                          {isEditing ? (
                            <div
                              className="space-y-2"
                              onClick={(e) => e.stopPropagation()}
                            >
                              <textarea
                                value={editText}
                                onChange={(e) => setEditText(e.target.value)}
                                rows={3}
                                className="w-full rounded-xl border border-slate-300 p-2.5 text-sm text-slate-900"
                              />
                              <div className="flex flex-wrap items-start gap-2">
                                <button
                                  type="button"
                                  disabled={busyId === fact.id}
                                  onClick={() =>
                                    handleAction(fact, "edit_approve", editText)
                                  }
                                  className="min-h-[38px] rounded-lg bg-emerald-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-800"
                                >
                                  Save &amp; Approve
                                </button>
                                <VoiceDictateButton
                                  compact
                                  contextHint="fact"
                                  languageHint={caseLanguage}
                                  label="Dictate Edit"
                                  onTranscript={(text) =>
                                    setEditText((prev) =>
                                      prev.trim() &&
                                      prev.trim() !== fact.statement.trim()
                                        ? `${prev.trim()} ${text}`
                                        : text
                                    )
                                  }
                                />
                                {editText && (
                                  <button
                                    type="button"
                                    onClick={() => setEditText("")}
                                    className="min-h-[38px] rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-semibold text-slate-500 hover:bg-slate-50"
                                  >
                                    Clear
                                  </button>
                                )}
                                <button
                                  type="button"
                                  onClick={() => setEditingId(null)}
                                  className="min-h-[38px] rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-700"
                                >
                                  Cancel
                                </button>
                              </div>
                            </div>
                          ) : (
                            <p className="text-sm font-medium leading-relaxed text-slate-900">
                              {fact.statement}
                            </p>
                          )}

                          {!isEditing && (
                            <div
                              className="mt-3 flex flex-wrap items-center gap-2"
                              onClick={(e) => e.stopPropagation()}
                            >
                              {fact.verification_status !== "verified" && (
                                <button
                                  type="button"
                                  disabled={busyId === fact.id}
                                  onClick={() => handleAction(fact, "approve")}
                                  className="inline-flex min-h-[38px] items-center gap-1.5 rounded-lg bg-emerald-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-800 disabled:opacity-50"
                                >
                                  <Check className="h-3.5 w-3.5" />
                                  Approve
                                </button>
                              )}
                              <button
                                type="button"
                                disabled={busyId === fact.id}
                                onClick={() => {
                                  setEditingId(fact.id);
                                  setEditText(fact.statement);
                                }}
                                className="inline-flex min-h-[38px] items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-800 hover:bg-slate-100"
                              >
                                <Edit3 className="h-3.5 w-3.5" />
                                Edit & Approve
                              </button>
                              {fact.verification_status !== "rejected" && (
                                <button
                                  type="button"
                                  disabled={busyId === fact.id}
                                  onClick={() => handleAction(fact, "reject")}
                                  className="inline-flex min-h-[38px] items-center gap-1.5 rounded-lg border border-red-200 bg-red-50 px-3 py-1.5 text-xs font-semibold text-red-700 hover:bg-red-100 disabled:opacity-50"
                                >
                                  <X className="h-3.5 w-3.5" />
                                  Reject
                                </button>
                              )}
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                </div>
              );
            })
          )}
        </div>

        {/* Right/Side: Source Transcript Quote Panel */}
        <div className="lg:col-span-5">
          <div className="sticky top-24 rounded-2xl border border-slate-200 bg-navy-900 p-5 text-white shadow-lg">
            <div className="mb-3 flex items-center gap-2 border-b border-slate-700 pb-3">
              <MessageSquareQuote className="h-5 w-5 text-amber-400" />
              <h4 className="text-sm font-bold uppercase tracking-wider text-amber-300">
                Source Transcript Quote
              </h4>
            </div>

            {selectedFact ? (
              <div className="space-y-4">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="rounded-lg bg-amber-500 px-2.5 py-1 text-xs font-bold text-navy-950">
                    [{formatTimeMMSS(selectedFact.start_time)} -{" "}
                    {formatTimeMMSS(selectedFact.end_time)}]
                  </span>
                  <span className="rounded-lg bg-slate-800 px-2.5 py-1 text-xs font-semibold text-slate-200">
                    Segment: {selectedFact.source_segment_id}
                  </span>
                  {selectedFact.source_quote && (
                    <span className="rounded-lg bg-sky-900 px-2.5 py-1 text-xs font-bold text-sky-200">
                      {selectedFact.source_quote.speaker} •{" "}
                      {selectedFact.source_quote.language}
                    </span>
                  )}
                </div>

                {selectedFact.source_quote ? (
                  <div className="space-y-3">
                    <div className="rounded-xl border border-slate-700 bg-navy-800 p-4">
                      <div className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                        Original Spoken / Code-Switched
                      </div>
                      <p className="text-sm leading-relaxed text-white">
                        “{selectedFact.source_quote.original_text}”
                      </p>
                    </div>

                    {selectedFact.source_quote.translated_text &&
                      selectedFact.source_quote.translated_text !==
                        selectedFact.source_quote.original_text && (
                        <div className="rounded-xl border border-slate-700 bg-slate-800/70 p-4">
                          <div className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-amber-300">
                            English Translation
                          </div>
                          <p className="text-sm leading-relaxed text-slate-100">
                            “{selectedFact.source_quote.translated_text}”
                          </p>
                        </div>
                      )}

                    {selectedFact.source_quote.edited_text && (
                      <div className="rounded-xl border border-emerald-700 bg-emerald-950/60 p-4">
                        <div className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-emerald-300">
                          Advocate Inline Edit
                        </div>
                        <p className="text-sm leading-relaxed text-emerald-100">
                          “{selectedFact.source_quote.edited_text}”
                        </p>
                      </div>
                    )}
                  </div>
                ) : (
                  <p className="text-sm text-slate-300">
                    Linked to segment {selectedFact.source_segment_id} (
                    {formatTimeMMSS(selectedFact.start_time)} –{" "}
                    {formatTimeMMSS(selectedFact.end_time)}).
                  </p>
                )}

                <div className="rounded-xl border border-slate-700 bg-navy-950/60 p-3 text-xs text-slate-300">
                  <strong className="text-amber-300">Verification Note:</strong>{" "}
                  Click any fact on the left to inspect its verbatim source segment
                  before approving onto the case timeline.
                </div>
              </div>
            ) : (
              <p className="text-sm text-slate-300">
                Select an extracted fact to view its verbatim source quote and timestamp.
              </p>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
