"use client";

import * as React from "react";
import Link from "next/link";
import {
  ArrowRight,
  BookOpenText,
  ChevronRight,
  FilePen,
  FolderOpen,
  ListChecks,
  MessageSquareText,
  Sparkles,
  UserRoundCheck,
  type LucideIcon,
} from "lucide-react";
import type { CaseSummary, UserProfile } from "@/lib/types";
import { useApi } from "@/lib/data";
import { cn, daysFromToday, formatDate, formatRelative, pluralize } from "@/lib/utils";
import { Avatar, Button, Notice, Skeleton } from "@/components/ui";
import { addDaysISO, relativeDay, todayIST } from "./caseUtils";
import { isUnconfirmedSuggestion, type AllTask } from "./types";
import { waitingCount, type HomeData, type WaitingItem, type WaitingKind } from "./homeTypes";

const WEEK = 7;

/* ------------------------------ building blocks ------------------------------ */

function Panel({
  title,
  count,
  href,
  hrefLabel,
  children,
  className,
}: {
  title: string;
  count?: number;
  href?: string;
  hrefLabel?: string;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <section aria-label={title} className={cn("rounded-2xl border border-border/70 bg-surface", className)}>
      <header className="flex items-center justify-between gap-3 px-5 pb-1 pt-4">
        <h2 className="flex items-baseline gap-2 text-sm font-semibold text-fg">
          {title}
          {count !== undefined && count > 0 && <span className="tnum text-xs font-normal text-fg-subtle">{count}</span>}
        </h2>
        {href && (
          <Link href={href} className="group inline-flex items-center gap-1 rounded text-xs font-medium text-fg-subtle transition-colors hover:text-primary">
            {hrefLabel ?? "View all"}
            <ArrowRight className="size-3 transition-transform group-hover:translate-x-0.5" aria-hidden />
          </Link>
        )}
      </header>
      <div className="pb-2">{children}</div>
    </section>
  );
}

function Row({
  href,
  lead,
  title,
  meta,
  trail,
  tone = "normal",
}: {
  href: string;
  lead: React.ReactNode;
  title: React.ReactNode;
  meta?: React.ReactNode;
  trail?: React.ReactNode;
  tone?: "normal" | "warn" | "danger";
}) {
  return (
    <Link
      href={href}
      className="group flex items-center gap-3.5 px-5 py-2.5 outline-none transition-colors hover:bg-surface-muted focus-visible:bg-surface-muted focus-visible:shadow-[inset_0_0_0_2px_rgb(var(--ring)/0.35)]"
    >
      <span className="flex w-10 shrink-0 justify-center">{lead}</span>
      <span className="min-w-0 flex-1">
        <span className="block truncate text-sm font-medium text-fg">{title}</span>
        {meta && <span className="mt-0.5 block truncate text-xs text-fg-subtle">{meta}</span>}
      </span>
      {trail && (
        <span className={cn("shrink-0 text-xs", tone === "danger" ? "font-medium text-danger" : tone === "warn" ? "font-medium text-warning" : "text-fg-subtle")}>{trail}</span>
      )}
      <ChevronRight className="size-4 shrink-0 text-fg-faint opacity-0 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100" aria-hidden />
    </Link>
  );
}

function DayLead({ iso, tone }: { iso: string; tone?: "warn" | "danger" | "normal" }) {
  const d = new Date(`${iso}T00:00:00+05:30`);
  const wd = d.toLocaleDateString("en-IN", { weekday: "short", timeZone: "Asia/Kolkata" });
  const day = d.toLocaleDateString("en-IN", { day: "numeric", timeZone: "Asia/Kolkata" });
  return (
    <span className="flex flex-col items-center leading-none" aria-hidden>
      <span className={cn("text-2xs font-medium uppercase tracking-wide", tone === "danger" ? "text-danger" : tone === "warn" ? "text-warning" : "text-fg-faint")}>{wd}</span>
      <span className={cn("tnum mt-1 text-lg font-semibold", tone === "danger" ? "text-danger" : "text-fg")}>{day}</span>
    </span>
  );
}

function IconLead({ icon: Icon, tone = "neutral" }: { icon: LucideIcon; tone?: "neutral" | "primary" | "warning" }) {
  return (
    <span
      className={cn(
        "flex size-8 items-center justify-center rounded-full [&_svg]:size-4",
        tone === "primary" ? "bg-primary-soft text-primary" : tone === "warning" ? "bg-warning-soft text-warning" : "bg-surface-sunken text-fg-muted",
      )}
      aria-hidden
    >
      <Icon />
    </span>
  );
}

