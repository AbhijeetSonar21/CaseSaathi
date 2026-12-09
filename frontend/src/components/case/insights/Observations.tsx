"use client";

import * as React from "react";
import { cn } from "@/lib/utils";
import { KIND_LABEL, sortObservations, type Observation, type Severity } from "./types";
import { Sources } from "./Sources";

const DOT: Record<Severity, string> = {
  important: "bg-danger",
  attention: "bg-warning",
  info: "bg-fg-faint",
};

const SEVERITY_TEXT: Record<Severity, { label: string; className: string } | null> = {
  important: { label: "Important", className: "text-danger" },
  attention: { label: "Worth a look", className: "text-warning" },
  info: null,
};

function ObservationRow({ item }: { item: Observation }) {
  const sev = SEVERITY_TEXT[item.severity];
  return (
    <li className="flex gap-3 py-4 first:pt-1">
      <span className={cn("mt-[7px] size-2 shrink-0 rounded-full", DOT[item.severity])} aria-hidden />
      <div className="min-w-0 flex-1">
        <p className="flex flex-wrap items-center gap-x-2 text-2xs font-medium uppercase tracking-wider text-fg-subtle">
          <span>{KIND_LABEL[item.kind] ?? "Observation"}</span>
          {sev && <span className={cn("normal-case tracking-normal", sev.className)}>{sev.label}</span>}
        </p>
        <h4 className="mt-0.5 text-base font-medium text-fg">{item.title}</h4>
        {item.detail && <p className="mt-1 max-w-[68ch] text-sm leading-relaxed text-fg-muted">{item.detail}</p>}
        <Sources citations={item.citations} className="mt-2.5" />
      </div>
    </li>
  );
}

/** "What stands out": observations an experienced advocate would notice, most important first. */
export function Observations({ items }: { items: Observation[] }) {
  const sorted = React.useMemo(() => sortObservations(items), [items]);
  if (sorted.length === 0) {
    return <p className="py-2 text-sm text-fg-subtle">Nothing unusual stands out in the records as they are today.</p>;
  }
  return <ul className="divide-y divide-border">{sorted.map((o) => <ObservationRow key={o.id} item={o} />)}</ul>;
}
