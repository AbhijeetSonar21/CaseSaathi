"use client";

import * as React from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { CheckCircle2, ChevronDown, ListChecks, Plus, Search, Sparkles, X } from "lucide-react";
import { isUnconfirmedSuggestion, type AllTask } from "@/components/cases/types";
import { Button, EmptyState, Input, Notice, PageHeader, Select, Skeleton, toast } from "@/components/ui";
import { useAuth } from "@/context/AuthContext";
import { apiFetch, errorMessage } from "@/lib/api";
import { invalidate, useApi } from "@/lib/data";
import type { CaseSummary } from "@/lib/types";
import { cn, daysFromToday, pluralize } from "@/lib/utils";
import { TaskRow, type TaskRowCase } from "./TaskRow";
import { TaskSheet } from "./TaskSheet";

const ALL = "all";
const ME = "me";
const NOBODY = "none";
const DONE_PAGE = 20;

type GroupKey = "suggested" | "overdue" | "today" | "week" | "later" | "done";

const GROUPS: { key: GroupKey; label: string; hint?: string; tone: "violet" | "danger" | "warning" | "primary" | "neutral" }[] = [
  { key: "overdue", label: "Overdue", tone: "danger" },
  { key: "today", label: "Today", tone: "warning" },
  { key: "week", label: "This week", tone: "primary" },
  { key: "suggested", label: "Suggested for you", hint: "Prepared from the case record. Add the ones you want.", tone: "violet" },
  { key: "later", label: "Later", hint: "Next week onwards, and tasks with no due date.", tone: "neutral" },
  { key: "done", label: "Done", tone: "neutral" },
];

const DOT: Record<string, string> = {
  violet: "bg-violet",
  danger: "bg-danger",
  warning: "bg-warning",
  primary: "bg-primary",
  neutral: "bg-fg-faint",
};

function groupOf(t: AllTask, status: AllTask["status"]): GroupKey {
  if (isUnconfirmedSuggestion(t)) return "suggested";
  if (status === "completed") return "done";
  const days = daysFromToday(t.due_date);
  if (days === null) return "later";
  if (days < 0) return "overdue";
  if (days === 0) return "today";
  if (days <= 7) return "week";
  return "later";
}

const PRIORITY_RANK: Record<string, number> = { high: 0, medium: 1, low: 2 };

function byUrgency(a: AllTask, b: AllTask) {
  const da = a.due_date ?? "9999-12-31";
  const db = b.due_date ?? "9999-12-31";
  if (da !== db) return da < db ? -1 : 1;
  const pa = PRIORITY_RANK[a.priority] ?? 1;
  const pb = PRIORITY_RANK[b.priority] ?? 1;
  if (pa !== pb) return pa - pb;
  return a.title.localeCompare(b.title);
}

function RowsSkeleton({ rows = 4 }: { rows?: number }) {
  return (
    <div className="divide-y divide-border rounded-xl border border-border bg-surface shadow-xs" aria-hidden>
      {Array.from({ length: rows }).map((_, i) => (
        <div key={i} className="flex items-start gap-3 px-4 py-3">
          <Skeleton className="mt-0.5 size-4 rounded" />
          <div className="flex-1">
            <Skeleton className="h-3.5 w-2/3" />
            <Skeleton className="mt-2 h-3 w-1/2" />
          </div>
        </div>
      ))}
    </div>
  );
}

