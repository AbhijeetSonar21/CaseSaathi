"use client";

import * as React from "react";
import { Plus } from "lucide-react";
import { useAuth } from "@/context/AuthContext";
import { apiFetch, errorMessage } from "@/lib/api";
import { useCase } from "@/components/case/CaseContext";
import { Button, Card, Input, Select, toast } from "@/components/ui";
import { DictateButton } from "@/components/voice";
import type { TaskRow } from "@/components/case/facts/types";
import { NONE, PRIORITY_OPTIONS } from "./taskUtils";

/** One-line task entry: type or say it, optionally set a date, priority and owner. */
export function QuickAddTask({ onCreated }: { onCreated: (task: TaskRow) => void }) {
  const { api, data, can } = useCase();
  const { user } = useAuth();
  const [title, setTitle] = React.useState("");
  const [due, setDue] = React.useState("");
  const [priority, setPriority] = React.useState("medium");
  const [assignee, setAssignee] = React.useState<string>(NONE);
  const [spoken, setSpoken] = React.useState(false);
  const [busy, setBusy] = React.useState(false);
  const inputRef = React.useRef<HTMLInputElement>(null);

  const people = data?.participants ?? [];

  const submit = async () => {
    const text = title.trim();
    if (!text || busy) return;
    setBusy(true);
    try {
      const created = await apiFetch<TaskRow>(api.tasks, {
        method: "POST",
        body: JSON.stringify({
          title: text,
          due_date: due || null,
          priority,
          assigned_to: assignee === NONE ? undefined : assignee,
          source: spoken ? "voice" : "manual",
          ai_confirmed: true,
        }),
      });
      toast.success("Task added", { description: text });
      setTitle("");
      setDue("");
      setSpoken(false);
      onCreated(created);
      inputRef.current?.focus();
    } catch (err) {
      toast.error("Couldn't add the task", { description: errorMessage(err) });
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card className="p-3 sm:p-4">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
        className="flex flex-col gap-2.5 lg:flex-row lg:items-center"
        aria-label="Add a task"
      >
        <div className="min-w-0 flex-1">
          <Input
            ref={inputRef}
            value={title}
            onChange={(e) => {
              setTitle(e.target.value);
              if (!e.target.value) setSpoken(false);
            }}
            placeholder="Add a task, or say it…"
            aria-label="Task title"
            maxLength={500}
            trailing={
              <DictateButton
                size="xs"
                contextHint="task"
                output="english"
                tooltip="Say the task"
                onText={(t) => {
                  setTitle(t);
                  setSpoken(true);
                }}
              />
            }
          />
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Input type="date" value={due} onChange={(e) => setDue(e.target.value)} aria-label="Due date" className="w-[148px]" />
          <Select value={priority} onValueChange={setPriority} options={PRIORITY_OPTIONS} aria-label="Priority" className="w-[108px]" />
          {can.manageTeam || people.length > 1 ? (
            <Select
              value={assignee}
              onValueChange={setAssignee}
              aria-label="Assign to"
              className="w-[160px]"
              options={[
                { value: NONE, label: "Me" },
                ...people.filter((p) => p.user_id !== user?.id).map((p) => ({ value: p.user_id, label: p.full_name })),
              ]}
            />
          ) : null}
          <Button type="submit" variant="soft" loading={busy} disabled={!title.trim()}>
            <Plus /> Add task
          </Button>
        </div>
      </form>
    </Card>
  );
}
