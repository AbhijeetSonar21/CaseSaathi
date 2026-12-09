"use client";

import * as React from "react";
import { ArrowRight, CalendarClock, Gavel, Mic } from "lucide-react";
import { cn, daysFromToday } from "@/lib/utils";
import { Badge, Button, Card } from "@/components/ui";
import { relativeDays } from "@/components/case/facts/common";
import type { HearingRow } from "@/components/case/facts/types";
import { displayPurpose, splitNotes } from "@/components/case/hearings/hearingUtils";

/** The next court date, why it matters and the way into "what happened at the last hearing". */
export function NextHearingCard({
  date,
  hearing,
  court,
  judge,
  canRecord,
  onOpen,
  onRecord,
}: {
  date?: string | null;
  hearing?: HearingRow | null;
  court?: string | null;
  judge?: string | null;
  canRecord: boolean;
  onOpen: () => void;
  onRecord: () => void;
}) {
  const days = date ? daysFromToday(date) : null;
  const d = date ? new Date(`${date.slice(0, 10)}T00:00:00+05:30`) : null;
  const purpose = hearing ? displayPurpose(splitNotes(hearing.notes).purpose) : "";
  const soon = days !== null && days >= 0 && days <= 3;
  const past = days !== null && days < 0;

  return (
    <Card className="flex flex-col overflow-hidden">
      <div className="flex flex-1 items-start gap-4 p-5">
        <div
          className={cn(
            "flex w-[68px] shrink-0 flex-col items-center rounded-xl border px-2 py-2.5 text-center",
            d ? "border-navy-slate/20 bg-navy-slate/[0.06]" : "border-border bg-surface-muted",
          )}
          aria-hidden
        >
          {d ? (
            <>
              <span className="text-2xs font-semibold uppercase tracking-wide text-navy-slate/80">
                {d.toLocaleDateString("en-IN", { month: "short", timeZone: "Asia/Kolkata" })}
              </span>
              <span className="tnum text-2xl font-semibold leading-tight text-navy-slate">
                {d.toLocaleDateString("en-IN", { day: "numeric", timeZone: "Asia/Kolkata" })}
              </span>
              <span className="text-2xs text-fg-subtle">{d.toLocaleDateString("en-IN", { year: "numeric", timeZone: "Asia/Kolkata" })}</span>
            </>
          ) : (
            <CalendarClock className="my-3 size-6 text-fg-faint" />
          )}
        </div>
        <div className="min-w-0 flex-1">
          <p className="text-xs font-medium uppercase tracking-wide text-fg-subtle">Next hearing</p>
          {d ? (
            <>
              <p className="mt-0.5 flex flex-wrap items-center gap-2 text-lg font-semibold text-fg">
                {d.toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "short", year: "numeric", timeZone: "Asia/Kolkata" })}
                <Badge tone={past ? "danger" : soon ? "warning" : "info"} size="sm">
                  {past ? `${relativeDays(days)}` : relativeDays(days)}
                </Badge>
              </p>
              {purpose ? <p className="mt-1 text-base text-fg">{purpose}</p> : <p className="mt-1 text-sm text-fg-subtle">No purpose noted yet.</p>}
              <p className="mt-1.5 flex items-center gap-1.5 text-sm text-fg-muted">
                <Gavel className="size-3.5 shrink-0 text-fg-faint" aria-hidden />
                <span className="truncate">{[court, judge].filter(Boolean).join(" · ")}</span>
              </p>
            </>
          ) : (
            <>
              <p className="mt-0.5 text-lg font-semibold text-fg">Not scheduled</p>
              <p className="mt-1 text-sm text-fg-subtle">Add the next date from the hearings page, or record what happened at the last hearing and the date comes with it.</p>
            </>
          )}
        </div>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border bg-surface-muted/60 px-5 py-2.5">
        <Button variant="ghost" size="sm" onClick={onOpen}>
          Open hearings <ArrowRight />
        </Button>
        {canRecord && (
          <Button variant="soft" size="sm" onClick={onRecord}>
            <Mic /> Record what happened
          </Button>
        )}
      </div>
    </Card>
  );
}
