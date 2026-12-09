"use client";

import * as React from "react";
import useSWRInfinite from "swr/infinite";
import { Download, History, RefreshCw } from "lucide-react";
import { downloadFile, errorMessage } from "@/lib/api";
import { fetcher, useApi } from "@/lib/data";
import type { ApiError } from "@/lib/api";
import { VersionHistorySheet } from "@/components/history/VersionHistory";
import { Button, EmptyState, Notice, Segmented, Skeleton, Tooltip, toast } from "@/components/ui";
import { useCase } from "../CaseContext";
import { SectionActions } from "../SectionActions";
import { ActivityFilters, activeFilterCount, NO_FILTERS, type ActivityFilterState } from "../activity/ActivityFilters";
import { ActivityRow } from "../activity/ActivityRow";
import { groupByDay, recordLabel, recordTarget, type ActivityItem, type ActivityOptions, type ActivityPage } from "../activity/model";

const PAGE = 30;

function query(f: ActivityFilterState): URLSearchParams {
  const q = new URLSearchParams();
  if (f.q.trim()) q.set("q", f.q.trim());
  if (f.actor) q.set("actor", f.actor);
  if (f.entityType) q.set("entity_type", f.entityType);
  if (f.action) q.set("action", f.action);
  if (f.from) q.set("from", f.from);
  if (f.to) q.set("to", f.to);
  if (f.includeViews) q.set("include_views", "true");
  return q;
}

