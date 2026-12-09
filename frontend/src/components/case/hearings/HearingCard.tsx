"use client";

import * as React from "react";
import { CalendarClock, ChevronDown, Mic, MoreHorizontal, PencilLine, Trash2 } from "lucide-react";
import { cn, daysFromToday } from "@/lib/utils";
import {
  Badge,
  Button,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui";
import { HistoryButton } from "@/components/history/VersionHistory";
import { formatDate } from "@/lib/utils";
import { relativeDays } from "@/components/case/facts/common";
import type { HearingRow } from "@/components/case/facts/types";
import { HEARING_STATUS_LABEL, HEARING_STATUS_TONE, displayPurpose, isOverdueUpdate, splitNotes } from "./hearingUtils";

function DateBlock({ date, muted }: { date: string; muted?: boolean }) {
  const d = new Date(`${date}T00:00:00+05:30`);
  const day = d.toLocaleDateString("en-IN", { day: "numeric", timeZone: "Asia/Kolkata" });
  const month = d.toLocaleDateString("en-IN", { month: "short", timeZone: "Asia/Kolkata" });
  const year = d.toLocaleDateString("en-IN", { year: "numeric", timeZone: "Asia/Kolkata" });
  return (
    <div
      className={cn(
        "flex h-[60px] w-[56px] shrink-0 flex-col items-center justify-center rounded-lg border",
        muted ? "border-border bg-surface-muted text-fg-muted" : "border-primary-border bg-primary-soft text-primary",
      )}
      aria-hidden
    >
      <span className="tnum text-lg font-semibold leading-none">{day}</span>
      <span className="mt-0.5 text-2xs font-semibold uppercase tracking-wide">{month}</span>
      <span className="tnum text-2xs leading-none opacity-70">{year}</span>
    </div>
  );
}

function BulletList({ items }: { items: string[] }) {
  return (
    <ul className="space-y-1">
      {items.map((x, i) => (
        <li key={i} className="flex gap-2 text-sm leading-relaxed text-fg">
          <span className="mt-2 size-1 shrink-0 rounded-full bg-fg-faint" aria-hidden />
          <span>{x}</span>
        </li>
      ))}
    </ul>
  );
}

export function HearingCard({
  hearing,
  caseId,
  canChange,
  canDelete,
  canRestore,
  highlighted,
  expandedByLink,
  onEdit,
  onDelete,
  onRecord,
  onRestored,
}: {
  hearing: HearingRow;
  caseId: string;
  canChange: boolean;
  canDelete: boolean;
  canRestore: boolean;
  highlighted?: boolean;
  expandedByLink?: boolean;
  onEdit: (h: HearingRow) => void;
  onDelete: (h: HearingRow) => void;
  onRecord: (h: HearingRow) => void;
  onRestored: () => void;
}) {
  const [expanded, setExpanded] = React.useState(false);
  React.useEffect(() => {
    if (expandedByLink) setExpanded(true);
  }, [expandedByLink]);

  const { purpose, rest } = splitNotes(hearing.notes);
  const days = daysFromToday(hearing.hearing_date);
  const upcoming = hearing.status === "scheduled" && days !== null && days >= 0;
  const needsUpdate = isOverdueUpdate(hearing);
  const hasMore = !!rest || hearing.arguments_made.length > 0 || hearing.pending_tasks.length > 0;

  return (
    <li
      id={`hearing-${hearing.id}`}
      className={cn("flex gap-4 px-4 py-4 transition-colors sm:px-5", highlighted && "bg-primary-soft ring-2 ring-inset ring-primary/40")}
    >
      <DateBlock date={hearing.hearing_date} muted={!upcoming} />

      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1">
          <div className="min-w-0">
            <p className="text-base font-medium leading-snug text-fg">{displayPurpose(purpose) || (hearing.status === "completed" ? "Hearing" : "Court date")}</p>
            <p className="mt-0.5 text-xs text-fg-subtle">
              {new Date(`${hearing.hearing_date}T00:00:00+05:30`).toLocaleDateString("en-IN", { weekday: "long", timeZone: "Asia/Kolkata" })}
              {days !== null && upcoming ? ` · ${relativeDays(days)}` : ""}
            </p>
          </div>
          <div className="flex items-center gap-1.5">
            {needsUpdate ? (
              <Badge tone="warning" size="sm">
                Date passed · not recorded
              </Badge>
            ) : (
              <Badge tone={HEARING_STATUS_TONE[hearing.status] ?? "neutral"} size="sm">
                {HEARING_STATUS_LABEL[hearing.status] ?? hearing.status}
              </Badge>
            )}
            <HistoryButton
              caseId={caseId}
              entityType="hearing"
              entityId={hearing.id}
              iconOnly
              size="xs"
              title="Hearing history"
              subtitle={formatDate(hearing.hearing_date)}
              canRestore={canRestore}
              onRestored={onRestored}
            />
            {canChange && (
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button variant="ghost" size="icon-xs" aria-label={`More actions for the hearing on ${formatDate(hearing.hearing_date)}`}>
                    <MoreHorizontal />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent className="w-52">
                  <DropdownMenuItem onSelect={() => onEdit(hearing)}>
                    <PencilLine /> Edit hearing
                  </DropdownMenuItem>
                  {hearing.status !== "completed" && (
                    <DropdownMenuItem onSelect={() => onRecord(hearing)}>
                      <Mic /> Record what happened
                    </DropdownMenuItem>
                  )}
                  {canDelete && (
                    <>
                      <DropdownMenuSeparator />
                      <DropdownMenuItem tone="danger" onSelect={() => onDelete(hearing)}>
                        <Trash2 /> Delete hearing
                      </DropdownMenuItem>
                    </>
                  )}
                </DropdownMenuContent>
              </DropdownMenu>
            )}
          </div>
        </div>

        {(hearing.orders_passed || hearing.court_directions.length > 0 || hearing.next_hearing_date) && (
          <div className="mt-3 space-y-3">
            {hearing.orders_passed && (
              <div className="rounded-lg border border-border bg-surface-muted px-3.5 py-2.5">
                <p className="text-2xs font-semibold uppercase tracking-wide text-fg-subtle">Orders passed</p>
                <p className="mt-1 whitespace-pre-line text-sm leading-relaxed text-fg">{hearing.orders_passed}</p>
              </div>
            )}
            {hearing.court_directions.length > 0 && (
              <div>
                <p className="mb-1 text-2xs font-semibold uppercase tracking-wide text-fg-subtle">Court directions</p>
                <BulletList items={hearing.court_directions} />
              </div>
            )}
            {hearing.next_hearing_date && (
              <p className="flex items-center gap-1.5 text-sm text-fg-muted">
                <CalendarClock className="size-4 text-fg-subtle" aria-hidden />
                Next date <span className="font-medium text-fg">{formatDate(hearing.next_hearing_date)}</span>
              </p>
            )}
          </div>
        )}

        {needsUpdate && canChange && (
          <Button variant="secondary" size="sm" className="mt-3" onClick={() => onRecord(hearing)}>
            <Mic /> Record what happened
          </Button>
        )}

        {hasMore && (
          <>
            <button
              type="button"
              onClick={() => setExpanded((v) => !v)}
              aria-expanded={expanded}
              className="mt-3 inline-flex items-center gap-1 rounded text-xs font-medium text-fg-subtle hover:text-fg"
            >
              <ChevronDown className={cn("size-3.5 transition-transform", expanded && "rotate-180")} />
              {expanded ? "Hide details" : "More details"}
            </button>
            {expanded && (
              <div className="mt-3 space-y-3 border-t border-border pt-3">
                {hearing.arguments_made.length > 0 && (
                  <div>
                    <p className="mb-1 text-2xs font-semibold uppercase tracking-wide text-fg-subtle">Arguments made</p>
                    <BulletList items={hearing.arguments_made} />
                  </div>
                )}
                {hearing.pending_tasks.length > 0 && (
                  <div>
                    <p className="mb-1 text-2xs font-semibold uppercase tracking-wide text-fg-subtle">Follow-ups noted</p>
                    <BulletList items={hearing.pending_tasks} />
                  </div>
                )}
                {rest && (
                  <div>
                    <p className="mb-1 text-2xs font-semibold uppercase tracking-wide text-fg-subtle">Notes</p>
                    <p className="whitespace-pre-line text-sm leading-relaxed text-fg-muted">{rest}</p>
                  </div>
                )}
              </div>
            )}
          </>
        )}
      </div>
    </li>
  );
}
