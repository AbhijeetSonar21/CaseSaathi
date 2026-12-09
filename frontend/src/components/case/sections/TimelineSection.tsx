"use client";

import * as React from "react";
import { CalendarRange, FileSearch } from "lucide-react";
import { useApi } from "@/lib/data";
import { languageTag } from "@/lib/languages";
import { pluralize } from "@/lib/utils";
import { useCase } from "@/components/case/CaseContext";
import { Button, Card, EmptyState, Notice, Segmented, Skeleton, Toolbar } from "@/components/ui";
import { ReadInSwitch, TranslatedNote, useEntityTranslation } from "@/components/translate/ReadIn";
import { useConsultationIndex } from "@/components/case/facts/SourceChip";
import type { FactRow, HearingRow, TimelineRow } from "@/components/case/facts/types";
import { TimelineEventRow } from "@/components/case/timeline/TimelineEventRow";
import { formatEventDate, formatMonth, groupByYear, monthKey, type TimelineKind } from "@/components/case/timeline/timelineUtils";

interface TimelineTranslation {
  events?: { id: string; date_text?: string; description: string }[];
}

export default function TimelineSection() {
  const { caseId, api, setSection, readIn, setReadIn } = useCase();
  const { data: events, error, isLoading, mutate } = useApi<TimelineRow[]>(api.timeline);
  const { data: facts } = useApi<FactRow[]>(api.facts);
  const { data: hearings } = useApi<HearingRow[]>(api.hearings);
  const consultationIndex = useConsultationIndex();
  const [kind, setKind] = React.useState<TimelineKind>("all");

  const tr = useEntityTranslation<TimelineTranslation>(caseId, "timeline", null, readIn, "en");
  const translatedById = React.useMemo(() => {
    const map = new Map<string, string>();
    for (const t of tr.translation?.fields?.events ?? []) map.set(t.id, t.description);
    return map;
  }, [tr.translation]);
  const locale = tr.isTranslated ? languageTag(readIn) : "en-IN";

  const unverified = (facts ?? []).filter((f) => f.verification_status === "unverified").length;
  const all = React.useMemo(() => events ?? [], [events]);
  const hasHearingEvents = all.some((e) => e.source_type === "hearing");
  const hasConsultationEvents = all.some((e) => e.source_type !== "hearing");
  const visible = React.useMemo(
    () => all.filter((e) => (kind === "all" ? true : kind === "hearing" ? e.source_type === "hearing" : e.source_type !== "hearing")),
    [all, kind],
  );
  const years = React.useMemo(() => groupByYear(visible), [visible]);

  // Older records may not say which consultation they came from; when there is only one, it is that one.
  const onlyConsultation = consultationIndex.size === 1 ? Array.from(consultationIndex.keys())[0] : null;

  const openHearing = (e: TimelineRow) => {
    const match = (hearings ?? []).find((h) => e.event_date && h.hearing_date?.slice(0, 10) === e.event_date.slice(0, 10));
    if (match) setSection("hearings", { hearing: match.id });
    else setSection("hearings");
  };

  if (error && !events) {
    return (
      <Notice
        tone="danger"
        title="Couldn't load the timeline"
        action={
          <Button size="sm" variant="secondary" onClick={() => void mutate()}>
            Try again
          </Button>
        }
      >
        {error.message}
      </Notice>
    );
  }

  return (
    <div className="space-y-4">
      {isLoading && !events ? (
        <Card className="space-y-4 p-5">
          {[0, 1, 2].map((i) => (
            <div key={i} className="flex gap-4">
              <Skeleton className="h-4 w-24" />
              <Skeleton className="h-16 flex-1" />
            </div>
          ))}
        </Card>
      ) : all.length === 0 ? (
        <Card>
          <EmptyState
            icon={<CalendarRange />}
            title={unverified > 0 ? "Verify facts to build the timeline" : "Nothing on the timeline yet"}
            description={
              unverified > 0
                ? `${pluralize(unverified, "fact")} ${unverified === 1 ? "is" : "are"} waiting for your check.`
                : "Dates from verified facts and hearings appear here."
            }
            action={
              <Button variant={unverified > 0 ? "primary" : "secondary"} onClick={() => setSection("facts")}>
                <FileSearch /> {unverified > 0 ? "Review facts" : "Go to facts"}
              </Button>
            }
          />
        </Card>
      ) : (
        <>
          <Toolbar className="justify-between gap-y-2">
            <div className="flex flex-wrap items-center gap-3">
              {hasHearingEvents && hasConsultationEvents && (
                <Segmented<TimelineKind>
                  aria-label="Show events"
                  value={kind}
                  onValueChange={setKind}
                  options={[
                    { value: "all", label: "All", count: all.length },
                    { value: "consultation", label: "From consultations", count: all.filter((e) => e.source_type !== "hearing").length },
                    { value: "hearing", label: "Court hearings", count: all.filter((e) => e.source_type === "hearing").length },
                  ]}
                />
              )}
              <p className="text-sm text-fg-subtle" title="Only verified facts and court hearings appear here.">Verified facts and hearings</p>
            </div>
            <div className="flex items-center gap-2">
              {unverified > 0 && (
                <Button size="sm" variant="secondary" onClick={() => setSection("facts")}>
                  <FileSearch /> Verify {pluralize(unverified, "fact")}
                </Button>
              )}
              <ReadInSwitch value={readIn} onChange={setReadIn} sourceLanguage="en" loading={tr.loading} />
            </div>
          </Toolbar>

          {tr.isTranslated && (
            <TranslatedNote sourceLanguage="en" targetLanguage={readIn} needsReview={tr.translation?.needs_review} onShowOriginal={() => setReadIn("original")} />
          )}
          {tr.error && readIn !== "original" && (
            <Notice
              tone="warning"
              title="Couldn't translate the timeline"
              action={
                <Button size="sm" variant="secondary" onClick={() => tr.retry()}>
                  Try again
                </Button>
              }
            >
              Showing it as written for now.
            </Notice>
          )}

          {unverified > 0 && (
            <Notice
              tone="info"
              action={
                <Button size="sm" variant="secondary" onClick={() => setSection("facts")}>
                  Review facts
                </Button>
              }
            >
              {pluralize(unverified, "fact")} {unverified === 1 ? "is" : "are"} not verified yet, so {unverified === 1 ? "it is" : "they are"} not on the timeline.
            </Notice>
          )}

          <div className="space-y-7">
            {years.map((y) => {
              const splitMonths = y.events.length >= 6;
              let lastMonth: string | null = null;
              return (
                <section key={y.key} aria-label={y.label}>
                  <div className="mb-3 flex items-baseline gap-2 sm:pl-[9.75rem]">
                    <h2 className="text-md font-semibold text-fg">{y.label}</h2>
                    <span className="tnum text-xs text-fg-subtle">{pluralize(y.events.length, "event")}</span>
                  </div>
                  <ol>
                    {y.events.map((e, i) => {
                      const mk = monthKey(e);
                      const showMonth = splitMonths && mk && mk !== lastMonth;
                      if (mk) lastMonth = mk;
                      return (
                        <React.Fragment key={e.id}>
                          {showMonth && (
                            <li className="mb-1.5 mt-1 text-2xs font-semibold uppercase tracking-wide text-fg-subtle sm:pl-[9.75rem]" aria-hidden>
                              {formatMonth(mk!, locale)}
                            </li>
                          )}
                          <TimelineEventRow
                            event={e}
                            dateLabel={formatEventDate(e, locale)}
                            text={translatedById.get(e.id) ?? e.description}
                            langTag={translatedById.has(e.id) ? locale : "en-IN"}
                            consultationId={e.consultation_id ?? onlyConsultation}
                            onOpenHearing={openHearing}
                            last={i === y.events.length - 1}
                          />
                        </React.Fragment>
                      );
                    })}
                  </ol>
                </section>
              );
            })}
          </div>
        </>
      )}
    </div>
  );
}
