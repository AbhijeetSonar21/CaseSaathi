"use client";

import * as React from "react";
import Link from "next/link";
import { ArrowUpRight, ChevronRight } from "lucide-react";
import { Badge, Notice, Skeleton } from "@/components/ui";
import { cn, formatDate } from "@/lib/utils";
import { RELEVANCE_LABEL, type RelatedMatter, type RelatedResponse } from "./types";

function statusText(status: string): string {
  const s = (status || "").replace(/_/g, " ");
  return s ? s.charAt(0).toUpperCase() + s.slice(1) : "";
}

function MatterRow({ matter }: { matter: RelatedMatter }) {
  const [open, setOpen] = React.useState(false);
  const panelId = `related-${matter.case_id}`;
  const w = matter.what_happened;
  return (
    <li className="py-1">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        aria-controls={panelId}
        className="group -mx-2 flex w-[calc(100%+1rem)] items-start gap-2.5 rounded-lg px-2 py-3 text-left transition-colors hover:bg-surface-sunken/70 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
      >
        <ChevronRight className={cn("mt-1 size-4 shrink-0 text-fg-subtle transition-transform duration-150", open && "rotate-90")} aria-hidden />
        <span className="min-w-0 flex-1">
          <span className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
            <span className="text-base font-medium text-fg">{matter.title}</span>
            <Badge tone={matter.relevance === "high" ? "primary" : "neutral"} size="sm">
              {RELEVANCE_LABEL[matter.relevance]}
            </Badge>
          </span>
          <span className="mt-0.5 block text-xs text-fg-subtle">
            <span className="tnum">{matter.case_number}</span>
            {matter.court ? ` · ${matter.court}` : ""}
          </span>
          {matter.reasons.length > 0 && <span className="mt-1 block text-sm text-fg-muted">{matter.reasons.join(" · ")}</span>}
        </span>
      </button>

      {open && (
        <div id={panelId} className="ml-[26px] space-y-5 pb-4 pt-1">
          <div>
            <h5 className="text-2xs font-medium uppercase tracking-wider text-fg-subtle">What happened there</h5>
            {w.status_line && <p className="mt-1 text-sm text-fg">{w.status_line}</p>}
            {w.hearings.length > 0 && (
              <ul className="mt-2 space-y-1.5">
                {w.hearings.map((h, i) => (
                  <li key={`${h.date}-${i}`} className="flex gap-3 text-sm">
                    <span className="tnum w-24 shrink-0 text-fg-subtle">{formatDate(h.date)}</span>
                    <span className="min-w-0 text-fg-muted">
                      {h.outcome || statusText(h.status)}
                    </span>
                  </li>
                ))}
              </ul>
            )}
            {w.filed.length > 0 && (
              <p className="mt-2 text-sm text-fg-muted">
                <span className="text-fg-subtle">On file: </span>
                {w.filed.join(", ")}
              </p>
            )}
            {w.next_hearing && (
              <p className="mt-1 text-sm text-fg-muted">
                <span className="text-fg-subtle">Next hearing: </span>
                {formatDate(w.next_hearing)}
              </p>
            )}
          </div>

          {matter.may_carry_over.length > 0 && (
            <div>
              <h5 className="text-2xs font-medium uppercase tracking-wider text-fg-subtle">What may carry over</h5>
              <ul className="mt-1.5 list-disc space-y-1 pl-4 text-sm leading-relaxed text-fg-muted marker:text-fg-faint">
                {matter.may_carry_over.map((t, i) => (
                  <li key={i}>{t}</li>
                ))}
              </ul>
            </div>
          )}

          <Link
            href={`/cases/${matter.case_id}`}
            className="inline-flex items-center gap-1 rounded text-sm font-medium text-primary hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            Open this matter <ArrowUpRight className="size-3.5" aria-hidden />
          </Link>
        </div>
      )}
    </li>
  );
}

/** "From your other matters": the user's own other matters that look alike, each expandable. */
export function RelatedMatters({ data, loading }: { data: RelatedResponse | undefined; loading: boolean }) {
  if (loading && !data) {
    return (
      <div className="space-y-3" aria-hidden>
        <Skeleton className="h-12 w-full" />
        <Skeleton className="h-12 w-full" />
      </div>
    );
  }
  if (!data) return null;
  if (data.matters.length === 0) {
    return (
      <p className="py-2 text-sm text-fg-subtle">
        {data.note || "None of your other matters is close enough to this one to learn from yet."}
      </p>
    );
  }
  return (
    <>
      {data.note && (
        <Notice tone="neutral" className="mb-2">
          {data.note}
        </Notice>
      )}
      <ul className="divide-y divide-border">
        {data.matters.map((m) => (
          <MatterRow key={m.case_id} matter={m} />
        ))}
      </ul>
    </>
  );
}