function Quiet({ children }: { children: React.ReactNode }) {
  return <p className="px-5 pb-3 pt-1 text-sm text-fg-subtle">{children}</p>;
}

function Rows({ n = 3 }: { n?: number }) {
  return (
    <div className="space-y-1 px-5 pb-2 pt-2">
      {Array.from({ length: n }).map((_, i) => (
        <div key={i} className="flex items-center gap-3.5 py-1.5">
          <Skeleton className="size-8 rounded-full" />
          <div className="flex-1">
            <Skeleton className="h-3.5 w-2/3" />
            <Skeleton className="mt-2 h-3 w-1/3" />
          </div>
        </div>
      ))}
    </div>
  );
}

const shortTitle = (c: { title: string }) => c.title.split(" — ")[0];

const WAITING_ICON: Record<WaitingKind, LucideIcon> = {
  summary: BookOpenText,
  draft: FilePen,
  client_update: MessageSquareText,
  facts: ListChecks,
  handover: UserRoundCheck,
};

/* --------------------------------- sections --------------------------------- */

function HearingsPanel({ cases, loading, title }: { cases: CaseSummary[]; loading: boolean; title: string }) {
  const today = todayIST();
  const horizon = addDaysISO(today, WEEK);
  const dated = cases.filter((c) => c.next_hearing_date);
  const week = dated.filter((c) => c.next_hearing_date! >= today && c.next_hearing_date! <= horizon).sort((a, b) => (a.next_hearing_date! < b.next_hearing_date! ? -1 : 1));
  const passed = dated.filter((c) => c.next_hearing_date! < today).sort((a, b) => (a.next_hearing_date! < b.next_hearing_date! ? -1 : 1));
  const next = dated.filter((c) => c.next_hearing_date! > horizon).sort((a, b) => (a.next_hearing_date! < b.next_hearing_date! ? -1 : 1))[0];
  return (
    <Panel title={title} count={week.length}>
      {loading ? (
        <Rows n={2} />
      ) : (
        <>
          {passed.map((c) => (
            <Row
              key={`p-${c.id}`}
              href={`/cases/${c.id}?tab=hearings`}
              lead={<DayLead iso={c.next_hearing_date!} tone="danger" />}
              title={shortTitle(c)}
              meta="This date has passed. Record what happened or set the next date."
              trail="Update"
              tone="danger"
            />
          ))}
          {week.map((c) => {
            const days = daysFromToday(c.next_hearing_date);
            const soon = days !== null && days <= 1;
            return (
              <Row
                key={c.id}
                href={`/cases/${c.id}?tab=hearings`}
                lead={<DayLead iso={c.next_hearing_date!} tone={soon ? "warn" : "normal"} />}
                title={shortTitle(c)}
                meta={
                  <>
                    <span className="tnum">{c.case_number}</span> · {c.court}
                  </>
                }
                trail={relativeDay(days)}
                tone={soon ? "warn" : "normal"}
              />
            );
          })}
          {week.length === 0 && passed.length === 0 && (
            <Quiet>
              No hearings in the next 7 days.
              {next && (
                <>
                  {" "}
                  Next is{" "}
                  <Link href={`/cases/${next.id}?tab=hearings`} className="font-medium text-fg-muted hover:text-primary">
                    {shortTitle(next)}
                  </Link>{" "}
                  on {formatDate(next.next_hearing_date)}.
                </>
              )}
            </Quiet>
          )}
        </>
      )}
    </Panel>
  );
}

