"use client";

import * as React from "react";
import { CheckSquare, Trash2, X } from "lucide-react";
import { apiFetch, errorMessage } from "@/lib/api";
import { useCase } from "@/components/case/CaseContext";
import {
  Button,
  Field,
  Input,
  Select,
  Sheet,
  SheetBody,
  SheetContent,
  SheetFooter,
  SheetHeader,
  toast,
  useConfirm,
} from "@/components/ui";
import { DictateButton } from "@/components/voice";
import { SmartEditor } from "@/components/editor";
import { ChangedByLine, HistoryButton } from "@/components/history/VersionHistory";
import { AiLabel } from "@/components/common/AiLabel";
import { useEditSource } from "@/components/case/facts/common";
import type { TaskRow } from "@/components/case/facts/types";
import { NONE, PRIORITY_OPTIONS, STATUS_OPTIONS } from "./taskUtils";

const VERB: Record<string, string> = {
  created: "Added",
  edited: "Edited",
  status_changed: "Status changed",
  confirmed: "Confirmed",
  restored: "Restored",
};

export function TaskSheet({
  task,
  open,
  onOpenChange,
  onSaved,
  onDelete,
  onRestored,
}: {
  task: TaskRow;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSaved: (t: TaskRow) => void;
  onDelete: (t: TaskRow) => void;
  onRestored: () => void;
}) {
  const { caseId, data, can } = useCase();
  const confirm = useConfirm();
  const people = data?.participants ?? [];

  const [title, setTitle] = React.useState(task.title);
  const [description, setDescription] = React.useState(task.description ?? "");
  const [due, setDue] = React.useState(task.due_date ?? "");
  const [priority, setPriority] = React.useState<string>(task.priority);
  const [status, setStatus] = React.useState<string>(task.status);
  const [assignee, setAssignee] = React.useState<string>(task.assigned_to ?? NONE);
  const [titleSpoken, setTitleSpoken] = React.useState(false);
  const edit = useEditSource();
  const [saving, setSaving] = React.useState(false);

  // Start from the saved task each time the sheet opens.
  React.useEffect(() => {
    if (!open) return;
    setTitle(task.title);
    setDescription(task.description ?? "");
    setDue(task.due_date ?? "");
    setPriority(task.priority);
    setStatus(task.status);
    setAssignee(task.assigned_to ?? NONE);
    setTitleSpoken(false);
    edit.reset();
  }, [open, task, edit]);

  const dirty =
    title.trim() !== task.title ||
    (description ?? "") !== (task.description ?? "") ||
    due !== (task.due_date ?? "") ||
    priority !== task.priority ||
    status !== task.status ||
    assignee !== (task.assigned_to ?? NONE);

  const requestClose = async () => {
    if (dirty && !(await confirm({ title: "Discard your changes?", description: "What you changed on this task hasn't been saved.", confirmLabel: "Discard", cancelLabel: "Keep editing" }))) return;
    onOpenChange(false);
  };

  const save = async () => {
    if (!title.trim()) {
      toast.error("The task needs a title");
      return;
    }
    const body: Record<string, unknown> = {};
    if (title.trim() !== task.title) body.title = title.trim();
    if ((description ?? "") !== (task.description ?? "")) body.description = description;
    if (status !== task.status) body.status = status;
    if (priority !== task.priority) body.priority = priority;
    if (due !== (task.due_date ?? "")) {
      if (due) body.due_date = due;
      else body.clear_due_date = true;
    }
    if (assignee !== (task.assigned_to ?? NONE)) {
      if (assignee !== NONE) body.assigned_to = assignee;
      else body.clear_assignee = true;
    }
    if (!Object.keys(body).length) {
      onOpenChange(false);
      return;
    }
    const tracked = edit.get();
    const src = titleSpoken && body.title ? "voice" : "description" in body ? tracked.source : "manual";
    body.source = src;
    if (src === "selection_edit" && tracked.note) body.note = tracked.note;

    setSaving(true);
    try {
      const updated = await apiFetch<TaskRow>(`/api/tasks/${task.id}`, { method: "PATCH", body: JSON.stringify(body) });
      toast.success("Task updated", { description: updated.title });
      onSaved(updated);
      onOpenChange(false);
    } catch (err) {
      toast.error("Couldn't save the task", { description: errorMessage(err) });
    } finally {
      setSaving(false);
    }
  };

  const assigneeOptions = [
    { value: NONE, label: "Unassigned" },
    ...people.map((p) => ({ value: p.user_id, label: p.full_name })),
  ];
  // The current assignee may have left the team: keep them selectable so nothing silently changes.
  if (task.assigned_to && !assigneeOptions.some((o) => o.value === task.assigned_to)) {
    assigneeOptions.push({ value: task.assigned_to, label: task.assigned_to_name || "Former team member" });
  }

  return (
    <Sheet open={open} onOpenChange={(o) => (o ? onOpenChange(true) : void requestClose())}>
      <SheetContent size="md">
        <SheetHeader
          title="Task"
          description={task.source === "ai_suggested" ? undefined : "Change the details, status or owner."}
          icon={<CheckSquare />}
          meta={
            <>
              {task.source === "ai_suggested" && <AiLabel />}
              <HistoryButton
                caseId={caseId}
                entityType="task"
                entityId={task.id}
                count={task.version_count}
                title="Task history"
                subtitle={task.title}
                canRestore={can.verify}
                onRestored={onRestored}
              />
            </>
          }
        />
        <SheetBody>
          <form
            className="space-y-5"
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
            <Field label="What needs to be done" htmlFor="task-title" required>
              <Input
                id="task-title"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                maxLength={500}
                trailing={
                  <DictateButton
                    size="xs"
                    contextHint="task"
                    output="english"
                    tooltip="Say the task"
                    onText={(t) => {
                      setTitle(t);
                      setTitleSpoken(true);
                    }}
                  />
                }
              />
            </Field>

            <Field label="Notes" optional>
              <SmartEditor
                value={description}
                onChange={setDescription}
                caseId={caseId}
                surface="note"
                language="en"
                minHeight={96}
                placeholder="Add detail, or dictate it"
                onEditSource={edit.track}
                aria-label="Task notes"
              />
            </Field>

            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Due date" htmlFor="task-due" optional>
                <div className="flex items-center gap-1.5">
                  <Input id="task-due" type="date" value={due} onChange={(e) => setDue(e.target.value)} />
                  {due && (
                    <Button type="button" variant="ghost" size="icon-sm" onClick={() => setDue("")} aria-label="Clear due date">
                      <X />
                    </Button>
                  )}
                </div>
              </Field>
              <Field label="Priority" htmlFor="task-priority">
                <Select id="task-priority" value={priority} onValueChange={setPriority} options={PRIORITY_OPTIONS} />
              </Field>
              <Field label="Status" htmlFor="task-status">
                <Select id="task-status" value={status} onValueChange={setStatus} options={STATUS_OPTIONS} />
              </Field>
              <Field label="Assigned to" htmlFor="task-assignee">
                <Select id="task-assignee" value={assignee} onValueChange={setAssignee} options={assigneeOptions} />
              </Field>
            </div>

            <ChangedByLine
              name={task.last_changed_by}
              at={task.last_changed_at ?? task.updated_at}
              source={task.last_change_source}
              verb={VERB[task.last_action ?? "edited"] ?? "Edited"}
            />
          </form>
        </SheetBody>
        <SheetFooter>
          <Button type="button" variant="danger-ghost" className="mr-auto" onClick={() => onDelete(task)}>
            <Trash2 /> Delete
          </Button>
          <Button type="button" variant="ghost" onClick={() => void requestClose()}>
            Cancel
          </Button>
          <Button type="button" variant="primary" onClick={() => void save()} loading={saving} disabled={!dirty}>
            Save changes
          </Button>
        </SheetFooter>
      </SheetContent>
    </Sheet>
  );
}
