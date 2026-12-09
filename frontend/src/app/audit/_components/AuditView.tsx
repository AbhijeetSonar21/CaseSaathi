"use client";

import * as React from "react";
import { useRouter, useSearchParams } from "next/navigation";
import useSWR from "swr";
import { ChevronLeft, ChevronRight, Download, FileClock, Search, X } from "lucide-react";
import { addDaysISO, todayIST } from "@/components/cases/caseUtils";
import { Button, EmptyState, Input, Notice, PageHeader, Select, toast } from "@/components/ui";
import { ApiError, UNAUTHORIZED_EVENT, downloadFile, errorMessage, getApiBaseUrl, getStoredToken } from "@/lib/api";
import { useApi } from "@/lib/data";
import type { CaseSummary } from "@/lib/types";
import { pluralize } from "@/lib/utils";
import { AuditRows } from "./AuditRows";
import { ACTION_OPTIONS, type AuditPage, type AuditRow } from "./auditUtils";

const ALL = "all";
const PAGE_SIZE = 50;

type Period = "any" | "today" | "7d" | "30d" | "custom";

const PERIODS: { value: Period; label: string }[] = [
  { value: "any", label: "Any time" },
  { value: "today", label: "Today" },
  { value: "7d", label: "Last 7 days" },
  { value: "30d", label: "Last 30 days" },
  { value: "custom", label: "Choose dates…" },
];

interface FirmUser {
  id: string;
  full_name: string;
  role: string;
}

/** The trail comes with its total in a header, which the shared fetcher doesn't expose. */
async function fetchAuditPage(path: string): Promise<AuditPage> {
  const token = getStoredToken();
  let res: Response;
  try {
    res = await fetch(`${getApiBaseUrl()}${path}`, { headers: token ? { Authorization: `Bearer ${token}` } : {} });
  } catch {
    throw new ApiError("Can't reach CaseSaathi. Check your connection and try again.", 0);
  }
  if (!res.ok) {
    if (res.status === 401 && token && typeof window !== "undefined") window.dispatchEvent(new CustomEvent(UNAUTHORIZED_EVENT));
    let detail: unknown;
    try {
      detail = (await res.json())?.detail;
    } catch {
      /* not JSON */
    }
    const message =
      res.status === 401
        ? "Your session has ended. Please sign in again."
        : res.status === 403
          ? "You don't have access to this."
          : typeof detail === "string"
            ? detail
            : `Couldn't load the audit trail (${res.status}).`;
    throw new ApiError(message, res.status, detail);
  }
  const items = (await res.json()) as AuditRow[];
  const header = Number(res.headers.get("X-Total-Count"));
  return { items, total: Number.isFinite(header) && header >= items.length ? header : items.length };
}

