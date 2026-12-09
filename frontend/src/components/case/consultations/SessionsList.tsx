"use client";

import * as React from "react";
import { ChevronRight, ClipboardCheck, Lock, Mic } from "lucide-react";
import { languageName } from "@/lib/languages";
import { cn, formatDateTime, formatRelative, pluralize } from "@/lib/utils";
import {
  Badge,
  Button,
  EmptyState,
  Notice,
  Skeleton,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui";
import type { ApiError } from "@/lib/api";
import {
  durationSeconds,
  formatDuration,
  MODE_LABEL,
  pickBrief,
  sessionStatus,
  type ConsultationRow,
  type SessionStatus,
} from "./meta";

export function StatusBadge({ status, className }: { status: SessionStatus; className?: string }) {
  return (
    <Badge tone={status.tone} dot={!status.live} className={className} title={status.hint}>
      {status.live && (
        <span className="relative flex size-1.5">
          <span className="absolute inline-flex size-full animate-ping rounded-full bg-current opacity-60" />
          <span className="relative inline-flex size-1.5 rounded-full bg-current" />
        </span>
      )}
      {status.label}
    </Badge>
  );
}

interface Row {
  c: ConsultationRow;
  status: SessionStatus;
  who: string;
  language: string;
  when: string;
  relative: string;
  length: string;
}

export function SessionsList({
  sessions,
  loading,
  error,
  onRetry,
  briefs,
  names,
  liveId,
  canStart,
  onOpen,
  onStart,
  canReview,
}: {
  sessions: ConsultationRow[] | undefined;
  loading: boolean;
  error?: ApiError;
  onRetry: () => void;
  briefs: { consultation_id?: string; summary_status?: string; created_at?: string | null }[];
  names: Record<string, string>;
  liveId: string | null;
  canStart: boolean;
  onOpen: (id: string) => void;
  onStart: () => void;
  canReview: boolean;
}) {
  if (loading && !sessions) {
    return (
      <div className="space-y-2.5">
        {[0, 1, 2].map((i) => (
          <Skeleton key={i} className="h-[60px] w-full rounded-xl" />
        ))}
      </div>
    );
  }

  if (error && !sessions) {
    return (
      <Notice
        tone="danger"
        title="Couldn't load consultations"
        action={
          <Button variant="secondary" size="xs" onClick={onRetry}>
            Try again
          </Button>
        }
      >
        {error.message}
      </Notice>
    );
  }

  if (!sessions || sessions.length === 0) {
    return (
      <div className="rounded-xl border border-border bg-surface shadow-xs">
        <EmptyState
          icon={<Mic />}
          title="No consultations yet"
          description="Record a client meeting or dictate notes. You review the summary first."
          action={
            canStart ? (
              <Button variant="primary" onClick={onStart}>
                <Mic /> Record consultation
              </Button>
            ) : undefined
          }
        />
      </div>
    );
  }

  const rows: Row[] = sessions.map((c) => {
    const brief = pickBrief(briefs.filter((b) => b.consultation_id === c.id));
    const status = sessionStatus(c, brief, liveId === c.id);
    return {
      c,
      status,
      who: c.advocate_name || names[c.advocate_id] || "Advocate",
      language: languageName(c.consent_language || "en"),
      when: formatDateTime(c.started_at),
      relative: formatRelative(c.started_at),
      length: formatDuration(durationSeconds(c)),
    };
  });
  const toReview = rows.filter((r) => r.status.key === "review");

  return (
    <div className="space-y-4">
      {canReview && toReview.length > 0 && (
        <Notice
          tone="warning"
          icon={<ClipboardCheck />}
          title={toReview.length === 1 ? "1 summary is waiting for your review" : `${toReview.length} summaries are waiting for your review`}
          action={
            <Button variant="secondary" size="xs" onClick={() => onOpen(toReview[0].c.id)}>
              Review
            </Button>
          }
        >
          Not in the case file until you confirm.
        </Notice>
      )}

      {/* Laptop: a table */}
      <TableContainer className="hidden md:block">
        <Table>
          <TableHeader>
            <tr>
              <TableHead>Session</TableHead>
              <TableHead>Language</TableHead>
              <TableHead>Captured as</TableHead>
              <TableHead>Length</TableHead>
              <TableHead>Recorded by</TableHead>
              <TableHead>Status</TableHead>
              <TableHead className="w-8">
                <span className="sr-only">Open</span>
              </TableHead>
            </tr>
          </TableHeader>
          <TableBody>
            {rows.map((r) => (
              <TableRow key={r.c.id} onClick={() => onOpen(r.c.id)}>
                <TableCell>
                  <button
                    type="button"
                    className="block text-left font-medium text-fg hover:underline"
                    onClick={(e) => {
                      e.stopPropagation();
                      onOpen(r.c.id);
                    }}
                  >
                    {r.when}
                  </button>
                  <span className="text-xs text-fg-subtle">{r.relative}</span>
                </TableCell>
                <TableCell className="text-fg-muted">{r.language}</TableCell>
                <TableCell className="text-fg-muted">{MODE_LABEL[r.c.session_type] ?? r.c.session_type}</TableCell>
                <TableCell className="tnum text-fg-muted">{r.length}</TableCell>
                <TableCell className="text-fg-muted">{r.who}</TableCell>
                <TableCell>
                  <StatusBadge status={r.status} />
                </TableCell>
                <TableCell className="text-fg-faint">
                  <ChevronRight className="size-4 transition-transform group-hover:translate-x-0.5" aria-hidden />
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </TableContainer>

      {/* Phone: stacked cards */}
      <ul className="space-y-2.5 md:hidden">
        {rows.map((r) => (
          <li key={r.c.id}>
            <button
              type="button"
              onClick={() => onOpen(r.c.id)}
              className={cn(
                "flex w-full flex-col gap-2 rounded-xl border border-border bg-surface p-4 text-left shadow-xs transition-colors",
                "hover:border-border-strong hover:bg-surface-muted/50",
              )}
            >
              <span className="flex items-start justify-between gap-3">
                <span>
                  <span className="block text-sm font-semibold text-fg">{r.when}</span>
                  <span className="text-xs text-fg-subtle">{r.relative}</span>
                </span>
                <StatusBadge status={r.status} />
              </span>
              <span className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-xs text-fg-muted">
                <span>{r.language}</span>
                <span aria-hidden>·</span>
                <span>{MODE_LABEL[r.c.session_type] ?? r.c.session_type}</span>
                {r.length !== "—" && (
                  <>
                    <span aria-hidden>·</span>
                    <span className="tnum">{r.length}</span>
                  </>
                )}
                <span aria-hidden>·</span>
                <span>{r.who}</span>
              </span>
            </button>
          </li>
        ))}
      </ul>

      <p className="flex items-center gap-1.5 text-2xs text-fg-subtle">
        <Lock className="size-3" aria-hidden />
        {pluralize(rows.length, "consultation")}. Stored audio can only be played by the advocate who recorded it.
      </p>
    </div>
  );
}
