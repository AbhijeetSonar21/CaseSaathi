"use client";

import * as React from "react";
import { ArrowUpRight, CalendarClock, FileText, Files, Gavel, ListChecks } from "lucide-react";
import { Badge } from "@/components/ui";
import { daysFromToday, formatDate, humanize, pluralize } from "@/lib/utils";
import { useCase } from "../CaseContext";
import { linkParams } from "../assistant/sources";
import type { HandoverRecord } from "./model";

export type Pkg = NonNullable<HandoverRecord["package"]>;

const PRIORITY_TONE: Record<string, "danger" | "warning" | "neutral"> = { high: "danger", medium: "warning", low: "neutral" };

function Block({ title, count, icon, children }: { title: string; count?: number; icon: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="rounded-xl border border-border bg-surface">
      <h4 className="flex items-center gap-2 border-b border-border px-4 py-2.5 text-sm font-semibold text-fg [&_svg]:size-4 [&_svg]:text-fg-subtle">
        {icon}
        {title}
        {count !== undefined && <span className="tnum text-xs font-normal text-fg-subtle">{count}</span>}
      </h4>
      <div className="px-4 py-3">{children}</div>
    </section>
  );
}

function When({ date }: { date?: string | null }) {
  if (!date) return null;
  const d = daysFromToday(date);
  const overdue = d !== null && d < 0;
  return (
    <span className={overdue ? "font-medium text-danger" : "text-fg-subtle"}>
      {formatDate(date)}
      {overdue ? " · overdue" : ""}
    </span>
  );
}

