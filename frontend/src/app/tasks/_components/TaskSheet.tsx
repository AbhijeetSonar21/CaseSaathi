"use client";

import * as React from "react";
import Link from "next/link";
import { ListChecks, Trash2, X } from "lucide-react";
import { AiLabel } from "@/components/common/AiLabel";
import { HistoryButton } from "@/components/history/VersionHistory";
import { addDaysISO, cleanDictation, parseSpokenDate, todayIST } from "@/components/cases/caseUtils";
import { VoiceField } from "@/components/cases/VoiceField";
import { isUnconfirmedSuggestion, type AllTask } from "@/components/cases/types";
import { DictateButton, VoiceTextarea } from "@/components/voice";
import {
  Button,
  Field,
  Input,
  Notice,
  Segmented,
  Select,
  Sheet,
  SheetBody,
  SheetContent,
  SheetFooter,
  SheetHeader,
  toast,
  useConfirm,
} from "@/components/ui";
import { apiFetch, errorMessage } from "@/lib/api";
import { caseApi, invalidate, useApi } from "@/lib/data";
import type { CaseDetail, CaseSummary } from "@/lib/types";

const NONE = "none";
type Priority = "high" | "medium" | "low";
type Status = "pending" | "in_progress" | "completed";

export interface TaskSheetProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** The task to edit; omit to add a new one. */
  task?: AllTask | null;
  cases: CaseSummary[];
  defaultCaseId?: string;
  currentUserId?: string;
  onChanged?: () => void;
}

