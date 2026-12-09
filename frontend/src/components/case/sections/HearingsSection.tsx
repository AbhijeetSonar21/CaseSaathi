"use client";

import * as React from "react";
import { CalendarClock, Gavel, Mic, Plus } from "lucide-react";
import { apiFetch, errorMessage } from "@/lib/api";
import { useApi } from "@/lib/data";
import { daysFromToday, formatDate, pluralize } from "@/lib/utils";
import { useCase } from "@/components/case/CaseContext";
import { SectionActions } from "@/components/case/SectionActions";
import { Button, Card, EmptyState, Notice, SectionHeader, Skeleton, toast, useConfirm } from "@/components/ui";
import { ClosedNotice, asIsoDate, relativeDays, useCanChange, useCaseQuery, useScrollHighlight } from "@/components/case/facts/common";
import type { HearingMutationResult, HearingRow } from "@/components/case/facts/types";
import { HearingCard } from "@/components/case/hearings/HearingCard";
import { HearingSheet, type HearingPrefill } from "@/components/case/hearings/HearingSheet";
import { PostHearingSheet } from "@/components/case/hearings/PostHearingSheet";
import { splitHearings } from "@/components/case/hearings/hearingUtils";

const PAST_PAGE = 8;

export default function HearingsSection() {
  const { caseId, api, data, can, refresh } = useCase();
  const confirm = useConfirm();
  const canChange = useCanChange();
  const { data: hearings, error, isLoading, mutate } = useApi<HearingRow[]>(api.hearings);

  const [sheetOpen, setSheetOpen] = React.useState(false);
  const [editing, setEditing] = React.useState<HearingRow | null>(null);
  const [prefill, setPrefill] = React.useState<HearingPrefill | null>(null);
  const [postOpen, setPostOpen] = React.useState(false);
  const [postDate, setPostDate] = React.useState<string | null>(null);
  const [pastShown, setPastShown] = React.useState(PAST_PAGE);

  const { upcoming, past } = React.useMemo(() => splitHearings(hearings ?? []), [hearings]);

  /* ---- deep links ---- */
  const { params, clear } = useCaseQuery();
  const hearingParam = params.get("hearing");
  const dateParam = params.get("hearing_date");
  const purposeParam = params.get("purpose");
  const dictateParam = params.get("dictate");
  const highlighted = useScrollHighlight(hearingParam ? `hearing-${hearingParam}` : null, !!hearings);

  React.useEffect(() => {
    if (!hearingParam || !hearings) return;
    setPastShown(Number.MAX_SAFE_INTEGER);
    const t = setTimeout(() => clear("hearing"), 3600);
    return () => clearTimeout(t);
  }, [hearingParam, hearings, clear]);

  React.useEffect(() => {
    if (!dateParam || !canChange) return;
    setEditing(null);
    setPrefill({ hearing_date: asIsoDate(dateParam) ?? undefined, purpose: purposeParam ?? undefined });
    setSheetOpen(true);
    clear("hearing_date", "purpose");
  }, [dateParam, purposeParam, canChange, clear]);

  React.useEffect(() => {
    if (!dictateParam || !canChange) return;
    setPostDate(null);
    setPostOpen(true);
    clear("dictate");
  }, [dictateParam, canChange, clear]);

  /* ---- actions ---- */
  const openAdd = (p?: HearingPrefill) => {
    setEditing(null);
    setPrefill(p ?? null);
    setSheetOpen(true);
  };
  const openEdit = (h: HearingRow) => {
    setEditing(h);
    setPrefill(null);
    setSheetOpen(true);
  };
  const openRecord = (h?: HearingRow) => {
    setPostDate(h ? h.hearing_date : null);
    setPostOpen(true);
  };

  const afterChange = async () => {
    await mutate();
    void refresh();
  };

  const remove = async (h: HearingRow) => {
    const ok = await confirm({
      title: "Delete this hearing?",
      description: `The entry for ${formatDate(h.hearing_date)} is removed. If it was the case's next date, the next scheduled hearing takes its place. The history keeps a record.`,
      confirmLabel: "Delete hearing",
      tone: "danger",
    });
    if (!ok) return;
    try {
      await apiFetch(`/api/hearings/${h.id}`, { method: "DELETE" });
      setSheetOpen(false);
      await mutate((cur) => cur?.filter((x) => x.id !== h.id), { revalidate: false });
      void refresh();
      toast.success("Hearing deleted", { description: formatDate(h.hearing_date) });
    } catch (err) {
      toast.error("Couldn't delete the hearing", { description: errorMessage(err) });
    }
  };

  const onSaved = (saved: HearingMutationResult) => {
    void mutate((cur) => {
      const list = cur ?? [];
      return list.some((x) => x.id === saved.id) ? list.map((x) => (x.id === saved.id ? saved : x)) : [saved, ...list];
    }, { revalidate: false });
    void afterChange();
  };

  /* ---- derived ---- */
  const caseDate = data?.next_hearing_date ?? null;
  const caseDateHasHearing = !!caseDate && upcoming.some((h) => h.hearing_date === caseDate);
  const showCaseDateRow = !!caseDate && !caseDateHasHearing && (daysFromToday(caseDate) ?? -1) >= 0;
  const nothingAtAll = !isLoading && (hearings?.length ?? 0) === 0 && !showCaseDateRow;

  if (error && !hearings) {
    return (
      <Notice tone="danger" title="Couldn't load the hearings" action={<Button size="sm" variant="secondary" onClick={() => void mutate()}>Try again</Button>}>
        {error.message}
      </Notice>
    );
  }

  return (
    <div className="space-y-6">
      <SectionActions>
        {canChange && (
          <>
            <Button variant="soft" onClick={() => openRecord()}>
              <Mic /> Record what happened
            </Button>
            <Button variant="secondary" onClick={() => openAdd()}>
              <Plus /> Add hearing
            </Button>
          </>
        )}
      </SectionActions>

      <ClosedNotice />

      {isLoading && !hearings ? (
        <Card className="divide-y divide-border">
          {[0, 1, 2].map((i) => (
            <div key={i} className="flex gap-4 px-5 py-4">
              <Skeleton className="h-[60px] w-[56px]" />
              <div className="flex-1 space-y-2">
                <Skeleton className="h-4 w-1/2" />
                <Skeleton className="h-3.5 w-1/3" />
              </div>
            </div>
          ))}
        </Card>
      ) : nothingAtAll ? (
        <Card>
          <EmptyState
            icon={<Gavel />}
            title="No hearings yet"
            description="Add the next date, or record a hearing to capture orders and follow-ups."
            action={
              canChange ? (
                <Button variant="primary" onClick={() => openAdd()}>
                  <Plus /> Add hearing
                </Button>
              ) : undefined
            }
            secondaryAction={
              canChange ? (
                <Button variant="ghost" onClick={() => openRecord()}>
                  <Mic /> Record what happened
                </Button>
              ) : undefined
            }
          />
        </Card>
      ) : (
        <>
          {(upcoming.length > 0 || showCaseDateRow) && (
            <section className="space-y-2.5" aria-label="Upcoming hearings">
              <SectionHeader as="h3" title={`Upcoming · ${upcoming.length + (showCaseDateRow ? 1 : 0)}`} />
              <Card className="overflow-hidden">
                <ul className="divide-y divide-border">
                  {showCaseDateRow && caseDate && (
                    <li className="flex items-center gap-4 px-4 py-4 sm:px-5">
                      <div className="flex h-[60px] w-[56px] shrink-0 flex-col items-center justify-center rounded-lg border border-primary-border bg-primary-soft text-primary" aria-hidden>
                        <CalendarClock className="size-5" />
                      </div>
                      <div className="min-w-0 flex-1">
                        <p className="text-base font-medium text-fg">Next date on the case: {formatDate(caseDate)}</p>
                        <p className="mt-0.5 text-xs text-fg-subtle">{relativeDays(daysFromToday(caseDate))} · no hearing entry yet</p>
                      </div>
                      {canChange && (
                        <Button size="sm" variant="secondary" onClick={() => openAdd({ hearing_date: caseDate })}>
                          Add details
                        </Button>
                      )}
                    </li>
                  )}
                  {upcoming.map((h) => (
                    <HearingCard
                      key={h.id}
                      hearing={h}
                      caseId={caseId}
                      canChange={canChange}
                      canDelete={can.deleteHearings}
                      canRestore={can.lifecycle}
                      highlighted={highlighted === `hearing-${h.id}`}
                      expandedByLink={hearingParam === h.id}
                      onEdit={openEdit}
                      onDelete={(x) => void remove(x)}
                      onRecord={openRecord}
                      onRestored={() => void afterChange()}
                    />
                  ))}
                </ul>
              </Card>
            </section>
          )}

          {past.length > 0 && (
            <section className="space-y-2.5" aria-label="Past hearings">
              <SectionHeader as="h3" title={`Past hearings · ${past.length}`} />
              <Card className="overflow-hidden">
                <ul className="divide-y divide-border">
                  {past.slice(0, pastShown).map((h) => (
                    <HearingCard
                      key={h.id}
                      hearing={h}
                      caseId={caseId}
                      canChange={canChange}
                      canDelete={can.deleteHearings}
                      canRestore={can.lifecycle}
                      highlighted={highlighted === `hearing-${h.id}`}
                      expandedByLink={hearingParam === h.id}
                      onEdit={openEdit}
                      onDelete={(x) => void remove(x)}
                      onRecord={openRecord}
                      onRestored={() => void afterChange()}
                    />
                  ))}
                </ul>
                {past.length > pastShown && (
                  <div className="border-t border-border px-5 py-3 text-center">
                    <Button variant="ghost" size="sm" onClick={() => setPastShown((n) => n + PAST_PAGE)}>
                      Show earlier hearings ({pluralize(past.length - pastShown, "more")})
                    </Button>
                  </div>
                )}
              </Card>
            </section>
          )}
        </>
      )}

      <HearingSheet
        hearing={editing}
        prefill={prefill}
        open={sheetOpen}
        onOpenChange={setSheetOpen}
        onSaved={onSaved}
        onDelete={(h) => void remove(h)}
        onRestored={() => void afterChange()}
        canDelete={can.deleteHearings}
      />
      <PostHearingSheet open={postOpen} onOpenChange={setPostOpen} defaultDate={postDate} />
    </div>
  );
}
