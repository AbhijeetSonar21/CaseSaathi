"use client";

import * as React from "react";
import { BookOpen, Mic, RefreshCw } from "lucide-react";
import { apiFetch, errorMessage } from "@/lib/api";
import { useCase } from "@/components/case/CaseContext";
import { SectionActions } from "@/components/case/SectionActions";
import { Button, Card, EmptyState, Notice, Select, Skeleton, toast, useConfirm } from "@/components/ui";
import { shortDate, useCanChange, ClosedNotice } from "@/components/case/facts/common";
import { useConsultationIndex } from "@/components/case/facts/SourceChip";
import { BriefView } from "@/components/case/brief/BriefView";
import { SummaryGate } from "@/components/case/brief/SummaryGate";
import { hasSnapshot, isConfirmed, isDraft, sortBriefs } from "@/components/case/brief/briefUtils";

export default function BriefSection() {
  const { caseId, data, error, isLoading, can, refresh, refreshAll, setSection } = useCase();
  const confirm = useConfirm();
  const canChange = useCanChange();
  const index = useConsultationIndex();
  const [selected, setSelected] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);

  const briefs = React.useMemo(() => sortBriefs(data?.briefs), [data?.briefs]);
  const drafts = briefs.filter(isDraft);
  const withBrief = briefs.filter(hasSnapshot);
  const current = withBrief.find((b) => b.id === selected) ?? withBrief[0] ?? null;
  const confirmedWithoutBrief = briefs.find((b) => isConfirmed(b) && !hasSnapshot(b)) ?? null;

  const label = (id: string | undefined, n: number) => {
    const c = id ? index.get(id) : undefined;
    return `Consultation ${c?.number ?? n}${c?.date ? ` · ${shortDate(c.date)}` : ""}`;
  };

  const prepare = async (briefId: string) => {
    setBusy(true);
    try {
      await apiFetch(`/api/briefs/${briefId}/confirm`, { method: "POST", body: JSON.stringify({}), timeoutMs: 180_000 });
      await refreshAll();
      toast.success("Case brief prepared");
    } catch (err) {
      toast.error("Couldn't prepare the brief", { description: errorMessage(err) });
    } finally {
      setBusy(false);
    }
  };

  const writeAgain = async () => {
    if (!current) return;
    const ok = await confirm({
      title: "Write the summary again?",
      description: "A new summary is written from the consultation and comes back to you to confirm. The current brief stays visible until you confirm it, and the history keeps the earlier wording.",
      confirmLabel: "Write it again",
    });
    if (!ok) return;
    setBusy(true);
    try {
      await apiFetch(`/api/briefs/${current.id}/regenerate-summary`, { method: "POST", body: JSON.stringify({}), timeoutMs: 120_000 });
      await refreshAll();
      toast.success("A new summary is ready", { description: "Read it through and confirm it." });
    } catch (err) {
      toast.error("Couldn't write the summary again", { description: errorMessage(err) });
    } finally {
      setBusy(false);
    }
  };

  if (error && !data) {
    return (
      <Notice tone="danger" title="Couldn't load the case brief" action={<Button size="sm" variant="secondary" onClick={() => void refresh()}>Try again</Button>}>
        {error.message}
      </Notice>
    );
  }

  if (isLoading && !data) {
    return (
      <div className="space-y-4">
        <Card className="space-y-3 p-5">
          <Skeleton className="h-6 w-2/3" />
          <Skeleton className="h-4 w-1/3" />
        </Card>
        <Card className="space-y-3 p-5">
          <Skeleton className="h-4 w-full" />
          <Skeleton className="h-4 w-11/12" />
          <Skeleton className="h-4 w-4/5" />
        </Card>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <SectionActions>
        <Button variant="secondary" onClick={() => setSection("facts")}>
          Review facts
        </Button>
        {current && can.verify && canChange && drafts.length === 0 && (
          <Button variant="secondary" onClick={() => void writeAgain()} loading={busy}>
            <RefreshCw /> Write summary again
          </Button>
        )}
        <Button variant="primary" onClick={() => setSection("drafting")}>
          Draft a document
        </Button>
      </SectionActions>

      <ClosedNotice />

      {drafts.map((b) => (
        <SummaryGate key={b.id} brief={b} onConfirmed={() => setSelected(b.id)} />
      ))}

      {confirmedWithoutBrief && !drafts.length && !current && (
        <Notice
          tone="warning"
          title="The case brief hasn't been prepared yet"
          action={
            can.verify && canChange ? (
              <Button size="sm" variant="secondary" loading={busy} onClick={() => void prepare(confirmedWithoutBrief.id)}>
                Prepare the brief
              </Button>
            ) : undefined
          }
        >
          The summary is confirmed, but the brief that builds on it is missing.
        </Notice>
      )}

      {current ? (
        <>
          {withBrief.length > 1 && (
            <div className="flex items-center gap-2">
              <span className="text-sm text-fg-subtle">Showing the brief from</span>
              <Select
                size="sm"
                className="w-[230px]"
                aria-label="Consultation"
                value={current.id}
                onValueChange={setSelected}
                options={withBrief.map((b, i) => ({ value: b.id, label: label(b.consultation_id, withBrief.length - i) }))}
              />
            </div>
          )}
          {isDraft(current) && drafts.some((d) => d.id === current.id) && (
            <Notice tone="neutral">This is the brief from the earlier confirmed summary. It updates when you confirm the new one.</Notice>
          )}
          <BriefView key={current.id} brief={current} canEdit={can.verify && canChange} />
        </>
      ) : (
        drafts.length === 0 &&
        !confirmedWithoutBrief && (
          <Card>
            <EmptyState
              icon={<BookOpen />}
              title="No case brief yet"
              description="Record a consultation. The brief is built from its confirmed summary."
              action={
                canChange ? (
                  <Button variant="primary" onClick={() => setSection("consultations", { start: "1" })}>
                    <Mic /> Record a consultation
                  </Button>
                ) : undefined
              }
            />
          </Card>
        )
      )}
    </div>
  );
}
