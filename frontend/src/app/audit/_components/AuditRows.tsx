"use client";

import * as React from "react";
import Link from "next/link";
import { ArrowUpRight, ChevronRight, Trash2 } from "lucide-react";
import {
  Avatar,
  Badge,
  Skeleton,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui";
import { roleLabel } from "@/lib/recent";
import { cn } from "@/lib/utils";
import {
  actionLabel,
  dayHeading,
  detailEntries,
  entityNoun,
  entryTone,
  istDayKey,
  recordLink,
  sourceLabel,
  timeOfDay,
  type AuditRow,
} from "./auditUtils";

interface Group {
  key: string;
  heading: string;
  rows: AuditRow[];
}

function groupByDay(rows: AuditRow[], today: string): Group[] {
  const groups: Group[] = [];
  for (const r of rows) {
    const key = istDayKey(r.created_at);
    const last = groups[groups.length - 1];
    if (last && last.key === key) last.rows.push(r);
    else groups.push({ key, heading: dayHeading(key, today), rows: [r] });
  }
  return groups;
}

const TONE_DOT: Record<string, string> = { danger: "bg-danger", warning: "bg-warning", neutral: "bg-fg-faint/70" };

function CaseCell({ row, compact }: { row: AuditRow; compact?: boolean }) {
  const erased = row.case_erased || (!row.case_id && !!row.case_number);
  if (erased) {
    return (
      <span className="inline-flex flex-wrap items-center gap-1.5">
        {row.case_number && <span className="tnum text-sm text-fg-muted">{row.case_number}</span>}
        <Badge tone="neutral" size="sm">
          <Trash2 /> Case erased
        </Badge>
      </span>
    );
  }
  if (!row.case_id) return compact ? null : <span className="text-fg-faint">—</span>;
  return (
    <Link
      href={`/cases/${row.case_id}`}
      className="group/case block max-w-[260px] rounded outline-none focus-visible:shadow-focus"
    >
      <span className="tnum text-sm font-medium text-fg group-hover/case:text-primary">{row.case_number ?? "Open case"}</span>
      {!compact && row.case_title && <span className="block truncate text-xs text-fg-subtle">{row.case_title}</span>}
    </Link>
  );
}

function Details({ row }: { row: AuditRow }) {
  const entries = detailEntries(row.details);
  const source = sourceLabel(typeof row.details?.source === "string" ? (row.details.source as string) : null);
  const link = recordLink(row);
  const facts: { label: string; value: string }[] = [];
  if (row.entity_type && row.entity_type !== "case") facts.push({ label: "About", value: entityNoun(row.entity_type).replace(/^./, (c) => c.toUpperCase()) });
  if (source) facts.push({ label: "How", value: source });
  facts.push(...entries);
  if (row.user_email && !facts.some((f) => f.value.toLowerCase() === row.user_email!.toLowerCase())) facts.push({ label: "Email", value: row.user_email });
  if (row.ip_address) facts.push({ label: "IP address", value: row.ip_address });

  return (
    <div className="space-y-3">
      {facts.length > 0 ? (
        <dl className="grid gap-x-8 gap-y-2 sm:grid-cols-2">
          {facts.map((f, i) => (
            <div key={`${f.label}-${i}`} className="min-w-0">
              <dt className="text-2xs font-medium uppercase tracking-wide text-fg-subtle">{f.label}</dt>
              <dd className="break-words text-sm text-fg">{f.value}</dd>
            </div>
          ))}
        </dl>
      ) : (
        <p className="text-sm text-fg-subtle">No further details were recorded for this entry.</p>
      )}
      {link && (
        <Link
          href={link.href}
          className="inline-flex items-center gap-1 rounded text-sm font-medium text-primary underline-offset-2 outline-none hover:underline focus-visible:shadow-focus"
        >
          {link.label} <ArrowUpRight className="size-3.5" aria-hidden />
        </Link>
      )}
    </div>
  );
}

function ExpandButton({ open, onClick, id, controls }: { open: boolean; onClick: () => void; id: string; controls: string }) {
  return (
    <button
      type="button"
      id={id}
      onClick={onClick}
      aria-expanded={open}
      aria-controls={controls}
      aria-label={open ? "Hide details" : "Show details"}
      className="flex size-7 items-center justify-center rounded-md text-fg-subtle outline-none transition-colors hover:bg-surface-sunken hover:text-fg focus-visible:shadow-focus"
    >
      <ChevronRight className={cn("size-4 transition-transform", open && "rotate-90")} aria-hidden />
    </button>
  );
}

function SkeletonRows() {
  return (
    <>
      {Array.from({ length: 7 }).map((_, i) => (
        <TableRow key={i}>
          <TableCell>
            <Skeleton className="h-3.5 w-14" />
          </TableCell>
          <TableCell>
            <div className="flex items-center gap-2">
              <Skeleton className="size-6 rounded-full" />
              <Skeleton className="h-3.5 w-24" />
            </div>
          </TableCell>
          <TableCell>
            <Skeleton className="h-3.5 w-3/4" />
          </TableCell>
          <TableCell className="hidden lg:table-cell">
            <Skeleton className="h-3.5 w-20" />
          </TableCell>
          <TableCell />
        </TableRow>
      ))}
    </>
  );
}

export interface AuditRowsProps {
  rows: AuditRow[];
  loading: boolean;
  today: string;
}

/** The trail as a table on laptops and a stacked list on phones. Rows open to show what was recorded. */
export function AuditRows({ rows, loading, today }: AuditRowsProps) {
  const [open, setOpen] = React.useState<Record<string, true>>({});
  const toggle = (id: string) =>
    setOpen((o) => {
      const n = { ...o };
      if (n[id]) delete n[id];
      else n[id] = true;
      return n;
    });
  const groups = React.useMemo(() => groupByDay(rows, today), [rows, today]);

  return (
    <>
      {/* Phones: stacked entries */}
      <div className="space-y-4 md:hidden">
        {loading
          ? Array.from({ length: 5 }).map((_, i) => (
              <div key={i} className="rounded-xl border border-border/70 bg-surface p-4">
                <Skeleton className="h-3.5 w-1/3" />
                <Skeleton className="mt-3 h-3.5 w-full" />
                <Skeleton className="mt-2 h-3.5 w-2/3" />
              </div>
            ))
          : groups.map((g) => (
              <section key={g.key || "unknown"} aria-label={g.heading} className="space-y-2">
                <h3 className="px-1 text-xs font-semibold text-fg-muted">{g.heading}</h3>
                <ul className="divide-y divide-border/50 overflow-hidden rounded-xl border border-border/70 bg-surface">
                  {g.rows.map((r) => {
                    const isOpen = !!open[r.id];
                    const tone = entryTone(r.action);
                    return (
                      <li key={r.id} className="px-4 py-3">
                        <div className="flex items-start gap-3">
                          <Avatar name={r.user_name} size="sm" className="mt-0.5" />
                          <div className="min-w-0 flex-1">
                            <p className="text-sm text-fg">{r.description || actionLabel(r)}</p>
                            <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-fg-subtle">
                              <span className="tnum">{timeOfDay(r.created_at)}</span>
                              <span aria-hidden>·</span>
                              <span className="inline-flex items-center gap-1.5">
                                <span className={cn("size-1.5 rounded-full", TONE_DOT[tone])} aria-hidden />
                                {actionLabel(r)}
                              </span>
                            </p>
                            {(r.case_id || r.case_number) && (
                              <div className="mt-1.5 text-xs">
                                <CaseCell row={r} compact />
                              </div>
                            )}
                          </div>
                          <ExpandButton open={isOpen} onClick={() => toggle(r.id)} id={`m-btn-${r.id}`} controls={`m-det-${r.id}`} />
                        </div>
                        {isOpen && (
                          <div id={`m-det-${r.id}`} className="mt-3 rounded-lg bg-surface-muted px-3 py-3">
                            <Details row={r} />
                          </div>
                        )}
                      </li>
                    );
                  })}
                </ul>
              </section>
            ))}
      </div>

      {/* Tablets and laptops: table */}
      <TableContainer className="hidden md:block">
        <Table>
          <TableHeader>
            <TableRow className="hover:bg-transparent">
              <TableHead className="w-28">Time</TableHead>
              <TableHead className="w-[210px]">Person</TableHead>
              <TableHead>What happened</TableHead>
              <TableHead className="hidden lg:table-cell">Case</TableHead>
              <TableHead className="w-12">
                <span className="sr-only">Details</span>
              </TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {loading ? (
              <SkeletonRows />
            ) : (
              groups.map((g) => (
                <React.Fragment key={g.key || "unknown"}>
                  <TableRow className="border-b bg-surface-muted/70 hover:bg-surface-muted/70">
                    <th
                      colSpan={5}
                      scope="colgroup"
                      className="px-5 py-1.5 text-left text-xs font-semibold text-fg-muted"
                    >
                      {g.heading}
                    </th>
                  </TableRow>
                  {g.rows.map((r) => {
                    const isOpen = !!open[r.id];
                    const tone = entryTone(r.action);
                    return (
                      <React.Fragment key={r.id}>
                        <TableRow onClick={() => toggle(r.id)} className={cn(isOpen && "border-b-0 bg-surface-muted/50")}>
                          <TableCell className="whitespace-nowrap align-top text-sm text-fg-muted">
                            <span className="tnum">{timeOfDay(r.created_at)}</span>
                          </TableCell>
                          <TableCell className="align-top">
                            <div className="flex items-center gap-2.5">
                              <Avatar name={r.user_name} size="sm" />
                              <div className="min-w-0">
                                <p className="truncate text-sm font-medium text-fg">{r.user_name}</p>
                                <p className="truncate text-xs text-fg-subtle">{r.user_role ? roleLabel(r.user_role) : "Automatic"}</p>
                              </div>
                            </div>
                          </TableCell>
                          <TableCell className="align-top">
                            <p className="text-sm text-fg">{r.description || actionLabel(r)}</p>
                            {!(r.description || "").toLowerCase().includes(actionLabel(r).toLowerCase()) && (
                              <p className="mt-0.5 inline-flex items-center gap-1.5 text-xs text-fg-subtle">
                                <span className={cn("size-1.5 rounded-full", TONE_DOT[tone])} aria-hidden />
                                {actionLabel(r)}
                              </p>
                            )}
                            {(r.case_id || r.case_number) && (
                              <div className="mt-1.5 lg:hidden">
                                <CaseCell row={r} compact />
                              </div>
                            )}
                          </TableCell>
                          <TableCell className="hidden align-top lg:table-cell" onClick={(e) => e.stopPropagation()}>
                            <CaseCell row={r} />
                          </TableCell>
                          <TableCell className="align-top" onClick={(e) => e.stopPropagation()}>
                            <ExpandButton open={isOpen} onClick={() => toggle(r.id)} id={`d-btn-${r.id}`} controls={`d-det-${r.id}`} />
                          </TableCell>
                        </TableRow>
                        {isOpen && (
                          <TableRow className="hover:bg-transparent">
                            <td colSpan={5} id={`d-det-${r.id}`} className="bg-surface-muted/50 pb-4 pl-[8rem] pr-5 pt-1">
                              <Details row={r} />
                            </td>
                          </TableRow>
                        )}
                      </React.Fragment>
                    );
                  })}
                </React.Fragment>
              ))
            )}
          </TableBody>
        </Table>
      </TableContainer>
    </>
  );
}
