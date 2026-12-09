"use client";

import * as React from "react";
import { useRouter } from "next/navigation";
import { CalendarClock, CircleHelp, FolderOpen, Gavel, Languages, ListChecks, MessageSquareText, Plus, Quote } from "lucide-react";
import { apiFetch, errorMessage } from "@/lib/api";
import type { VoiceCommandPreview } from "@/lib/types";
import { NEW_CASE_PREFILL_KEY } from "@/lib/recent";
import { languageName } from "@/lib/languages";
import { cn } from "@/lib/utils";
import {
  Badge,
  Button,
  Dialog,
  DialogBody,
  DialogContent,
  DialogFooter,
  DialogHeader,
  Field,
  Input,
  Notice,
  Segmented,
  Select,
  toast,
} from "@/components/ui";
import { VoiceInput } from "@/components/voice";
import { askAssistant } from "@/components/case/assistant/scope";

type Priority = "low" | "medium" | "high";

interface Props {
  preview: VoiceCommandPreview | null;
  onClose: () => void;
  /** Called after a task was created (case id). */
  onSaved?: (caseId: string) => void;
}

const INTENT_META: Record<string, { title: string; icon: React.ReactNode; description: string }> = {
  create_task: { title: "Add a task", icon: <ListChecks />, description: "Check the details, then add it to the case." },
  set_reminder: { title: "Set a reminder", icon: <CalendarClock />, description: "Reminders are saved as tasks with a due date." },
  add_hearing: { title: "Record a hearing date", icon: <Gavel />, description: "Opens the case's hearings with these details filled in." },
  open_case: { title: "Open a case", icon: <FolderOpen />, description: "Choose the case you meant." },
  create_case: { title: "Start a new case", icon: <Plus />, description: "The new case form opens with what you said filled in." },
  ask_question: { title: "Ask about a case", icon: <MessageSquareText />, description: "Opens the case assistant with your question." },
  translate: { title: "Read in another language", icon: <Languages />, description: "Opens the case in the language you asked for." },
  unknown: { title: "Not sure what to do", icon: <CircleHelp />, description: "You can still save it as a task, or try rephrasing." },
};

