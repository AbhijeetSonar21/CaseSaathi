"use client";

import * as React from "react";
import Link from "next/link";
import { ArrowRight, CalendarDays, Gavel } from "lucide-react";
import { daysFromToday, formatDate } from "@/lib/utils";
import type { CaseSummary } from "@/lib/types";
import { Badge, Card, Segmented, Skeleton } from "@/components/ui";
import { addDaysISO, formatDayShort, relativeDay, todayIST } from "./caseUtils";
import { isUnconfirmedSuggestion, type AllTask } from "./types";

const WINDOW_DAYS = 7;

function rangeLabel() {
  const a = todayIST();
  const b = addDaysISO(a, WINDOW_DAYS);
  const fmt = (iso: string) => new Date(`${iso}T00:00:00+05:30`).toLocaleDateString("en-IN", { day: "numeric", month: "short", timeZone: "Asia/Kolkata" });
  return `${fmt(a)} – ${fmt(b)}`;
}

function DateTile({ iso, tone }: { iso: string; tone: "danger" | "warning" | "neutral" }) {
  const d = new Date(`${iso}T00:00:00+05:30`);
  const wd = d.toLocaleDateString("en-IN", { weekday: "short", timeZone: "Asia/Kolkata" });
  const day = d.toLocaleDateString("en-IN", { day: "numeric", timeZone: "Asia/Kolkata" });
  const cls =
    tone === "danger" ? "border-danger-border bg-danger-soft text-danger" : tone === "warning" ? "border-warning-border bg-warning-soft text-warning" : "border-border bg-surface-muted text-fg-muted";
  return (
    <span className={`flex size-10 shrink-0 flex-col items-center justify-center rounded-lg border leading-none ${cls}`} aria-hidden>
      <span className="text-[9px] font-semibold uppercase tracking-wide">{wd}</span>
      <span className="tnum mt-0.5 text-sm font-semibold">{day}</span>
    </span>
  );
}

function RowSkeleton() {
  return (
    <div className="flex items-center gap-3 px-5 py-3">
      <Skeleton className="size-10 rounded-lg" />
      <div className="flex-1">
        <Skeleton className="h-3.5 w-3/4" />
        <Skeleton className="mt-2 h-3 w-1/2" />
      </div>
    </div>
  );
}

export interface WeekPanelProps {
  cases: CaseSummary[];
  tasks: AllTask[] | undefined;
  tasksLoading: boolean;
  casesLoading: boolean;
  userId?: string;
  /** Seniors see everyone's tasks on their cases by default; everyone else sees their own. */
  defaultScope: "mine" | "all";
}

