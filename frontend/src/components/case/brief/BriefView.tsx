"use client";

import * as React from "react";
import {
  AlertCircle,
  CalendarDays,
  CircleHelp,
  FileText,
  Flag,
  Gavel,
  Landmark,
  ListChecks,
  Scale,
  Sparkles,
  Users,
  UserRound,
  type LucideIcon,
} from "lucide-react";
import { apiFetch, errorMessage } from "@/lib/api";
import { invalidate, useApi } from "@/lib/data";
import { languageTag } from "@/lib/languages";
import type { BriefInfo, CaseSnapshotData, SnapshotItem } from "@/lib/types";
import { useCase } from "@/components/case/CaseContext";
import { Button, Card, toast } from "@/components/ui";
import { AiLabel } from "@/components/common/AiLabel";
import { ChangedByLine, HistoryButton } from "@/components/history/VersionHistory";
import { ReadInSwitch, TranslatedNote, useEntityTranslation } from "@/components/translate/ReadIn";
import { shortDate, useCanChange, type ChangeSourceKind } from "@/components/case/facts/common";
import { SourceChip, useConsultationIndex } from "@/components/case/facts/SourceChip";
import type { TaskRow } from "@/components/case/facts/types";
import { isSuggestion } from "@/components/case/tasks/taskUtils";
import { itemsToLines, linesToItems, linesToList, listToLines } from "./briefUtils";
import { BulletList, Empty, ItemList, SnapshotCard, SuggestedStepList } from "./SnapshotCard";

type Snap = CaseSnapshotData;