export function TasksView() {
  const router = useRouter();
  const params = useSearchParams();
  const { user } = useAuth();
  const isSenior = user?.role === "senior_advocate";

  const tasksQ = useApi<AllTask[]>("/api/tasks");
  const casesQ = useApi<CaseSummary[]>("/api/cases?bucket=all");
  const tasks = tasksQ.data;
  const cases = React.useMemo(() => casesQ.data ?? [], [casesQ.data]);

  // Filters. Juniors and paralegals start on their own work; seniors see the whole team's.
  const [q, setQ] = React.useState("");
  const [caseFilter, setCaseFilter] = React.useState(ALL);
  const [priority, setPriority] = React.useState(ALL);
  const [assignee, setAssignee] = React.useState<string>(isSenior ? ALL : ME);
  const roleSeen = React.useRef<string | undefined>(user?.role);
  React.useEffect(() => {
    if (user?.role && roleSeen.current !== user.role) {
      roleSeen.current = user.role;
      setAssignee(user.role === "senior_advocate" ? ALL : ME);
    }
  }, [user?.role]);

  const [showDone, setShowDone] = React.useState(false);
  const [doneShown, setDoneShown] = React.useState(DONE_PAGE);

  // Optimistic status while a change is saving.
  const [pending, setPending] = React.useState<Record<string, AllTask["status"]>>({});
  const [busyIds, setBusyIds] = React.useState<Record<string, true>>({});

  const [sheetOpen, setSheetOpen] = React.useState(false);
  const [editing, setEditing] = React.useState<AllTask | null>(null);
  const [addCase, setAddCase] = React.useState<string | undefined>(undefined);

  /* ----------------------------- deep links ----------------------------- */
  const handled = React.useRef<string>("");
  React.useEffect(() => {
    const key = params.toString();
    if (!key || handled.current === key) return;
    const wantCase = params.get("case");
    const wantAdd = params.get("add");
    const wantTask = params.get("task");

    if (wantTask) {
      if (!tasks) return; // wait for the list
      const found = tasks.find((t) => t.id === wantTask);
      handled.current = key;
      if (found) {
        setEditing(found);
        setSheetOpen(true);
      } else toast.message("That task is no longer on your list");
    } else {
      handled.current = key;
      if (wantCase) {
        setCaseFilter(wantCase);
        setAssignee(ALL);
      }
      if (wantAdd) {
        setEditing(null);
        setAddCase(wantCase ?? undefined);
        setSheetOpen(true);
      }
    }
    router.replace("/tasks", { scroll: false });
  }, [params, tasks, router]);

  /* ------------------------------- derived ------------------------------- */
  const caseInfo = React.useMemo(() => {
    const m = new Map<string, TaskRowCase>();
    for (const c of cases) m.set(c.id, { number: c.case_number, title: c.title });
    return m;
  }, [cases]);

  const statusOf = React.useCallback((t: AllTask) => pending[t.id] ?? t.status, [pending]);

  const people = React.useMemo(() => {
    const m = new Map<string, string>();
    for (const t of tasks ?? []) if (t.assigned_to && t.assigned_to_name) m.set(t.assigned_to, t.assigned_to_name);
    return Array.from(m.entries()).filter(([id]) => id !== user?.id).sort((a, b) => a[1].localeCompare(b[1]));
  }, [tasks, user?.id]);

  const caseOptions = React.useMemo(() => {
    const ids = new Set((tasks ?? []).map((t) => t.case_id));
    return cases
      .filter((c) => ids.has(c.id))
      .sort((a, b) => a.case_number.localeCompare(b.case_number))
      .map((c) => ({ value: c.id, label: `${c.case_number} · ${c.title}` }));
  }, [tasks, cases]);

  const filtersActive = !!q.trim() || caseFilter !== ALL || priority !== ALL || assignee !== (isSenior ? ALL : ME);
  const clearFilters = () => {
    setQ("");
    setCaseFilter(ALL);
    setPriority(ALL);
    setAssignee(isSenior ? ALL : ME);
  };

  const filtered = React.useMemo(() => {
    const needle = q.trim().toLowerCase();
    return (tasks ?? []).filter((t) => {
      if (caseFilter !== ALL && t.case_id !== caseFilter) return false;
      if (priority !== ALL && t.priority !== priority) return false;
      if (assignee === ME && t.assigned_to !== user?.id) return false;
      if (assignee === NOBODY && t.assigned_to) return false;
      if (assignee !== ALL && assignee !== ME && assignee !== NOBODY && t.assigned_to !== assignee) return false;
      if (needle) {
        const info = caseInfo.get(t.case_id);
        const hay = `${t.title} ${t.description ?? ""} ${info?.number ?? ""} ${info?.title ?? ""} ${t.assigned_to_name ?? ""}`.toLowerCase();
        if (!hay.includes(needle)) return false;
      }
      return true;
    });
  }, [tasks, q, caseFilter, priority, assignee, user?.id, caseInfo]);

  const grouped = React.useMemo(() => {
    const g: Record<GroupKey, AllTask[]> = { suggested: [], overdue: [], today: [], week: [], later: [], done: [] };
    for (const t of filtered) g[groupOf(t, statusOf(t))].push(t);
    for (const k of Object.keys(g) as GroupKey[]) {
      g[k].sort(k === "done" ? (a, b) => (b.updated_at ?? "").localeCompare(a.updated_at ?? "") : byUrgency);
    }
    return g;
  }, [filtered, statusOf]);

  const openCount = grouped.overdue.length + grouped.today.length + grouped.week.length + grouped.later.length;

  // The headline counts follow the person chosen above, not the search, case or priority filters.
  const summary = React.useMemo(() => {
    if (!tasks) return "Everything you need to do across your cases.";
    let overdue = 0;
    let today = 0;
    let open = 0;
    for (const t of tasks) {
      if (assignee === ME && t.assigned_to !== user?.id) continue;
      if (assignee === NOBODY && t.assigned_to) continue;
      if (assignee !== ALL && assignee !== ME && assignee !== NOBODY && t.assigned_to !== assignee) continue;
      const g = groupOf(t, statusOf(t));
      if (g === "suggested" || g === "done") continue;
      open += 1;
      if (g === "overdue") overdue += 1;
      if (g === "today") today += 1;
    }
    if (open === 0) return "Nothing is waiting. You're all caught up.";
    const bits = [pluralize(open, "open task")];
    if (overdue) bits.push(`${overdue} overdue`);
    if (today) bits.push(`${today} due today`);
    return bits.join(" · ");
  }, [tasks, assignee, user?.id, statusOf]);

  /* ------------------------------- actions ------------------------------- */
  const refresh = React.useCallback(async () => {
    await Promise.all([invalidate("/api/tasks"), invalidate("/api/cases")]);
  }, []);

  const setBusy = (id: string, on: boolean) =>
    setBusyIds((b) => {
      const n = { ...b };
      if (on) n[id] = true;
      else delete n[id];
      return n;
    });

  const setStatus = React.useCallback(
    async (task: AllTask, next: AllTask["status"], opts: { undo?: boolean } = {}) => {
      setPending((p) => ({ ...p, [task.id]: next }));
      setBusy(task.id, true);
      try {
        await apiFetch(`/api/tasks/${task.id}`, { method: "PATCH", body: JSON.stringify({ status: next, source: "manual" }) });
        await refresh();
        if (!opts.undo) {
          toast.success(next === "completed" ? "Marked as done" : "Moved back to your list", {
            description: task.title,
            action: {
              label: "Undo",
              onClick: () => void setStatus(task, task.status === next ? "pending" : task.status, { undo: true }),
            },
          });
        }
      } catch (err) {
        toast.error("Couldn't update the task", { description: errorMessage(err) });
      } finally {
        setPending((p) => {
          const n = { ...p };
          delete n[task.id];
          return n;
        });
        setBusy(task.id, false);
      }
    },
    [refresh],
  );

  const onToggle = React.useCallback((t: AllTask, done: boolean) => void setStatus(t, done ? "completed" : "pending"), [setStatus]);

  const onOpen = React.useCallback((t: AllTask) => {
    setEditing(t);
    setSheetOpen(true);
  }, []);

  const onConfirm = React.useCallback(
    async (t: AllTask) => {
      setBusy(t.id, true);
      try {
        await apiFetch(`/api/tasks/${t.id}`, { method: "PATCH", body: JSON.stringify({ confirm_ai: true, source: "manual" }) });
        await refresh();
        toast.success("Added to your tasks", { description: t.title });
      } catch (err) {
        toast.error("Couldn't add the task", { description: errorMessage(err) });
      } finally {
        setBusy(t.id, false);
      }
    },
    [refresh],
  );

  const onDismiss = React.useCallback(
    async (t: AllTask) => {
      setBusy(t.id, true);
      try {
        await apiFetch(`/api/tasks/${t.id}`, { method: "DELETE" });
        await refresh();
        toast.success("Suggestion dismissed", { description: t.title });
      } catch (err) {
        toast.error("Couldn't dismiss the suggestion", { description: errorMessage(err) });
      } finally {
        setBusy(t.id, false);
      }
    },
    [refresh],
  );

  const openAdd = () => {
    setEditing(null);
    setAddCase(caseFilter !== ALL ? caseFilter : undefined);
    setSheetOpen(true);
  };

  /* -------------------------------- render -------------------------------- */
  const loading = tasksQ.isLoading && !tasks;
  const failed = !!tasksQ.error && !tasks;
  const nothingAtAll = !loading && !failed && (tasks?.length ?? 0) === 0;
  const nothingShown = !loading && !failed && !nothingAtAll && filtered.length === 0;
  const allDone = !loading && !failed && !nothingAtAll && !nothingShown && openCount === 0 && grouped.suggested.length === 0;

  const renderRows = (list: AllTask[]) => (
    <ul className="divide-y divide-border overflow-hidden rounded-xl border border-border bg-surface shadow-xs">
      {list.map((t) => (
        <TaskRow
          key={t.id}
          task={t}
          status={statusOf(t)}
          caseInfo={caseInfo.get(t.case_id)}
          userId={user?.id}
          busy={!!busyIds[t.id]}
          onToggle={onToggle}
          onOpen={onOpen}
          onConfirm={(x) => void onConfirm(x)}
          onDismiss={(x) => void onDismiss(x)}
          onHistoryChanged={() => void refresh()}
        />
      ))}
    </ul>
  );

  return (
    <div className="mx-auto w-full max-w-[1200px] space-y-6">
      <PageHeader
        title="Tasks"
        description={summary}
        actions={
          <Button variant="primary" onClick={openAdd}>
            <Plus /> Add task
          </Button>
        }
      />

      <div className="grid grid-cols-2 gap-2 sm:flex sm:flex-wrap sm:items-center">
        <Input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Search tasks"
          aria-label="Search tasks by title, case or person"
          leading={<Search />}
          trailing={
            q ? (
              <Button variant="ghost" size="icon-xs" onClick={() => setQ("")} aria-label="Clear search">
                <X />
              </Button>
            ) : undefined
          }
          className="col-span-2 w-full sm:w-56"
          inputSize="md"
        />
        <Select
          value={caseFilter}
          onValueChange={setCaseFilter}
          aria-label="Filter by case"
          className="col-span-2 w-full sm:w-52"
          options={[{ value: ALL, label: "All cases" }, ...caseOptions]}
        />
        <Select
          value={assignee}
          onValueChange={setAssignee}
          aria-label="Filter by person"
          className="w-full sm:w-40"
          options={[
            { value: ALL, label: "Everyone" },
            { value: ME, label: "Assigned to me" },
            ...people.map(([id, name]) => ({ value: id, label: name })),
            { value: NOBODY, label: "Unassigned" },
          ]}
        />
        <Select
          value={priority}
          onValueChange={setPriority}
          aria-label="Filter by priority"
          className="w-full sm:w-36"
          options={[
            { value: ALL, label: "Any priority" },
            { value: "high", label: "High" },
            { value: "medium", label: "Medium" },
            { value: "low", label: "Low" },
          ]}
        />
        {filtersActive && (
          <Button variant="ghost" size="sm" onClick={clearFilters} className="col-span-2 justify-self-start">
            <X /> Clear
          </Button>
        )}
      </div>

      {failed ? (
        <Notice
          tone="danger"
          title="Couldn't load your tasks"
          action={
            <Button variant="secondary" size="sm" onClick={() => void tasksQ.mutate()}>
              Try again
            </Button>
          }
        >
          {errorMessage(tasksQ.error)}
        </Notice>
      ) : loading ? (
        <div className="space-y-6">
          <RowsSkeleton rows={3} />
          <RowsSkeleton rows={3} />
        </div>
      ) : nothingAtAll ? (
        <div className="rounded-xl border border-border bg-surface shadow-xs">
          <EmptyState
            icon={<ListChecks />}
            title="No tasks yet"
            description="Add a task, or say it from the top bar."
            action={
              <Button variant="secondary" onClick={openAdd}>
                <Plus /> Add a task
              </Button>
            }
          />
        </div>
      ) : nothingShown ? (
        <div className="rounded-xl border border-border bg-surface shadow-xs">
          <EmptyState
            icon={<Search />}
            title="No tasks match these filters"
            description={assignee === ME && !q && caseFilter === ALL && priority === ALL ? "Nothing is assigned to you. Choose Everyone to see the whole team's tasks." : "Try a different word, or clear the filters."}
            action={
              <Button variant="secondary" onClick={() => (assignee === ME && !q && caseFilter === ALL && priority === ALL ? setAssignee(ALL) : clearFilters())}>
                {assignee === ME && !q && caseFilter === ALL && priority === ALL ? "Show everyone's tasks" : "Clear filters"}
              </Button>
            }
          />
        </div>
      ) : (
        <div className="space-y-7">
          {allDone && (
            <div className="flex items-center gap-3 rounded-xl border border-success-border bg-success-soft px-4 py-3 text-sm text-success">
              <CheckCircle2 className="size-5 shrink-0" aria-hidden />
              <p>
                <span className="font-medium">You're all caught up.</span> <span className="text-success/80">Completed tasks are listed below.</span>
              </p>
            </div>
          )}

          {GROUPS.filter((g) => g.key !== "done").map((g) => {
            const list = grouped[g.key];
            if (list.length === 0) return null;
            return (
              <section key={g.key} aria-labelledby={`group-${g.key}`} className="space-y-2">
                <div className="flex items-baseline gap-2 px-1">
                  <span className={cn("size-2 translate-y-[-1px] self-center rounded-full", DOT[g.tone])} aria-hidden />
                  <h2 id={`group-${g.key}`} className="text-sm font-semibold text-fg">
                    {g.label}
                  </h2>
                  <span className="tnum text-xs text-fg-subtle">{list.length}</span>
                  {g.key === "suggested" && <Sparkles className="size-3.5 self-center text-violet" aria-hidden />}
                  {g.hint && <span className="hidden truncate text-xs text-fg-subtle sm:inline">{g.hint}</span>}
                </div>
                {renderRows(list)}
              </section>
            );
          })}

          {grouped.done.length > 0 && (
            <section aria-labelledby="group-done" className="space-y-2">
              <button
                type="button"
                onClick={() => setShowDone((v) => !v)}
                aria-expanded={showDone}
                aria-controls="done-list"
                className="flex w-full items-center gap-2 rounded-md px-1 py-1 text-left outline-none focus-visible:shadow-focus"
              >
                <span className="size-2 rounded-full bg-success" aria-hidden />
                <h2 id="group-done" className="text-sm font-semibold text-fg">
                  Done
                </h2>
                <span className="tnum text-xs text-fg-subtle">{grouped.done.length}</span>
                <ChevronDown className={cn("ml-auto size-4 text-fg-subtle transition-transform", showDone && "rotate-180")} aria-hidden />
                <span className="sr-only">{showDone ? "Hide completed tasks" : "Show completed tasks"}</span>
              </button>
              {showDone && (
                <div id="done-list" className="space-y-2">
                  {renderRows(grouped.done.slice(0, doneShown))}
                  {grouped.done.length > doneShown && (
                    <div className="flex justify-center">
                      <Button variant="ghost" size="sm" onClick={() => setDoneShown((n) => n + DONE_PAGE)}>
                        Show {Math.min(DONE_PAGE, grouped.done.length - doneShown)} more
                      </Button>
                    </div>
                  )}
                </div>
              )}
            </section>
          )}
        </div>
      )}

      <TaskSheet
        open={sheetOpen}
        onOpenChange={(o) => {
          setSheetOpen(o);
          if (!o) setAddCase(undefined);
        }}
        task={editing}
        cases={cases}
        defaultCaseId={addCase}
        currentUserId={user?.id}
        onChanged={() => void refresh()}
      />
    </div>
  );
}
