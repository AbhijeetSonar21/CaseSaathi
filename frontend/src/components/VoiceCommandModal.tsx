"use client";

import React, { useState } from "react";
import { Calendar, CheckCircle2, Sparkles, X } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { VoiceCommandPreview } from "@/lib/types";

interface VoiceCommandModalProps {
  preview: VoiceCommandPreview;
  onClose: () => void;
  onSaved: (caseId: string) => void;
}

export default function VoiceCommandModal({
  preview,
  onClose,
  onSaved,
}: VoiceCommandModalProps) {
  const [selectedCaseId, setSelectedCaseId] = useState<string>(
    preview.matched_case_id || preview.available_cases[0]?.id || ""
  );
  const [taskTitle, setTaskTitle] = useState<string>(preview.task_title);
  const [dueDate, setDueDate] = useState<string>(preview.due_date || "");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleConfirm = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedCaseId || !taskTitle.trim()) {
      setError("Please choose a case and enter a task title.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await apiFetch(`/api/cases/${selectedCaseId}/tasks`, {
        method: "POST",
        body: JSON.stringify({
          title: taskTitle.trim(),
          due_date: dueDate || null,
          priority: "high",
          source: "ai_suggested",
          ai_confirmed: true,
        }),
      });
      onSaved(selectedCaseId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save task");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/70 p-4 backdrop-blur-sm">
      <div className="w-full max-w-lg rounded-2xl border border-slate-200 bg-white shadow-2xl">
        <div className="flex items-center justify-between border-b border-slate-200 bg-navy-900 px-5 py-4 text-white rounded-t-2xl">
          <div className="flex items-center gap-2">
            <Sparkles className="h-5 w-5 text-amber-400" />
            <h3 className="text-base font-semibold">Confirm Voice Command</h3>
          </div>
          <button
            onClick={onClose}
            className="rounded-lg p-1 text-slate-300 hover:bg-slate-800 hover:text-white"
            aria-label="Close modal"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <form onSubmit={handleConfirm} className="space-y-4 p-5">
          <div className="flex items-center justify-between rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs font-medium text-amber-900">
            <span>{preview.ai_label}</span>
            <span className="rounded bg-amber-100 px-2 py-0.5 uppercase tracking-wide">
              {preview.intent.replace("_", " ")}
            </span>
          </div>

          {error && (
            <div className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
              {error}
            </div>
          )}

          <div>
            <label className="mb-1 block text-xs font-semibold uppercase tracking-wide text-slate-600">
              Matched Case
            </label>
            <select
              value={selectedCaseId}
              onChange={(e) => setSelectedCaseId(e.target.value)}
              className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm font-medium text-slate-900"
            >
              {preview.available_cases.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.case_number} — {c.title}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="mb-1 block text-xs font-semibold uppercase tracking-wide text-slate-600">
              Task / Reminder Title
            </label>
            <input
              type="text"
              value={taskTitle}
              onChange={(e) => setTaskTitle(e.target.value)}
              className="w-full rounded-xl border border-slate-300 px-3 py-2.5 text-sm text-slate-900"
              required
            />
          </div>

          <div>
            <label className="mb-1 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-slate-600">
              <Calendar className="h-3.5 w-3.5" />
              Due Date (IST / Asia-Kolkata, Ref: {preview.ist_reference_date})
            </label>
            <input
              type="date"
              value={dueDate}
              onChange={(e) => setDueDate(e.target.value)}
              className="w-full rounded-xl border border-slate-300 px-3 py-2.5 text-sm text-slate-900"
            />
          </div>

          <div className="flex items-center justify-end gap-3 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="min-h-[44px] rounded-xl border border-slate-300 px-4 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-100"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saving}
              className="flex min-h-[44px] items-center gap-2 rounded-xl bg-navy-900 px-5 py-2 text-sm font-semibold text-white hover:bg-navy-800 disabled:opacity-50"
            >
              <CheckCircle2 className="h-4 w-4 text-amber-400" />
              {saving ? "Saving..." : "Confirm & Save Task"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
