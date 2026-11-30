"use client";

import React, { useState } from "react";
import { Check, Copy, Languages, MessageSquareShare, ShieldCheck } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { ClientUpdateItem } from "@/lib/types";

interface ClientUpdatesTabProps {
  caseId: string;
  defaultLanguage: string;
  userRole: string;
  updates: ClientUpdateItem[];
  onRefresh: () => void;
}

export default function ClientUpdatesTab({
  caseId,
  defaultLanguage,
  userRole,
  updates,
  onRefresh,
}: ClientUpdatesTabProps) {
  const [lang, setLang] = useState<string>(defaultLanguage || "hi");
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [edits, setEdits] = useState<Record<string, string>>({});

  const isSenior = userRole === "senior_advocate";

  const handleGenerate = async () => {
    setGenerating(true);
    setError(null);
    try {
      await apiFetch(`/api/cases/${caseId}/client-updates/generate`, {
        method: "POST",
        body: JSON.stringify({ language: lang }),
      });
      onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to generate update");
    } finally {
      setGenerating(false);
    }
  };

  const handleApprove = async (u: ClientUpdateItem) => {
    await apiFetch(`/api/client-updates/${u.id}/approve`, {
      method: "POST",
      body: JSON.stringify({ content: edits[u.id] ?? u.content }),
    });
    onRefresh();
  };

  const handleCopy = async (u: ClientUpdateItem) => {
    await navigator.clipboard.writeText(u.content);
    setCopiedId(u.id);
    setTimeout(() => setCopiedId(null), 2000);
  };

  return (
    <div className="space-y-5">
      <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-lg font-bold text-slate-900">
              Regional-Language Client Updates
            </h3>
            <p className="text-xs text-slate-600">
              Generates plain-language, jargon-free updates using ONLY
              advocate-verified facts. Senior approval required before sharing.
            </p>
          </div>
          <span className="rounded-full bg-amber-100 px-3 py-1 text-xs font-bold text-amber-950">
            AI-assisted: advocate to verify
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-2">
            <Languages className="h-4 w-4 text-slate-600" />
            <select
              value={lang}
              onChange={(e) => setLang(e.target.value)}
              className="rounded-xl border border-slate-300 px-3 py-2 text-sm font-semibold"
            >
              <option value="hi">Hindi (हिन्दी)</option>
              <option value="mr">Marathi (मराठी)</option>
              <option value="te">Telugu (తెలుగు)</option>
              <option value="ta">Tamil (தமிழ்)</option>
              <option value="en">English</option>
            </select>
          </div>

          <button
            type="button"
            disabled={generating}
            onClick={handleGenerate}
            className="min-h-[44px] rounded-xl bg-navy-900 px-5 py-2 text-sm font-bold text-white hover:bg-navy-800 disabled:opacity-50"
          >
            {generating ? "Generating..." : "Generate Client Update"}
          </button>
        </div>

        {error && (
          <div className="mt-3 rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
            {error}
          </div>
        )}
      </div>

      <div className="space-y-4">
        {updates.map((u) => (
          <div
            key={u.id}
            className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm"
          >
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <span className="rounded-lg bg-slate-100 px-2.5 py-1 text-xs font-bold uppercase text-slate-800">
                  Lang: {u.language}
                </span>
                <span
                  className={`rounded-full px-2.5 py-0.5 text-xs font-bold uppercase ${
                    u.share_unlocked
                      ? "bg-emerald-600 text-white"
                      : "bg-amber-100 text-amber-900"
                  }`}
                >
                  {u.status}
                </span>
              </div>
              <span className="text-xs text-slate-500">{u.ai_label}</span>
            </div>

            {u.status === "draft" && isSenior ? (
              <textarea
                rows={6}
                value={edits[u.id] ?? u.content}
                onChange={(e) =>
                  setEdits((prev) => ({ ...prev, [u.id]: e.target.value }))
                }
                className="w-full rounded-xl border border-slate-300 p-3 text-sm leading-relaxed"
              />
            ) : (
              <div className="whitespace-pre-line rounded-xl bg-slate-50 p-4 text-sm leading-relaxed text-slate-900">
                {u.content}
              </div>
            )}

            <div className="mt-4 flex flex-wrap items-center gap-2">
              {!u.share_unlocked && isSenior && (
                <button
                  type="button"
                  onClick={() => handleApprove(u)}
                  className="flex min-h-[42px] items-center gap-1.5 rounded-xl bg-emerald-700 px-4 py-2 text-xs font-bold text-white hover:bg-emerald-800"
                >
                  <ShieldCheck className="h-4 w-4" />
                  Approve Update (Unlock Share)
                </button>
              )}

              {!u.share_unlocked && !isSenior && (
                <span className="text-xs font-semibold text-amber-800">
                  Awaiting Senior Advocate approval before sharing.
                </span>
              )}

              {u.share_unlocked && (
                <>
                  <button
                    type="button"
                    onClick={() => handleCopy(u)}
                    className="flex min-h-[42px] items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-4 py-2 text-xs font-bold text-slate-800 hover:bg-slate-100"
                  >
                    {copiedId === u.id ? (
                      <Check className="h-4 w-4 text-emerald-600" />
                    ) : (
                      <Copy className="h-4 w-4" />
                    )}
                    {copiedId === u.id ? "Copied!" : "Copy Text"}
                  </button>
                  {u.whatsapp_url && (
                    <a
                      href={u.whatsapp_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="flex min-h-[42px] items-center gap-1.5 rounded-xl bg-emerald-600 px-4 py-2 text-xs font-bold text-white hover:bg-emerald-700"
                    >
                      <MessageSquareShare className="h-4 w-4" />
                      Share on WhatsApp
                    </a>
                  )}
                </>
              )}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
