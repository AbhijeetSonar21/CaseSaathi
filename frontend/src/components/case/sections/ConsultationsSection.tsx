"use client";

import * as React from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { Mic, Radio } from "lucide-react";
import { useApi } from "@/lib/data";
import { Button, LoadingBlock, Notice, toast } from "@/components/ui";
import { useCase } from "../CaseContext";
import { SectionActions } from "../SectionActions";
import { getCaptureSnapshot, isBusyPhase, releaseCapture, useCapture } from "../consultations/capture";
import { LiveCapture } from "../consultations/LiveCapture";
import type { ConsultationRow } from "../consultations/meta";
import { SessionView, type SessionTab } from "../consultations/SessionView";
import { SessionsList } from "../consultations/SessionsList";
import { StartConsultationDialog } from "../consultations/StartConsultationDialog";

/**
 * Consultations: record or dictate, watch it being captured, then review the summary and the
 * transcript. URL: ?tab=consultations[&session=<id>[&seg=<segment>][&view=summary|transcript]][&start=1]
 */
export default function ConsultationsSection() {
  const { caseId, data, api, can, isClosed, isTrashed, setSection, refresh } = useCase();
  const router = useRouter();
  const params = useSearchParams();
  const cap = useCapture();
  const [startOpen, setStartOpen] = React.useState(false);

  const sessionId = params.get("session");
  const seg = params.get("seg");
  const viewParam = params.get("view");
  const initialTab: SessionTab | null = viewParam === "transcript" || viewParam === "summary" ? viewParam : null;

  const { data: sessions, error, isLoading, mutate } = useApi<ConsultationRow[]>(api.consultations, {
    refreshInterval: (rows) => (rows?.some((r) => r.status === "processing") ? 4000 : 0),
  });

  const names = React.useMemo(() => {
    const m: Record<string, string> = {};
    for (const p of data?.participants ?? []) m[p.user_id] = p.full_name;
    return m;
  }, [data?.participants]);

  const canStart = !isClosed && !isTrashed;
  const capturingHere = cap.caseId === caseId && !!cap.consultationId && (isBusyPhase(cap.phase) || cap.phase === "failed");
  const capturingElsewhere = !!cap.caseId && cap.caseId !== caseId && isBusyPhase(cap.phase);
  const finishedHere = cap.caseId === caseId && !!cap.consultationId && cap.phase === "done";

  const openStart = React.useCallback(() => {
    const now = getCaptureSnapshot();
    if (isBusyPhase(now.phase)) {
      if (now.caseId !== caseId) {
        toast.error("A consultation is already being recorded", {
          description: `Finish it first${now.caseTitle ? ` (${now.caseTitle})` : ""}, then start another.`,
          action: now.caseId ? { label: "Go to it", onClick: () => router.push(`/cases/${now.caseId}?tab=consultations`) } : undefined,
        });
      }
      return;
    }
    setStartOpen(true);
  }, [caseId, router]);

  // ?start=1 (from the case header) opens the start flow, then the parameter is removed.
  React.useEffect(() => {
    if (params.get("start") !== "1") return;
    const q = new URLSearchParams(Array.from(params.entries()));
    q.delete("start");
    router.replace(`/cases/${caseId}?${q.toString()}`, { scroll: false });
    if (canStart) openStart();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [params]);

  const openSession = (id: string) => setSection("consultations", { session: id, seg: null, view: null, start: null });
  const closeSession = () => setSection("consultations", { session: null, seg: null, view: null, start: null });

  // When a capture ends: go straight to the summary, or say that nothing was captured.
  React.useEffect(() => {
    if (!finishedHere || !cap.consultationId) return;
    if (cap.nothingCaptured || !cap.summary) {
      toast.message("Nothing was captured in this session", { description: "It has been closed." });
      releaseCapture(cap.consultationId);
      void mutate();
      void refresh();
      return;
    }
    if (sessionId !== cap.consultationId) setSection("consultations", { session: cap.consultationId, seg: null, view: "summary", start: null });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [finishedHere, cap.consultationId, cap.nothingCaptured, cap.summary]);

  const actions = !capturingHere && canStart && (
    <SectionActions>
      <Button variant="secondary" onClick={openStart}>
        <Mic />
        Record consultation
      </Button>
    </SectionActions>
  );

  const dialog = (
    <StartConsultationDialog
      open={startOpen}
      onOpenChange={setStartOpen}
      onStarted={() => setSection("consultations", { session: null, seg: null, view: null, start: null })}
    />
  );

  if (capturingHere) {
    return (
      <>
        <LiveCapture onLeave={() => releaseCapture(cap.consultationId ?? undefined)} />
        {dialog}
      </>
    );
  }

  if (finishedHere && sessionId !== cap.consultationId && !cap.nothingCaptured && cap.summary) {
    return <LoadingBlock label="Opening the summary…" />;
  }

  if (sessionId) {
    return (
      <>
        {actions}
        <SessionView
          key={sessionId}
          consultationId={sessionId}
          names={names}
          initialTab={initialTab}
          highlightSeg={seg}
          onBack={closeSession}
          onStart={openStart}
        />
        {dialog}
      </>
    );
  }

  return (
    <div className="space-y-4">
      {actions}

      {capturingElsewhere && (
        <Notice
          tone="info"
          icon={<Radio />}
          title="A consultation is being recorded"
          action={
            <Button variant="secondary" size="xs" onClick={() => router.push(`/cases/${cap.caseId}?tab=consultations`)}>
              Go to it
            </Button>
          }
        >
          {cap.caseTitle ? `It's in ${cap.caseTitle}. ` : ""}Finish it before starting another.
        </Notice>
      )}

      {(isClosed || isTrashed) && (
        <Notice tone="neutral">
          {isTrashed
            ? "This case is in the Trash Bin. You can read its consultations but not add new ones."
            : "This case is closed. You can read its consultations but not add new ones."}
        </Notice>
      )}

      <SessionsList
        sessions={sessions}
        loading={isLoading}
        error={error}
        onRetry={() => void mutate()}
        briefs={data?.briefs ?? []}
        names={names}
        liveId={null}
        canStart={canStart}
        onOpen={openSession}
        onStart={openStart}
        canReview={can.verify}
      />
      {dialog}
    </div>
  );
}
