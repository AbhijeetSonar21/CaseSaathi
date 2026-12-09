"use client";

import * as React from "react";
import { CalendarRange, Search, X } from "lucide-react";
import { Button, Field, Input, Popover, PopoverContent, PopoverTrigger, Select } from "@/components/ui";
import { formatDate } from "@/lib/utils";
import { recordLabel, type ActivityOptions } from "./model";

export interface ActivityFilterState {
  q: string;
  actor: string;
  entityType: string;
  action: string;
  from: string;
  to: string;
  includeViews: boolean;
}

export const NO_FILTERS: ActivityFilterState = { q: "", actor: "", entityType: "", action: "", from: "", to: "", includeViews: false };

const ALL = "all";

export function activeFilterCount(f: ActivityFilterState): number {
  return [f.q.trim(), f.actor, f.entityType, f.action, f.from || f.to].filter(Boolean).length;
}

function dateLabel(from: string, to: string) {
  if (!from && !to) return "Any time";
  if (from && to) return from === to ? formatDate(from) : `${formatDate(from)} – ${formatDate(to)}`;
  return from ? `Since ${formatDate(from)}` : `Until ${formatDate(to)}`;
}

/** Person, kind of record, what happened, when, and a free-text search. */
export function ActivityFilters({
  value,
  onChange,
  people,
  options,
}: {
  value: ActivityFilterState;
  onChange: (next: ActivityFilterState) => void;
  people: { id: string; name: string }[];
  options?: ActivityOptions;
}) {
  const set = (patch: Partial<ActivityFilterState>) => onChange({ ...value, ...patch });
  const [search, setSearch] = React.useState(value.q);

  // Search as you type, without a request per key press.
  React.useEffect(() => {
    if (search === value.q) return;
    const t = window.setTimeout(() => set({ q: search }), 350);
    return () => window.clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [search]);
  React.useEffect(() => setSearch(value.q), [value.q]);

  const count = activeFilterCount(value);

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <Input
          aria-label="Search activity"
          placeholder="Search activity"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          leading={<Search />}
          inputSize="md"
          className="w-full sm:w-[190px]"
        />
        <Select
          aria-label="Person"
          className="w-[190px]"
          value={value.actor || ALL}
          onValueChange={(v) => set({ actor: v === ALL ? "" : v })}
          options={[{ value: ALL, label: "Everyone" }, ...people.map((p) => ({ value: p.id, label: p.name }))]}
        />
        <Select
          aria-label="Kind of record"
          className="w-[172px]"
          value={value.entityType || ALL}
          onValueChange={(v) => set({ entityType: v === ALL ? "" : v })}
          options={[
            { value: ALL, label: "All records" },
            ...(options?.entity_types ?? []).map((t) => ({ value: t.value, label: recordLabel(t.value, { [t.value]: t.label }) })),
          ]}
        />
        <Select
          aria-label="What happened"
          className="w-[150px]"
          value={value.action || ALL}
          onValueChange={(v) => set({ action: v === ALL ? "" : v })}
          options={[{ value: ALL, label: "Any action" }, ...(options?.actions ?? [])]}
        />
        <Popover>
          <PopoverTrigger asChild>
            <Button variant="secondary" size="md" className="gap-2 font-normal" aria-label="Choose dates">
              <CalendarRange className="text-fg-subtle" />
              <span className={value.from || value.to ? "text-fg" : "text-fg-muted"}>{dateLabel(value.from, value.to)}</span>
            </Button>
          </PopoverTrigger>
          <PopoverContent className="w-[300px] space-y-3 p-4" align="start">
            <Field label="From" htmlFor="activity-from">
              <Input
                id="activity-from"
                type="date"
                value={value.from}
                max={value.to || undefined}
                onChange={(e) => set({ from: e.target.value })}
              />
            </Field>
            <Field label="To" htmlFor="activity-to">
              <Input
                id="activity-to"
                type="date"
                value={value.to}
                min={value.from || undefined}
                onChange={(e) => set({ to: e.target.value })}
              />
            </Field>
            {(value.from || value.to) && (
              <Button variant="ghost" size="sm" onClick={() => set({ from: "", to: "" })}>
                Any time
              </Button>
            )}
          </PopoverContent>
        </Popover>
      </div>
      {count > 0 && (
        <div className="flex flex-wrap items-center gap-2 text-xs text-fg-subtle">
          <span>
            {count} filter{count === 1 ? "" : "s"} on
          </span>
          <Button variant="ghost" size="xs" onClick={() => onChange({ ...NO_FILTERS, includeViews: value.includeViews })}>
            <X />
            Clear filters
          </Button>
        </div>
      )}
    </div>
  );
}
