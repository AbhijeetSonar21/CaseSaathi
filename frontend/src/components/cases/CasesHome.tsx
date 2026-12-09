"use client";

import * as React from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Briefcase, CheckCircle2, ChevronDown, MoreHorizontal, Mic, Plus, Search, Trash2, UserPlus, X } from "lucide-react";
import { useAuth } from "@/context/AuthContext";
import { errorMessage } from "@/lib/api";
import { useApi } from "@/lib/data";
import { languageName } from "@/lib/languages";
import { NEW_CASE_PREFILL_KEY } from "@/lib/recent";
import type { CaseSummary } from "@/lib/types";
import { cn, daysFromToday } from "@/lib/utils";
import {
  Button,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
  EmptyState,
  Input,
  Notice,
  PageHeader,
  Segmented,
  Select,
  Tooltip,
} from "@/components/ui";
import { CasesTable, type SortKey, type SortState } from "./CasesTable";
import { NewCaseSheet, type NewCasePrefill } from "./NewCaseSheet";
import { TeamMemberDialog } from "./TeamMemberDialog";
import { TodayView, todayLine, useTodaySummary } from "./TodayView";
import { bucketOf, teamOf, type CaseBucket } from "./caseUtils";
import { readPrefill } from "./voiceFill";
import { isUnconfirmedSuggestion, type AllTask } from "./types";
import { useCaseLifecycle } from "./useCaseLifecycle";

const ALL = "all";

type StatusFilter = "all" | "overdue" | "verify" | "week" | "nodate";

const STATUS_OPTIONS: { value: StatusFilter; label: string }[] = [
  { value: "all", label: "Any status" },
  { value: "overdue", label: "Has overdue tasks" },
  { value: "verify", label: "Facts to verify" },
  { value: "week", label: "Hearing within 7 days" },
  { value: "nodate", label: "No next date" },
];

function isBucket(v: string | null): v is CaseBucket {
  return v === "active" || v === "closed" || v === "trash";
}

type HomeView = "today" | "all";

/** The home page address: Today is "/", the full list is "/?view=all" (plus the Closed / Trash list). */
function homeUrl(view: HomeView, bucket: CaseBucket = "active") {
  if (view === "today") return "/";
  return bucket === "active" ? "/?view=all" : `/?view=all&bucket=${bucket}`;
}

function greeting(fullName?: string | null) {
  const hour = Number(new Date().toLocaleString("en-IN", { hour: "numeric", hour12: false, timeZone: "Asia/Kolkata" })) % 24;
  const part = hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening";
  const first = (fullName ?? "").replace(/^(adv\.?|advocate|dr\.?|mr\.?|ms\.?|mrs\.?)\s+/i, "").trim().split(/\s+/)[0];
  return first ? `${part}, ${first}` : part;
}

function ViewTabs({ view, bucket, count }: { view: HomeView; bucket: CaseBucket; count: number }) {
  const tabs: { id: HomeView; label: string; count?: number }[] = [
    { id: "today", label: "Today" },
    { id: "all", label: "All matters", count },
  ];
  return (
    <nav aria-label="Home view" className="flex items-center gap-6 border-b border-border/70">
      {tabs.map((t) => (
        <Link
          key={t.id}
          href={homeUrl(t.id, bucket)}
          replace
          scroll={false}
          aria-current={view === t.id ? "page" : undefined}
          className={cn(
            "-mb-px inline-flex h-10 items-center gap-1.5 border-b-2 text-sm font-medium transition-colors",
            view === t.id ? "border-fg text-fg" : "border-transparent text-fg-subtle hover:text-fg",
          )}
        >
          {t.label}
          {t.count !== undefined && <span className="tnum text-xs font-normal text-fg-faint">{t.count}</span>}
        </Link>
      ))}
    </nav>
  );
}