/** The structured case brief for one confirmed consultation summary. */
export function BriefView({ brief, canEdit }: { brief: BriefInfo; canEdit: boolean }) {
  const { caseId, api, can, refresh, refreshAll, setSection, readIn, setReadIn } = useCase();
  const index = useConsultationIndex();
  const canChange = useCanChange();
  const snap = (brief.structured_snapshot?.snapshot ?? {}) as Partial<Snap>;
  const consult = brief.consultation_id ? index.get(brief.consultation_id) : undefined;

  /* ---- reading in another language ---- */
  const reading = readIn !== "original" && readIn !== "en";
  const trSnap = useEntityTranslation<Partial<Snap>>(caseId, "snapshot", brief.id, reading ? readIn : "original", "en");
  const trSummary = useEntityTranslation<{ summary?: string }>(caseId, "consultation_summary", brief.id, reading ? readIn : "original", "en");
  const translated = reading && trSnap.isTranslated;
  const tag = translated ? languageTag(readIn) : "en-IN";
  const tFields = (translated ? trSnap.translation?.fields : null) as Partial<Snap> | null;

  function pick<K extends keyof Snap>(key: K): Snap[K] | undefined {
    const original = snap[key];
    const t = tFields?.[key];
    if (t === undefined || t === null || typeof t !== typeof original) return original;
    if (Array.isArray(original) && (!Array.isArray(t) || t.length !== original.length)) return original;
    return t as Snap[K];
  }
  // Items keep their source details; only the wording comes from the translation.
  const pickItems = (key: "key_facts" | "main_allegations_and_claims" | "important_evidence_and_documents" | "key_legal_issues"): SnapshotItem[] => {
    const original = (snap[key] ?? []) as SnapshotItem[];
    const t = tFields?.[key] as SnapshotItem[] | undefined;
    if (!translated || !Array.isArray(t) || t.length !== original.length) return original;
    return original.map((it, i) => ({ ...it, statement: t[i]?.statement || it.statement }));
  };

  const summaryText = translated ? trSummary.translation?.fields?.summary ?? brief.summary : brief.summary;
  const editable = canEdit && !translated;

  /* ---- tasks ---- */
  const { data: tasks } = useApi<TaskRow[]>(api.tasks);
  // Tasks already on the list. Suggestions nobody has confirmed yet do not count: adding one confirms it.
  const existingTitles = React.useMemo(
    () => new Set((tasks ?? []).filter((t) => !isSuggestion(t)).map((t) => t.title.trim().toLowerCase())),
    [tasks],
  );
  const pendingSuggestions = React.useMemo(() => {
    const map = new Map<string, TaskRow>();
    for (const t of tasks ?? []) if (isSuggestion(t)) map.set(t.title.trim().toLowerCase(), t);
    return map;
  }, [tasks]);

  const addTask = async (title: string) => {
    try {
      const suggestion = pendingSuggestions.get(title.trim().toLowerCase());
      if (suggestion) {
        await apiFetch(`/api/tasks/${suggestion.id}`, { method: "PATCH", body: JSON.stringify({ confirm_ai: true }) });
      } else {
        await apiFetch(`/api/cases/${caseId}/tasks`, {
          method: "POST",
          body: JSON.stringify({ title, source: "ai_suggested", ai_confirmed: true }),
        });
      }
      await invalidate(api.tasks);
      void refresh();
      toast.success("Added to your tasks", { description: title, action: { label: "View tasks", onClick: () => setSection("tasks") } });
    } catch (err) {
      toast.error("Couldn't add the task", { description: errorMessage(err) });
    }
  };

  /* ---- saving edits ---- */
  const afterSave = async () => {
    await refresh();
    void invalidate(api.history());
  };

  const saveSection = async (key: keyof Snap, value: unknown, source: ChangeSourceKind, note?: string) => {
    try {
      await apiFetch(`/api/briefs/${brief.id}/snapshot`, {
        method: "PATCH",
        body: JSON.stringify({ snapshot: { [key]: value }, source, ...(note ? { note } : {}) }),
      });
      await afterSave();
      toast.success("Brief updated");
      return true;
    } catch (err) {
      toast.error("Couldn't save the change", { description: errorMessage(err) });
      return false;
    }
  };

  const saveSummary = async (text: string, source: ChangeSourceKind, note?: string) => {
    const cleaned = text.trim();
    if (!cleaned) return false;
    try {
      await apiFetch(`/api/briefs/${brief.id}/summary`, {
        method: "PATCH",
        body: JSON.stringify({ summary: cleaned, source, ...(note ? { note } : {}) }),
      });
      await afterSave();
      void refreshAll();
      toast.success("Summary updated");
      return true;
    } catch (err) {
      toast.error("Couldn't save the summary", { description: errorMessage(err) });
      return false;
    }
  };

  const listEdit = (key: keyof Snap, hint?: string) =>
    editable
      ? {
          initial: listToLines(snap[key] as string[] | undefined),
          hint: hint ?? "One item per line.",
          onSave: (text: string, source: ChangeSourceKind, note?: string) => saveSection(key, linesToList(text), source, note),
        }
      : undefined;

  const itemsEdit = (key: "key_facts" | "main_allegations_and_claims" | "important_evidence_and_documents" | "key_legal_issues") =>
    editable
      ? {
          initial: itemsToLines(snap[key] as SnapshotItem[] | undefined),
          hint: "One item per line. Items you leave in place keep their source.",
          onSave: (text: string, source: ChangeSourceKind, note?: string) => saveSection(key, linesToItems(text, (snap[key] ?? []) as SnapshotItem[]), source, note),
        }
      : undefined;

  const stage = pick("current_case_status") as string | undefined;
  const dates = (pick("important_dates_and_timeline") ?? []) as NonNullable<Snap["important_dates_and_timeline"]>;
  const iconOf = (Icon: LucideIcon) => <Icon />;

  return (
    <div className="space-y-4">
      {/* Header */}
      <Card>
        <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-3 px-5 py-4">
          <div className="min-w-0">
            <h2 lang={tag} className="text-lg font-semibold text-fg">
              {(pick("case_title") as string) || "Case brief"}
            </h2>
            {snap.case_type && (
              <p lang={tag} className="mt-0.5 text-sm text-fg-muted">
                {pick("case_type") as string}
              </p>
            )}
            <ChangedByLine
              className="mt-2"
              verb="Summary confirmed"
              at={brief.confirmed_at}
              name={null}
            />
            {consult?.date && <p className="text-2xs text-fg-subtle">Prepared from the consultation on {shortDate(consult.date)}</p>}
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            <AiLabel className="mr-1" />
            <ReadInSwitch value={readIn} onChange={setReadIn} sourceLanguage="en" loading={trSnap.loading || trSummary.loading} />
            <HistoryButton
              caseId={caseId}
              entityType="snapshot"
              entityId={brief.id}
              title="Case brief history"
              subtitle="Changes to the brief"
              canRestore={can.verify}
              onRestored={() => void afterSave()}
            />
          </div>
        </div>
        {translated && (
          <div className="border-t border-border px-5 py-2.5">
            <TranslatedNote sourceLanguage="en" targetLanguage={readIn} needsReview={trSnap.translation?.needs_review} onShowOriginal={() => setReadIn("original")} />
          </div>
        )}
        {reading && trSnap.error && (
          <div className="flex flex-wrap items-center gap-2 border-t border-border px-5 py-2.5 text-sm text-warning">
            Couldn't translate the brief. Showing it as written.
            <Button size="xs" variant="secondary" onClick={() => { trSnap.retry(); trSummary.retry(); }}>
              Try again
            </Button>
          </div>
        )}
      </Card>

      {/* Where the case stands */}
      {(stage || editable) && (
        <SnapshotCard
          title="Where the case stands"
          icon={iconOf(Flag)}
          edit={
            editable
              ? { initial: snap.current_case_status ?? "", onSave: (t, s, n) => saveSection("current_case_status", t.trim(), s, n) }
              : undefined
          }
        >
          {stage ? (
            <p lang={tag} className="text-base leading-relaxed text-fg">
              {stage}
            </p>
          ) : (
            <Empty>Nothing recorded yet.</Empty>
          )}
        </SnapshotCard>
      )}

      {/* Summary */}
      <SnapshotCard
        title="Summary"
        icon={iconOf(FileText)}
        edit={editable ? { initial: brief.summary, onSave: saveSummary } : undefined}
        actions={
          <HistoryButton
            caseId={caseId}
            entityType="consultation_summary"
            entityId={brief.id}
            iconOnly
            size="xs"
            title="Summary history"
            canRestore={can.verify}
            onRestored={() => {
              void afterSave();
              void refreshAll();
            }}
          />
        }
      >
        <p lang={tag} className="whitespace-pre-line text-base leading-relaxed text-fg">
          {summaryText}
        </p>
      </SnapshotCard>

      <div className="grid gap-4 md:grid-cols-2">
        <SnapshotCard title="Parties" icon={iconOf(Users)} count={snap.parties_involved?.length} edit={listEdit("parties_involved")}>
          <BulletList items={(pick("parties_involved") ?? []) as string[]} empty="No parties recorded yet." langTag={tag} />
        </SnapshotCard>
        <SnapshotCard title="People and their roles" icon={iconOf(UserRound)} count={snap.important_people_and_roles?.length} edit={listEdit("important_people_and_roles")}>
          <BulletList items={(pick("important_people_and_roles") ?? []) as string[]} empty="No one else recorded yet." langTag={tag} />
        </SnapshotCard>
      </div>

      <SnapshotCard title="Key highlights" icon={iconOf(Sparkles)} count={snap.important_highlights?.length} edit={listEdit("important_highlights")}>
        <BulletList items={(pick("important_highlights") ?? []) as string[]} empty="Nothing highlighted yet." langTag={tag} />
      </SnapshotCard>

      <SnapshotCard
        title="Key dates"
        icon={iconOf(CalendarDays)}
        count={dates.length}
        actions={
          <Button variant="ghost" size="xs" onClick={() => setSection("timeline")}>
            Open timeline
          </Button>
        }
      >
        {dates.length === 0 ? (
          <Empty>No dates recorded yet.</Empty>
        ) : (
          <ul lang={tag} className="divide-y divide-border">
            {dates.map((d, i) => (
              <li key={i} className="grid gap-x-4 gap-y-1 py-3 first:pt-0 last:pb-0 sm:grid-cols-[8rem_1fr]">
                <p className="text-sm font-medium text-fg">
                  {d.date_text}
                  {d.is_approximate && <span className="ml-1.5 text-2xs font-normal text-fg-subtle">Approximate</span>}
                </p>
                <div className="min-w-0">
                  <p className="text-base leading-relaxed text-fg">{d.description}</p>
                  {d.source_segment_id && (
                    <div className="mt-1.5">
                      <SourceChip consultationId={brief.consultation_id} segmentId={d.source_segment_id} />
                    </div>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
      </SnapshotCard>

      <SnapshotCard title="Key facts" icon={iconOf(Landmark)} count={snap.key_facts?.length} edit={itemsEdit("key_facts")}>
        <ItemList items={pickItems("key_facts")} consultationId={brief.consultation_id} empty="None identified." langTag={tag} />
      </SnapshotCard>
      <SnapshotCard title="Claims and allegations" icon={iconOf(Gavel)} count={snap.main_allegations_and_claims?.length} edit={itemsEdit("main_allegations_and_claims")}>
        <ItemList items={pickItems("main_allegations_and_claims")} consultationId={brief.consultation_id} empty="None identified." langTag={tag} />
      </SnapshotCard>
      <SnapshotCard title="Evidence and documents" icon={iconOf(FileText)} count={snap.important_evidence_and_documents?.length} edit={itemsEdit("important_evidence_and_documents")}>
        <ItemList items={pickItems("important_evidence_and_documents")} consultationId={brief.consultation_id} empty="None identified." langTag={tag} />
      </SnapshotCard>
      <SnapshotCard title="Legal issues" icon={iconOf(Scale)} count={snap.key_legal_issues?.length} edit={itemsEdit("key_legal_issues")}>
        <ItemList items={pickItems("key_legal_issues")} consultationId={brief.consultation_id} empty="None identified." langTag={tag} />
      </SnapshotCard>

      <SnapshotCard
        title="Still to confirm"
        icon={iconOf(AlertCircle)}
        tone={(snap.missing_information?.length ?? 0) > 0 ? "warning" : "default"}
        count={snap.missing_information?.length}
        edit={listEdit("missing_information")}
        actions={
          (brief.missing_documents?.length ?? 0) > 0 ? (
            <Button variant="ghost" size="xs" onClick={() => setSection("documents")}>
              Upload documents
            </Button>
          ) : undefined
        }
      >
        <BulletList items={(pick("missing_information") ?? []) as string[]} empty="Nothing is waiting for confirmation." langTag={tag} />
      </SnapshotCard>

      <div className="grid gap-4 md:grid-cols-2">
        <SnapshotCard title="Questions for the client" icon={iconOf(CircleHelp)} count={snap.follow_up_questions?.length} edit={listEdit("follow_up_questions")}>
          <BulletList items={(pick("follow_up_questions") ?? []) as string[]} empty="No open questions." langTag={tag} />
        </SnapshotCard>
        <SnapshotCard title="Suggested next steps" icon={iconOf(ListChecks)} count={snap.suggested_tasks?.length} edit={listEdit("suggested_tasks")}>
          <SuggestedStepList
            items={(pick("suggested_tasks") ?? []) as string[]}
            titles={(snap.suggested_tasks ?? []) as string[]}
            existingTitles={existingTitles}
            canAdd={canChange}
            onAdd={addTask}
            empty="No next steps suggested."
            langTag={tag}
          />
        </SnapshotCard>
      </div>
    </div>
  );
}
