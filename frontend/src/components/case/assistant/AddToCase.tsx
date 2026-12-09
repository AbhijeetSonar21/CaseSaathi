"use client";

import * as React from "react";
import { CheckSquare, ListChecks } from "lucide-react";
import { apiFetch, errorMessage } from "@/lib/api";
import { invalidate } from "@/lib/data";
import { Button, Field, Popover, PopoverContent, PopoverTrigger, toast } from "@/components/ui";
import { VoiceTextarea } from "@/components/voice";
import { useCase } from "../CaseContext";

type Kind = "task" | "fact";

const COPY: Record<
  Kind,
  { button: string; title: string; hint: string; confirm: string; done: string; icon: React.ReactNode; placeholder: string }
> = {
  task: {
    button: "Add as task",
    title: "Add a task to this case",
    hint: "It appears in Tasks for the team. You can set a due date there.",
    confirm: "Add task",
    done: "Task added",
    icon: <CheckSquare />,
    placeholder: "What needs to be done?",
  },
  fact: {
    button: "Add as fact",
    title: "Add as a fact to verify",
    hint: "It is added to Facts as unverified. An advocate verifies it before it is used in drafts or client updates.",
    confirm: "Add fact",
    done: "Fact added for verification",
    icon: <ListChecks />,
    placeholder: "State the fact in one clear sentence.",
  },
};

/**
 * "Add as task" / "Add as fact" for an answer: a small form (typed or spoken) that creates the record on this case.
 */
export function AddToCase({
  kind,
  defaultText,
  note,
  size = "xs",
  label,
}: {
  kind: Kind;
  defaultText: string;
  /** Recorded in the version history so it's clear where it came from. */
  note?: string;
  size?: "xs" | "sm";
  label?: string;
}) {
  const { caseId, api, setSection } = useCase();
  const copy = COPY[kind];
  const [open, setOpen] = React.useState(false);
  const [text, setText] = React.useState(defaultText);
  const [saving, setSaving] = React.useState(false);

  React.useEffect(() => {
    if (open) setText(defaultText);
  }, [open, defaultText]);

  const submit = async () => {
    const value = text.trim();
    if (!value || saving) return;
    setSaving(true);
    try {
      if (kind === "task") {
        await apiFetch(api.tasks, { method: "POST", body: JSON.stringify({ title: value.slice(0, 480), source: "manual", note }) });
      } else {
        await apiFetch(api.facts, {
          method: "POST",
          body: JSON.stringify({ statement: value.slice(0, 3900), category: "fact", source: "ai", note }),
        });
      }
      toast.success(copy.done, {
        action: { label: "View", onClick: () => setSection(kind === "task" ? "tasks" : "facts") },
      });
      invalidate(`/api/cases/${caseId}`);
      setOpen(false);
    } catch (err) {
      toast.error(kind === "task" ? "Couldn't add the task" : "Couldn't add the fact", { description: errorMessage(err) });
    } finally {
      setSaving(false);
    }
  };

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button variant="ghost" size={size} className="text-fg-muted">
          {copy.icon}
          {label ?? copy.button}
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-[min(340px,calc(100vw-2rem))] space-y-3 p-4" align="start">
        <div>
          <p className="text-sm font-semibold text-fg">{copy.title}</p>
          <p className="mt-0.5 text-xs text-fg-subtle">{copy.hint}</p>
        </div>
        <Field label={kind === "task" ? "Task" : "Fact"} htmlFor={`add-${kind}-text`}>
          <VoiceTextarea
            id={`add-${kind}-text`}
            value={text}
            onValueChange={setText}
            rows={3}
            maxLength={kind === "task" ? 480 : 3900}
            placeholder={copy.placeholder}
            contextHint={kind === "task" ? "task" : "fact"}
            output={kind === "task" ? "english" : "spoken"}
            dictationMode="replace"
            onKeyDown={(e) => {
              if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
                e.preventDefault();
                void submit();
              }
            }}
          />
        </Field>
        <div className="flex justify-end gap-2">
          <Button variant="ghost" size="sm" onClick={() => setOpen(false)}>
            Cancel
          </Button>
          <Button variant="secondary" size="sm" onClick={() => void submit()} loading={saving} disabled={!text.trim()}>
            {copy.confirm}
          </Button>
        </div>
      </PopoverContent>
    </Popover>
  );
}