export function AuditView() {
  const router = useRouter();
  const params = useSearchParams();
  const today = React.useMemo(() => todayIST(), []);

  const [q, setQ] = React.useState("");
  const [qApplied, setQApplied] = React.useState("");
  const [caseId, setCaseId] = React.useState(ALL);
  const [actor, setActor] = React.useState(ALL);
  const [action, setAction] = React.useState(ALL);
  const [period, setPeriod] = React.useState<Period>("any");
  const [fromDate, setFromDate] = React.useState("");
  const [toDate, setToDate] = React.useState("");
  const [page, setPage] = React.useState(0);
  const [exporting, setExporting] = React.useState(false);

  // A link such as /audit?case=<id> arrives with that case already chosen.
  const handled = React.useRef(false);
  React.useEffect(() => {
    if (handled.current) return;
    const c = params.get("case");
    if (!c) return;
    handled.current = true;
    setCaseId(c);
    router.replace("/audit", { scroll: false });
  }, [params, router]);

  // Wait for a pause in typing before asking the server.
  React.useEffect(() => {
    const t = setTimeout(() => setQApplied(q.trim()), 300);
    return () => clearTimeout(t);
  }, [q]);

  React.useEffect(() => setPage(0), [qApplied, caseId, actor, action, period, fromDate, toDate]);

  const range = React.useMemo(() => {
    if (period === "today") return { from: today, to: today };
    if (period === "7d") return { from: addDaysISO(today, -6), to: today };
    if (period === "30d") return { from: addDaysISO(today, -29), to: today };
    if (period === "custom") return { from: fromDate, to: toDate };
    return { from: "", to: "" };
  }, [period, today, fromDate, toDate]);

  const filterQuery = React.useMemo(() => {
    const p = new URLSearchParams();
    if (qApplied) p.set("q", qApplied);
    if (caseId !== ALL) p.set("case_id", caseId);
    if (actor !== ALL) p.set("actor", actor);
    if (action !== ALL) p.set("action", action);
    if (range.from) p.set("from", range.from);
    if (range.to) p.set("to", range.to);
    return p;
  }, [qApplied, caseId, actor, action, range.from, range.to]);

  const listPath = React.useMemo(() => {
    const p = new URLSearchParams(filterQuery);
    p.set("limit", String(PAGE_SIZE));
    p.set("offset", String(page * PAGE_SIZE));
    return `/api/audit?${p.toString()}`;
  }, [filterQuery, page]);

  const trail = useSWR<AuditPage, ApiError>(listPath, fetchAuditPage, {
    keepPreviousData: true,
    revalidateOnFocus: false,
    shouldRetryOnError: (e) => !(e instanceof ApiError) || e.status >= 500 || e.status === 0,
    errorRetryCount: 2,
  });
  const casesQ = useApi<CaseSummary[]>("/api/cases?bucket=all");
  const usersQ = useApi<FirmUser[]>("/api/auth/users");

  const items = trail.data?.items ?? [];
  const total = trail.data?.total ?? 0;
  const loading = trail.isLoading && !trail.data;
  const failed = !!trail.error && !trail.data;
  const paging = trail.isLoading || trail.isValidating;

  const filtersActive = !!qApplied || !!q || caseId !== ALL || actor !== ALL || action !== ALL || period !== "any";
  const clearFilters = () => {
    setQ("");
    setQApplied("");
    setCaseId(ALL);
    setActor(ALL);
    setAction(ALL);
    setPeriod("any");
    setFromDate("");
    setToDate("");
  };

  const from = total === 0 ? 0 : page * PAGE_SIZE + 1;
  const to = Math.min(total, page * PAGE_SIZE + items.length);
  const hasPrev = page > 0;
  const hasNext = (page + 1) * PAGE_SIZE < total;

  // If the last page empties (rows removed elsewhere), step back instead of showing nothing.
  React.useEffect(() => {
    if (!loading && page > 0 && items.length === 0 && total > 0) setPage(Math.max(0, Math.ceil(total / PAGE_SIZE) - 1));
  }, [loading, page, items.length, total]);

  const exportCsv = async () => {
    setExporting(true);
    try {
      const qs = filterQuery.toString();
      await downloadFile(`/api/audit/export.csv${qs ? `?${qs}` : ""}`, "audit-trail.csv");
      toast.success("Audit trail downloaded", { description: filtersActive ? "It includes only the entries matching your filters." : undefined });
    } catch (err) {
      toast.error("Couldn't download the audit trail", { description: errorMessage(err) });
    } finally {
      setExporting(false);
    }
  };

  const caseOptions = React.useMemo(
    () => (casesQ.data ?? []).slice().sort((a, b) => a.case_number.localeCompare(b.case_number)).map((c) => ({ value: c.id, label: `${c.case_number} · ${c.title}` })),
    [casesQ.data],
  );
  const personOptions = React.useMemo(() => (usersQ.data ?? []).map((u) => ({ value: u.id, label: u.full_name })), [usersQ.data]);

  return (
    <div className="mx-auto w-full max-w-[1200px] space-y-5">
      <PageHeader
        title="Audit trail"
        description="Who opened, changed or shared what, and when. Read-only."
        actions={
          <Button variant="secondary" onClick={() => void exportCsv()} loading={exporting} disabled={loading || failed || total === 0}>
            <Download /> Download CSV
          </Button>
        }
      />

      <div className="space-y-2">
        <div className="grid grid-cols-2 gap-2 sm:flex sm:flex-wrap sm:items-center">
          <Input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Search the trail"
            aria-label="Search the audit trail by person, case or what happened"
            leading={<Search />}
            trailing={
              q ? (
                <Button variant="ghost" size="icon-xs" onClick={() => setQ("")} aria-label="Clear search">
                  <X />
                </Button>
              ) : undefined
            }
            className="col-span-2 w-full sm:w-56"
            inputSize="md"
          />
          <Select
            value={caseId}
            onValueChange={setCaseId}
            aria-label="Filter by case"
            className="col-span-2 w-full sm:w-52"
            options={[{ value: ALL, label: "All cases" }, ...caseOptions]}
          />
          <Select
            value={actor}
            onValueChange={setActor}
            aria-label="Filter by person"
            className="w-full sm:w-44"
            options={[{ value: ALL, label: "Everyone" }, ...personOptions]}
          />
          <Select
            value={action}
            onValueChange={setAction}
            aria-label="Filter by what happened"
            className="w-full sm:w-52"
            options={[{ value: ALL, label: "Everything" }, ...ACTION_OPTIONS]}
          />
          <Select
            value={period}
            onValueChange={(v) => setPeriod(v as Period)}
            aria-label="Filter by date"
            className="col-span-2 w-full sm:w-40"
            options={PERIODS}
          />
          {period === "custom" && (
            <div className="col-span-2 flex items-center gap-2">
              <Input
                type="date"
                value={fromDate}
                max={toDate || undefined}
                onChange={(e) => setFromDate(e.target.value)}
                aria-label="From date"
                className="w-[9.5rem]"
              />
              <span className="text-sm text-fg-subtle" aria-hidden>
                to
              </span>
              <Input
                type="date"
                value={toDate}
                min={fromDate || undefined}
                onChange={(e) => setToDate(e.target.value)}
                aria-label="To date"
                className="w-[9.5rem]"
              />
            </div>
          )}
        </div>
        {!failed && (
          <div className="flex min-h-8 items-center justify-between gap-3 px-0.5">
            <p className="tnum text-sm text-fg-subtle" aria-live="polite">
              {loading ? "Loading…" : `${pluralize(total, "entry", "entries")}${filtersActive ? " found" : ""}`}
            </p>
            {filtersActive && (
              <Button variant="ghost" size="sm" onClick={clearFilters}>
                <X /> Clear filters
              </Button>
            )}
          </div>
        )}
      </div>

      {failed ? (
        <Notice
          tone="danger"
          title="Couldn't load the audit trail"
          action={
            <Button variant="secondary" size="sm" onClick={() => void trail.mutate()}>
              Try again
            </Button>
          }
        >
          {errorMessage(trail.error)}
        </Notice>
      ) : !loading && items.length === 0 ? (
        <div className="rounded-xl border border-border bg-surface shadow-xs">
          {filtersActive ? (
            <EmptyState
              icon={<Search />}
              title="No entries match these filters"
              description="Try a wider date range, a different person, or clear the filters."
              action={
                <Button variant="secondary" onClick={clearFilters}>
                  Clear filters
                </Button>
              }
            />
          ) : (
            <EmptyState
              icon={<FileClock />}
              title="Nothing recorded yet"
              description="Actions on cases will be listed here."
            />
          )}
        </div>
      ) : (
        <div className={paging && !loading ? "opacity-70 transition-opacity" : "transition-opacity"} aria-busy={paging}>
          <AuditRows rows={items} loading={loading} today={today} />
        </div>
      )}

      {!loading && !failed && total > PAGE_SIZE && (
        <nav className="flex items-center justify-between gap-3" aria-label="Pages of the audit trail">
          <p className="tnum text-sm text-fg-subtle">
            {from}–{to} of {total}
          </p>
          <div className="flex items-center gap-2">
            <Button variant="secondary" size="sm" onClick={() => setPage((p) => Math.max(0, p - 1))} disabled={!hasPrev || paging}>
              <ChevronLeft /> Newer
            </Button>
            <Button variant="secondary" size="sm" onClick={() => setPage((p) => p + 1)} disabled={!hasNext || paging}>
              Older <ChevronRight />
            </Button>
          </div>
        </nav>
      )}
    </div>
  );
}
