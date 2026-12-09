"use client";

import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Landmark, Mic, MoreHorizontal, RotateCcw, Trash2, Undo2, Lock, User } from "lucide-react";
import { AiLabel } from "@/components/common/AiLabel";
import { languageName } from "@/lib/languages";
import type { CaseSummary } from "@/lib/types";
import { cn, formatRelative, pluralize } from "@/lib/utils";
import {
  AvatarStack,
  Badge,
  Button,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  HoverCard,
  HoverCardContent,
  HoverCardTrigger,
  Skeleton,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableHeader,
  TableRow,
  Tooltip,
} from "@/components/ui";
import { bucketOf, nextDateLabel, teamOf } from "./caseUtils";
import type { LifecycleAction } from "./useCaseLifecycle";

export type SortKey = "case" | "client" | "next";
export interface SortState {
  key: SortKey;
  dir: "asc" | "desc";
}

export interface CasesTableProps {
  cases: CaseSummary[];
  loading?: boolean;
  canLifecycle: boolean;
  canDelete: boolean;
  /** Show the team column (only when the list carries team members). */
  showTeam: boolean;
  busyId: string | null;
  sort: SortState;
  onSort: (key: SortKey) => void;
  onAction: (action: LifecycleAction, c: CaseSummary) => void;
  /** Changes whenever the filters change, so paging starts again. */
  resetKey: string;
  pageSize?: number;
}

/* ------------------------------ small pieces ------------------------------ */

function StatusBadge({ c }: { c: CaseSummary }) {
  const b = bucketOf(c);
  if (b === "trash") return <Badge tone="danger" dot>In trash</Badge>;
  if (b === "closed") return <Badge tone="neutral" dot>Closed</Badge>;
  return <Badge tone="success" dot>Active</Badge>;
}

function AttentionChips({ c }: { c: CaseSummary }) {
  if (c.deleted_at) return null;
  const s = c.stats;
  const chips: React.ReactNode[] = [];
  if (s.overdue_tasks_count > 0)
    chips.push(
      <Badge key="o" tone="danger" size="sm">
        {s.overdue_tasks_count} overdue
      </Badge>,
    );
  if (s.unverified_facts_count > 0)
    chips.push(
      <Badge key="v" tone="warning" size="sm">
        {s.unverified_facts_count} to verify
      </Badge>,
    );
  if (s.missing_documents_count > 0)
    chips.push(
      <Badge key="m" tone="neutral" size="sm">
        {pluralize(s.missing_documents_count, "document")} missing
      </Badge>,
    );
  if (s.pending_tasks_count > 0)
    chips.push(
      <Badge key="t" tone="neutral" size="sm">
        {pluralize(s.pending_tasks_count, "open task")}
      </Badge>,
    );
  if (!chips.length) return null;
  return <div className="mt-1.5 flex flex-wrap gap-1">{chips}</div>;
}

/** What needs the advocate's eye, one short line each (the dot carries the severity). */
function AttentionList({ c }: { c: CaseSummary }) {
  if (c.deleted_at) return <span className="text-fg-faint">—</span>;
  const s = c.stats;
  const lines: { key: string; text: string; tone: "danger" | "warning" | "neutral" }[] = [];
  if (s.overdue_tasks_count > 0) lines.push({ key: "o", text: `${pluralize(s.overdue_tasks_count, "task")} overdue`, tone: "danger" });
  if (s.unverified_facts_count > 0) lines.push({ key: "v", text: `${pluralize(s.unverified_facts_count, "fact")} to verify`, tone: "warning" });
  if (s.missing_documents_count > 0) lines.push({ key: "m", text: `${pluralize(s.missing_documents_count, "document")} missing`, tone: "neutral" });
  if (s.pending_tasks_count > 0) lines.push({ key: "t", text: `${pluralize(s.pending_tasks_count, "open task")}`, tone: "neutral" });
  if (!lines.length) return <span className="text-xs text-fg-subtle">All clear</span>;
  const dot = { danger: "bg-danger", warning: "bg-warning", neutral: "bg-fg-faint" };
  const text = { danger: "font-medium text-danger", warning: "font-medium text-warning", neutral: "text-fg-subtle" };
  return (
    <ul className="space-y-0.5">
      {lines.map((l) => (
        <li key={l.key} className={cn("flex items-center gap-1.5 whitespace-nowrap text-xs", text[l.tone])}>
          <span className={cn("size-1.5 shrink-0 rounded-full", dot[l.tone])} aria-hidden />
          {l.text}
        </li>
      ))}
    </ul>
  );
}