/** A compact look at the next seven days: hearings and tasks that are due or overdue. */
export function WeekPanel({ cases, tasks, tasksLoading, casesLoading, userId, defaultScope }: WeekPanelProps) {
  const [scope, setScope] = React.useState<"mine" | "all">(defaultScope);
  React.useEffect(() => setScope(defaultScope), [defaultScope]);

  const today = todayIST();
  const horizon = addDaysISO(today, WINDOW_DAYS);
  const byId = React.useMemo(() => new Map(cases.map((c) => [c.id, c])), [cases]);

  const hearings = React.useMemo(
    () =>
      cases
        .filter((c) => !c.deleted_at && c.status !== "closed" && c.next_hearing_date && c.next_hearing_date >= today && c.next_hearing_date <= horizon)
        .sort((a, b) => (a.next_hearing_date! < b.next_hearing_date! ? -1 : 1)),
    [cases, today, horizon],
  );

  const due = React.useMemo(() => {
    const list = (tasks ?? []).filter(
      (t) => t.status !== "completed" && !isUnconfirmedSuggestion(t) && t.due_date && t.due_date <= horizon && byId.has(t.case_id) && byId.get(t.case_id)?.status !== "closed",
    );
    const scoped = scope === "mine" ? list.filter((t) => !t.assigned_to || t.assigned_to === userId) : list;
    return scoped.sort((a, b) => (a.due_date! < b.due_date! ? -1 : a.due_date! > b.due_date! ? 1 : 0));
  }, [tasks, horizon, byId, scope, userId]);

  const overdueCount = due.filter((t) => t.due_date! < today).length;
  const shownHearings = hearings.slice(0, 4);
  const shownTasks = due.slice(0, 4);
  const nextBeyond = React.useMemo(
    () =>
      cases
        .filter((c) => !c.deleted_at && c.status !== "closed" && c.next_hearing_date && c.next_hearing_date > horizon)
        .sort((a, b) => (a.next_hearing_date! < b.next_hearing_date! ? -1 : 1))[0],
    [cases, horizon],
  );

  return (
    <Card aria-label="This week">
      <div className="flex items-center justify-between gap-3 border-b border-border px-5 py-3.5">
        <div className="flex items-center gap-2.5">
          <CalendarDays className="size-4 text-fg-subtle" aria-hidden />
          <h2 className="text-md font-semibold text-fg">This week</h2>
          <span className="text-sm text-fg-subtle">{rangeLabel()}</span>
        </div>
        <Link href="/tasks" className="inline-flex items-center gap-1 rounded text-sm font-medium text-primary hover:underline">
          All tasks <ArrowRight className="size-3.5" />
        </Link>
      </div>

      <div className="grid divide-border md:grid-cols-[minmax(0,5fr)_minmax(0,7fr)] md:divide-x">
        {/* Hearings */}
        <div className="min-w-0">
          <div className="flex items-center gap-2 px-5 pb-1 pt-3">
            <Gavel className="size-3.5 text-fg-subtle" aria-hidden />
            <h3 className="text-xs font-semibold uppercase tracking-wide text-fg-subtle">Hearings</h3>
            {hearings.length > 0 && <span className="tnum text-xs text-fg-faint">{hearings.length}</span>}
          </div>
          {casesLoading ? (
            <>
              <RowSkeleton />
              <RowSkeleton />
            </>
          ) : shownHearings.length === 0 ? (
            <div className="px-5 pb-4 pt-1 text-sm text-fg-subtle">
              <p>No hearings in the next 7 days.</p>
              {nextBeyond && (
                <p className="mt-1 text-xs">
                  Next:{" "}
                  <Link href={`/cases/${nextBeyond.id}?tab=hearings`} className="font-medium text-fg-muted hover:text-primary">
                    {nextBeyond.title.split(" — ")[0]}
                  </Link>{" "}
                  on {formatDate(nextBeyond.next_hearing_date)} ({relativeDay(daysFromToday(nextBeyond.next_hearing_date))})
                </p>
              )}
            </div>
          ) : (
            <ul className="pb-2">
              {shownHearings.map((c) => {
                const days = daysFromToday(c.next_hearing_date);
                return (
                  <li key={c.id}>
                    <Link
                      href={`/cases/${c.id}?tab=hearings`}
                      className="flex items-center gap-3 px-5 py-2.5 outline-none transition-colors hover:bg-surface-muted focus-visible:bg-surface-muted focus-visible:shadow-[inset_0_0_0_2px_rgb(var(--ring)/0.4)]"
                    >
                      <DateTile iso={c.next_hearing_date!} tone={days !== null && days <= 1 ? "warning" : "neutral"} />
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-sm font-medium text-fg">{c.title}</span>
                        <span className="block truncate text-xs text-fg-subtle">
                          <span className="tnum">{c.case_number}</span> · {c.court}
                        </span>
                      </span>
                      <span className={`shrink-0 text-xs ${days !== null && days <= 1 ? "font-medium text-warning" : "text-fg-subtle"}`}>{relativeDay(days)}</span>
                    </Link>
                  </li>
                );
              })}
            </ul>
          )}
          {hearings.length > shownHearings.length && <p className="px-5 pb-3 text-xs text-fg-subtle">+ {hearings.length - shownHearings.length} more this week</p>}
        </div>

        {/* Tasks */}
        <div className="min-w-0 border-t border-border md:border-t-0">
          <div className="flex items-center justify-between gap-2 px-5 pb-1 pt-3">
            <div className="flex items-center gap-2">
              <h3 className="text-xs font-semibold uppercase tracking-wide text-fg-subtle">Tasks due</h3>
              {overdueCount > 0 && (
                <Badge tone="danger" size="sm">
                  {overdueCount} overdue
                </Badge>
              )}
            </div>
            <Segmented
              size="xs"
              aria-label="Whose tasks"
              value={scope}
              onValueChange={setScope}
              options={[
                { value: "mine", label: "Mine" },
                { value: "all", label: "Everyone" },
              ]}
            />
          </div>
          {tasksLoading && !tasks ? (
            <>
              <RowSkeleton />
              <RowSkeleton />
            </>
          ) : shownTasks.length === 0 ? (
            <p className="px-5 pb-4 pt-1 text-sm text-fg-subtle">{scope === "mine" ? "Nothing of yours is due this week." : "Nothing is due this week."}</p>
          ) : (
            <ul className="pb-2">
              {shownTasks.map((t) => {
                const c = byId.get(t.case_id);
                const overdue = t.due_date! < today;
                const isToday = t.due_date === today;
                return (
                  <li key={t.id}>
                    <Link
                      href={`/cases/${t.case_id}?tab=tasks&task=${t.id}`}
                      className="flex items-center gap-3 px-5 py-2.5 outline-none transition-colors hover:bg-surface-muted focus-visible:bg-surface-muted focus-visible:shadow-[inset_0_0_0_2px_rgb(var(--ring)/0.4)]"
                    >
                      <DateTile iso={t.due_date!} tone={overdue ? "danger" : isToday ? "warning" : "neutral"} />
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-sm font-medium text-fg">{t.title}</span>
                        <span className="block truncate text-xs text-fg-subtle">
                          <span className="tnum">{c?.case_number}</span>
                          {t.assigned_to_name ? ` · ${t.assigned_to_name}` : ""}
                        </span>
                      </span>
                      <span className={`shrink-0 text-xs ${overdue ? "font-medium text-danger" : isToday ? "font-medium text-warning" : "text-fg-subtle"}`}>
                        {overdue ? `${relativeDay(daysFromToday(t.due_date))}` : isToday ? "Today" : formatDayShort(t.due_date)}
                      </span>
                    </Link>
                  </li>
                );
              })}
            </ul>
          )}
          {due.length > shownTasks.length && (
            <p className="px-5 pb-3 text-xs text-fg-subtle">
              + {due.length - shownTasks.length} more · <Link href="/tasks" className="text-primary hover:underline">See all</Link>
            </p>
          )}
        </div>
      </div>
    </Card>
  );
}
