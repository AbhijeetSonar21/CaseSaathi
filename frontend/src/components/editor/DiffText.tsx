"use client";

import * as React from "react";
import { diffWordsWithSpace } from "diff";
import { cn } from "@/lib/utils";

/**
 * Word-level comparison of two texts. Removed words are struck through in red,
 * added words highlighted in green. Works for every Indian script (splits on whitespace).
 */
export function DiffText({
  before,
  after,
  mode = "inline",
  className,
  lang,
}: {
  before: string;
  after: string;
  /** inline = one merged view; after = only the new text; side = two columns */
  mode?: "inline" | "after" | "side";
  className?: string;
  lang?: string;
}) {
  const parts = React.useMemo(() => diffWordsWithSpace(before || "", after || ""), [before, after]);

  if (mode === "after") {
    return (
      <p lang={lang} className={cn("whitespace-pre-wrap text-sm leading-6 text-fg", className)}>
        {after}
      </p>
    );
  }

  if (mode === "side") {
    return (
      <div className={cn("grid gap-3 md:grid-cols-2", className)}>
        <div className="min-w-0 rounded-lg border border-border bg-surface-muted p-3">
          <p className="mb-1.5 text-2xs font-semibold uppercase tracking-wide text-fg-subtle">Before</p>
          <p lang={lang} className="whitespace-pre-wrap text-sm leading-6 text-fg">
            {parts.map((p, i) =>
              p.added ? null : (
                <span key={i} className={cn(p.removed && "rounded-sm bg-danger-soft text-danger line-through decoration-danger/60")}>
                  {p.value}
                </span>
              ),
            )}
          </p>
        </div>
        <div className="min-w-0 rounded-lg border border-border bg-surface p-3">
          <p className="mb-1.5 text-2xs font-semibold uppercase tracking-wide text-fg-subtle">After</p>
          <p lang={lang} className="whitespace-pre-wrap text-sm leading-6 text-fg">
            {parts.map((p, i) =>
              p.removed ? null : (
                <span key={i} className={cn(p.added && "rounded-sm bg-success-soft text-success")}>
                  {p.value}
                </span>
              ),
            )}
          </p>
        </div>
      </div>
    );
  }

  return (
    <p lang={lang} className={cn("whitespace-pre-wrap text-sm leading-6 text-fg", className)}>
      {parts.map((p, i) => (
        <span
          key={i}
          className={cn(
            p.added && "rounded-sm bg-success-soft text-success",
            p.removed && "rounded-sm bg-danger-soft text-danger line-through decoration-danger/60",
          )}
        >
          {p.value}
        </span>
      ))}
    </p>
  );
}

/** Count of changed words, for "12 words changed" labels. */
export function changedWordCount(before: string, after: string): number {
  return diffWordsWithSpace(before || "", after || "")
    .filter((p) => p.added || p.removed)
    .reduce((n, p) => n + p.value.split(/\s+/).filter(Boolean).length, 0);
}