function NextDate({ c, compact }: { c: CaseSummary; compact?: boolean }) {
  if (c.deleted_at) return <span className="text-fg-faint">—</span>;
  const n = nextDateLabel(c.next_hearing_date);
  if (!n.date) return <span className="text-fg-faint">Not set</span>;
  return (
    <div className={compact ? "flex items-center gap-1.5" : undefined}>
      <div className="tnum font-medium text-fg">{n.date}</div>
      <div
        className={cn(
          "text-xs",
          n.tone === "overdue" ? "font-medium text-danger" : n.tone === "soon" ? "font-medium text-warning" : "text-fg-subtle",
        )}
      >
        {n.tone === "overdue" ? `Passed · ${n.rel}` : n.rel}
      </div>
    </div>
  );
}

function CaseTitle({ c, onClick }: { c: CaseSummary; onClick?: (e: React.MouseEvent) => void }) {
  const summary = c.latest_brief_summary;
  const title = c.deleted_at ? (
    <span className="line-clamp-2 font-medium text-fg">{c.title}</span>
  ) : (
    <Link
      href={`/cases/${c.id}`}
      onClick={onClick}
      className="line-clamp-2 rounded font-medium text-fg outline-none hover:text-primary focus-visible:shadow-focus"
    >
      {c.title}
    </Link>
  );
  if (!summary || c.deleted_at) return title;
  return (
    <HoverCard openDelay={500} closeDelay={80}>
      <HoverCardTrigger asChild>{title}</HoverCardTrigger>
      <HoverCardContent side="bottom" className="w-96">
        <p className="text-2xs font-semibold uppercase tracking-wide text-fg-subtle">Latest case summary</p>
        <p className="mt-1.5 line-clamp-6 text-sm leading-relaxed text-fg-muted">{summary}</p>
        <div className="mt-2">
          <AiLabel compact />
        </div>
      </HoverCardContent>
    </HoverCard>
  );
}