/** Add a task, or edit one: title (spoken or typed), case, due date, priority, assignee and notes. */
export function TaskSheet({ open, onOpenChange, task, cases, defaultCaseId, currentUserId, onChanged }: TaskSheetProps) {
  const confirm = useConfirm();
  const editing = !!task;
  const choices = React.useMemo(() => cases.filter((c) => !c.deleted_at && c.status !== "closed"), [cases]);

  const [title, setTitle] = React.useState("");
  const [caseId, setCaseId] = React.useState("");
  const [due, setDue] = React.useState("");
  const [priority, setPriority] = React.useState<Priority>("medium");
  const [status, setStatus] = React.useState<Status>("pending");
  const [assignee, setAssignee] = React.useState(NONE);
  const [notes, setNotes] = React.useState("");
  const [dictated, setDictated] = React.useState(false);
  const [dateHeard, setDateHeard] = React.useState<string | null>(null);
  const [errors, setErrors] = React.useState<{ title?: string; case?: string }>({});
  const [formError, setFormError] = React.useState<string | null>(null);
  const [saving, setSaving] = React.useState(false);
  const [deleting, setDeleting] = React.useState(false);

  // Fresh values every time the sheet opens.
  React.useEffect(() => {
    if (!open) return;
    setTitle(task?.title ?? "");
    setCaseId(task?.case_id ?? defaultCaseId ?? (choices.length === 1 ? choices[0].id : ""));
    setDue(task?.due_date ?? "");
    setPriority((task?.priority as Priority) ?? "medium");
    setStatus((task?.status as Status) ?? "pending");
    setAssignee(task ? task.assigned_to ?? NONE : currentUserId ?? NONE);
    setNotes(task?.description ?? "");
    setDictated(false);
    setDateHeard(null);
    setErrors({});
    setFormError(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, task?.id]);

  // People on the chosen case (the server only lets you assign someone who is on it).
  const { data: caseDetail, isLoading: peopleLoading } = useApi<CaseDetail>(open && caseId ? caseApi(caseId).detail : null);
  const people = caseDetail?.participants ?? [];

  const selectedCase = cases.find((c) => c.id === caseId);
  const assigneeOptions = React.useMemo(() => {
    const named = people.map((p) => ({ value: p.user_id, label: p.user_id === currentUserId ? `${p.full_name} (you)` : p.full_name }));
    const opts = editing ? [{ value: NONE, label: "Unassigned" }, ...named] : named;
    // Until the team has loaded, keep the current choice visible instead of an empty box.
    if (!opts.some((o) => o.value === assignee)) {
      if (assignee === currentUserId) opts.unshift({ value: assignee, label: "Me" });
      else if (task?.assigned_to === assignee && task.assigned_to_name) opts.unshift({ value: assignee, label: task.assigned_to_name });
    }
    return opts;
  }, [people, editing, assignee, currentUserId, task]);
  const initialAssignee = task?.assigned_to ?? NONE;
  const dirty = editing
    ? title.trim() !== task!.title ||
      (due || "") !== (task!.due_date || "") ||
      priority !== task!.priority ||
      status !== task!.status ||
      assignee !== initialAssignee ||
      (notes.trim() || "") !== (task!.description || "")
    : !!(title.trim() || notes.trim() || due);

  const requestClose = async (next: boolean) => {
    if (next || saving || deleting) return onOpenChange(next);
    if (dirty) {
      const ok = await confirm({ title: "Discard your changes?", description: editing ? "The task stays as it was." : "This task won't be added.", confirmLabel: "Discard", tone: "danger" });
      if (!ok) return;
    }
    onOpenChange(false);
  };

  const save = async () => {
    const e: typeof errors = {};
    if (!title.trim()) e.title = "Enter what needs to be done";
    if (!editing && !caseId) e.case = "Choose the case this belongs to";
    setErrors(e);
    setFormError(null);
    if (Object.keys(e).length) return;

    setSaving(true);
    try {
      if (editing && task) {
        const body: Record<string, unknown> = { source: dictated ? "voice" : "manual" };
        if (title.trim() !== task.title) body.title = title.trim();
        if ((due || "") !== (task.due_date || "")) {
          if (due) body.due_date = due;
          else body.clear_due_date = true;
        }
        if (priority !== task.priority) body.priority = priority;
        if (status !== task.status) body.status = status;
        if (assignee !== initialAssignee) {
          if (assignee === NONE) body.clear_assignee = true;
          else body.assigned_to = assignee;
        }
        if ((notes.trim() || "") !== (task.description || "")) body.description = notes.trim();
        await apiFetch(`/api/tasks/${task.id}`, { method: "PATCH", body: JSON.stringify(body) });
        toast.success("Task saved");
      } else {
        await apiFetch(`/api/cases/${caseId}/tasks`, {
          method: "POST",
          body: JSON.stringify({
            title: title.trim(),
            description: notes.trim() || null,
            due_date: due || null,
            priority,
            assigned_to: assignee !== NONE ? assignee : undefined,
            source: dictated ? "voice" : "manual",
            ai_confirmed: true,
          }),
        });
        toast.success("Task added", { description: selectedCase ? `${selectedCase.case_number} · ${selectedCase.title}` : undefined });
      }
      await Promise.all([invalidate("/api/tasks"), invalidate("/api/cases")]);
      onChanged?.();
      onOpenChange(false);
    } catch (err) {
      const msg = errorMessage(err, "Couldn't save the task. Please try again.");
      setFormError(msg);
      toast.error(editing ? "Couldn't save the task" : "Couldn't add the task", { description: msg });
    } finally {
      setSaving(false);
    }
  };

  const remove = async () => {
    if (!task) return;
    const ok = await confirm({
      title: "Delete this task?",
      description: "It is removed from the case. Its history keeps the last version, so you can restore it from there.",
      confirmLabel: "Delete task",
      tone: "danger",
    });
    if (!ok) return;
    setDeleting(true);
    try {
      await apiFetch(`/api/tasks/${task.id}`, { method: "DELETE" });
      await Promise.all([invalidate("/api/tasks"), invalidate("/api/cases")]);
      toast.success("Task deleted");
      onChanged?.();
      onOpenChange(false);
    } catch (err) {
      toast.error("Couldn't delete the task", { description: errorMessage(err) });
    } finally {
      setDeleting(false);
    }
  };

  const quickDates = [
    { label: "Today", iso: todayIST() },
    { label: "Tomorrow", iso: addDaysISO(todayIST(), 1) },
    { label: "In a week", iso: addDaysISO(todayIST(), 7) },
  ];

  return (
    <Sheet open={open} onOpenChange={(o) => void requestClose(o)}>
      <SheetContent
        size="md"
        onOpenAutoFocus={(e) => {
          e.preventDefault();
          document.getElementById("task-title")?.focus();
        }}
      >
        <SheetHeader
          icon={<ListChecks />}
          title={editing ? "Edit task" : "Add a task"}
          description={editing ? undefined : "Speak or type what needs to be done."}
          meta={
            editing && task ? (
              <>
                <HistoryButton caseId={task.case_id} entityType="task" entityId={task.id} label="History" count={task.version_count} title="Task history" onRestored={() => { void invalidate("/api/tasks"); onChanged?.(); }} />
                {isUnconfirmedSuggestion(task) && <AiLabel />}
              </>
            ) : undefined
          }
        />
        <form
          className="flex min-h-0 flex-1 flex-col"
          noValidate
          onSubmit={(e) => {
            e.preventDefault();
            void save();
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
              e.preventDefault();
              void save();
            }
          }}
        >
          <SheetBody className="space-y-4">
            {formError && <Notice tone="danger">{formError}</Notice>}

            <Field label="Task" htmlFor="task-title" required error={errors.title}>
              <VoiceField
                id="task-title"
                value={title}
                onValueChange={(v) => {
                  setTitle(v);
                  if (errors.title) setErrors((x) => ({ ...x, title: undefined }));
                }}
                onDictated={() => setDictated(true)}
                transform={cleanDictation}
                contextHint="task"
                output="english"
                placeholder="Collect the certified 7/12 extract"
                autoFocus={!editing}
                autoComplete="off"
                aria-invalid={errors.title ? true : undefined}
                disabled={saving}
              />
            </Field>

            <Field label="Case" htmlFor="task-case" required error={errors.case}>
              {editing && task ? (
                <p className="text-sm text-fg">
                  <Link href={`/cases/${task.case_id}?tab=tasks&task=${task.id}`} className="font-medium text-primary hover:underline">
                    {selectedCase ? `${selectedCase.case_number} · ${selectedCase.title}` : "Open case"}
                  </Link>
                </p>
              ) : (
                <Select
                  id="task-case"
                  value={caseId}
                  onValueChange={(v) => {
                    setCaseId(v);
                    setAssignee(currentUserId ?? NONE);
                    setErrors((x) => ({ ...x, case: undefined }));
                  }}
                  placeholder="Choose a case"
                  options={choices.map((c) => ({ value: c.id, label: `${c.case_number} · ${c.title}` }))}
                  aria-label="Case"
                />
              )}
            </Field>

            <Field label="Due date" htmlFor="task-due" optional hint={dateHeard ?? undefined}>
              <div className="flex items-center gap-1.5">
                <Input id="task-due" type="date" value={due} onChange={(e) => { setDue(e.target.value); setDateHeard(null); }} disabled={saving} />
                <DictateButton
                  size="sm"
                  contextHint="task"
                  output="english"
                  tooltip="Say the date, e.g. “next Friday”"
                  disabled={saving}
                  onText={(t) => {
                    const iso = parseSpokenDate(t);
                    if (iso) {
                      setDue(iso);
                      setDateHeard(`Heard “${cleanDictation(t)}”`);
                      setDictated(true);
                    } else toast.message("Couldn't read a date", { description: `Heard “${cleanDictation(t)}”. Pick the date instead.` });
                  }}
                />
                {due && (
                  <Button variant="ghost" size="icon-sm" aria-label="Clear due date" onClick={() => { setDue(""); setDateHeard(null); }}>
                    <X />
                  </Button>
                )}
              </div>
              <div className="mt-1 flex flex-wrap gap-1.5">
                {quickDates.map((q) => (
                  <Button key={q.label} variant="secondary" size="xs" onClick={() => { setDue(q.iso); setDateHeard(null); }} disabled={saving}>
                    {q.label}
                  </Button>
                ))}
              </div>
            </Field>

            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Priority">
                <Segmented
                  aria-label="Priority"
                  value={priority}
                  onValueChange={setPriority}
                  className="w-full [&>button]:flex-1 [&>button]:justify-center"
                  options={[
                    { value: "high", label: "High" },
                    { value: "medium", label: "Medium" },
                    { value: "low", label: "Low" },
                  ]}
                />
              </Field>
              <Field label="Assigned to" htmlFor="task-assignee">
                <Select
                  id="task-assignee"
                  value={assignee}
                  onValueChange={setAssignee}
                  disabled={!caseId || saving}
                  placeholder={peopleLoading ? "Loading…" : "Choose a person"}
                  aria-label="Assigned to"
                  options={assigneeOptions}
                />
              </Field>
            </div>

            {editing && (
              <Field label="Status">
                <Segmented
                  aria-label="Status"
                  value={status}
                  onValueChange={setStatus}
                  className="w-full [&>button]:flex-1 [&>button]:justify-center"
                  options={[
                    { value: "pending", label: "To do" },
                    { value: "in_progress", label: "In progress" },
                    { value: "completed", label: "Done" },
                  ]}
                />
              </Field>
            )}

            <Field label="Notes" htmlFor="task-notes" optional>
              <VoiceTextarea
                id="task-notes"
                value={notes}
                onValueChange={(v) => {
                  setNotes(v);
                }}
                contextHint="note"
                output="spoken"
                rows={3}
                placeholder="Anything the person doing this should know"
                disabled={saving}
              />
            </Field>
          </SheetBody>
          <SheetFooter>
            {editing && (
              <Button variant="danger-ghost" className="mr-auto" onClick={() => void remove()} loading={deleting} disabled={saving}>
                <Trash2 /> Delete
              </Button>
            )}
            <Button variant="ghost" onClick={() => void requestClose(false)} disabled={saving || deleting}>
              Cancel
            </Button>
            <Button type="submit" variant="primary" loading={saving} disabled={deleting || (editing && !dirty)}>
              {editing ? "Save changes" : "Add task"}
            </Button>
          </SheetFooter>
        </form>
      </SheetContent>
    </Sheet>
  );
}
