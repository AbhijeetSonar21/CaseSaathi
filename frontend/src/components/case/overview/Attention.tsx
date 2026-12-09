"use client";

import * as React from "react";
import {
  AlertTriangle,
  CalendarX2,
  CheckCircle2,
  ChevronDown,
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
import { Card } from "@/components/ui";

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

const VISIBLE = 4;

/** Everything on this case that is waiting for someone, each one opening where it can be dealt with. */
export function Attention({ items, loading }: { items: AttentionItem[]; loading?: boolean }) {
  const [all, setAll] = React.useState(false);
  const shown = all ? items : items.slice(0, VISIBLE);
  const hidden = items.length - shown.length;

  return (
    <section aria-label="Needs attention">
      <div className="mb-2 flex items-baseline justify-between gap-3 px-1">
        <h3 className="text-md font-semibold text-fg">Needs attention</h3>
        {items.length > 0 && <span className="text-xs text-fg-subtle">{items.length === 1 ? "1 thing is waiting" : `${items.length} things are waiting`}</span>}
      </div>
      <Card className="overflow-hidden">
        {loading && items.length === 0 ? (
          <div className="space-y-2 p-5" aria-hidden>
            <div className="h-9 animate-pulse rounded-lg bg-surface-sunken" />
            <div className="h-9 animate-pulse rounded-lg bg-surface-sunken" />
          </div>
        ) : items.length === 0 ? (
          <div className="flex items-center gap-3 px-5 py-4">
            <span className="flex size-8 items-center justify-center rounded-full bg-success-soft text-success">
              <CheckCircle2 className="size-4" />
            </span>
            <div>
              <p className="text-base font-medium text-fg">You&apos;re all caught up</p>
              <p className="text-sm text-fg-subtle">Nothing on this case is waiting for you right now.</p>
            </div>
          </div>
        ) : (
          <ul className="divide-y divide-border">
            {shown.map((it) => {
              const Icon = ICONS[it.icon];
              return (
                <li key={it.key}>
                  <button
                    type="button"
                    onClick={it.onOpen}
                    className="group flex w-full items-center gap-3 px-4 py-2.5 text-left transition-colors hover:bg-surface-muted/70 focus-visible:bg-surface-muted/70 focus-visible:outline-none"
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
        {items.length > VISIBLE && (
          <button
            type="button"
            onClick={() => setAll((v) => !v)}
            aria-expanded={all}
            className="flex w-full items-center justify-center gap-1.5 border-t border-border bg-surface-muted/50 py-2 text-xs font-medium text-fg-muted transition-colors hover:bg-surface-muted hover:text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring"
          >
            {all ? "Show fewer" : `Show ${hidden} more`}
            <ChevronDown className={cn("size-3.5 transition-transform", all && "rotate-180")} aria-hidden />
          </button>
        )}
      </Card>
    </section>
  );
}
