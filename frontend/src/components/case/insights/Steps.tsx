"use client";

import * as React from "react";
import { CalendarClock, CheckSquare, FilePen, FileText, MessageSquareText, Scale, Search, type LucideIcon } from "lucide-react";
import { Button } from "@/components/ui";
import { cn, daysFromToday } from "@/lib/utils";
import { useCase } from "../CaseContext";
import { sortRecommendations, type Recommendation, type RecommendationKind } from "./types";
import { Sources } from "./Sources";

const ICON: Record<RecommendationKind, LucideIcon> = {
  document: FileText,
  task: CheckSquare,
  filing: FilePen,
  client: MessageSquareText,
  preparation: Scale,
  research: Search,
};

const KIND_TEXT: Record<RecommendationKind, string> = {
  document: "Documents",
  task: "Task",
  filing: "Filing",
  client: "Client",
  preparation: "Preparation",
  research: "Research",
};

function DueChip({ item }: { item: Recommendation }) {
  if (!item.due_label && !item.due_date) return null;
  const days = daysFromToday(item.due_date);
  const soon = days !== null && days <= 7;
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium",
        soon ? "bg-warning-soft text-warning" : "bg-surface-sunken text-fg-muted",
      )}
    >
      <CalendarClock className="size-3" aria-hidden />
      {item.due_label || item.due_date}
    </span>
  );
}

function StepRow({ item }: { item: Recommendation }) {
  const { setSection } = useCase();
  const Icon = ICON[item.kind] ?? FileText;
  return (
    <li className="flex gap-3 py-4 first:pt-1">
      <span className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-full bg-surface-sunken text-fg-muted [&_svg]:size-3.5" aria-hidden>
        <Icon />
      </span>
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
          <h4 className="text-base font-medium text-fg">{item.title}</h4>
          <DueChip item={item} />
        </div>
        <p className="mt-0.5 text-2xs font-medium uppercase tracking-wider text-fg-subtle">
          {KIND_TEXT[item.kind]}
          {item.priority === "high" && <span className="ml-2 normal-case tracking-normal text-danger">High priority</span>}
        </p>
        {item.reason && <p className="mt-1 max-w-[68ch] text-sm leading-relaxed text-fg-muted">{item.reason}</p>}
        <div className="mt-2.5 flex flex-wrap items-center gap-x-3 gap-y-2">
          <Sources citations={item.sources} />
          {item.task_id && (
            <Button type="button" variant="link" size="xs" onClick={() => setSection("tasks", { task: item.task_id })}>
              Open the task
            </Button>
          )}
        </div>
      </div>
    </li>
  );
}

/** "Next steps": what to do, tied to dates, each with the reason and where it comes from. */
export function Steps({ items }: { items: Recommendation[] }) {
  const sorted = React.useMemo(() => sortRecommendations(items), [items]);
  if (sorted.length === 0) {
    return <p className="py-2 text-sm text-fg-subtle">No further steps to suggest right now.</p>;
  }
  return <ul className="divide-y divide-border">{sorted.map((r) => <StepRow key={r.id} item={r} />)}</ul>;
}
