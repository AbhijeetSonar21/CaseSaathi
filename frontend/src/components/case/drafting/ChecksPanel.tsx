"use client";

import * as React from "react";
import { CheckCircle2, ChevronRight, CircleDot, Eye } from "lucide-react";
import { cn } from "@/lib/utils";
import { Badge, Button, Notice } from "@/components/ui";
import { blockLabel } from "@/components/documents/ir-utils";
import type { DocFinding, DocIR, DocLint } from "@/components/documents/draft-types";

/** The checks on the draft as a quiet list: what to fill in, and what to look at before filing. */
/** A plain note above the findings, with something to do about it. */
export interface CheckNote {
  id: string;
  title: string;
  message: string;
  action?: { label: string; onClick: () => void };
}

export function ChecksPanel({
  lint,
  ir,
  pending,
  notes = [],
  onGo,
}: {
  lint: DocLint | null;
  ir: DocIR;
  /** The page has changes the checks haven't seen yet. */
  pending: boolean;
  notes?: CheckNote[];
  onGo: (f: DocFinding) => void;
}) {
  const noteList = notes.length > 0 && (
    <div className="space-y-2 px-2.5">
      {notes.map((n) => (
        <Notice key={n.id} tone="warning" title={n.title}>
          <p>{n.message}</p>
          {n.action && (
            <Button size="sm" variant="secondary" className="mt-2" onClick={n.action.onClick}>
              {n.action.label}
            </Button>
          )}
        </Notice>
      ))}
    </div>
  );

  if (!lint) {
    return (
      <div className="space-y-3 py-3">
        {noteList}
        <p className="px-4 py-3 text-center text-sm text-fg-subtle">Checks appear once the draft is saved.</p>
      </div>
    );
  }
  const blocking = lint.findings.filter((f) => f.severity === "blocking");
  const review = lint.findings.filter((f) => f.severity === "review");

  if (!blocking.length && !review.length) {
    return (
      <div className="py-3">
        {noteList}
        <div className="flex flex-col items-center gap-2 px-6 py-8 text-center">
          <span className="flex size-10 items-center justify-center rounded-full bg-success-soft text-success">
            <CheckCircle2 className="size-5" />
          </span>
          <p className="text-sm font-semibold text-fg">{notes.length ? "No blanks or flagged text" : "Nothing to fix"}</p>
          <p className="text-xs text-fg-subtle">No blanks to fill in and nothing that needs a second look.{pending ? " Checking your latest changes…" : ""}</p>
        </div>
      </div>
    );
  }

  const Row = ({ f }: { f: DocFinding }) => (
    <li>
      <button
        type="button"
        onClick={() => onGo(f)}
        className="group flex w-full items-start gap-2.5 rounded-lg px-2.5 py-2 text-left transition-colors hover:bg-surface-sunken focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/40"
      >
        <span className={cn("mt-1 shrink-0", f.severity === "blocking" ? "text-warning" : "text-info")}>{f.severity === "blocking" ? <CircleDot className="size-3.5" /> : <Eye className="size-3.5" />}</span>
        <span className="min-w-0 flex-1">
          <span className="block text-sm text-fg">{f.message}</span>
          <span className="mt-0.5 flex flex-wrap items-center gap-x-2 text-2xs text-fg-subtle">
            <span>{blockLabel(ir, f.container_id || f.block_id)}</span>
            {f.text ? <q className="max-w-full truncate rounded bg-surface-sunken px-1 py-px text-fg-muted">{f.text}</q> : null}
          </span>
          {f.suggestion ? <span className="mt-0.5 block text-2xs text-fg-muted">{f.suggestion}</span> : null}
        </span>
        <ChevronRight className="mt-1 size-3.5 shrink-0 text-fg-faint opacity-0 transition-opacity group-hover:opacity-100" aria-hidden />
      </button>
    </li>
  );

  return (
    <div className="space-y-4 px-2 py-3">
      {noteList}
      {pending && <p className="px-2.5 text-2xs text-fg-subtle">Your latest changes aren&apos;t checked yet.</p>}
      {blocking.length > 0 && (
        <section aria-label="To fill in before filing">
          <h3 className="mb-1 flex items-center gap-2 px-2.5 text-xs font-semibold uppercase tracking-wider text-fg-subtle">
            To fill in before filing
            <Badge tone="warning" size="sm">
              {blocking.length}
            </Badge>
          </h3>
          <ul>
            {blocking.map((f) => (
              <Row key={f.id} f={f} />
            ))}
          </ul>
        </section>
      )}
      {review.length > 0 && (
        <section aria-label="Please look at these">
          <h3 className="mb-1 flex items-center gap-2 px-2.5 text-xs font-semibold uppercase tracking-wider text-fg-subtle">
            Please look at these
            <Badge tone="info" size="sm">
              {review.length}
            </Badge>
          </h3>
          <ul>
            {review.map((f) => (
              <Row key={f.id} f={f} />
            ))}
          </ul>
          <Notice tone="neutral" className="mx-2.5 mt-2">
            You&apos;ll be asked to confirm these when you finalise.
          </Notice>
        </section>
      )}
    </div>
  );
}