function RowMenu({
  c,
  canLifecycle,
  canDelete,
  busy,
  onAction,
}: {
  c: CaseSummary;
  canLifecycle: boolean;
  canDelete: boolean;
  busy: boolean;
  onAction: (a: LifecycleAction, c: CaseSummary) => void;
}) {
  const router = useRouter();
  const b = bucketOf(c);
  return (
    <DropdownMenu>
      <Tooltip content="Actions">
        <DropdownMenuTrigger asChild>
          <Button variant="ghost" size="icon-sm" aria-label={`Actions for ${c.case_number}`} disabled={busy} onClick={(e) => e.stopPropagation()}>
            {busy ? <span className="size-3.5 animate-spin rounded-full border-2 border-fg-faint border-t-transparent" /> : <MoreHorizontal />}
          </Button>
        </DropdownMenuTrigger>
      </Tooltip>
      <DropdownMenuContent align="end" className="min-w-[220px]" onClick={(e) => e.stopPropagation()}>
        {b !== "trash" && (
          <>
            <DropdownMenuItem onSelect={() => router.push(`/cases/${c.id}`)}>
              <Landmark /> Open case
            </DropdownMenuItem>
            {b === "active" && (
              <DropdownMenuItem onSelect={() => router.push(`/cases/${c.id}?tab=consultations&start=1`)}>
                <Mic /> Record consultation
              </DropdownMenuItem>
            )}
          </>
        )}
        {canLifecycle && (
          <>
            {b !== "trash" && <DropdownMenuSeparator />}
            {b === "active" && (
              <DropdownMenuItem onSelect={() => onAction("close", c)}>
                <Lock /> Close case
              </DropdownMenuItem>
            )}
            {b === "closed" && (
              <DropdownMenuItem onSelect={() => onAction("reopen", c)}>
                <RotateCcw /> Reopen case
              </DropdownMenuItem>
            )}
            {b !== "trash" && (
              <DropdownMenuItem tone="danger" onSelect={() => onAction("trash", c)}>
                <Trash2 /> Move to trash
              </DropdownMenuItem>
            )}
            {b === "trash" && (
              <DropdownMenuItem onSelect={() => onAction("restore", c)}>
                <Undo2 /> Restore case
              </DropdownMenuItem>
            )}
            {b === "trash" && canDelete && (
              <>
                <DropdownMenuSeparator />
                <DropdownMenuItem tone="danger" onSelect={() => onAction("permanent", c)}>
                  <Trash2 /> Delete permanently…
                </DropdownMenuItem>
              </>
            )}
          </>
        )}
        {!canLifecycle && b === "trash" && <div className="px-2 py-2 text-xs text-fg-subtle">Ask an advocate on the team to restore this case.</div>}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

function SkeletonRows() {
  return (
    <>
      {Array.from({ length: 6 }).map((_, i) => (
        <TableRow key={i}>
          <TableCell>
            <Skeleton className="h-4 w-56" />
            <Skeleton className="mt-2 h-3 w-32" />
          </TableCell>
          <TableCell className="hidden lg:table-cell">
            <Skeleton className="h-4 w-28" />
          </TableCell>
          <TableCell className="hidden min-[1400px]:table-cell">
            <Skeleton className="h-4 w-32" />
          </TableCell>
          <TableCell>
            <Skeleton className="h-4 w-24" />
            <Skeleton className="mt-2 h-3 w-16" />
          </TableCell>
          <TableCell className="hidden xl:table-cell">
            <Skeleton className="h-3 w-24" />
            <Skeleton className="mt-2 h-3 w-20" />
          </TableCell>
          <TableCell>
            <Skeleton className="h-5 w-16 rounded-full" />
          </TableCell>
          <TableCell />
        </TableRow>
      ))}
    </>
  );
}

/* --------------------------------- table --------------------------------- */

export function CasesTable({
  cases,
  loading,
  canLifecycle,
  canDelete,
  showTeam,
  busyId,
  sort,
  onSort,
  onAction,
  resetKey,
  pageSize = 25,
}: CasesTableProps) {
  const router = useRouter();
  const [visible, setVisible] = React.useState(pageSize);
  React.useEffect(() => setVisible(pageSize), [resetKey, pageSize]);
  const shown = cases.slice(0, visible);
  const dir = (k: SortKey) => (sort.key === k ? sort.dir : null);
  // A column of "Active" on every row says nothing; the status shows once something is closed or in the trash.
  const showStatus = cases.some((c) => bucketOf(c) !== "active");

  return (
    <div>
      {/* Phones and small tablets: one card per case */}
      <ul className="space-y-2 md:hidden">
        {loading &&
          Array.from({ length: 4 }).map((_, i) => (
            <li key={i} className="rounded-xl border border-border bg-surface p-4 shadow-xs">
              <Skeleton className="h-4 w-4/5" />
              <Skeleton className="mt-2 h-3 w-1/2" />
              <Skeleton className="mt-4 h-3 w-2/3" />
            </li>
          ))}
        {!loading &&
          shown.map((c) => (
            <li key={c.id} className="rounded-xl border border-border bg-surface p-4 shadow-xs">
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <CaseTitle c={c} />
                  <p className="tnum mt-0.5 text-xs text-fg-subtle">{c.case_number}</p>
                </div>
                <RowMenu c={c} canLifecycle={canLifecycle} canDelete={canDelete} busy={busyId === c.id} onAction={onAction} />
              </div>
              <dl className="mt-3 grid grid-cols-2 gap-x-3 gap-y-2 text-sm">
                <div className="min-w-0">
                  <dt className="text-xs text-fg-subtle">Client</dt>
                  <dd className="truncate text-fg">{c.client?.name || "—"}</dd>
                </div>
                <div className="min-w-0">
                  <dt className="text-xs text-fg-subtle">Next date</dt>
                  <dd>
                    <NextDate c={c} />
                  </dd>
                </div>
                <div className="col-span-2 min-w-0">
                  <dt className="text-xs text-fg-subtle">Court</dt>
                  <dd className="truncate text-fg-muted">{c.court}</dd>
                </div>
              </dl>
              <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <StatusBadge c={c} />
                  <span className="text-xs text-fg-subtle">{languageName(c.language)}</span>
                </div>
                {!c.deleted_at && (
                  <Button asChild variant="secondary" size="xs">
                    <Link href={`/cases/${c.id}`}>Open</Link>
                  </Button>
                )}
              </div>
              {c.latest_brief_summary && !c.deleted_at && <p className="mt-3 line-clamp-2 text-xs leading-relaxed text-fg-subtle">{c.latest_brief_summary}</p>}
              <AttentionChips c={c} />
            </li>
          ))}
      </ul>

      {/* Tablets and laptops: data table */}
      <TableContainer className="hidden md:block">
        <Table>
          <TableHeader>
            <TableRow className="hover:bg-transparent">
              <TableHead sortable sortDirection={dir("case")} onSort={() => onSort("case")}>
                Case
              </TableHead>
              <TableHead className="hidden lg:table-cell" sortable sortDirection={dir("client")} onSort={() => onSort("client")}>
                Client
              </TableHead>
              <TableHead className="hidden min-[1400px]:table-cell">Court</TableHead>
              <TableHead sortable sortDirection={dir("next")} onSort={() => onSort("next")}>
                Next date
              </TableHead>
              <TableHead className="hidden xl:table-cell">Needs attention</TableHead>
              {showTeam && <TableHead className="hidden min-[1400px]:table-cell">Team</TableHead>}
              {showStatus && <TableHead>Status</TableHead>}
              <TableHead className="w-12">
                <span className="sr-only">Actions</span>
              </TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {loading ? (
              <SkeletonRows />
            ) : (
              shown.map((c) => {
                const team = teamOf(c);
                return (
                  <TableRow
                    key={c.id}
                    onClick={c.deleted_at ? undefined : () => router.push(`/cases/${c.id}`)}
                    className={cn(busyId === c.id && "opacity-60")}
                  >
                    <TableCell className="max-w-0 w-[34%] min-w-[240px] align-top">
                      <CaseTitle c={c} onClick={(e) => e.stopPropagation()} />
                      <p className="mt-0.5 truncate text-xs text-fg-subtle">
                        <span className="tnum">{c.case_number}</span>
                        <span className="min-[1400px]:hidden"> · {c.court}</span>
                      </p>
                      <div className="mt-1.5 xl:hidden">
                        <AttentionList c={c} />
                      </div>
                    </TableCell>
                    <TableCell className="hidden align-top lg:table-cell">
                      <span className="line-clamp-2 text-fg">{c.client?.name || "—"}</span>
                      <span className="mt-0.5 block text-xs text-fg-subtle">{languageName(c.language)}</span>
                    </TableCell>
                    <TableCell className="hidden max-w-[200px] align-top text-fg-muted min-[1400px]:table-cell">
                      <span className="line-clamp-2">{c.court}</span>
                    </TableCell>
                    <TableCell className="whitespace-nowrap align-top">
                      <NextDate c={c} />
                    </TableCell>
                    <TableCell className="hidden align-top xl:table-cell">
                      <AttentionList c={c} />
                    </TableCell>
                    {showTeam && (
                      <TableCell className="hidden align-top min-[1400px]:table-cell">
                        {team.length ? <AvatarStack names={team.map((t) => t.full_name)} /> : <User className="size-4 text-fg-faint" aria-hidden />}
                      </TableCell>
                    )}
                    {showStatus && (
                      <TableCell className="whitespace-nowrap align-top">
                        <StatusBadge c={c} />
                        {c.deleted_at && <p className="mt-1 text-xs text-fg-subtle">{formatRelative(c.deleted_at)}</p>}
                      </TableCell>
                    )}
                    <TableCell className="align-top" onClick={(e) => e.stopPropagation()}>
                      <RowMenu c={c} canLifecycle={canLifecycle} canDelete={canDelete} busy={busyId === c.id} onAction={onAction} />
                    </TableCell>
                  </TableRow>
                );
              })
            )}
          </TableBody>
        </Table>
      </TableContainer>

      {!loading && cases.length > shown.length && (
        <div className="mt-3 flex items-center justify-between gap-3 text-sm text-fg-subtle">
          <span className="tnum">
            Showing {shown.length} of {cases.length}
          </span>
          <Button variant="secondary" size="sm" onClick={() => setVisible((v) => v + pageSize)}>
            Show more
          </Button>
        </div>
      )}
    </div>
  );
}

