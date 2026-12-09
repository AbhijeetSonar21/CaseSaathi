"use client";

import * as React from "react";
import Link from "next/link";
import { Check, X } from "lucide-react";
import { AiLabel } from "@/components/common/AiLabel";
import { HistoryButton } from "@/components/history/VersionHistory";
import { dateTone, formatDayShort, relativeDay } from "@/components/cases/caseUtils";
import { isUnconfirmedSuggestion, type AllTask } from "@/components/cases/types";
import { Avatar, Badge, Button, Checkbox, Tooltip } from "@/components/ui";
import { cn, daysFromToday } from "@/lib/utils";

export interface TaskRowCase {
  number: string;
  title: string;
}

export interface TaskRowProps {
  task: AllTask;
  /** What to show as the status right now (an optimistic value while a change is saving). */
  status: AllTask["status"];
  caseInfo?: TaskRowCase;
  userId?: string;
  busy?: boolean;
  onToggle: (task: AllTask, done: boolean) => void;
  onOpen: (task: AllTask) => void;
  onConfirm: (task: AllTask) => void;
  onDismiss: (task: AllTask) => void;
  onHistoryChanged: () => void;
}

/** Skip placeholder wording that says nothing about the task itself. */
function readableNote(text?: string | null) {
  const t = (text ?? "").trim();
  return t.length > 0 && !/^ai-suggested follow-up awaiting/i.test(t);
}

function DueLabel({ iso, done }: { iso?: string | null; done: boolean }) {
  if (!iso) return <span className="text-fg-faint">No due date</span>;
  const days = daysFromToday(iso);
  const tone = done ? "none" : dateTone(days, 1);
  const cls = tone === "overdue" ? "font-medium text-danger" : tone === "soon" ? "font-medium text-warning" : "text-fg-muted";
  return (
    <span className={cn("inline-flex items-center gap-1", cls)}>
      <span className="tnum">{formatDayShort(iso)}</span>
      {!done && days !== null && days < 60 && days > -60 && <span className="font-normal text-fg-subtle">· {relativeDay(days)}</span>}
    </span>
  );
}

/** One task: tick it off, open it to edit, jump to its case, or (for a suggestion) accept or dismiss it. */
export const TaskRow = React.memo(function TaskRow({
  task,
  status,
  caseInfo,
  userId,
  busy,
  onToggle,
  onOpen,
  onConfirm,
  onDismiss,
  onHistoryChanged,
}: TaskRowProps) {
  const done = status === "completed";
  const suggestion = isUnconfirmedSuggestion(task);
  const mine = !!userId && task.assigned_to === userId;
  const assignee = task.assigned_to_name ?? null;

  return (
    <li
      className={cn(
        "group relative flex items-start gap-3 px-4 py-3.5 transition-colors hover:bg-surface-muted/60 focus-within:bg-surface-muted/60",
        busy && "opacity-70",
      )}
    >
      <div className="mt-0.5 flex size-6 shrink-0 items-center justify-center">
        {suggestion ? (
          <span className="size-2 rounded-full bg-fg-faint" aria-hidden />
        ) : (
          <label className="flex size-6 cursor-pointer items-center justify-center rounded-md">
            <Checkbox
              checked={done}
              disabled={busy}
              onCheckedChange={(v) => onToggle(task, v === true)}
              aria-label={done ? `Mark “${task.title}” as not done` : `Mark “${task.title}” as done`}
            />
          </label>
        )}
      </div>

      <div className="min-w-0 flex-1">
        <button
          type="button"
          onClick={() => onOpen(task)}
          className={cn(
            "block max-w-full rounded text-left text-sm font-medium leading-snug outline-none focus-visible:shadow-focus",
            done ? "text-fg-subtle line-through decoration-fg-faint/60" : "text-fg hover:text-primary",
          )}
        >
          {task.title}
        </button>

        <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-fg-subtle">
          <DueLabel iso={task.due_date} done={done} />
          {caseInfo && (
            <Tooltip content={caseInfo.title}>
              <Link
                href={`/cases/${task.case_id}?tab=tasks&task=${task.id}`}
                className="max-w-[220px] truncate rounded text-fg-muted underline-offset-2 hover:text-primary hover:underline focus-visible:shadow-focus sm:max-w-[320px]"
              >
                <span className="tnum">{caseInfo.number}</span>
                <span className="hidden sm:inline"> · {caseInfo.title}</span>
              </Link>
            </Tooltip>
          )}
          {assignee ? (
            <span className="inline-flex items-center gap-1.5 text-fg-muted">
              <Avatar name={assignee} size="xs" />
              {mine ? "You" : assignee}
            </span>
          ) : (
            <span className="text-fg-faint">Unassigned</span>
          )}
          {task.priority === "high" && !done && (
            <Badge tone="danger" size="sm">
              High priority
            </Badge>
          )}
          {task.priority === "low" && !done && (
            <Badge tone="neutral" size="sm">
              Low
            </Badge>
          )}
          {suggestion && <AiLabel compact tone="violet" />}
        </div>
        {suggestion && readableNote(task.description) && <p className="mt-1.5 line-clamp-2 text-xs text-fg-muted">{task.description}</p>}
      </div>

      <div className="flex shrink-0 items-center gap-1">
        {suggestion ? (
          <>
            <Button variant="secondary" size="xs" onClick={() => onConfirm(task)} disabled={busy} aria-label={`Add “${task.title}” to your tasks`}>
              <Check /> Add
            </Button>
            <Tooltip content="Dismiss this suggestion">
              <Button variant="ghost" size="icon-xs" onClick={() => onDismiss(task)} disabled={busy} aria-label={`Dismiss “${task.title}”`}>
                <X />
              </Button>
            </Tooltip>
          </>
        ) : (
          <span className="opacity-0 transition-opacity group-focus-within:opacity-100 group-hover:opacity-100 [&:has([aria-expanded=true])]:opacity-100">
          <HistoryButton
            caseId={task.case_id}
            entityType="task"
            entityId={task.id}
            iconOnly
            size="xs"
            label="History"
            count={task.version_count}
            title="Task history"
            subtitle={task.title}
            onRestored={onHistoryChanged}
          />
          </span>
        )}
      </div>
    </li>
  );
});