function RecordConsultationMenu({ active }: { active: CaseSummary[] }) {
  const router = useRouter();
  if (active.length === 0) {
    return (
      <Tooltip content="Create a case first">
        <span>
          <Button variant="secondary" disabled>
            <Mic /> Record consultation
          </Button>
        </span>
      </Tooltip>
    );
  }
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="secondary">
          <Mic /> Record consultation <ChevronDown className="!size-3.5 text-fg-subtle" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-80">
        <DropdownMenuLabel>Which case?</DropdownMenuLabel>
        <div className="scroll-thin max-h-72 overflow-y-auto">
          {active.map((c) => (
            <DropdownMenuItem key={c.id} className="h-auto py-2" onSelect={() => router.push(`/cases/${c.id}?tab=consultations&start=1`)}>
              <span className="min-w-0">
                <span className="block truncate text-sm font-medium text-fg">{c.title}</span>
                <span className="tnum block truncate text-xs text-fg-subtle">
                  {c.case_number} · {c.client?.name ?? "—"}
                </span>
              </span>
            </DropdownMenuItem>
          ))}
        </div>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

export function CasesHome() {
  const router = useRouter();
  const params = useSearchParams();
  const { user, can } = useAuth();
  const isSenior = can("manage_team_accounts"); // adds people to the practice
  const canLifecycle = can("edit_cases") || can("trash_cases");

  /* ------------------------------- data ------------------------------- */
  const casesQ = useApi<CaseSummary[]>("/api/cases?bucket=all");
  const trashQ = useApi<CaseSummary[]>("/api/cases?bucket=trash");
  const tasksQ = useApi<AllTask[]>("/api/tasks");
  // Tasks that are only suggestions don't count as work yet, so the numbers match the Tasks page.
  const all = React.useMemo(() => {
    const cases = casesQ.data ?? [];
    const tasks = tasksQ.data;
    if (!tasks) return cases;
    const open = new Map<string, { pending: number; overdue: number }>();
    for (const t of tasks) {
      if (t.status === "completed" || isUnconfirmedSuggestion(t)) continue;
      const e = open.get(t.case_id) ?? { pending: 0, overdue: 0 };
      e.pending += 1;
      if (t.is_overdue) e.overdue += 1;
      open.set(t.case_id, e);
    }
    return cases.map((c) => {
      const e = open.get(c.id) ?? { pending: 0, overdue: 0 };
      return { ...c, stats: { ...c.stats, pending_tasks_count: e.pending, overdue_tasks_count: e.overdue } };
    });
  }, [casesQ.data, tasksQ.data]);
  const trash = React.useMemo(() => trashQ.data ?? [], [trashQ.data]);
  const loading = casesQ.isLoading && !casesQ.data;

  const buckets = React.useMemo(
    () => ({
      active: all.filter((c) => bucketOf(c) === "active"),
      closed: all.filter((c) => bucketOf(c) === "closed"),
      trash,
    }),
    [all, trash],
  );

  /* ------------------------------ UI state ----------------------------- */
  const urlBucket = params.get("bucket");
  const [bucket, setBucketState] = React.useState<CaseBucket>(isBucket(urlBucket) ? urlBucket : "active");
  React.useEffect(() => {
    setBucketState(isBucket(urlBucket) ? urlBucket : "active");
  }, [urlBucket]);
  // Today is the default. The full list opens with ?view=all (an old ?bucket= link also opens it).
  const view: HomeView = params.get("view") === "all" || isBucket(urlBucket) ? "all" : "today";
  const setBucket = (b: CaseBucket) => {
    setBucketState(b);
    router.replace(homeUrl("all", b), { scroll: false });
  };

  const [q, setQ] = React.useState("");
  const [court, setCourt] = React.useState(ALL);
  const [language, setLanguage] = React.useState(ALL);
  const [status, setStatus] = React.useState<StatusFilter>("all");
  const [sort, setSort] = React.useState<SortState>({ key: "next", dir: "asc" });
  const searchRef = React.useRef<HTMLInputElement>(null);

  const [newOpen, setNewOpen] = React.useState(false);
  const [autoRecord, setAutoRecord] = React.useState(false);
  const [prefill, setPrefill] = React.useState<NewCasePrefill | null>(null);
  const [teamOpen, setTeamOpen] = React.useState(false);

  const { run: runLifecycle, busyId } = useCaseLifecycle();

  // `/` jumps to search (when not typing somewhere else).
  React.useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      const typing = t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable);
      if (e.key === "/" && !typing && !e.metaKey && !e.ctrlKey) {
        e.preventDefault();
        searchRef.current?.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // ?new=1 · ?new=voice · ?new=voice-prefill (from the command palette and spoken commands)
  const newParam = params.get("new");
  // The hand-over is read once. Effects can run twice in development, and the second run must see the same value.
  const handedOver = React.useRef<string | null | undefined>(undefined);
  React.useEffect(() => {
    if (!newParam) {
      handedOver.current = undefined;
      return;
    }
    if (newParam === "voice-prefill") {
      if (handedOver.current === undefined) {
        try {
          handedOver.current = sessionStorage.getItem(NEW_CASE_PREFILL_KEY);
          sessionStorage.removeItem(NEW_CASE_PREFILL_KEY);
        } catch {
          handedOver.current = null;
        }
      }
      setPrefill(readPrefill(handedOver.current ?? null));
      setAutoRecord(false);
    } else {
      setPrefill(null);
      setAutoRecord(newParam === "voice");
    }
    setNewOpen(true);
    router.replace(homeUrl(view, bucket), { scroll: false });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [newParam]);

  const openNew = (voice = false) => {
    setPrefill(null);
    setAutoRecord(voice);
    setNewOpen(true);
  };

  /* ----------------------------- derived data ---------------------------- */
  const pool = buckets[bucket];
  const courts = React.useMemo(() => Array.from(new Set(pool.map((c) => c.court))).sort((a, b) => a.localeCompare(b)), [pool]);
  const languages = React.useMemo(() => Array.from(new Set(pool.map((c) => c.language))).sort(), [pool]);
  const allCourts = React.useMemo(() => Array.from(new Set(all.map((c) => c.court))), [all]);

  const filtersActive = !!q.trim() || court !== ALL || language !== ALL || status !== "all";
  const clearFilters = () => {
    setQ("");
    setCourt(ALL);
    setLanguage(ALL);
    setStatus("all");
  };

  const rows = React.useMemo(() => {
    const needle = q.trim().toLowerCase();
    let list = pool.filter((c) => {
      if (needle) {
        const hay = `${c.case_number} ${c.title} ${c.client?.name ?? ""} ${c.court} ${c.case_type}`.toLowerCase();
        if (!needle.split(/\s+/).every((w) => hay.includes(w))) return false;
      }
      if (court !== ALL && c.court !== court) return false;
      if (language !== ALL && c.language !== language) return false;
      const days = daysFromToday(c.next_hearing_date);
      if (status === "overdue" && !(c.stats.overdue_tasks_count > 0)) return false;
      if (status === "verify" && !(c.stats.unverified_facts_count > 0)) return false;
      if (status === "week" && !(days !== null && days >= 0 && days <= 7)) return false;
      if (status === "nodate" && days !== null) return false;
      return true;
    });
    const dir = sort.dir === "asc" ? 1 : -1;
    list = [...list].sort((a, b) => {
      if (sort.key === "next") {
        const x = a.next_hearing_date || "";
        const y = b.next_hearing_date || "";
        if (!x && !y) return a.title.localeCompare(b.title);
        if (!x) return 1; // cases without a date always last
        if (!y) return -1;
        return x < y ? -dir : x > y ? dir : 0;
      }
      if (sort.key === "client") return dir * (a.client?.name ?? "").localeCompare(b.client?.name ?? "");
      return dir * a.title.localeCompare(b.title);
    });
    return list;
  }, [pool, q, court, language, status, sort]);

  const onSort = (key: SortKey) => setSort((s) => (s.key === key ? { key, dir: s.dir === "asc" ? "desc" : "asc" } : { key, dir: "asc" }));

  const showTeam = pool.some((c) => teamOf(c).length > 0);
  const summary = useTodaySummary(user, buckets.active, tasksQ.data);
  const resetKey = `${bucket}|${q}|${court}|${language}|${status}`;

  /* -------------------------------- render ------------------------------- */
  const emptyBucket =
    bucket === "trash" ? (
      <EmptyState icon={<Trash2 />} title="Trash is empty" description="Trashed cases wait here to be restored or deleted." />
    ) : bucket === "closed" ? (
      <EmptyState icon={<CheckCircle2 />} title="No closed cases yet" description="Cases you close move here. You can reopen them whenever you need." />
    ) : canLifecycle ? (
      <EmptyState
        icon={<Briefcase />}
        title="No cases yet"
        description="Create one, or describe it by voice."
        action={
          <Button variant="primary" onClick={() => openNew(false)}>
            <Plus /> New case
          </Button>
        }
        secondaryAction={
          <Button variant="secondary" onClick={() => openNew(true)}>
            <Mic /> Describe by voice
          </Button>
        }
      />
    ) : (
      <EmptyState icon={<Briefcase />} title="No cases yet" description="You'll see a case here once an advocate adds you to its team. You can also create one yourself." action={<Button variant="primary" onClick={() => openNew(false)}><Plus /> New case</Button>} />
    );

  const todayDate = new Date().toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long", timeZone: "Asia/Kolkata" });

  return (
    <div className="mx-auto w-full max-w-[1200px] space-y-6">
      <PageHeader
        eyebrow={view === "today" ? todayDate : undefined}
        title={view === "today" ? greeting(user?.full_name) : "All matters"}
        description={view === "today" ? (user ? todayLine(user.role, summary) : undefined) : "Every case you are on. Search, filter and open any of them."}
        actions={
          <>
            <RecordConsultationMenu active={buckets.active} />
            <Tooltip content="Describe a new case by voice">
              <Button variant="secondary" size="icon" onClick={() => openNew(true)} aria-label="Start a new case by voice">
                <Mic />
              </Button>
            </Tooltip>
            <Button variant="primary" onClick={() => openNew(false)}>
              <Plus /> New case
            </Button>
            {isSenior && (
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button variant="ghost" size="icon" aria-label="More actions">
                    <MoreHorizontal />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end" className="w-52">
                  <DropdownMenuItem onSelect={() => setTeamOpen(true)}>
                    <UserPlus /> Add team member
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            )}
          </>
        }
      />

      <ViewTabs view={view} bucket={view === "all" ? bucket : "active"} count={buckets.active.length} />

      {view === "today" && user && (
        <TodayView user={user} cases={buckets.active} tasks={tasksQ.data} casesLoading={loading} tasksLoading={tasksQ.isLoading} home={summary.home} />
      )}

      {/* Cases */}
      {view === "all" && (
      <section className="space-y-3" aria-label="Cases">
        <div className="flex flex-wrap items-center gap-2">
          <Segmented
            aria-label="Case list"
            value={bucket}
            onValueChange={setBucket}
            options={[
              { value: "active", label: "Active", count: buckets.active.length },
              { value: "closed", label: "Closed", count: buckets.closed.length },
              { value: "trash", label: "Trash", count: buckets.trash.length },
            ]}
          />
          <Input
            ref={searchRef}
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Search cases"
            aria-label="Search cases by title, number, client or court"
            leading={<Search />}
            trailing={
              q ? (
                <Button variant="ghost" size="icon-xs" onClick={() => setQ("")} aria-label="Clear search">
                  <X />
                </Button>
              ) : (
                <span className="pointer-events-none mr-1.5 hidden rounded border border-border-strong/80 px-1 text-2xs text-fg-faint sm:inline">/</span>
              )
            }
            className="w-full sm:w-48"
            inputSize="md"
          />
          <Select
            value={court}
            onValueChange={setCourt}
            aria-label="Filter by court"
            className="w-full sm:w-40"
            options={[{ value: ALL, label: "All courts" }, ...courts.map((c) => ({ value: c, label: c }))]}
          />
          <Select
            value={language}
            onValueChange={setLanguage}
            aria-label="Filter by language"
            className="w-full sm:w-36"
            options={[{ value: ALL, label: "All languages" }, ...languages.map((l) => ({ value: l, label: languageName(l) }))]}
          />
          <Select
            value={status}
            onValueChange={(v) => setStatus(v as StatusFilter)}
            aria-label="Filter by status"
            className="w-full sm:w-44"
            options={STATUS_OPTIONS}
          />
          {filtersActive && (
            <Button variant="ghost" size="sm" onClick={clearFilters}>
              <X /> Clear
            </Button>
          )}
          {filtersActive && !loading && (
            <span className="tnum ml-auto text-sm text-fg-subtle" aria-live="polite">
              {rows.length} of {pool.length}
            </span>
          )}
        </div>

        {bucket === "trash" && (
          <Notice tone="neutral">Restore a case to bring it back, or delete it permanently to erase all of its records and files.</Notice>
        )}

        {casesQ.error && !casesQ.data ? (
          <Notice
            tone="danger"
            title="Couldn't load your cases"
            action={
              <Button variant="secondary" size="sm" onClick={() => void casesQ.mutate()}>
                Try again
              </Button>
            }
          >
            {errorMessage(casesQ.error)}
          </Notice>
        ) : !loading && rows.length === 0 ? (
          <div className="rounded-xl border border-border bg-surface shadow-xs">
            {filtersActive && pool.length > 0 ? (
              <EmptyState
                icon={<Search />}
                title="No cases match these filters"
                description="Try a different word, or clear the filters to see every case."
                action={
                  <Button variant="secondary" onClick={clearFilters}>
                    Clear filters
                  </Button>
                }
              />
            ) : (
              emptyBucket
            )}
          </div>
        ) : (
          <CasesTable
            cases={rows}
            loading={loading}
            canLifecycle={canLifecycle}
            canDelete={can("erase_cases")}
            showTeam={showTeam}
            busyId={busyId}
            sort={sort}
            onSort={onSort}
            onAction={(a, c) => void runLifecycle(a, c)}
            resetKey={resetKey}
          />
        )}
      </section>
      )}

      <NewCaseSheet
        open={newOpen}
        onOpenChange={(o) => {
          setNewOpen(o);
          if (!o) {
            setAutoRecord(false);
          }
        }}
        autoRecord={autoRecord}
        prefill={prefill}
        courtSuggestions={allCourts}
      />
      {isSenior && <TeamMemberDialog open={teamOpen} onOpenChange={setTeamOpen} cases={[...buckets.active, ...buckets.closed]} />}
    </div>
  );
}