function WaitingPanel({
  title,
  items,
  suggested,
  loading,
  empty,
}: {
  title: string;
  items: WaitingItem[];
  /** Tasks suggested from the case record, still to be accepted or dismissed. */
  suggested: number;
  loading: boolean;
  empty: string;
}) {
  const total = items.length + (suggested > 0 ? 1 : 0);
  const [all, setAll] = React.useState(false);
  const shown = all ? items : items.slice(0, 6);
  return (
    <Panel title={title} count={total}>
      {loading ? (
        <Rows n={3} />
      ) : total === 0 ? (
        <Quiet>{empty}</Quiet>
      ) : (
        <>
          {shown.map((w) => (
            <Row
              key={`${w.kind}-${w.id}`}
              href={`/cases/${w.case_id}?tab=${w.tab}`}
              lead={<IconLead icon={WAITING_ICON[w.kind]} tone={w.kind === "facts" ? "warning" : "neutral"} />}
              title={w.title}
              meta={
                <>
                  {shortTitle({ title: w.case_title })} · <span className="tnum">{w.case_number}</span>
                </>
              }
              trail={w.at ? formatRelative(w.at) : undefined}
            />
          ))}
          {suggested > 0 && (
            <Row
              href="/tasks"
              lead={<IconLead icon={Sparkles} />}
              title={`${pluralize(suggested, "suggested task")} to review`}
              meta="Prepared from the case records. Add the ones you want."
            />
          )}
          {items.length > 6 && (
            <button type="button" onClick={() => setAll((v) => !v)} className="mx-5 mb-1 mt-1 rounded text-xs font-medium text-fg-subtle hover:text-primary">
              {all ? "Show fewer" : `Show ${items.length - 6} more`}
            </button>
          )}
        </>
      )}
    </Panel>
  );
}

function TasksPanel({
  title,
  tasks,
  cases,
  loading,
  showAssignee,
  empty,
}: {
  title: string;
  tasks: AllTask[];
  cases: Map<string, CaseSummary>;
  loading: boolean;
  showAssignee: boolean;
  empty: string;
}) {
  const today = todayIST();
  const overdue = tasks.filter((t) => t.due_date! < today).length;
  const shown = tasks.slice(0, 5);
  return (
    <Panel title={title} count={tasks.length} href="/tasks" hrefLabel="All tasks">
      {loading ? (
        <Rows n={3} />
      ) : shown.length === 0 ? (
        <Quiet>{empty}</Quiet>
      ) : (
        <>
          {overdue > 0 && <p className="px-5 pb-1 text-xs font-medium text-danger">{overdue} overdue</p>}
          {shown.map((t) => {
            const late = t.due_date! < today;
            const isToday = t.due_date === today;
            const c = cases.get(t.case_id);
            return (
              <Row
                key={t.id}
                href={`/cases/${t.case_id}?tab=tasks&task=${t.id}`}
                lead={<DayLead iso={t.due_date!} tone={late ? "danger" : isToday ? "warn" : "normal"} />}
                title={t.title}
                meta={
                  <>
                    <span className="tnum">{c?.case_number}</span>
                    {showAssignee && t.assigned_to_name ? ` · ${t.assigned_to_name}` : ""}
                  </>
                }
                trail={relativeDay(daysFromToday(t.due_date))}
                tone={late ? "danger" : isToday ? "warn" : "normal"}
              />
            );
          })}
          {tasks.length > shown.length && (
            <Link href="/tasks" className="mx-5 mb-1 mt-1 inline-block rounded text-xs font-medium text-fg-subtle hover:text-primary">
              {tasks.length - shown.length} more
            </Link>
          )}
        </>
      )}
    </Panel>
  );
}

function ToCollectPanel({ cases, loading }: { cases: CaseSummary[]; loading: boolean }) {
  const items = cases.flatMap((c) => (c.missing_documents ?? []).map((name) => ({ name, c })));
  const shown = items.slice(0, 7);
  return (
    <Panel title="Documents to collect" count={items.length}>
      {loading ? (
        <Rows n={3} />
      ) : items.length === 0 ? (
        <Quiet>Nothing is waiting to be collected.</Quiet>
      ) : (
        <>
          {shown.map(({ name, c }, i) => (
            <Row
              key={`${c.id}-${i}`}
              href={`/cases/${c.id}?tab=documents`}
              lead={<IconLead icon={FolderOpen} />}
              title={name}
              meta={
                <>
                  {shortTitle(c)} · <span className="tnum">{c.case_number}</span>
                </>
              }
            />
          ))}
          {items.length > shown.length && <p className="px-5 pb-1 pt-1 text-xs text-fg-subtle">+ {items.length - shown.length} more across your cases</p>}
        </>
      )}
    </Panel>
  );
}

function HandoversPanel({ home, loading }: { home: HomeData | undefined; loading: boolean }) {
  const list = home?.handovers ?? [];
  return (
    <Panel title="Handovers to read" count={list.length}>
      {loading && !home ? (
        <Rows n={2} />
      ) : list.length === 0 ? (
        <Quiet>No handovers are waiting for you.</Quiet>
      ) : (
        list.map((h) => (
          <Row
            key={h.id}
            href={`/cases/${h.case_id}?tab=${h.tab}`}
            lead={<IconLead icon={UserRoundCheck} tone="primary" />}
            title={shortTitle({ title: h.case_title })}
            meta={h.detail}
            trail={h.released_at ? formatRelative(h.released_at) : undefined}
          />
        ))
      )}
    </Panel>
  );
}

