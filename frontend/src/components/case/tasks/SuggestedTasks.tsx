"use client";

import * as React from "react";
import { Check, Sparkles, X } from "lucide-react";
import { cn } from "@/lib/utils";
import { Button, Card, CardHeader } from "@/components/ui";
import { AiLabel } from "@/components/common/AiLabel";
import type { TaskRow } from "@/components/case/facts/types";
import { dueState } from "./taskUtils";

/** Follow-ups proposed from a consultation. They only join the task list once someone confirms them. */
export function SuggestedTasks({
  tasks,
  canChange,
  busyId,
  onConfirm,
  onDismiss,
  onOpen,
}: {
  tasks: TaskRow[];
  canChange: boolean;
  busyId: string | null;
  onConfirm: (t: TaskRow) => void;
  onDismiss: (t: TaskRow) => void;
  onOpen: (t: TaskRow) => void;
}) {
  if (!tasks.length) return null;
  return (
    <Card className="border-violet-border/70">
      <CardHeader
        icon={<Sparkles className="text-violet" />}
        title="Suggested follow-ups"
        description="From your consultations. Confirmed ones join your task list."
        actions={<AiLabel compact />}
        className="py-3.5"
      />
      <ul className="divide-y divide-border">
        {tasks.map((t) => {
          const due = dueState(t);
          const dueText = due ? (due.label.startsWith("Due") ? due.label : `Due ${due.label}`) : "No date yet";
          return (
            <li key={t.id} id={`task-${t.id}`} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-5 py-3">
              <div className="min-w-0 flex-1 basis-56">
                <button type="button" onClick={() => onOpen(t)} className="block max-w-full rounded text-left sm:truncate text-base font-medium text-fg hover:text-primary">
                  {t.title}
                </button>
                <p className="mt-0.5 text-xs text-fg-subtle">
                  <span className={cn(due?.overdue && "font-medium text-danger")}>{dueText}</span>
                  {t.assigned_to_name ? ` · ${t.assigned_to_name}` : ""}
                </p>
              </div>
              {canChange && (
                <div className="flex items-center gap-1.5">
                  <Button size="sm" variant="secondary" loading={busyId === t.id} onClick={() => onConfirm(t)}>
                    <Check /> Add to tasks
                  </Button>
                  <Button size="sm" variant="ghost" disabled={busyId === t.id} onClick={() => onDismiss(t)} aria-label={`Dismiss ${t.title}`}>
                    <X /> Dismiss
                  </Button>
                </div>
              )}
            </li>
          );
        })}
      </ul>
    </Card>
  );
}
