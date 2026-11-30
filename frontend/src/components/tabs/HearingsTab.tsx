"use client";

import React, { useState } from "react";
import { Calendar, CheckCircle2, Gavel, Sparkles } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { HearingExtractionPreview, HearingItem } from "@/lib/types";
import VoiceDictateButton from "@/components/VoiceDictateButton";

interface HearingsTabProps {
  caseId: string;
  caseLanguage?: string;
  hearings: HearingItem[];
  onConfirmed: () => void;
}

const SAMPLE_DICTATION =
  "Today before Pune Civil Court, opposing counsel requested time to file reply on our injunction application. Judge directed both sides to submit survey sketches and 7/12 extract within 10 days. Interim order of status quo granted until the next hearing next Friday. Pending tasks: collect certified 7/12 extract from Kothrud tehsildar office and file compliance affidavit.";

export default function HearingsTab({
  caseId,
  caseLanguage,
  hearings,
  onConfirmed,
}: HearingsTabProps) {
  const [dictation, setDictation] = useState("");
  const [extracting, setExtracting] = useState(false);
  const [preview, setPreview] = useState<HearingExtractionPreview | null>(null);
  const [nextDate, setNextDate] = useState("");
  const [orders, setOrders] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleExtract = async () => {
    if (!dictation.trim()) return;
    setExtracting(true);
    setError(null);
    try {
      const res = await apiFetch<HearingExtractionPreview>(
        `/api/cases/${caseId}/hearings/extract`,
        {
          method: "POST",
          body: JSON.stringify({ dictation_text: dictation }),
        }
      );
      setPreview(res);
      setNextDate(res.next_hearing_date || "");
      setOrders(res.orders_passed || "");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Extraction failed");
    } finally {
      setExtracting(false);
    }
  };

  const handleConfirm = async () => {
    if (!preview) return;
    setConfirming(true);
    setError(null);
    try {
      await apiFetch(`/api/cases/${caseId}/hearings/confirm`, {
        method: "POST",
        body: JSON.stringify({
          court_directions: preview.court_directions,
          next_hearing_date: nextDate || null,
          orders_passed: orders || null,
          arguments_made: preview.arguments_made,
          pending_tasks: preview.pending_tasks,
          notes: dictation,
        }),
      });
      setPreview(null);
      setDictation("");
      onConfirmed();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Confirmation failed");
    } finally {
      setConfirming(false);
    }
  };

  return (
    <div className="space-y-6">
      {/* Post-Hearing Dictation Extractor */}
      <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-lg font-bold text-slate-900">
              Post-Hearing Update Dictation
            </h3>
            <p className="text-xs text-slate-600">
              Dictate or enter proceedings. AI extracts directions, next hearing date,
              orders, and tasks for your confirmation.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <VoiceDictateButton
              contextHint="hearing"
              languageHint={caseLanguage}
              label="Dictate Hearing"
              onTranscript={(text) =>
                setDictation((prev) => (prev.trim() ? `${prev.trim()} ${text}` : text))
              }
            />
            <button
              type="button"
              onClick={() => setDictation(SAMPLE_DICTATION)}
              className="min-h-[44px] rounded-xl border border-amber-400 bg-amber-50 px-3.5 py-1.5 text-xs font-bold text-amber-950 hover:bg-amber-100"
            >
              Load Sample Dictation
            </button>
          </div>
        </div>

        <textarea
          rows={4}
          value={dictation}
          onChange={(e) => setDictation(e.target.value)}
          placeholder="Dictate what happened in court today, judge's directions, next date, and follow-up tasks..."
          className="w-full rounded-xl border border-slate-300 p-3 text-sm text-slate-900"
        />

        {error && (
          <div className="mt-2 rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700">
            {error}
          </div>
        )}

        <div className="mt-3 flex justify-end">
          <button
            type="button"
            disabled={extracting || !dictation.trim()}
            onClick={handleExtract}
            className="flex min-h-[44px] items-center gap-2 rounded-xl bg-navy-900 px-5 py-2 text-sm font-bold text-white hover:bg-navy-800 disabled:opacity-40"
          >
            <Sparkles className="h-4 w-4 text-amber-400" />
            {extracting ? "Extracting..." : "Extract Hearing Update"}
          </button>
        </div>

        {preview && (
          <div className="mt-5 space-y-4 rounded-2xl border-2 border-amber-300 bg-amber-50/50 p-4">
            <div className="flex items-center justify-between">
              <span className="text-xs font-bold uppercase tracking-wide text-amber-900">
                {preview.ai_label}
              </span>
              <span className="text-xs font-semibold text-slate-600">
                Review &amp; Confirm before updating Case Header
              </span>
            </div>

            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              <div>
                <label className="mb-1 block text-xs font-bold text-slate-700">
                  Next Hearing Date (IST)
                </label>
                <input
                  type="date"
                  value={nextDate}
                  onChange={(e) => setNextDate(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-bold text-slate-700">
                  Orders Passed
                </label>
                <input
                  type="text"
                  value={orders}
                  onChange={(e) => setOrders(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm"
                />
              </div>
            </div>

            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              <div>
                <div className="mb-1 text-xs font-bold text-slate-700">
                  Court Directions
                </div>
                <ul className="list-disc space-y-1 pl-4 text-xs text-slate-800">
                  {preview.court_directions.map((d, i) => (
                    <li key={i}>{d}</li>
                  ))}
                </ul>
              </div>
              <div>
                <div className="mb-1 text-xs font-bold text-slate-700">
                  Tasks to Create
                </div>
                <ul className="list-disc space-y-1 pl-4 text-xs text-slate-800">
                  {preview.pending_tasks.map((t, i) => (
                    <li key={i}>{t}</li>
                  ))}
                </ul>
              </div>
            </div>

            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setPreview(null)}
                className="min-h-[42px] rounded-xl border border-slate-300 bg-white px-4 py-2 text-xs font-bold text-slate-700"
              >
                Discard
              </button>
              <button
                type="button"
                disabled={confirming}
                onClick={handleConfirm}
                className="flex min-h-[42px] items-center gap-1.5 rounded-xl bg-emerald-700 px-5 py-2 text-xs font-bold text-white hover:bg-emerald-800"
              >
                <CheckCircle2 className="h-4 w-4" />
                {confirming ? "Saving..." : "Confirm & Update Case"}
              </button>
            </div>
          </div>
        )}
      </div>

      {/* Hearings History */}
      <div className="space-y-3">
        {hearings.map((h) => (
          <div
            key={h.id}
            className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm"
          >
            <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Gavel className="h-4 w-4 text-navy-900" />
                <span className="font-bold text-slate-900">{h.hearing_date}</span>
              </div>
              <span
                className={`rounded-full px-2.5 py-0.5 text-xs font-bold uppercase ${
                  h.status === "scheduled"
                    ? "bg-sky-100 text-sky-900"
                    : "bg-emerald-100 text-emerald-900"
                }`}
              >
                {h.status}
              </span>
            </div>
            {h.orders_passed && (
              <p className="mb-2 rounded-lg bg-slate-100 px-3 py-2 text-xs font-semibold text-slate-900">
                Order: {h.orders_passed}
              </p>
            )}
            {h.court_directions.length > 0 && (
              <ul className="list-disc space-y-1 pl-5 text-xs text-slate-700">
                {h.court_directions.map((d, idx) => (
                  <li key={idx}>{d}</li>
                ))}
              </ul>
            )}
            {h.next_hearing_date && (
              <div className="mt-2 inline-flex items-center gap-1 text-xs font-bold text-sky-800">
                <Calendar className="h-3.5 w-3.5" />
                Next Date: {h.next_hearing_date}
              </div>
            )}
            {h.notes && <p className="mt-2 text-xs text-slate-500">{h.notes}</p>}
          </div>
        ))}
      </div>
    </div>
  );
}
