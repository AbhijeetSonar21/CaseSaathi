"use client";

import * as React from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { AlertCircle, Briefcase, CheckCircle2, ChevronDown, ListChecks, Mic, Plus, Search, ShieldQuestion, Trash2, UserPlus, X } from "lucide-react";
import { useAuth } from "@/context/AuthContext";
import { errorMessage } from "@/lib/api";
import { useApi } from "@/lib/data";
import { languageName } from "@/lib/languages";
import { NEW_CASE_PREFILL_KEY } from "@/lib/recent";
import type { CaseSummary } from "@/lib/types";
import { daysFromToday, pluralize } from "@/lib/utils";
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
  StatTile,
  Skeleton,
  Tooltip,
} from "@/components/ui";
import { CasesTable, type SortKey, type SortState } from "./CasesTable";
import { NewCaseSheet, type NewCasePrefill } from "./NewCaseSheet";
import { TeamMemberDialog } from "./TeamMemberDialog";
import { WeekPanel } from "./WeekPanel";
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
  const { user } = useAuth();
  const isSenior = user?.role === "senior_advocate";
  const canLifecycle = user?.role === "senior_advocate" || user?.role === "junior_advocate";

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
    if (isBucket(urlBucket)) setBucketState(urlBucket);
  }, [urlBucket]);
  const setBucket = (b: CaseBucket) => {
    setBucketState(b);
    router.replace(b === "active" ? "/" : `/?bucket=${b}`, { scroll: false });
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
    const keep = isBucket(urlBucket) && urlBucket !== "active" ? `/?bucket=${urlBucket}` : "/";
    router.replace(keep, { scroll: false });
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

  const kpi = React.useMemo(() => {
    const act = buckets.active;
    const sum = (f: (c: CaseSummary) => number) => act.reduce((n, c) => n + f(c), 0);
    return {
      active: act.length,
      closed: buckets.closed.length,
      pending: sum((c) => c.stats.pending_tasks_count),
      pendingCases: act.filter((c) => c.stats.pending_tasks_count > 0).length,
      overdue: sum((c) => c.stats.overdue_tasks_count),
      overdueCases: act.filter((c) => c.stats.overdue_tasks_count > 0).length,
      verify: sum((c) => c.stats.unverified_facts_count),
      verifyCases: act.filter((c) => c.stats.unverified_facts_count > 0).length,
    };
  }, [buckets]);

  const showTeam = pool.some((c) => teamOf(c).length > 0);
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

  return (
    <div className="mx-auto w-full max-w-[1200px] space-y-6">
      <PageHeader
        title="Cases"
        description="Hearings, deadlines and open work across your matters."
        actions={
          <>
            <RecordConsultationMenu active={buckets.active} />
            {isSenior && (
              <Button variant="secondary" onClick={() => setTeamOpen(true)}>
                <UserPlus /> Add team member
              </Button>
            )}
            <Tooltip content="Describe a new case by voice">
              <Button variant="secondary" size="icon" onClick={() => openNew(true)} aria-label="Start a new case by voice">
                <Mic />
              </Button>
            </Tooltip>
            <Button variant="primary" onClick={() => openNew(false)}>
              <Plus /> New case
            </Button>
          </>
        }
      />

      {/* KPIs */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {loading ? (
          Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-[84px] rounded-xl" />)
        ) : (
          <>
            <StatTile
              icon={<Briefcase />}
              label="Active cases"
              value={kpi.active}
              hint={kpi.closed ? `${kpi.closed} closed` : "All matters open"}
              onClick={() => {
                setBucket("active");
                clearFilters();
              }}
            />
            <StatTile
              icon={<ListChecks />}
              label="Open tasks"
              value={kpi.pending}
              hint={kpi.pending ? `Across ${pluralize(kpi.pendingCases, "case")}` : "Nothing waiting"}
              onClick={() => router.push("/tasks")}
            />
            <StatTile
              icon={<AlertCircle />}
              tone={kpi.overdue ? "danger" : "neutral"}
              label="Overdue tasks"
              value={kpi.overdue}
              hint={kpi.overdue ? `In ${pluralize(kpi.overdueCases, "case")}` : "All on time"}
              onClick={() => (kpi.overdue ? setStatus("overdue") : router.push("/tasks"))}
            />
            <StatTile
              icon={<ShieldQuestion />}
              tone={kpi.verify ? "warning" : "neutral"}
              label="Facts to verify"
              value={kpi.verify}
              hint={kpi.verify ? `In ${pluralize(kpi.verifyCases, "case")}` : "Everything verified"}
              onClick={() => {
                setBucket("active");
                setStatus("verify");
              }}
            />
          </>
        )}
      </div>

      <WeekPanel
        cases={all}
        tasks={tasksQ.data}
        tasksLoading={tasksQ.isLoading}
        casesLoading={loading}
        userId={user?.id}
        defaultScope={isSenior ? "all" : "mine"}
      />

      {/* Cases */}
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
            className="w-full sm:w-56"
            inputSize="md"
          />
          <Select
            value={court}
            onValueChange={setCourt}
            aria-label="Filter by court"
            className="w-full sm:w-44"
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
            className="w-full sm:w-48"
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
            canDelete={isSenior}
            showTeam={showTeam}
            busyId={busyId}
            sort={sort}
            onSort={onSort}
            onAction={(a, c) => void runLifecycle(a, c)}
            resetKey={resetKey}
          />
        )}
      </section>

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

