"use client";

import * as React from "react";
import {
  AlertTriangle,
  CalendarX2,
  CheckCircle2,
  ChevronRight,
  ClipboardCheck,
  FileWarning,
  ListChecks,
  MessageSquareText,
  Sparkles,
  UserRoundCheck,
  type LucideIcon,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { Card, CardHeader } from "@/components/ui";

export type AttentionTone = "danger" | "warning" | "info";

export interface AttentionItem {
  key: string;
  tone: AttentionTone;
  icon: "summary" | "hearing" | "facts" | "suggested" | "overdue" | "documents" | "updates" | "handover";
  title: string;
  detail?: string;
  onOpen: () => void;
}

const ICONS: Record<AttentionItem["icon"], LucideIcon> = {
  summary: ClipboardCheck,
  hearing: CalendarX2,
  facts: ListChecks,
  suggested: Sparkles,
  overdue: AlertTriangle,
  documents: FileWarning,
  updates: MessageSquareText,
  handover: UserRoundCheck,
};

const TONE: Record<AttentionTone, string> = {
  danger: "bg-danger-soft text-danger",
  warning: "bg-warning-soft text-warning",
  info: "bg-info-soft text-info",
};

/** Everything on this case that is waiting for someone, each one opening where it can be dealt with. */
export function Attention({ items, loading }: { items: AttentionItem[]; loading?: boolean }) {
  return (
    <Card>
      <CardHeader
        title="Needs attention"
        description={items.length ? `${items.length} ${items.length === 1 ? "thing is" : "things are"} waiting` : undefined}
        className="py-3.5"
      />
      {loading && items.length === 0 ? (
        <div className="space-y-2 p-5" aria-hidden>
          <div className="h-9 animate-pulse rounded-lg bg-surface-sunken" />
          <div className="h-9 animate-pulse rounded-lg bg-surface-sunken" />
        </div>
      ) : items.length === 0 ? (
        <div className="flex items-center gap-3 px-5 py-5">
          <span className="flex size-8 items-center justify-center rounded-full bg-success-soft text-success">
            <CheckCircle2 className="size-4" />
          </span>
          <div>
            <p className="text-base font-medium text-fg">You're all caught up</p>
            <p className="text-sm text-fg-subtle">Nothing on this case is waiting for you right now.</p>
          </div>
        </div>
      ) : (
        <ul className="divide-y divide-border">
          {items.map((it) => {
            const Icon = ICONS[it.icon];
            return (
              <li key={it.key}>
                <button
                  type="button"
                  onClick={it.onOpen}
                  className="group flex w-full items-center gap-3 px-5 py-3 text-left transition-colors hover:bg-surface-muted/70 focus-visible:bg-surface-muted/70 focus-visible:outline-none"
                >
                  <span className={cn("flex size-8 shrink-0 items-center justify-center rounded-lg [&_svg]:size-4", TONE[it.tone])}>
                    <Icon />
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block text-base font-medium text-fg">{it.title}</span>
                    {it.detail && <span className="block truncate text-sm text-fg-subtle">{it.detail}</span>}
                  </span>
                  <ChevronRight className="size-4 shrink-0 text-fg-faint transition-transform group-hover:translate-x-0.5 group-hover:text-fg-muted" aria-hidden />
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </Card>
  );
}