export function VoiceCommandDialog({ preview, onClose, onSaved }: Props) {
  const router = useRouter();
  const open = !!preview;
  const intent = preview?.intent ?? "unknown";
  const meta = INTENT_META[intent] ?? INTENT_META.unknown;

  const cases = preview?.available_cases ?? [];
  const candidates = preview?.candidates ?? [];
  const matchedId = preview?.matched_case_id ?? "";

  const [caseId, setCaseId] = React.useState("");
  const [title, setTitle] = React.useState("");
  const [dueDate, setDueDate] = React.useState("");
  const [priority, setPriority] = React.useState<Priority>("medium");
  const [hearingDate, setHearingDate] = React.useState("");
  const [purpose, setPurpose] = React.useState("");
  const [saving, setSaving] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  React.useEffect(() => {
    if (!preview) return;
    // Never silently pick a case: only preselect an unambiguous match.
    setCaseId(preview.matched_case_id ?? "");
    setTitle(preview.task_title ?? "");
    setDueDate(preview.due_date ?? "");
    setPriority((preview.priority as Priority) || "medium");
    setHearingDate(preview.hearing_date ?? preview.due_date ?? "");
    setPurpose(preview.hearing_purpose ?? "");
    setError(null);
    setSaving(false);
  }, [preview]);

  const selectedCase = cases.find((c) => c.id === caseId) || candidates.find((c) => c.id === caseId);
  const caseOptions = cases.map((c) => ({
    value: c.id,
    label: `${c.case_number} · ${c.title}`,
    description: c.client_name ? `Client: ${c.client_name}` : undefined,
  }));

  const needsCase = intent !== "create_case";
  const isTask = intent === "create_task" || intent === "set_reminder" || intent === "unknown";

  const go = (path: string) => {
    onClose();
    router.push(path);
  };

  const saveTask = async () => {
    if (!caseId) return setError("Choose the case this task belongs to.");
    if (!title.trim()) return setError("Add a short title for the task.");
    setSaving(true);
    setError(null);
    try {
      await apiFetch(`/api/cases/${caseId}/tasks`, {
        method: "POST",
        body: JSON.stringify({
          title: title.trim(),
          due_date: dueDate || null,
          priority,
          source: "ai_suggested",
          ai_confirmed: true,
        }),
      });
      const c = selectedCase;
      toast.success(intent === "set_reminder" ? "Reminder set" : "Task added", {
        description: c ? `${c.case_number} · ${title.trim()}` : title.trim(),
        action: { label: "View", onClick: () => router.push(`/cases/${caseId}?tab=tasks`) },
      });
      onClose();
      onSaved?.(caseId);
    } catch (err) {
      setError(errorMessage(err, "Couldn't add the task. Please try again."));
    } finally {
      setSaving(false);
    }
  };

  const primary = () => {
    if (isTask) return saveTask();
    if (intent === "create_case") {
      try {
        sessionStorage.setItem(NEW_CASE_PREFILL_KEY, JSON.stringify({ fields: preview?.case_fields ?? {}, transcript: preview?.original_text ?? "" }));
      } catch {
        // storage unavailable: the form simply opens empty
      }
      return go("/?new=voice-prefill");
    }
    if (!caseId) return setError("Choose a case first.");
    if (intent === "open_case") return go(`/cases/${caseId}`);
    if (intent === "add_hearing") {
      const q = new URLSearchParams({ tab: "hearings" });
      if (hearingDate) q.set("hearing_date", hearingDate);
      if (purpose) q.set("purpose", purpose);
      return go(`/cases/${caseId}?${q.toString()}`);
    }
    if (intent === "ask_question") {
      const question = preview?.question || preview?.original_text || "";
      // Already on that case: ask in the open conversation instead of reloading the page.
      if (typeof window !== "undefined" && window.location.pathname === `/cases/${caseId}`) {
        onClose();
        return askAssistant(question);
      }
      return go(`/cases/${caseId}?ask=${encodeURIComponent(question)}`);
    }
    if (intent === "translate") return go(`/cases/${caseId}?read=${encodeURIComponent(preview?.target_language || "")}`);
  };

  const primaryLabel =
    intent === "set_reminder"
      ? "Set reminder"
      : isTask
        ? "Add task"
        : intent === "create_case"
          ? "Continue to new case"
          : intent === "add_hearing"
            ? "Open hearings"
            : intent === "ask_question"
              ? "Ask"
              : intent === "translate"
                ? "Open"
                : "Open case";

  const spoken = preview?.original_text?.trim();

  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent size="md">
        <DialogHeader title={meta.title} description={meta.description} icon={meta.icon} />
        <DialogBody className="space-y-4">
          {spoken && (
            <div className="flex gap-2 rounded-lg border border-border bg-surface-muted px-3 py-2.5 text-sm text-fg-muted">
              <Quote className="mt-0.5 size-3.5 shrink-0 text-fg-faint" aria-hidden />
              <p className="min-w-0">{spoken}</p>
            </div>
          )}

          {intent === "unknown" && (
            <Notice tone="info" title="Didn't catch an action">
              {preview?.message || "Try something like “Remind me to file the reply in the Patil case by Friday” or “Open the Deshmukh case”. You can also save this as a task below."}
            </Notice>
          )}

          {/* Case choice */}
          {needsCase && (
            <div className="space-y-2">
              {candidates.length > 0 && !matchedId ? (
                <Field label="Which case did you mean?" required>
                  <div className="grid gap-2" role="radiogroup">
                    {candidates.map((c) => (
                      <button
                        key={c.id}
                        type="button"
                        role="radio"
                        aria-checked={caseId === c.id}
                        onClick={() => setCaseId(c.id)}
                        className={cn(
                          "flex w-full items-start justify-between gap-3 rounded-lg border px-3 py-2.5 text-left transition-colors",
                          caseId === c.id ? "border-primary bg-primary-soft/60 ring-1 ring-primary" : "border-border bg-surface hover:border-border-strong hover:bg-surface-muted",
                        )}
                      >
                        <span className="min-w-0">
                          <span className="block truncate text-sm font-medium text-fg">{c.title}</span>
                          <span className="block truncate text-xs text-fg-subtle">
                            {c.case_number}
                            {c.client_name ? ` · ${c.client_name}` : ""}
                          </span>
                        </span>
                        {c.reason && <span className="shrink-0 text-2xs text-fg-subtle">{c.reason}</span>}
                      </button>
                    ))}
                  </div>
                </Field>
              ) : (
                <Field
                  label="Case"
                  required
                  hint={
                    matchedId && preview?.case_query
                      ? `Matched from “${preview.case_query}”. Change it if that's wrong.`
                      : cases.length === 0
                        ? "You don't have any open cases yet."
                        : undefined
                  }
                >
                  <Select value={caseId} onValueChange={setCaseId} options={caseOptions} placeholder="Choose a case" />
                </Field>
              )}
            </div>
          )}

          {isTask && (
            <>
              <Field label={intent === "set_reminder" ? "Remind me to" : "Task"} required>
                <VoiceInput value={title} onValueChange={setTitle} contextHint="task" placeholder="e.g. Collect certified copy of the order" />
              </Field>
              <div className="grid gap-4 sm:grid-cols-[1fr_auto]">
                <Field label="Due date" hint="Dates are in India time.">
                  <Input type="date" value={dueDate} onChange={(e) => setDueDate(e.target.value)} />
                </Field>
                <Field label="Priority">
                  <Segmented<Priority>
                    value={priority}
                    onValueChange={setPriority}
                    options={[
                      { value: "low", label: "Low" },
                      { value: "medium", label: "Medium" },
                      { value: "high", label: "High" },
                    ]}
                  />
                </Field>
              </div>
            </>
          )}

          {intent === "add_hearing" && (
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Hearing date">
                <Input type="date" value={hearingDate} onChange={(e) => setHearingDate(e.target.value)} />
              </Field>
              <Field label="Purpose" optional>
                <Input value={purpose} onChange={(e) => setPurpose(e.target.value)} placeholder="e.g. Arguments on stay" />
              </Field>
            </div>
          )}

          {intent === "ask_question" && preview?.question && (
            <Field label="Question">
              <p className="rounded-md border border-border bg-surface-muted px-3 py-2 text-sm">{preview.question}</p>
            </Field>
          )}

          {intent === "translate" && preview?.target_language && (
            <p className="text-sm text-fg-muted">
              Read in <Badge tone="primary">{languageName(preview.target_language)}</Badge>
            </p>
          )}

          {intent === "create_case" && preview?.case_fields && (
            <dl className="grid gap-x-4 gap-y-2 rounded-lg border border-border bg-surface-muted p-3 sm:grid-cols-2">
              {Object.entries(preview.case_fields)
                .map(([k, v]) => [k, typeof v === "string" || v === null ? v : v?.value] as const)
                .filter(([, v]) => !!v)
                .map(([k, v]) => (
                  <div key={k} className="min-w-0">
                    <dt className="text-2xs uppercase tracking-wide text-fg-subtle">{k.replace(/_/g, " ")}</dt>
                    <dd className="truncate text-sm text-fg">{v}</dd>
                  </div>
                ))}
            </dl>
          )}

          {error && <Notice tone="danger">{error}</Notice>}
          <p className="text-2xs text-fg-subtle">AI-assisted · Advocate to verify</p>
        </DialogBody>
        <DialogFooter>
          <Button variant="ghost" onClick={onClose} disabled={saving}>
            Cancel
          </Button>
          <Button variant="primary" onClick={() => void primary()} loading={saving} disabled={needsCase && !caseId && cases.length + candidates.length === 0}>
            {primaryLabel}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export default VoiceCommandDialog;
