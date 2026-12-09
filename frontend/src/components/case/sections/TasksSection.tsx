"use client";

import * as React from "react";
import { CheckSquare, ListFilter } from "lucide-react";
import { useAuth } from "@/context/AuthContext";
import { apiFetch, errorMessage } from "@/lib/api";
import { useApi } from "@/lib/data";
import { pluralize } from "@/lib/utils";
import { useCase } from "@/components/case/CaseContext";
import { Card, EmptyState, Notice, Button, Segmented, Select, Skeleton, Toolbar, toast, useConfirm } from "@/components/ui";
import { ClosedNotice, useCanChange, useCaseQuery, useScrollHighlight } from "@/components/case/facts/common";
import type { TaskRow } from "@/components/case/facts/types";
import { QuickAddTask } from "@/components/case/tasks/QuickAdd";
import { SuggestedTasks } from "@/components/case/tasks/SuggestedTasks";
import { TASK_GRID, TaskRowItem } from "@/components/case/tasks/TaskRowItem";
import { TaskSheet } from "@/components/case/tasks/TaskSheet";
import { isSuggestion, sortTasks } from "@/components/case/tasks/taskUtils";
import { cn } from "@/lib/utils";

type Filter = "open" | "overdue" | "done" | "all";

export default function TasksSection() {
  const { caseId, api, data, can, refresh } = useCase();
  const { user } = useAuth();
  const confirm = useConfirm();
  const canChange = useCanChange();
  const { data: tasks, error, isLoading, mutate } = useApi<TaskRow[]>(api.tasks);

  const [filter, setFilter] = React.useState<Filter>("open");
  const [who, setWho] = React.useState<string>("all");
  const [busyId, setBusyId] = React.useState<string | null>(null);
  const [editing, setEditing] = React.useState<TaskRow | null>(null);
  const [sheetOpen, setSheetOpen] = React.useState(false);

  /* ---- deep link: ?task=<id> ---- */
  const { params, clear } = useCaseQuery();
  const taskParam = params.get("task");
  const highlighted = useScrollHighlight(taskParam ? `task-${taskParam}` : null, !!tasks);
  React.useEffect(() => {
    if (!taskParam || !tasks) return;
    setFilter("all");
    setWho("all");
    const t = setTimeout(() => clear("task"), 3600);
    return () => clearTimeout(t);
  }, [taskParam, tasks, clear]);

  const suggestions = React.useMemo(() => (tasks ?? []).filter(isSuggestion), [tasks]);
  const accepted = React.useMemo(() => (tasks ?? []).filter((t) => !isSuggestion(t)), [tasks]);
  const counts = React.useMemo(
    () => ({
      open: accepted.filter((t) => t.status !== "completed").length,
      overdue: accepted.filter((t) => t.status !== "completed" && t.is_overdue).length,
      done: accepted.filter((t) => t.status === "completed").length,
      all: accepted.length,
    }),
    [accepted],
  );

  const visible = React.useMemo(() => {
    let list = accepted;
    if (filter === "open") list = list.filter((t) => t.status !== "completed");
    else if (filter === "overdue") list = list.filter((t) => t.status !== "completed" && t.is_overdue);
    else if (filter === "done") list = list.filter((t) => t.status === "completed");
    if (who === "me") list = list.filter((t) => t.assigned_to === user?.id);
    else if (who !== "all") list = list.filter((t) => t.assigned_to === who);
    return sortTasks(list);
  }, [accepted, filter, who, user?.id]);

  /* ---- mutations ---- */
  const afterChange = React.useCallback(async () => {
    await mutate();
    void refresh();
  }, [mutate, refresh]);

  const patchTask = async (t: TaskRow, body: Record<string, unknown>, local?: Partial<TaskRow>) => {
    setBusyId(t.id);
    if (local) await mutate((cur) => cur?.map((x) => (x.id === t.id ? { ...x, ...local } : x)), { revalidate: false });
    try {
      const updated = await apiFetch<TaskRow>(`/api/tasks/${t.id}`, { method: "PATCH", body: JSON.stringify(body) });
      await mutate((cur) => cur?.map((x) => (x.id === t.id ? updated : x)), { revalidate: false });
      void refresh();
      return updated;
    } catch (err) {
      await mutate(); // put the list back as the server has it
      throw err;
    } finally {
      setBusyId(null);
    }
  };

  const toggle = async (t: TaskRow) => {
    if (!canChange) return;
    const next = t.status === "completed" ? "pending" : "completed";
    try {
      await patchTask(t, { status: next }, { status: next, ...(next === "completed" ? { is_overdue: false } : {}) });
      toast.success(next === "completed" ? "Task completed" : "Task reopened", {
        description: t.title,
        action: {
          label: "Undo",
          onClick: () => {
            patchTask(t, { status: t.status }, { status: t.status }).catch((err) =>
              toast.error("Couldn't undo", { description: errorMessage(err) }),
            );
          },
        },
      });
    } catch (err) {
      toast.error("Couldn't update the task", { description: errorMessage(err) });
    }
  };

  const setStatus = async (t: TaskRow, status: TaskRow["status"]) => {
    try {
      await patchTask(t, { status }, { status });
      toast.success(status === "in_progress" ? "Marked in progress" : "Moved back to to do", { description: t.title });
    } catch (err) {
      toast.error("Couldn't update the task", { description: errorMessage(err) });
    }
  };

  const confirmSuggestion = async (t: TaskRow) => {
    try {
      await patchTask(t, { confirm_ai: true });
      toast.success("Added to your tasks", { description: t.title });
    } catch (err) {
      toast.error("Couldn't add the task", { description: errorMessage(err) });
    }
  };

  const remove = async (t: TaskRow, opts?: { quiet?: boolean }) => {
    if (!opts?.quiet) {
      const ok = await confirm({
        title: "Delete this task?",
        description: `"${t.title}" is removed from the list. Its history keeps a record, so it can be restored from there.`,
        confirmLabel: "Delete task",
        tone: "danger",
      });
      if (!ok) return;
    }
    setBusyId(t.id);
    try {
      await apiFetch(`/api/tasks/${t.id}`, { method: "DELETE" });
      setSheetOpen(false);
      await mutate((cur) => cur?.filter((x) => x.id !== t.id), { revalidate: false });
      void refresh();
      toast.success(opts?.quiet ? "Suggestion dismissed" : "Task deleted", { description: t.title });
    } catch (err) {
      toast.error("Couldn't delete the task", { description: errorMessage(err) });
    } finally {
      setBusyId(null);
    }
  };

  const openEditor = (t: TaskRow) => {
    if (!canChange) return;
    setEditing(t);
    setSheetOpen(true);
  };

  const people = data?.participants ?? [];

  /* ---- render ---- */
  if (error && !tasks) {
    return (
      <Notice
        tone="danger"
        title="Couldn't load the tasks"
        action={
          <Button size="sm" variant="secondary" onClick={() => void mutate()}>
            Try again
          </Button>
        }
      >
        {error.message}
      </Notice>
    );
  }

  return (
    <div className="space-y-4">
      <ClosedNotice />
      {canChange && (
        <QuickAddTask
          onCreated={(t) => {
            void mutate((cur) => [t, ...(cur ?? [])], { revalidate: false });
            void afterChange();
          }}
        />
      )}

      <SuggestedTasks
        tasks={suggestions}
        canChange={canChange}
        busyId={busyId}
        onConfirm={confirmSuggestion}
        onDismiss={(t) => void remove(t, { quiet: true })}
        onOpen={openEditor}
      />

      {(isLoading && !tasks) ? (
        <Card className="divide-y divide-border">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="flex items-center gap-4 px-5 py-4">
              <Skeleton className="size-5 rounded-full" />
              <Skeleton className="h-4 flex-1" />
              <Skeleton className="hidden h-4 w-24 md:block" />
              <Skeleton className="hidden h-5 w-16 md:block" />
            </div>
          ))}
        </Card>
      ) : accepted.length === 0 ? (
        suggestions.length === 0 && (
          <Card>
            <EmptyState
              icon={<CheckSquare />}
              title="No tasks yet"
              description={canChange ? "Add one above, or say it aloud." : "Nothing has been assigned on this case."}
            />
          </Card>
        )
      ) : (
        <div className="space-y-3">
          <Toolbar className="justify-between">
            <div className="flex flex-wrap items-center gap-2">
              <Segmented<Filter>
                aria-label="Show tasks"
                value={filter}
                onValueChange={setFilter}
                options={[
                  { value: "open", label: "Open", count: counts.open },
                  ...(counts.overdue ? [{ value: "overdue" as const, label: "Overdue", count: counts.overdue }] : []),
                  { value: "done", label: "Done", count: counts.done },
                  { value: "all", label: "All", count: counts.all },
                ]}
              />
              {people.length > 1 && (
                <Select
                  size="sm"
                  value={who}
                  onValueChange={setWho}
                  aria-label="Filter by person"
                  className="w-[170px]"
                  options={[
                    { value: "all", label: "Everyone" },
                    { value: "me", label: "Assigned to me" },
                    ...people.filter((p) => p.user_id !== user?.id).map((p) => ({ value: p.user_id, label: p.full_name })),
                  ]}
                />
              )}
            </div>
            <p className="text-xs text-fg-subtle">{pluralize(visible.length, "task")}</p>
          </Toolbar>

          <Card className="overflow-hidden">
            <div
              className={cn(
                "hidden items-center gap-x-3 border-b border-border bg-surface-muted px-5 py-2 text-xs font-medium text-fg-subtle md:grid",
                TASK_GRID,
              )}
              aria-hidden
            >
              <span />
              <span>Task</span>
              <span>Due</span>
              <span>Priority</span>
              <span>Assigned to</span>
              <span />
            </div>
            {visible.length === 0 ? (
              <EmptyState
                compact
                icon={<ListFilter />}
                title={filter === "open" ? "Nothing open" : filter === "overdue" ? "Nothing overdue" : filter === "done" ? "Nothing finished yet" : "No tasks match"}
                description={filter === "open" ? "Every task on this case is done." : who !== "all" ? "Try showing everyone's tasks." : undefined}
                action={
                  filter !== "all" || who !== "all" ? (
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={() => {
                        setFilter("all");
                        setWho("all");
                      }}
                    >
                      Show all tasks
                    </Button>
                  ) : undefined
                }
              />
            ) : (
              <ul className="divide-y divide-border">
                {visible.map((t) => (
                  <TaskRowItem
                    key={t.id}
                    task={t}
                    caseId={caseId}
                    canChange={canChange}
                    canRestore={can.verify}
                    highlighted={highlighted === `task-${t.id}`}
                    busy={busyId === t.id}
                    onToggle={(x) => void toggle(x)}
                    onOpen={openEditor}
                    onSetStatus={(x, s) => void setStatus(x, s)}
                    onDelete={(x) => void remove(x)}
                    onRestored={() => void afterChange()}
                  />
                ))}
              </ul>
            )}
          </Card>
        </div>
      )}

      {editing && (
        <TaskSheet
          task={editing}
          open={sheetOpen}
          onOpenChange={setSheetOpen}
          onSaved={(updated) => {
            void mutate((cur) => cur?.map((x) => (x.id === updated.id ? updated : x)), { revalidate: false });
            void refresh();
          }}
          onDelete={(x) => void remove(x)}
          onRestored={() => void afterChange()}
        />
      )}
    </div>
  );
}
