"use client";

import * as React from "react";
import { ArrowRight, CheckCircle2, CircleHelp, ClipboardCheck, FileWarning, History, ListChecks, Users } from "lucide-react";
import { cn, formatRelative } from "@/lib/utils";
import { languageTag } from "@/lib/languages";
import { caseRoleLabel } from "@/components/cases/caseUtils";
import type { BriefInfo, CaseParticipantInfo, TaskItem } from "@/lib/types";
import { Avatar, Badge, Button, Card, CardHeader, Skeleton } from "@/components/ui";
import { AiLabel } from "@/components/common/AiLabel";
import { TranslatedNote, useEntityTranslation } from "@/components/translate/ReadIn";
import { shortDate } from "@/components/case/facts/common";
import { useCase } from "@/components/case/CaseContext";

/* -------------------------------------------------------------------------- */
/* Latest summary                                                             */
/* -------------------------------------------------------------------------- */

export function SummaryCard({
  confirmed,
  draft,
  onReviewDraft,
  onOpenBrief,
  onDraft,
}: {
  confirmed: BriefInfo | null;
  draft: BriefInfo | null;
  onReviewDraft: () => void;
  onOpenBrief: () => void;
  onDraft: () => void;
}) {
  const { caseId, readIn, setReadIn } = useCase();
  const brief = confirmed;
  const reading = readIn !== "original" && readIn !== "en";
  const tr = useEntityTranslation<{ summary?: string }>(caseId, "consultation_summary", brief?.id, reading && brief ? readIn : "original", "en");
  const text = tr.isTranslated ? tr.translation?.fields?.summary ?? brief?.summary : brief?.summary;

  return (
    <Card className="flex h-full flex-col">
      <CardHeader
        icon={<ClipboardCheck />}
        title="Latest consultation summary"
        className="py-3.5"
        actions={brief ? <AiLabel compact /> : undefined}
      />
      <div className="flex-1 px-5 py-4">
        {draft && (
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-warning-border bg-warning-soft px-3.5 py-2.5">
            <p className="text-sm text-fg">A new summary is waiting for confirmation.</p>
            <Button size="sm" variant="secondary" onClick={onReviewDraft}>
              Review and confirm
            </Button>
          </div>
        )}
        {brief ? (
          <>
            <p lang={tr.isTranslated ? languageTag(readIn) : "en-IN"} className="line-clamp-5 whitespace-pre-line text-base leading-relaxed text-fg">
              {text}
            </p>
            {tr.isTranslated && (
              <TranslatedNote className="mt-2" sourceLanguage="en" targetLanguage={readIn} needsReview={tr.translation?.needs_review} onShowOriginal={() => setReadIn("original")} />
            )}
            <p className="mt-2 text-2xs text-fg-subtle">Confirmed by an advocate{brief.confirmed_at ? ` · ${shortDate(brief.confirmed_at)}` : ""}</p>
          </>
        ) : !draft ? (
          <p className="text-sm text-fg-subtle">No summary yet. One is prepared after each consultation.</p>
        ) : null}
      </div>
      {brief && (
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border px-5 py-2.5">
          <Button variant="ghost" size="sm" onClick={onOpenBrief}>
            Open case brief <ArrowRight />
          </Button>
          <Button variant="ghost" size="sm" onClick={onDraft}>
            Draft a document
          </Button>
        </div>
      )}
    </Card>
  );
}

/* -------------------------------------------------------------------------- */
/* Tasks                                                                      */
/* -------------------------------------------------------------------------- */

