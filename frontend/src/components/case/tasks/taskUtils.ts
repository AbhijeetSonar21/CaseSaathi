import { daysFromToday, formatDate } from "@/lib/utils";
import type { TaskRow } from "@/components/case/facts/types";

export const PRIORITY_OPTIONS = [
  { value: "high", label: "High" },
  { value: "medium", label: "Medium" },
  { value: "low", label: "Low" },
];

export const STATUS_OPTIONS = [
  { value: "pending", label: "To do" },
  { value: "in_progress", label: "In progress" },
  { value: "completed", label: "Done" },
];

export const STATUS_LABEL: Record<string, string> = { pending: "To do", in_progress: "In progress", completed: "Done" };

export const PRIORITY_LABEL: Record<string, string> = { high: "High", medium: "Medium", low: "Low" };

const PRIORITY_RANK: Record<string, number> = { high: 0, medium: 1, low: 2 };

export const NONE = "__none__";

export interface DueState {
  label: string;
  hint?: string;
  tone: "danger" | "warning" | "muted";
  overdue: boolean;
}

export function dueState(task: Pick<TaskRow, "due_date" | "status" | "is_overdue">): DueState | null {
  if (!task.due_date) return null;
  const days = daysFromToday(task.due_date);
  if (task.status === "completed") return { label: formatDate(task.due_date), tone: "muted", overdue: false };
  if (task.is_overdue || (days !== null && days < 0)) {
    const late = days === null ? "" : `${Math.abs(days)} day${Math.abs(days) === 1 ? "" : "s"} late`;
    return { label: formatDate(task.due_date), hint: late, tone: "danger", overdue: true };
  }
  if (days === 0) return { label: "Due today", hint: formatDate(task.due_date), tone: "warning", overdue: false };
  if (days === 1) return { label: "Due tomorrow", hint: formatDate(task.due_date), tone: "warning", overdue: false };
  return { label: formatDate(task.due_date), hint: days !== null && days <= 14 ? `in ${days} days` : undefined, tone: "muted", overdue: false };
}

/** Overdue first, then by due date, then priority. Finished work sinks to the bottom. */
export function sortTasks(tasks: TaskRow[]): TaskRow[] {
  const key = (t: TaskRow) => {
    const done = t.status === "completed" ? 1 : 0;
    const overdue = dueState(t)?.overdue ? 0 : 1;
    return [done, overdue, t.due_date ?? "9999-12-31", PRIORITY_RANK[t.priority] ?? 1, t.title] as const;
  };
  return [...tasks].sort((a, b) => {
    const ka = key(a);
    const kb = key(b);
    for (let i = 0; i < ka.length; i++) {
      if (ka[i] < kb[i]) return -1;
      if (ka[i] > kb[i]) return 1;
    }
    return 0;
  });
}

/** Tasks the team has accepted (everything except AI suggestions still waiting for a decision). */
export const isSuggestion = (t: TaskRow) => t.source === "ai_suggested" && !t.ai_confirmed;