/** What the case looks like today: the things a colleague picking it up needs to see at a glance. */
export function HandoverPackage({ pkg, lang }: { pkg: Pkg; lang?: string }) {
  const { setSection } = useCase();
  const facts = pkg.verified_facts ?? [];
  const tasks = pkg.pending_tasks ?? [];
  const missing = pkg.missing_documents ?? [];
  const timeline = pkg.timeline_events ?? [];
  const hearings = pkg.hearings ?? [];
  const parties = pkg.parties ?? [];
  const nextIn = daysFromToday(pkg.next_hearing_date);

  return (
    <div className="space-y-4">
      {/* The numbers a reader looks for first */}
      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <div className="rounded-xl border border-border bg-surface px-4 py-3">
          <dt className="text-2xs font-semibold uppercase tracking-wider text-fg-subtle">Next hearing</dt>
          <dd className="mt-1 text-sm font-medium text-fg">
            {pkg.next_hearing_date ? formatDate(pkg.next_hearing_date) : "Not scheduled"}
            {nextIn !== null && nextIn >= 0 && (
              <span className="block text-xs font-normal text-fg-subtle">
                {nextIn === 0 ? "today" : nextIn === 1 ? "tomorrow" : `in ${nextIn} days`}
              </span>
            )}
          </dd>
        </div>
        <div className="rounded-xl border border-border bg-surface px-4 py-3">
          <dt className="text-2xs font-semibold uppercase tracking-wider text-fg-subtle">Open tasks</dt>
          <dd className="tnum mt-1 text-sm font-medium text-fg">{tasks.length}</dd>
        </div>
        <div className="rounded-xl border border-border bg-surface px-4 py-3">
          <dt className="text-2xs font-semibold uppercase tracking-wider text-fg-subtle">Evidence on file</dt>
          <dd className="tnum mt-1 text-sm font-medium text-fg">{pkg.evidence_count}</dd>
        </div>
        <div className="rounded-xl border border-border bg-surface px-4 py-3">
          <dt className="text-2xs font-semibold uppercase tracking-wider text-fg-subtle">Not yet verified</dt>
          <dd className="tnum mt-1 text-sm font-medium text-fg">
            {pkg.unverified_count}
            {pkg.unverified_count > 0 && <span className="block text-xs font-normal text-fg-subtle">facts to check with the client</span>}
          </dd>
        </div>
      </dl>

      <div className="grid gap-4 lg:grid-cols-2">
        <Block title="Pending tasks" count={tasks.length} icon={<ListChecks />}>
          {tasks.length === 0 ? (
            <p className="text-sm text-fg-subtle">Nothing pending.</p>
          ) : (
            <ul className="space-y-2">
              {tasks.map((t) => (
                <li key={t.id} className="flex items-start gap-2 text-sm">
                  <button
                    type="button"
                    onClick={() => setSection("tasks", linkParams({ task: t.id }))}
                    className="group min-w-0 flex-1 rounded text-left text-fg hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  >
                    <span lang={lang} className="group-hover:underline">
                      {t.title}
                    </span>
                    {t.due_date && (
                      <span className="block text-xs">
                        Due <When date={t.due_date} />
                      </span>
                    )}
                  </button>
                  <Badge size="sm" tone={PRIORITY_TONE[t.priority] ?? "neutral"}>
                    {humanize(t.priority)}
                  </Badge>
                </li>
              ))}
            </ul>
          )}
        </Block>

        <Block title="Documents still missing" count={missing.length} icon={<Files />}>
          {missing.length === 0 ? (
            <p className="text-sm text-fg-subtle">Nothing missing.</p>
          ) : (
            <ul className="list-disc space-y-1.5 pl-4 text-sm text-fg marker:text-fg-faint">
              {missing.map((m) => (
                <li key={m} lang={lang}>
                  {m}
                </li>
              ))}
            </ul>
          )}
        </Block>

        <Block title="Hearings" count={hearings.length} icon={<Gavel />}>
          {hearings.length === 0 ? (
            <p className="text-sm text-fg-subtle">No hearings recorded.</p>
          ) : (
            <ul className="space-y-3">
              {hearings.map((h, i) => (
                <li key={`${h.hearing_date}-${i}`} className="text-sm">
                  <p className="flex items-center gap-2 font-medium text-fg">
                    {formatDate(h.hearing_date)}
                    <Badge size="sm" tone={h.status === "scheduled" ? "info" : h.status === "adjourned" ? "warning" : "success"}>
                      {humanize(h.status)}
                    </Badge>
                  </p>
                  {h.orders_passed && (
                    <p lang={lang} className="mt-0.5 text-fg-muted">
                      {h.orders_passed}
                    </p>
                  )}
                  {h.court_directions?.length > 0 && (
                    <ul className="mt-1 list-disc space-y-0.5 pl-4 text-xs text-fg-muted marker:text-fg-faint">
                      {h.court_directions.map((d) => (
                        <li key={d} lang={lang}>
                          {d}
                        </li>
                      ))}
                    </ul>
                  )}
                </li>
              ))}
            </ul>
          )}
        </Block>

        <Block title="Timeline" count={timeline.length} icon={<CalendarClock />}>
          {timeline.length === 0 ? (
            <p className="text-sm text-fg-subtle">No confirmed events yet.</p>
          ) : (
            <ol className="space-y-2">
              {timeline.map((e, i) => (
                <li key={i} className="grid grid-cols-[88px_1fr] gap-3 text-sm">
                  <span className="text-xs font-medium text-fg-subtle">
                    {/^\d{4}-\d{2}-\d{2}$/.test(e.date_text) ? formatDate(e.date_text) : e.date_text}
                  </span>
                  <span lang={lang} className="text-fg">
                    {e.description}
                  </span>
                </li>
              ))}
            </ol>
          )}
        </Block>
      </div>

      <Block title="Verified facts" count={facts.length} icon={<FileText />}>
        {facts.length === 0 ? (
          <p className="text-sm text-fg-subtle">No facts have been verified yet.</p>
        ) : (
          <ul className="divide-y divide-border">
            {facts.map((f) => (
              <li key={f.id} className="flex items-start gap-3 py-2 first:pt-0 last:pb-0">
                <Badge size="sm" tone="neutral" className="mt-0.5 shrink-0">
                  {humanize(f.category)}
                </Badge>
                <span lang={lang} className="min-w-0 flex-1 text-sm text-fg">
                  {f.statement}
                </span>
                <button
                  type="button"
                  onClick={() => setSection("facts", linkParams({ fact: f.id }))}
                  aria-label="Open this fact"
                  className="mt-0.5 shrink-0 rounded text-fg-faint hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                >
                  <ArrowUpRight className="size-3.5" />
                </button>
              </li>
            ))}
          </ul>
        )}
        {parties.length > 0 && (
          <p className="mt-3 border-t border-border pt-3 text-xs text-fg-subtle">
            {pluralize(parties.length, "party", "parties")}: <span lang={lang}>{parties.join(" · ")}</span>
          </p>
        )}
      </Block>
    </div>
  );
}
