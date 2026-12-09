"use client";

import * as React from "react";
import { Check, CircleDashed, Loader2, MoreHorizontal, PencilLine, Play, Trash2, Undo2 } from "lucide-react";
import { cn } from "@/lib/utils";
import {
  Avatar,
  Badge,
  Button,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  Tooltip,
} from "@/components/ui";
import { HistoryButton } from "@/components/history/VersionHistory";
import type { TaskRow } from "@/components/case/facts/types";
import { PRIORITY_LABEL, dueState } from "./taskUtils";

const priorityTone = { high: "danger", medium: "warning", low: "neutral" } as const;

export const TASK_GRID = "md:grid-cols-[28px_minmax(0,1fr)_150px_84px_150px_72px]";

export function TaskRowItem({
  task,
  caseId,
  canChange,
  canRestore,
  highlighted,
  busy,
  onToggle,
  onOpen,
  onSetStatus,
  onDelete,
  onRestored,
}: {
  task: TaskRow;
  caseId: string;
  canChange: boolean;
  canRestore: boolean;
  highlighted?: boolean;
  busy?: boolean;
  onToggle: (t: TaskRow) => void;
  onOpen: (t: TaskRow) => void;
  onSetStatus: (t: TaskRow, status: TaskRow["status"]) => void;
  onDelete: (t: TaskRow) => void;
  onRestored: () => void;
}) {
  const done = task.status === "completed";
  const due = dueState(task);
  const assignee = task.assigned_to_name;

  return (
    <li
      id={`task-${task.id}`}
      className={cn(
        "relative grid grid-cols-[28px_minmax(0,1fr)_auto] items-start gap-x-3 gap-y-1 px-4 py-3 transition-colors md:items-center md:px-5",
        TASK_GRID,
        due?.overdue && "bg-danger-soft/40",
        highlighted && "bg-primary-soft ring-2 ring-inset ring-primary/40",
      )}
    >
      {due?.overdue && <span className="absolute inset-y-0 left-0 w-0.5 bg-danger" aria-hidden />}

      {/* Done toggle */}
      <Tooltip content={canChange ? (done ? "Mark as not done" : "Mark as done") : undefined}>
        <button
          type="button"
          disabled={!canChange || busy}
          onClick={() => onToggle(task)}
          aria-label={done ? `Mark "${task.title}" as not done` : `Mark "${task.title}" as done`}
          aria-pressed={done}
          className={cn(
            "mt-0.5 flex size-5 items-center justify-center rounded-full border transition-colors md:mt-0",
            done
              ? "border-success bg-success text-white"
              : task.status === "in_progress"
                ? "border-info text-info hover:bg-info-soft"
                : "border-border-strong text-transparent hover:border-success hover:text-success",
            (!canChange || busy) && "cursor-default opacity-70",
          )}
        >
          {busy ? (
            <Loader2 className="size-3 animate-spin text-fg-subtle" />
          ) : done ? (
            <Check className="size-3" strokeWidth={3} />
          ) : task.status === "in_progress" ? (
            <CircleDashed className="size-3" />
          ) : (
            <Check className="size-3" strokeWidth={3} />
          )}
        </button>
      </Tooltip>

      {/* Title and meta */}
      <div className="min-w-0">
        <button
          type="button"
          onClick={() => onOpen(task)}
          className={cn(
            "block max-w-full rounded text-left text-base font-medium leading-snug hover:text-primary",
            done ? "text-fg-subtle line-through decoration-fg-faint" : "text-fg",
          )}
        >
          {task.title}
        </button>
        {task.description && !done && <p className="mt-0.5 line-clamp-1 text-xs text-fg-subtle">{task.description}</p>}
        {/* compact meta for narrow screens */}
        <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs md:hidden">
          {due && (
            <span className={cn(due.tone === "danger" ? "font-medium text-danger" : due.tone === "warning" ? "font-medium text-warning" : "text-fg-subtle")}>
              {due.overdue ? "Overdue · " : ""}
              {due.label}
              {due.hint ? ` · ${due.hint}` : ""}
            </span>
          )}
          <Badge size="sm" tone={priorityTone[task.priority] ?? "neutral"}>
            {PRIORITY_LABEL[task.priority] ?? task.priority}
          </Badge>
          {task.status === "in_progress" && (
            <Badge size="sm" tone="info">
              In progress
            </Badge>
          )}
          {assignee && <span className="text-fg-subtle">{assignee}</span>}
        </div>
      </div>

      {/* Due */}
      <div className="hidden min-w-0 text-sm md:block">
        {due ? (
          <>
            <p className={cn("truncate", due.tone === "danger" ? "font-medium text-danger" : due.tone === "warning" ? "font-medium text-warning" : "text-fg-muted")}>
              {due.overdue ? "Overdue · " : ""}
              {due.label}
            </p>
            {due.hint && <p className={cn("truncate text-2xs", due.overdue ? "text-danger/80" : "text-fg-subtle")}>{due.hint}</p>}
          </>
        ) : (
          <span className="text-fg-faint">No date</span>
        )}
      </div>

      {/* Priority and status */}
      <div className="hidden flex-col items-start gap-1 md:flex">
        <Badge size="sm" tone={priorityTone[task.priority] ?? "neutral"}>
          {PRIORITY_LABEL[task.priority] ?? task.priority}
        </Badge>
        {task.status === "in_progress" && (
          <Badge size="sm" tone="info">
            In progress
          </Badge>
        )}
      </div>

      {/* Assignee */}
      <div className="hidden min-w-0 items-center gap-2 text-sm text-fg-muted md:flex">
        {assignee ? (
          <>
            <Avatar name={assignee} size="sm" />
            <span className="truncate">{assignee}</span>
          </>
        ) : (
          <span className="text-fg-faint">Unassigned</span>
        )}
      </div>

      {/* Actions */}
      <div className="flex items-center justify-end gap-0.5">
        <HistoryButton
          caseId={caseId}
          entityType="task"
          entityId={task.id}
          count={task.version_count}
          iconOnly
          size="xs"
          label="History"
          title="Task history"
          subtitle={task.title}
          canRestore={canRestore}
          onRestored={onRestored}
        />
        {canChange && (
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="ghost" size="icon-xs" aria-label={`More actions for ${task.title}`}>
                <MoreHorizontal />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent className="w-48">
              <DropdownMenuItem onSelect={() => onOpen(task)}>
                <PencilLine /> Edit details
              </DropdownMenuItem>
              {task.status === "pending" && (
                <DropdownMenuItem onSelect={() => onSetStatus(task, "in_progress")}>
                  <Play /> Mark in progress
                </DropdownMenuItem>
              )}
              {task.status === "in_progress" && (
                <DropdownMenuItem onSelect={() => onSetStatus(task, "pending")}>
                  <Undo2 /> Back to to do
                </DropdownMenuItem>
              )}
              <DropdownMenuSeparator />
              <DropdownMenuItem tone="danger" onSelect={() => onDelete(task)}>
                <Trash2 /> Delete task
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        )}
      </div>
    </li>
  );
}