export function TasksCard({
  pending,
  overdue,
  openCount,
  overdueCount,
  onOpenTask,
  onOpenAll,
}: {
  pending: TaskItem[];
  overdue: TaskItem[];
  openCount: number;
  overdueCount: number;
  onOpenTask: (t: TaskItem) => void;
  onOpenAll: () => void;
}) {
  const rows = [...overdue, ...pending.filter((p) => !overdue.some((o) => o.id === p.id))].slice(0, 4);
  return (
    <Card className="flex h-full flex-col">
      <CardHeader
        icon={<ListChecks />}
        title="Tasks"
        className="py-3.5"
        description={
          <span>
            {openCount} open
            {overdueCount > 0 && <span className="font-medium text-danger"> · {overdueCount} overdue</span>}
          </span>
        }
      />
      <div className="flex-1">
        {rows.length === 0 ? (
          <p className="px-5 py-4 text-sm text-fg-subtle">No open tasks.</p>
        ) : (
          <ul className="divide-y divide-border">
            {rows.map((t) => (
              <li key={t.id}>
                <button
                  type="button"
                  onClick={() => onOpenTask(t)}
                  className="flex w-full items-center justify-between gap-3 px-5 py-2.5 text-left transition-colors hover:bg-surface-muted/70"
                >
                  <span className="min-w-0 truncate text-base text-fg">{t.title}</span>
                  <span className={cn("shrink-0 text-xs", t.is_overdue ? "font-medium text-danger" : "text-fg-subtle")}>
                    {t.due_date ? (t.is_overdue ? `Overdue · ${shortDate(t.due_date)}` : `Due ${shortDate(t.due_date)}`) : "No date"}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
      <div className="border-t border-border px-5 py-2.5">
        <Button variant="ghost" size="sm" onClick={onOpenAll}>
          Manage tasks <ArrowRight />
        </Button>
      </div>
    </Card>
  );
}

/* -------------------------------------------------------------------------- */
/* Missing documents and open questions                                       */
/* -------------------------------------------------------------------------- */

export function MissingDocsCard({ items, canUpload, onUpload }: { items: string[]; canUpload: boolean; onUpload: () => void }) {
  return (
    <Card className="flex h-full flex-col">
      <CardHeader
        icon={<FileWarning className={items.length ? "text-warning" : undefined} />}
        title={`Missing documents${items.length ? ` (${items.length})` : ""}`}
        className="py-3.5"
      />
      <div className="flex-1 px-5 py-4">
        {items.length === 0 ? (
          <p className="flex items-center gap-2 text-sm text-fg-subtle">
            <CheckCircle2 className="size-4 text-success" aria-hidden /> No documents are missing.
          </p>
        ) : (
          <ul className="space-y-2">
            {items.map((d, i) => (
              <li key={i} className="flex gap-2.5 text-base leading-relaxed text-fg">
                <span className="mt-[0.6rem] size-1.5 shrink-0 rounded-full bg-warning" aria-hidden />
                {d}
              </li>
            ))}
          </ul>
        )}
      </div>
      {canUpload && (
        <div className="border-t border-border px-5 py-2.5">
          <Button variant="ghost" size="sm" onClick={onUpload}>
            {items.length ? "Tick off or upload" : "Upload a document"} <ArrowRight />
          </Button>
        </div>
      )}
    </Card>
  );
}

export function QuestionsCard({ items }: { items: string[] }) {
  return (
    <Card className="flex h-full flex-col">
      <CardHeader icon={<CircleHelp />} title="Open questions for the client" className="py-3.5" />
      <div className="flex-1 px-5 py-4">
        {items.length === 0 ? (
          <p className="text-sm text-fg-subtle">No open questions.</p>
        ) : (
          <ul className="space-y-2">
            {items.map((q, i) => (
              <li key={i} className="flex gap-2.5 text-base leading-relaxed text-fg">
                <span className="mt-[0.6rem] size-1.5 shrink-0 rounded-full bg-fg-faint" aria-hidden />
                {q}
              </li>
            ))}
          </ul>
        )}
      </div>
    </Card>
  );
}

/* -------------------------------------------------------------------------- */
/* Recent activity                                                            */
/* -------------------------------------------------------------------------- */

export interface ActivityRow {
  id: string;
  at: string;
  summary: string;
  actor_name?: string | null;
}

export function ActivityCard({ items, loading, onOpen }: { items: ActivityRow[]; loading: boolean; onOpen: () => void }) {
  return (
    <Card className="flex h-full flex-col">
      <CardHeader icon={<History />} title="Recent activity" className="py-3.5" />
      <div className="flex-1">
        {loading && items.length === 0 ? (
          <div className="space-y-3 px-5 py-4">
            {[0, 1, 2].map((i) => (
              <Skeleton key={i} className="h-4 w-full" />
            ))}
          </div>
        ) : items.length === 0 ? (
          <p className="px-5 py-4 text-sm text-fg-subtle">Nothing has happened on this case yet.</p>
        ) : (
          <ul className="divide-y divide-border">
            {items.map((a) => (
              <li key={a.id} className="flex items-start justify-between gap-3 px-5 py-2.5">
                <span className="min-w-0 text-sm text-fg">{a.summary}</span>
                <time dateTime={a.at} className="shrink-0 text-xs text-fg-subtle">
                  {formatRelative(a.at)}
                </time>
              </li>
            ))}
          </ul>
        )}
      </div>
      <div className="border-t border-border px-5 py-2.5">
        <Button variant="ghost" size="sm" onClick={onOpen}>
          See all activity <ArrowRight />
        </Button>
      </div>
    </Card>
  );
}

/* -------------------------------------------------------------------------- */
/* Case team                                                                  */
/* -------------------------------------------------------------------------- */

export function TeamCard({ members, canManage, onOpen }: { members: CaseParticipantInfo[]; canManage: boolean; onOpen: () => void }) {
  return (
    <Card className="flex h-full flex-col">
      <CardHeader icon={<Users />} title={`Case team (${members.length})`} className="py-3.5" />
      <div className="flex-1">
        <ul className="divide-y divide-border">
          {members.map((m) => (
            <li key={m.id} className="flex items-center gap-3 px-5 py-2.5">
              <Avatar name={m.full_name} size="md" />
              <div className="min-w-0 flex-1">
                <p className="truncate text-base font-medium text-fg">{m.full_name}</p>
                <p className="truncate text-xs text-fg-subtle">{m.email}</p>
              </div>
              <Badge tone="neutral" size="sm">
                {caseRoleLabel(m.role)}
              </Badge>
            </li>
          ))}
        </ul>
      </div>
      <div className="border-t border-border px-5 py-2.5">
        <Button variant="ghost" size="sm" onClick={onOpen}>
          {canManage ? "Manage team" : "View team"} <ArrowRight />
        </Button>
      </div>
    </Card>
  );
}

/* -------------------------------------------------------------------------- */
/* Where it stands (the confirmed summary, quietly)                           */
/* -------------------------------------------------------------------------- */

export function StatusSummary({ confirmed, draft, onOpenBrief, className }: { confirmed: BriefInfo | null; draft: BriefInfo | null; onOpenBrief: () => void; className?: string }) {
  const { caseId, readIn, setReadIn } = useCase();
  const brief = confirmed;
  const reading = readIn !== "original" && readIn !== "en";
  const tr = useEntityTranslation<{ summary?: string }>(caseId, "consultation_summary", brief?.id, reading && brief ? readIn : "original", "en");
  const text = tr.isTranslated ? tr.translation?.fields?.summary ?? brief?.summary : brief?.summary;

  return (
    <div className={cn("flex h-full flex-col", className)}>
      <p className="text-xs font-medium uppercase tracking-wide text-fg-subtle">Where it stands</p>
      {brief ? (
        <>
          <p lang={tr.isTranslated ? languageTag(readIn) : "en-IN"} className="mt-1.5 line-clamp-4 whitespace-pre-line text-base leading-relaxed text-fg">
            {text}
          </p>
          {tr.isTranslated && (
            <TranslatedNote className="mt-2" sourceLanguage="en" targetLanguage={readIn} needsReview={tr.translation?.needs_review} onShowOriginal={() => setReadIn("original")} />
          )}
          <div className="mt-auto flex flex-wrap items-center gap-x-3 gap-y-1 pt-3">
            <Button variant="ghost" size="sm" onClick={onOpenBrief} className="-ml-2">
              Open the case brief <ArrowRight />
            </Button>
            <AiLabel compact />
            <span className="text-2xs text-fg-subtle">Confirmed by an advocate{brief.confirmed_at ? ` · ${shortDate(brief.confirmed_at)}` : ""}</span>
          </div>
        </>
      ) : (
        <p className="mt-1.5 text-sm text-fg-subtle">
          {draft ? "A consultation summary is waiting for confirmation. Once confirmed, it appears here." : "No summary yet. One is prepared after each consultation."}
        </p>
      )}
    </div>
  );
}
