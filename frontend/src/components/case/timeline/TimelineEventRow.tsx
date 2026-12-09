"use client";

import * as React from "react";
import { Gavel, Mic } from "lucide-react";
import { cn } from "@/lib/utils";
import { Badge } from "@/components/ui";
import { SourceChip } from "@/components/case/facts/SourceChip";
import type { TimelineRow } from "@/components/case/facts/types";

/** One event on the rail: the date, the wording and where it came from. */
export function TimelineEventRow({
  event,
  dateLabel,
  text,
  langTag,
  consultationId,
  onOpenHearing,
  last,
}: {
  event: TimelineRow;
  dateLabel: string;
  text: string;
  langTag: string;
  consultationId: string | null;
  onOpenHearing: (e: TimelineRow) => void;
  last?: boolean;
}) {
  const isHearing = event.source_type === "hearing";
  return (
    <li className="relative grid grid-cols-[1.25rem_1fr] gap-x-3 sm:grid-cols-[8.5rem_1.25rem_1fr] sm:gap-x-4">
      {/* date (wide screens) */}
      <div className="hidden pt-3.5 text-right sm:block">
        <p lang={langTag} className="text-sm font-medium text-fg">
          {dateLabel}
        </p>
        {event.is_approximate && <p className="text-2xs text-fg-subtle">Approximate</p>}
      </div>

      {/* rail */}
      <div className="relative flex justify-center">
        <span className={cn("absolute left-1/2 top-0 w-px -translate-x-1/2 bg-border-strong/70", last ? "h-5" : "h-full")} aria-hidden />
        <span
          className={cn(
            "relative z-10 mt-[1.15rem] flex size-3 shrink-0 items-center justify-center rounded-full border-2 border-surface",
            isHearing ? "bg-navy-slate" : "bg-primary",
            "ring-1 ring-border-strong/70",
          )}
          aria-hidden
        />
      </div>

      {/* card */}
      <div className="min-w-0 pb-3">
        <div id={`event-${event.id}`} className="rounded-lg border border-border bg-surface px-4 py-3 shadow-xs">
          <p lang={langTag} className="mb-1 text-sm font-medium text-fg sm:hidden">
            {dateLabel}
            {event.is_approximate && <span className="ml-2 text-2xs font-normal text-fg-subtle">Approximate</span>}
          </p>
          <p lang={langTag} className="text-base leading-relaxed text-fg">
            {text}
          </p>
          <div className="mt-2 flex flex-wrap items-center gap-1.5">
            {isHearing ? (
              <>
                <Badge tone="navy" size="sm">
                  <Gavel /> Court hearing
                </Badge>
                <SourceChip kind="hearing" label="Open in hearings" onOpen={() => onOpenHearing(event)} />
              </>
            ) : consultationId || event.source_segment_id ? (
              <SourceChip consultationId={consultationId} segmentId={event.source_segment_id} />
            ) : (
              <Badge tone="neutral" size="sm">
                <Mic /> From a consultation
              </Badge>
            )}
          </div>
        </div>
      </div>
    </li>
  );
}