function TeamPanel({ home, loading }: { home: HomeData | undefined; loading: boolean }) {
  const list = (home?.recent ?? []).slice(0, 6);
  return (
    <Panel title="Recently in the team" href="/audit" hrefLabel="Audit trail">
      {loading && !home ? (
        <Rows n={3} />
      ) : list.length === 0 ? (
        <Quiet>Nothing new from the team yet.</Quiet>
      ) : (
        <ul className="px-5 pb-1 pt-1">
          {list.map((r) => {
            const body = (
              <>
                <Avatar name={r.who} size="sm" className="mt-0.5" />
                <span className="min-w-0 flex-1">
                  <span className="block text-sm leading-5 text-fg-muted">{r.what}</span>
                  <span className="block text-xs text-fg-faint">{formatRelative(r.at)}</span>
                </span>
              </>
            );
            return (
              <li key={r.id}>
                {r.case_id ? (
                  <Link href={`/cases/${r.case_id}?tab=activity`} className="-mx-2 flex items-start gap-3 rounded-lg px-2 py-2 transition-colors hover:bg-surface-muted">
                    {body}
                  </Link>
                ) : (
                  <div className="-mx-2 flex items-start gap-3 px-2 py-2">{body}</div>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </Panel>
  );
}

/* ------------------------------- the page body ------------------------------- */

export interface TodaySummary {
  hearingsWeek: number;
  overdue: number;
  waiting: number;
}

/** Plain facts about the day, shown under the greeting. */
export function useTodaySummary(user: UserProfile | null, cases: CaseSummary[], tasks: AllTask[] | undefined): TodaySummary & { home: ReturnType<typeof useApi<HomeData>> } {
  const home = useApi<HomeData>(user ? "/api/home" : null);
  return React.useMemo(() => {
    const today = todayIST();
    const horizon = addDaysISO(today, WEEK);
    const hearingsWeek = cases.filter((c) => c.next_hearing_date && c.next_hearing_date >= today && c.next_hearing_date <= horizon).length;
    const mine = (t: AllTask) => !t.assigned_to || t.assigned_to === user?.id;
    const overdue = (tasks ?? []).filter((t) => t.status !== "completed" && !isUnconfirmedSuggestion(t) && t.due_date && t.due_date < today && (user?.role === "senior_advocate" || mine(t))).length;
    const waiting = user?.role === "paralegal" ? cases.reduce((n, c) => n + (c.missing_documents?.length ?? 0), 0) : waitingCount(user?.role, home.data, (tasks ?? []).some(isUnconfirmedSuggestion));
    return { hearingsWeek, overdue, waiting, home };
  }, [user, cases, tasks, home]);
}

export function TodayView({
  user,
  cases,
  tasks,
  casesLoading,
  tasksLoading,
  home,
}: {
  user: UserProfile;
  cases: CaseSummary[];
  tasks: AllTask[] | undefined;
  casesLoading: boolean;
  tasksLoading: boolean;
  home: ReturnType<typeof useApi<HomeData>>;
}) {
  const today = todayIST();
  const horizon = addDaysISO(today, WEEK);
  const byId = React.useMemo(() => new Map(cases.map((c) => [c.id, c])), [cases]);
  const role = user.role;

  const due = React.useMemo(
    () =>
      (tasks ?? [])
        .filter((t) => t.status !== "completed" && !isUnconfirmedSuggestion(t) && t.due_date && t.due_date <= horizon && byId.has(t.case_id))
        .sort((a, b) => (a.due_date! < b.due_date! ? -1 : a.due_date! > b.due_date! ? 1 : 0)),
    [tasks, horizon, byId],
  );
  const myDue = React.useMemo(() => due.filter((t) => !t.assigned_to || t.assigned_to === user.id), [due, user.id]);
  const suggested = React.useMemo(() => (tasks ?? []).filter((t) => isUnconfirmedSuggestion(t) && byId.has(t.case_id)).length, [tasks, byId]);

  const waiting = home.data?.waiting ?? [];
  const homeLoading = home.isLoading && !home.data;
  const homeFailed = Boolean(home.error) && !home.data;
  // Hearings lead when one is coming up (or a date has passed); otherwise they sit quietly below.
  const hearingsFirst = cases.some((c) => c.next_hearing_date && c.next_hearing_date <= horizon);

  const notice = homeFailed ? (
    <Notice
      tone="warning"
      action={
        <Button variant="secondary" size="sm" onClick={() => void home.mutate()}>
          Try again
        </Button>
      }
    >
      Couldn&apos;t load what is waiting for you. The lists below may be incomplete.
    </Notice>
  ) : null;

  const layout = (children: React.ReactNode) => (
    <div className="space-y-5">
      {notice}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-[minmax(0,7fr)_minmax(0,5fr)]">
        {children}
      </div>
    </div>
  );

  if (role === "senior_advocate") {
    return layout(
      <>
        <div className="min-w-0 space-y-5">
          {hearingsFirst && <HearingsPanel title="Hearings this week" cases={cases} loading={casesLoading} />}
          <WaitingPanel title="Waiting for you" items={waiting} suggested={suggested} loading={homeLoading} empty="Nothing is waiting for your decision. You're all caught up." />
          {!hearingsFirst && <HearingsPanel title="Hearings this week" cases={cases} loading={casesLoading} />}
        </div>
        <div className="min-w-0 space-y-5">
          <TasksPanel title="Tasks due" tasks={due} cases={byId} loading={tasksLoading && !tasks} showAssignee empty="Nothing is due this week." />
          <TeamPanel home={home.data} loading={homeLoading} />
        </div>
      </>,
    );
  }

  if (role === "junior_advocate") {
    const prepare = waiting.filter((w) => w.kind === "draft" || w.kind === "summary" || w.kind === "facts");
    return layout(
      <>
        <div className="min-w-0 space-y-5">
          <HandoversPanel home={home.data} loading={homeLoading} />
          <HearingsPanel title="Hearings to attend" cases={cases} loading={casesLoading} />
          <WaitingPanel title="To prepare" items={prepare} suggested={0} loading={homeLoading} empty="No drafts or summaries are waiting on you." />
        </div>
        <div className="min-w-0 space-y-5">
          <TasksPanel title="My tasks" tasks={myDue} cases={byId} loading={tasksLoading && !tasks} showAssignee={false} empty="Nothing of yours is due this week." />
          <TeamPanel home={home.data} loading={homeLoading} />
        </div>
      </>,
    );
  }

  return layout(
    <>
      <div className="min-w-0 space-y-5">
        {hearingsFirst && <HearingsPanel title="Hearings this week" cases={cases} loading={casesLoading} />}
        <ToCollectPanel cases={cases} loading={casesLoading} />
        {!hearingsFirst && <HearingsPanel title="Hearings this week" cases={cases} loading={casesLoading} />}
      </div>
      <div className="min-w-0 space-y-5">
        <TasksPanel title="Filings and tasks due" tasks={myDue} cases={byId} loading={tasksLoading && !tasks} showAssignee={false} empty="Nothing of yours is due this week." />
        <TeamPanel home={home.data} loading={homeLoading} />
      </div>
    </>,
  );
}

/** One short sentence for under the greeting. */
export function todayLine(role: UserProfile["role"], s: TodaySummary): React.ReactNode {
  const parts: React.ReactNode[] = [];
  if (role === "senior_advocate") {
    parts.push(s.waiting > 0 ? `${pluralize(s.waiting, "item")} waiting for you` : "Nothing waiting for you");
  } else if (role === "junior_advocate") {
    parts.push(s.waiting > 0 ? `${pluralize(s.waiting, "thing")} to read or prepare` : "Nothing to prepare");
  } else {
    parts.push(s.waiting > 0 ? `${pluralize(s.waiting, "document")} to collect` : "No documents to collect");
  }
  parts.push(s.hearingsWeek > 0 ? `${pluralize(s.hearingsWeek, "hearing")} this week` : "No hearings this week");
  if (s.overdue > 0) {
    parts.push(
      <span key="o" className="font-medium text-danger">
        {s.overdue} overdue
      </span>,
    );
  }
  return (
    <span className="flex flex-wrap items-center gap-x-2">
      {parts.map((p, i) => (
        <React.Fragment key={i}>
          {i > 0 && <span className="text-fg-faint" aria-hidden>·</span>}
          <span>{p}</span>
        </React.Fragment>
      ))}
    </span>
  );
}
