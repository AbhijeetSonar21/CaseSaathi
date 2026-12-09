"use client";

import * as React from "react";
import { ArrowLeft, FileText, Loader2, Mic, ScrollText } from "lucide-react";
import { apiFetch, ApiError, errorMessage } from "@/lib/api";
import { invalidate, useApi } from "@/lib/data";
import { languageName } from "@/lib/languages";
import { formatDateTime } from "@/lib/utils";
import {
  Button,
  EmptyState,
  Notice,
  Skeleton,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
  toast,
  useConfirm,
} from "@/components/ui";
import { useCase } from "../CaseContext";
import { AudioBar, type AudioHandle } from "./AudioBar";
import { releaseCapture, useCapture } from "./capture";
import {
  durationSeconds,
  formatDuration,
  MODE_DETAIL,
  MODE_LABEL,
  pickBrief,
  sessionStatus,
  type ConsultationDetail,
} from "./meta";
import { StatusBadge } from "./SessionsList";
import { SummaryReview } from "./SummaryReview";
import { TranscriptDocument } from "./TranscriptDocument";
import { isOffRecordMarker } from "./transcript";

export type SessionTab = "summary" | "transcript";

export function SessionView({
  consultationId,
  names,
  initialTab,
  highlightSeg,
  onBack,
  onStart,
}: {
  consultationId: string;
  names: Record<string, string>;
  initialTab?: SessionTab | null;
  highlightSeg?: string | null;
  onBack: () => void;
  onStart: () => void;
}) {
  const { caseId, data: caseData, api, can, isClosed, isTrashed } = useCase();
  const confirm = useConfirm();
  const cap = useCapture();
  const audioRef = React.useRef<AudioHandle>(null);
  const [busy, setBusy] = React.useState<null | "stop" | "retry" | "cancel">(null);
  const [summaryDirty, setSummaryDirty] = React.useState(false);

  const path = `/api/consultations/${consultationId}`;
  const { data: c, error, isLoading, mutate } = useApi<ConsultationDetail>(path, {
    refreshInterval: (d) => (d?.status === "processing" ? 3000 : 0),
  });

  const reload = React.useCallback(async () => {
    await mutate();
    await invalidate(api.consultations, api.detail);
  }, [mutate, api.consultations, api.detail]);

  // A capture that has just finished hands over to this page: reload from the server, then let go of it.
  React.useEffect(() => {
    if (cap.consultationId !== consultationId || cap.phase !== "done") return;
    let alive = true;
    void reload().finally(() => {
      if (alive) releaseCapture(consultationId);
    });
    return () => {
      alive = false;
    };
  }, [cap.phase, cap.consultationId, consultationId, reload]);

  const brief = pickBrief(c?.briefs);
  const hasWords = !!c?.segments.some((s) => !isOffRecordMarker(s) && (s.edited_text || s.translated_text || s.original_text || "").trim());
  const [tab, setTab] = React.useState<SessionTab>(initialTab || (highlightSeg ? "transcript" : "summary"));
  React.useEffect(() => {
    if (highlightSeg) setTab("transcript");
  }, [highlightSeg]);
  // Without a summary there is only the transcript to show.
  const activeTab: SessionTab = brief ? tab : "transcript";

  const goBack = async () => {
    if (summaryDirty) {
      const ok = await confirm({
        title: "Leave without saving?",
        description: "You have changes to the summary that are not saved.",
        confirmLabel: "Leave",
        tone: "danger",
      });
      if (!ok) return;
    }
    onBack();
  };

  /* ---- actions on a session that is not being recorded here ---- */
  const run = async (kind: "stop" | "retry" | "cancel", action: () => Promise<unknown>, done: (res: unknown) => string) => {
    setBusy(kind);
    try {
      const res = await action();
      const stillWriting = (res as { processing_status?: string } | undefined)?.processing_status === "processing";
      if (stillWriting) toast.message("Writing the summary…", { description: "It will appear here shortly." });
      else toast.success(done(res));
      await reload();
    } catch (err) {
      if (err instanceof ApiError && err.status === 400 && kind === "stop") {
        toast.message("Nothing was captured in this session", { description: "It has been closed." });
        await reload();
      } else {
        toast.error(kind === "cancel" ? "Couldn't close this session" : "Couldn't write the summary", {
          description: errorMessage(err),
          action: kind === "cancel" ? undefined : { label: "Try again", onClick: () => void run(kind, action, done) },
        });
      }
    } finally {
      setBusy(null);
    }
  };

  const finishNow = async () => {
    const ok = await confirm({
      title: "End this consultation?",
      description: "We'll write the summary from what was captured. You can review and edit it before it goes into the case file.",
      confirmLabel: "End and write summary",
    });
    if (!ok) return;
    await run(
      "stop",
      () => apiFetch(`${path}/stop`, { method: "POST", timeoutMs: 170_000 }),
      () => "Summary ready for your review",
    );
  };
  const retryNow = () => run("retry", () => apiFetch(`${path}/retry`, { method: "POST", timeoutMs: 170_000 }), () => "Summary ready for your review");
  const closeNow = async () => {
    const ok = await confirm({
      title: "Close this session?",
      description: "Nothing was captured in it, so there is nothing to keep.",
      confirmLabel: "Close session",
    });
    if (!ok) return;
    await run("cancel", () => apiFetch(`${path}/cancel`, { method: "POST", body: JSON.stringify({ reason: "Closed without capturing anything." }) }), () => "Session closed");
  };

  /* ---- loading and errors ---- */
  const back = (
    <Button variant="ghost" size="sm" onClick={() => void goBack()} className="-ml-2 mb-3">
      <ArrowLeft />
      All consultations
    </Button>
  );

  if (error && !c) {
    return (
      <div>
        {back}
        <Notice
          tone={error.status === 404 ? "warning" : "danger"}
          title={error.status === 404 ? "This session couldn't be found" : "Couldn't open this session"}
          action={
            error.status === 404 ? undefined : (
              <Button variant="secondary" size="xs" onClick={() => void mutate()}>
                Try again
              </Button>
            )
          }
        >
          {error.status === 404 ? "It may have been removed, or it belongs to another case." : error.message}
        </Notice>
      </div>
    );
  }

  if (!c) {
    return (
      <div>
        {back}
        <div className="space-y-3" aria-busy={isLoading}>
          <Skeleton className="h-7 w-72" />
          <Skeleton className="h-4 w-96 max-w-full" />
          <Skeleton className="h-64 w-full rounded-xl" />
        </div>
      </div>
    );
  }

  const status = sessionStatus(c, brief, false);
  const who = c.advocate_name || names[c.advocate_id] || "Advocate";
  const dur = durationSeconds(c, c.segments);
  const readOnly = isClosed || isTrashed;
  const caseLanguage = caseData?.language || "en";
  const canCorrect = can.verify && !readOnly && c.status !== "processing" && c.status !== "recording";
  const canPlay = c.has_audio && c.can_play_audio;

  const meta = [
    MODE_LABEL[c.session_type] ?? c.session_type,
    c.consent_language ? `${c.session_type === "dictation" ? "Language" : "Client language"}: ${languageName(c.consent_language)}` : null,
    dur ? formatDuration(dur) : null,
    `Recorded by ${who}`,
  ].filter(Boolean);

  const showTabs = !!brief;

  return (
    <div>
      {back}

      <header className="mb-5 flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2.5">
            <h2 className="text-lg font-semibold text-fg">{formatDateTime(c.started_at)}</h2>
            <StatusBadge status={status} />
          </div>
          <p className="mt-1 text-sm text-fg-subtle">{meta.join(" · ")}</p>
        </div>
      </header>

      {/* ---- what needs attention ---- */}
      <div className="space-y-3 empty:hidden">
        {status.key === "declined" && (
          <Notice
            tone="neutral"
            title="The client chose not to be recorded"
            action={
              !readOnly && (
                <Button variant="secondary" size="sm" onClick={onStart}>
                  <Mic />
                  Dictate your own notes
                </Button>
              )
            }
          >
            Nothing was captured. You can still dictate your own notes about the meeting.
          </Notice>
        )}

        {status.key === "processing" && (
          <Notice tone="info" icon={<Loader2 className="animate-spin" />} title="Writing the summary…">
            Usually under a minute. You can leave this page.
          </Notice>
        )}

        {status.key === "failed" && (
          <Notice
            tone="danger"
            title="The summary couldn't be written"
            action={
              !readOnly && (
                <Button variant="secondary" size="sm" onClick={() => void retryNow()} loading={busy === "retry"}>
                  Try again
                </Button>
              )
            }
          >
            {c.processing_error || "The transcript is safe. Try again in a moment."}
          </Notice>
        )}

        {status.key === "left_open" && (
          <Notice
            tone="warning"
            title="This session wasn't ended"
            action={
              !readOnly &&
              (hasWords ? (
                <Button variant="secondary" size="sm" onClick={() => void finishNow()} loading={busy === "stop"}>
                  End and write summary
                </Button>
              ) : (
                <Button variant="secondary" size="sm" onClick={() => void closeNow()} loading={busy === "cancel"}>
                  Close session
                </Button>
              ))
            }
          >
            {hasWords
              ? "The conversation was captured, but the summary hasn't been written. End the session to write it."
              : "Nothing was captured, so there's nothing to keep."}
          </Notice>
        )}

        {status.key === "cancelled" && (
          <Notice tone="neutral" title="Nothing was captured in this session">
            {c.processing_error || "It ended without any speech, so no summary was written."}
          </Notice>
        )}

        {status.key === "transcript_only" && hasWords && (
          <Notice tone="neutral" title="No summary for this session">
            The transcript is below. A summary was not written for it.
          </Notice>
        )}

        {readOnly && (
          <Notice tone="neutral">{isTrashed ? "This case is in the Trash Bin, so its consultations are read-only." : "This case is closed, so its consultations are read-only."}</Notice>
        )}
      </div>

      {/* ---- the record ---- */}
      <div className="mt-5">
        {showTabs ? (
          <Tabs value={activeTab} onValueChange={(v) => setTab(v as SessionTab)}>
            <TabsList className="mb-5">
              <TabsTrigger value="summary" icon={<FileText />}>
                Summary
              </TabsTrigger>
              <TabsTrigger value="transcript" icon={<ScrollText />}>
                Transcript
              </TabsTrigger>
            </TabsList>
            <TabsContent value="summary" forceMount className="data-[state=inactive]:hidden">
              <SummaryReview
                caseId={caseId}
                brief={brief!}
                language={caseLanguage}
                canConfirm={can.verify}
                readOnly={readOnly}
                onChanged={reload}
                onDirtyChange={setSummaryDirty}
              />
            </TabsContent>
            <TabsContent value="transcript" forceMount className="data-[state=inactive]:hidden">
              <TranscriptPanel
                caseId={caseId}
                c={c}
                audioRef={audioRef}
                canPlay={canPlay}
                who={who}
                canCorrect={canCorrect}
                highlightSeg={highlightSeg}
                caseNumber={caseData?.case_number}
                caseTitle={caseData?.title}
                onChanged={reload}
              />
            </TabsContent>
          </Tabs>
        ) : hasWords ? (
          <TranscriptPanel
            caseId={caseId}
            c={c}
            audioRef={audioRef}
            canPlay={canPlay}
            who={who}
            canCorrect={canCorrect}
            highlightSeg={highlightSeg}
            caseNumber={caseData?.case_number}
            caseTitle={caseData?.title}
            onChanged={reload}
          />
        ) : status.key === "processing" || status.key === "failed" || status.key === "left_open" || status.key === "declined" || status.key === "cancelled" ? null : (
          <EmptyState icon={<ScrollText />} title="Nothing to show yet" description={MODE_DETAIL[c.session_type]} />
        )}
      </div>
    </div>
  );
}

function TranscriptPanel({
  caseId,
  c,
  audioRef,
  canPlay,
  who,
  canCorrect,
  highlightSeg,
  caseNumber,
  caseTitle,
  onChanged,
}: {
  caseId: string;
  c: ConsultationDetail;
  audioRef: React.RefObject<AudioHandle>;
  canPlay: boolean;
  who: string;
  canCorrect: boolean;
  highlightSeg?: string | null;
  caseNumber?: string;
  caseTitle?: string;
  onChanged: () => Promise<unknown>;
}) {
  return (
    <div className="space-y-4">
      <AudioBar ref={audioRef} consultationId={c.id} hasAudio={c.has_audio} canPlay={canPlay} recordedBy={who} />
      <TranscriptDocument
        caseId={caseId}
        caseNumber={caseNumber}
        caseTitle={caseTitle}
        consultation={c}
        recordedBy={who}
        canCorrect={canCorrect}
        highlightSeg={highlightSeg}
        onSeek={canPlay ? (t) => audioRef.current?.seek(t) : undefined}
        onChanged={onChanged}
      />
    </div>
  );
}
