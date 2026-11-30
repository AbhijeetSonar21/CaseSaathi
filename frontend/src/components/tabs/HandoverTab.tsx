"use client";

import React, { useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowRightLeft,
  CheckCircle2,
  MessageCircle,
  Send,
  Sparkles,
} from "lucide-react";
import { apiFetch } from "@/lib/api";
import { HandoverItem, QAResponse, UserProfile } from "@/lib/types";

interface HandoverTabProps {
  caseId: string;
  userRole: string;
  handovers: HandoverItem[];
  onRefresh: () => void;
}

export default function HandoverTab({
  caseId,
  userRole,
  handovers,
  onRefresh,
}: HandoverTabProps) {
  const [instructions, setInstructions] = useState("");
  const [juniorId, setJuniorId] = useState("");
  const [firmUsers, setFirmUsers] = useState<UserProfile[]>([]);
  const [generating, setGenerating] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);

  // Junior Handover Q&A
  const [qaInput, setQaInput] = useState("");
  const [qaResult, setQaResult] = useState<QAResponse | null>(null);
  const [qaLoading, setQaLoading] = useState(false);

  useEffect(() => {
    apiFetch<UserProfile[]>("/api/auth/users")
      .then((users) => {
        setFirmUsers(users);
        const jr = users.find((u) => u.role === "junior_advocate");
        if (jr) setJuniorId(jr.id);
      })
      .catch(() => {});
  }, []);

  const isSenior = userRole === "senior_advocate";
  const latest = handovers[0] || null;

  const handleGenerate = async () => {
    setGenerating(true);
    try {
      await apiFetch(`/api/cases/${caseId}/handovers/generate`, {
        method: "POST",
        body: JSON.stringify({
          senior_instructions: instructions.trim() || null,
          junior_id: juniorId || null,
        }),
      });
      setInstructions("");
      onRefresh();
    } finally {
      setGenerating(false);
    }
  };

  const handleRelease = async (handoverId: string) => {
    setBusyId(handoverId);
    try {
      await apiFetch(`/api/handovers/${handoverId}/release`, {
        method: "POST",
        body: JSON.stringify({ junior_id: juniorId || null }),
      });
      onRefresh();
    } finally {
      setBusyId(null);
    }
  };

  const handleAcknowledge = async (handoverId: string) => {
    setBusyId(handoverId);
    try {
      await apiFetch(`/api/handovers/${handoverId}/acknowledge`, {
        method: "POST",
      });
      onRefresh();
    } finally {
      setBusyId(null);
    }
  };

  const handleHandoverQA = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!qaInput.trim()) return;
    setQaLoading(true);
    try {
      const res = await apiFetch<QAResponse>(`/api/cases/${caseId}/handovers/qa`, {
        method: "POST",
        body: JSON.stringify({ question: qaInput.trim() }),
      });
      setQaResult(res);
    } finally {
      setQaLoading(false);
    }
  };

  return (
    <div className="space-y-6">
      {/* Senior Generation Card */}
      {isSenior && (
        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="mb-3 flex items-center gap-2">
            <ArrowRightLeft className="h-5 w-5 text-navy-900" />
            <h3 className="text-lg font-bold text-slate-900">
              Senior-to-Junior Case Handover
            </h3>
          </div>

          <div className="space-y-3">
            <div>
              <label className="mb-1 block text-xs font-semibold text-slate-600">
                Assign Junior Advocate
              </label>
              <select
                value={juniorId}
                onChange={(e) => setJuniorId(e.target.value)}
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm sm:max-w-xs"
              >
                {firmUsers
                  .filter((u) => u.role !== "senior_advocate")
                  .map((u) => (
                    <option key={u.id} value={u.id}>
                      {u.full_name} ({u.role.replace("_", " ")})
                    </option>
                  ))}
              </select>
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold text-slate-600">
                Senior Instructions (Optional — highlighted prominently for Junior)
              </label>
              <textarea
                rows={3}
                value={instructions}
                onChange={(e) => setInstructions(e.target.value)}
                placeholder="e.g., Press for interim stay order first; confirm 7/12 utara status with tehsildar clerk before 11 AM..."
                className="w-full rounded-xl border border-slate-300 p-3 text-sm"
              />
            </div>

            <button
              type="button"
              disabled={generating}
              onClick={handleGenerate}
              className="flex min-h-[44px] items-center gap-2 rounded-xl bg-navy-900 px-5 py-2 text-sm font-bold text-white hover:bg-navy-800 disabled:opacity-50"
            >
              <Sparkles className="h-4 w-4 text-amber-400" />
              {generating ? "Compiling Handover..." : "Generate Handover"}
            </button>
          </div>
        </div>
      )}

      {/* Handover Display */}
      {!latest ? (
        <div className="rounded-2xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
          {isSenior
            ? "No handover package generated yet. Click 'Generate Handover' above."
            : "No handover has been released to you on this case yet."}
        </div>
      ) : (
        <div className="space-y-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-3">
            <div className="flex items-center gap-2">
              <span className="rounded-lg bg-navy-900 px-3 py-1 text-xs font-bold uppercase text-amber-300">
                Status: {latest.status}
              </span>
              <span className="text-xs font-semibold text-slate-500">
                {latest.ai_label}
              </span>
            </div>

            <div className="flex gap-2">
              {isSenior && latest.status === "draft" && (
                <button
                  type="button"
                  disabled={busyId === latest.id}
                  onClick={() => handleRelease(latest.id)}
                  className="flex min-h-[42px] items-center gap-1.5 rounded-xl bg-emerald-700 px-4 py-2 text-xs font-bold text-white hover:bg-emerald-800"
                >
                  <Send className="h-3.5 w-3.5" />
                  Release to Junior
                </button>
              )}
              {!isSenior && latest.status === "released" && (
                <button
                  type="button"
                  disabled={busyId === latest.id}
                  onClick={() => handleAcknowledge(latest.id)}
                  className="flex min-h-[42px] items-center gap-1.5 rounded-xl bg-navy-900 px-4 py-2 text-xs font-bold text-white"
                >
                  <CheckCircle2 className="h-4 w-4 text-amber-400" />
                  Acknowledge Handover
                </button>
              )}
            </div>
          </div>

          {latest.senior_instructions && (
            <div className="rounded-2xl border-2 border-amber-400 bg-amber-50 p-4">
              <div className="mb-1 flex items-center gap-1.5 text-xs font-extrabold uppercase tracking-wider text-amber-950">
                <AlertTriangle className="h-4 w-4 text-amber-700" />
                Senior Advocate Instructions
              </div>
              <p className="text-sm font-semibold text-slate-900">
                {latest.senior_instructions}
              </p>
            </div>
          )}

          {latest.case_background && (
            <div className="whitespace-pre-line rounded-xl bg-slate-50 p-4 text-sm leading-relaxed text-slate-800">
              {latest.case_background}
            </div>
          )}

          {latest.package && (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              <div className="rounded-xl border border-slate-200 p-4">
                <h4 className="mb-2 text-xs font-bold uppercase tracking-wider text-slate-600">
                  Missing Documents ({latest.package.missing_documents.length})
                </h4>
                <ul className="list-disc space-y-1 pl-4 text-xs text-slate-800">
                  {latest.package.missing_documents.map((d, i) => (
                    <li key={i}>{d}</li>
                  ))}
                </ul>
              </div>
              <div className="rounded-xl border border-slate-200 p-4">
                <h4 className="mb-2 text-xs font-bold uppercase tracking-wider text-slate-600">
                  Pending Tasks ({latest.package.pending_tasks.length})
                </h4>
                <ul className="list-disc space-y-1 pl-4 text-xs text-slate-800">
                  {latest.package.pending_tasks.map((t) => (
                    <li key={t.id}>
                      {t.title} {t.due_date ? `(Due: ${t.due_date})` : ""}
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          )}

          {/* Conversational Handover Q&A */}
          <div className="border-t border-slate-200 pt-4">
            <h4 className="mb-2 flex items-center gap-1.5 text-sm font-bold text-slate-900">
              <MessageCircle className="h-4 w-4 text-amber-600" />
              Conversational Handover Q&amp;A (Grounded in Case History)
            </h4>
            <form onSubmit={handleHandoverQA} className="flex gap-2">
              <input
                type="text"
                value={qaInput}
                onChange={(e) => setQaInput(e.target.value)}
                placeholder="Ask about prior hearings, evidence, or client statements..."
                className="flex-1 rounded-xl border border-slate-300 px-3.5 py-2 text-sm"
              />
              <button
                type="submit"
                disabled={qaLoading || !qaInput.trim()}
                className="min-h-[42px] rounded-xl bg-navy-900 px-4 py-2 text-xs font-bold text-white"
              >
                {qaLoading ? "Checking..." : "Ask"}
              </button>
            </form>
            {qaResult && (
              <div className="mt-3 rounded-xl border border-slate-200 bg-slate-50 p-3.5 text-sm text-slate-900">
                <p>{qaResult.answer}</p>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
