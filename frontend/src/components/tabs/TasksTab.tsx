"use client";

import React, { useState } from "react";
import { Check, CheckCircle2, Clock, Plus, Sparkles, Trash2 } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { TaskItem } from "@/lib/types";
import VoiceDictateButton from "@/components/VoiceDictateButton";

interface TasksTabProps {
  caseId: string;
  caseLanguage?: string;
  tasks: TaskItem[];
  onRefresh: () => void;
}

export default function TasksTab({
  caseId,
  caseLanguage,
  tasks,
  onRefresh,
}: TasksTabProps) {
  const [title, setTitle] = useState("");
  const [dueDate, setDueDate] = useState("");
  const [priority, setPriority] = useState<"high" | "medium" | "low">("medium");
  const [adding, setAdding] = useState(false);

  const proposedAiTasks = tasks.filter(
    (t) => t.source === "ai_suggested" && !t.ai_confirmed
  );
  const confirmedTasks = tasks.filter(
    (t) => t.source === "manual" || t.ai_confirmed
  );

  const handleAdd = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!title.trim()) return;
    setAdding(true);
    try {
      await apiFetch(`/api/cases/${caseId}/tasks`, {
        method: "POST",
        body: JSON.stringify({
          title: title.trim(),
          due_date: dueDate || null,
          priority,
          source: "manual",
          ai_confirmed: true,
        }),
      });
      setTitle("");
      setDueDate("");
      onRefresh();
    } finally {
      setAdding(false);
    }
  };

  const handleConfirmAi = async (taskId: string) => {
    await apiFetch(`/api/tasks/${taskId}`, {
      method: "PATCH",
      body: JSON.stringify({ confirm_ai: true }),
    });
    onRefresh();
  };

  const handleToggleDone = async (task: TaskItem) => {
    const nextStatus = task.status === "completed" ? "pending" : "completed";
    await apiFetch(`/api/tasks/${task.id}`, {
      method: "PATCH",
      body: JSON.stringify({ status: nextStatus }),
    });
    onRefresh();
  };

  const handleDelete = async (taskId: string) => {
    await apiFetch(`/api/tasks/${taskId}`, { method: "DELETE" });
    onRefresh();
  };

  return (
    <div className="space-y-6">
      {/* AI Proposed Tasks awaiting 1-click confirmation */}
      {proposedAiTasks.length > 0 && (
        <div className="rounded-2xl border-2 border-amber-300 bg-amber-50 p-4 shadow-sm">
          <div className="mb-3 flex items-center gap-2 text-sm font-bold text-amber-950">
            <Sparkles className="h-4 w-4 text-amber-700" />
            AI-Suggested Tasks Awaiting 1-Click Confirmation (AI-assisted: advocate to verify)
          </div>
          <div className="space-y-2">
            {proposedAiTasks.map((t) => (
              <div
                key={t.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-200 bg-white px-4 py-3"
              >
                <span className="text-sm font-medium text-slate-900">{t.title}</span>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => handleConfirmAi(t.id)}
                    className="inline-flex min-h-[38px] items-center gap-1.5 rounded-lg bg-emerald-700 px-3 py-1.5 text-xs font-bold text-white hover:bg-emerald-800"
                  >
                    <Check className="h-3.5 w-3.5" />
                    Confirm Task
                  </button>
                  <button
                    type="button"
                    onClick={() => handleDelete(t.id)}
                    className="min-h-[38px] rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs font-semibold text-slate-600 hover:bg-slate-100"
                  >
                    Dismiss
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Add Manual Task */}
      <form
        onSubmit={handleAdd}
        className="flex flex-wrap items-end gap-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm"
      >
        <div className="min-w-[220px] flex-1">
          <label className="mb-1 block text-xs font-semibold text-slate-600">
            New Task
          </label>
          <div className="flex items-start gap-2">
            <input
              type="text"
              required
              placeholder="e.g., Collect certified copy of Sale Deed"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              className="flex-1 rounded-xl border border-slate-300 px-3 py-2 text-sm"
            />
            <VoiceDictateButton
              compact
              contextHint="task"
              languageHint={caseLanguage}
              label="Dictate"
              onTranscript={(text) => setTitle(text)}
            />
          </div>
        </div>
        <div>
          <label className="mb-1 block text-xs font-semibold text-slate-600">
            Due Date
          </label>
          <input
            type="date"
            value={dueDate}
            onChange={(e) => setDueDate(e.target.value)}
            className="rounded-xl border border-slate-300 px-3 py-2 text-sm"
          />
        </div>
        <div>
          <label className="mb-1 block text-xs font-semibold text-slate-600">
            Priority
          </label>
          <select
            value={priority}
            onChange={(e) => setPriority(e.target.value as "high" | "medium" | "low")}
            className="rounded-xl border border-slate-300 px-3 py-2 text-sm"
          >
            <option value="high">High</option>
            <option value="medium">Medium</option>
            <option value="low">Low</option>
          </select>
        </div>
        <button
          type="submit"
          disabled={adding}
          className="flex min-h-[42px] items-center gap-1.5 rounded-xl bg-navy-900 px-4 py-2 text-sm font-bold text-white hover:bg-navy-800"
        >
          <Plus className="h-4 w-4 text-amber-400" />
          Add Task
        </button>
      </form>

      {/* Active & Completed Tasks */}
      <div className="divide-y divide-slate-100 rounded-2xl border border-slate-200 bg-white shadow-sm">
        {confirmedTasks.length === 0 ? (
          <div className="p-8 text-center text-sm text-slate-500">
            No tasks yet. Add one above or use the Global Voice Command Bar.
          </div>
        ) : (
          confirmedTasks.map((t) => (
            <div
              key={t.id}
              className="flex flex-wrap items-center justify-between gap-3 p-4"
            >
              <div className="flex items-start gap-3">
                <button
                  type="button"
                  onClick={() => handleToggleDone(t)}
                  className={`mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-lg border-2 ${
                    t.status === "completed"
                      ? "border-emerald-600 bg-emerald-600 text-white"
                      : "border-slate-300 bg-white hover:border-navy-900"
                  }`}
                >
                  {t.status === "completed" && <CheckCircle2 className="h-4 w-4" />}
                </button>
                <div>
                  <div
                    className={`text-sm font-semibold ${
                      t.status === "completed"
                        ? "text-slate-400 line-through"
                        : "text-slate-900"
                    }`}
                  >
                    {t.title}
                  </div>
                  <div className="mt-1 flex flex-wrap items-center gap-2 text-xs">
                    {t.due_date && (
                      <span
                        className={`inline-flex items-center gap-1 font-semibold ${
                          t.is_overdue ? "text-red-700" : "text-slate-600"
                        }`}
                      >
                        <Clock className="h-3.5 w-3.5" />
                        {t.is_overdue ? `OVERDUE (${t.due_date})` : t.due_date}
                      </span>
                    )}
                    <span className="rounded bg-slate-100 px-2 py-0.5 font-semibold uppercase text-slate-700">
                      {t.priority}
                    </span>
                  </div>
                </div>
              </div>
              <button
                type="button"
                onClick={() => handleDelete(t.id)}
                className="rounded-lg p-2 text-slate-400 hover:bg-red-50 hover:text-red-600"
                title="Delete task"
              >
                <Trash2 className="h-4 w-4" />
              </button>
            </div>
          ))
        )}
      </div>
    </div>
  );
}