/** The case's activity log: who changed what, when and how, newest first, grouped by day. */
export default function ActivitySection() {
  const { caseId, api, data: caseData, setSection } = useCase();
  const [filters, setFilters] = React.useState<ActivityFilterState>(NO_FILTERS);
  const [exporting, setExporting] = React.useState(false);
  const [history, setHistory] = React.useState<ActivityItem | null>(null);

  const people = React.useMemo(
    () => (caseData?.participants ?? []).map((p) => ({ id: p.user_id, name: p.full_name })),
    [caseData?.participants],
  );

  // The record kinds and "what happened" choices come from the server, so the lists never drift from what it can filter.
  const { data: options } = useApi<ActivityOptions>("/api/activity/options");
  const labels = React.useMemo(() => Object.fromEntries((options?.entity_types ?? []).map((t) => [t.value, t.label])), [options]);

  const base = React.useMemo(() => query(filters).toString(), [filters]);
  const { data, error, size, setSize, isLoading, isValidating, mutate } = useSWRInfinite<ActivityPage, ApiError>(
    (index, prev) => {
      if (prev && !prev.next_cursor) return null;
      const q = new URLSearchParams(base);
      q.set("limit", String(PAGE));
      if (index > 0 && prev?.next_cursor) q.set("cursor", prev.next_cursor);
      return `${api.activity}?${q.toString()}`;
    },
    fetcher,
    { revalidateOnFocus: false, revalidateFirstPage: true, keepPreviousData: true },
  );

  const items = React.useMemo(() => (data ?? []).flatMap((p) => p.items ?? []), [data]);
  const groups = React.useMemo(() => groupByDay(items), [items]);
  const last = data?.[data.length - 1];
  const hasMore = !!last?.next_cursor;
  const loadingMore = isValidating && size > (data?.length ?? 0);
  const filtering = activeFilterCount(filters) > 0;

  // Load the next page as the end of the list scrolls into view.
  const sentinel = React.useRef<HTMLDivElement | null>(null);
  React.useEffect(() => {
    const el = sentinel.current;
    if (!el || !hasMore) return;
    const io = new IntersectionObserver(
      (entries) => {
        if (entries[0]?.isIntersecting && !isValidating) void setSize((s) => s + 1);
      },
      { rootMargin: "240px" },
    );
    io.observe(el);
    return () => io.disconnect();
  }, [hasMore, isValidating, setSize, items.length]);

  const open = (item: ActivityItem) => {
    const t = recordTarget(item);
    if (t) setSection(t.section, t.params);
  };

  const exportCsv = async () => {
    setExporting(true);
    try {
      // Exactly what is on screen: the same filters as the list.
      const qs = query(filters).toString();
      await downloadFile(
        `${api.activity}/export.csv${qs ? `?${qs}` : ""}`,
        `${caseData?.case_number?.replace(/[^\w-]+/g, "-") || "case"}-activity.csv`,
      );
      toast.success("Activity exported", { description: "Saved as a spreadsheet (CSV)." });
    } catch (err) {
      toast.error("Couldn't export the activity", { description: errorMessage(err) });
    } finally {
      setExporting(false);
    }
  };

  return (
    <div className="space-y-5">
      <SectionActions>
        <Segmented
          aria-label="What to show"
          value={filters.includeViews ? "all" : "changes"}
          onValueChange={(v) => setFilters((f) => ({ ...f, includeViews: v === "all" }))}
          options={[
            { value: "changes", label: "Changes" },
            { value: "all", label: "Everything" },
          ]}
        />
        <Tooltip content="Download what you see here as a spreadsheet. Your filters apply.">
          <Button variant="secondary" onClick={() => void exportCsv()} loading={exporting}>
            <Download />
            Export CSV
          </Button>
        </Tooltip>
      </SectionActions>

      <ActivityFilters value={filters} onChange={setFilters} people={people} options={options} />

      {isLoading && !data ? (
        <div className="divide-y divide-border rounded-xl border border-border bg-surface" aria-busy aria-label="Loading activity">
          {Array.from({ length: 7 }).map((_, i) => (
            <div key={i} className="flex gap-3 px-4 py-3.5">
              <Skeleton className="size-8 shrink-0 rounded-full" />
              <div className="flex-1 space-y-2">
                <Skeleton className="h-3.5 w-3/5" />
                <Skeleton className="h-3 w-2/5" />
              </div>
              <Skeleton className="h-3 w-12" />
            </div>
          ))}
        </div>
      ) : error && !data ? (
        <Notice
          tone="danger"
          title="Couldn't load the activity"
          action={
            <Button size="xs" variant="secondary" onClick={() => void mutate()}>
              Retry
            </Button>
          }
        >
          {error.message}
        </Notice>
      ) : items.length === 0 ? (
        <EmptyState
          icon={<History />}
          title={filtering ? "Nothing matches those filters" : "No activity yet"}
          description={
            filtering
              ? "Try a different person, record or date range."
              : "Changes to facts, tasks, hearings, handovers and drafts will appear here with who made them and when."
          }
          action={
            filtering ? (
              <Button variant="secondary" onClick={() => setFilters({ ...NO_FILTERS, includeViews: filters.includeViews })}>
                Clear filters
              </Button>
            ) : undefined
          }
        />
      ) : (
        <div className="space-y-6">
          {groups.map((g) => (
            <section key={g.key} aria-label={g.label}>
              <h3 className="sticky top-[100px] z-10 mb-2 flex items-center gap-2 bg-canvas/90 py-1 text-xs font-semibold uppercase tracking-wider text-fg-subtle backdrop-blur xl:top-[56px]">
                {g.label}
                <span className="tnum font-normal normal-case tracking-normal text-fg-faint">
                  {g.items.length} {g.items.length === 1 ? "entry" : "entries"}
                </span>
              </h3>
              <ul className="divide-y divide-border overflow-hidden rounded-xl border border-border bg-surface">
                {g.items.map((it) => (
                  <ActivityRow
                    key={`${it.kind}-${it.id}`}
                    item={it}
                    caseNumber={caseData?.case_number}
                    labels={labels}
                    onOpen={open}
                    onViewChanges={setHistory}
                  />
                ))}
              </ul>
            </section>
          ))}

          <div ref={sentinel} className="flex min-h-10 items-center justify-center">
            {hasMore ? (
              <Button variant="secondary" size="sm" onClick={() => void setSize(size + 1)} loading={loadingMore}>
                Show earlier activity
              </Button>
            ) : (
              <p className="text-xs text-fg-faint">That&apos;s everything.</p>
            )}
          </div>
          {error && (
            <Notice
              tone="danger"
              title="Couldn't load more"
              action={
                <Button size="xs" variant="secondary" onClick={() => void mutate()}>
                  <RefreshCw />
                  Retry
                </Button>
              }
            >
              {error.message}
            </Notice>
          )}
        </div>
      )}

      {history?.entity_id && history.entity_type && (
        <VersionHistorySheet
          open
          onOpenChange={(o) => !o && setHistory(null)}
          caseId={caseId}
          entityType={history.entity_type}
          entityId={history.entity_id}
          title={`${recordLabel(history.entity_type, labels)} history`}
          subtitle={history.entity_label || undefined}
        />
      )}
    </div>
  );
}
