"use client";

import * as React from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useCase } from "@/components/case/CaseContext";
import { Badge, Notice } from "@/components/ui";

/* -------------------------------------------------------------------------- */
/* Query-string helpers (deep links into a section)                           */
/* -------------------------------------------------------------------------- */

/** Read a section's deep-link params and drop them from the URL once handled. */
export function useCaseQuery() {
  const router = useRouter();
  const params = useSearchParams();
  const { caseId } = useCase();
  const clear = React.useCallback(
    (...names: string[]) => {
      const q = new URLSearchParams(Array.from(params.entries()));
      let changed = false;
      for (const n of names) {
        if (q.has(n)) {
          q.delete(n);
          changed = true;
        }
      }
      if (changed) router.replace(`/cases/${caseId}?${q.toString()}`, { scroll: false });
    },
    [params, router, caseId],
  );
  return { params, clear };
}

/**
 * Scroll an element into view and highlight it briefly. Returns the id that is currently highlighted.
 * `ready` should be true once the element can exist (data loaded).
 */
export function useScrollHighlight(domId: string | null, ready: boolean) {
  const [active, setActive] = React.useState<string | null>(null);
  React.useEffect(() => {
    if (!domId || !ready) return;
    let tries = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const attempt = () => {
      const el = document.getElementById(domId);
      if (!el) {
        if (tries++ < 10) timer = setTimeout(attempt, 120);
        return;
      }
      el.scrollIntoView({ behavior: "smooth", block: "center" });
      setActive(domId);
      timer = setTimeout(() => setActive(null), 3200);
    };
    attempt();
    return () => {
      if (timer) clearTimeout(timer);
    };
  }, [domId, ready]);
  return active;
}

/* -------------------------------------------------------------------------- */
/* Read-only state                                                            */
/* -------------------------------------------------------------------------- */

/** True when the case accepts changes. Closed and trashed cases are read-only. */
export function useCanChange() {
  const { isClosed, isTrashed } = useCase();
  return !isClosed && !isTrashed;
}

export function ClosedNotice({ className }: { className?: string }) {
  const { isClosed, isTrashed } = useCase();
  if (!isClosed || isTrashed) return null;
  return (
    <Notice tone="neutral" className={className} title="This case is closed">
      You can read everything, but changes are turned off. Reopen the case from the menu at the top to continue working.
    </Notice>
  );
}

/* -------------------------------------------------------------------------- */
/* Dates                                                                      */
/* -------------------------------------------------------------------------- */

const IST = "Asia/Kolkata";

/** Today's date in India as YYYY-MM-DD. */
export function todayIso(): string {
  return new Date().toLocaleDateString("en-CA", { timeZone: IST });
}

/** Returns the value when it is a plain YYYY-MM-DD date, otherwise null. */
export function asIsoDate(value?: string | null): string | null {
  if (!value) return null;
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(value.trim());
  return m ? `${m[1]}-${m[2]}-${m[3]}` : null;
}

/** "24 Nov" (adds the year when it is not the current one). */
export function shortDate(value?: string | null): string {
  if (!value) return "";
  const d = new Date(value.length <= 10 ? `${value}T00:00:00+05:30` : value);
  if (Number.isNaN(d.getTime())) return "";
  const sameYear = d.toLocaleDateString("en-CA", { timeZone: IST, year: "numeric" }) === todayIso().slice(0, 4);
  return d.toLocaleDateString("en-IN", { day: "numeric", month: "short", ...(sameYear ? {} : { year: "numeric" }), timeZone: IST });
}

/** "today", "tomorrow", "in 13 days", "yesterday", "5 days ago". */
export function relativeDays(days: number | null): string {
  if (days === null) return "";
  if (days === 0) return "today";
  if (days === 1) return "tomorrow";
  if (days === -1) return "yesterday";
  return days > 0 ? `in ${days} days` : `${Math.abs(days)} days ago`;
}

/* -------------------------------------------------------------------------- */
/* Fact vocabulary                                                            */
/* -------------------------------------------------------------------------- */

export const FACT_CATEGORY_ORDER = ["party", "fact", "claim", "opposing_claim", "evidence"] as const;

export const FACT_CATEGORY_LABEL: Record<string, string> = {
  party: "Parties",
  fact: "Key facts",
  claim: "Claims and relief sought",
  opposing_claim: "Opposing claims",
  evidence: "Evidence and documents",
};

export const FACT_CATEGORY_SINGULAR: Record<string, string> = {
  party: "Party",
  fact: "Fact",
  claim: "Claim",
  opposing_claim: "Opposing claim",
  evidence: "Evidence",
};

/** How a statement came to be in the record. Statements the client made plainly need no badge in lists. */
export function SourceBasisBadge({ basis, showStated }: { basis?: string | null; showStated?: boolean }) {
  if (basis === "ai_inferred") {
    return (
      <Badge tone="violet" size="sm">
        Inferred, please check
      </Badge>
    );
  }
  if (basis === "missing_needs_confirmation") {
    return (
      <Badge tone="warning" size="sm">
        Needs confirmation
      </Badge>
    );
  }
  if (showStated && basis === "explicitly_mentioned") {
    return (
      <Badge tone="info" size="sm">
        Stated by client
      </Badge>
    );
  }
  return null;
}

/* -------------------------------------------------------------------------- */
/* How a piece of text was changed (typed, dictated, quick rewrite)           */
/* -------------------------------------------------------------------------- */

export type ChangeSourceKind = "manual" | "voice" | "selection_edit";

/**
 * Remembers the most telling way an editor's text was changed, so saves can tell the history
 * ("dictated", "edited with a suggestion") even when the user also typed a few words afterwards.
 */
export function useEditSource() {
  const ref = React.useRef<{ source: ChangeSourceKind; note?: string }>({ source: "manual" });
  const track = React.useCallback((source: ChangeSourceKind, note?: string) => {
    if (source !== "manual") ref.current = { source, note };
  }, []);
  const reset = React.useCallback(() => {
    ref.current = { source: "manual" };
  }, []);
  const get = React.useCallback(() => ref.current, []);
  return { track, reset, get };
}
