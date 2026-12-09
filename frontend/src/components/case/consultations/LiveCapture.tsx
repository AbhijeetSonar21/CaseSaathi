"use client";

import * as React from "react";
import {
  AlertTriangle,
  ChevronsDown,
  CircleStop,
  EyeOff,
  HardDriveDownload,
  Loader2,
  Mic,
  MicOff,
  Pause,
  PlayCircle,
  Play,
  RotateCw,
  Wifi,
  WifiOff,
} from "lucide-react";
import { useAuth } from "@/context/AuthContext";
import { languageName, languageTag } from "@/lib/languages";
import { cn } from "@/lib/utils";
import { Button, Card, Notice, Progress, Switch, Tooltip, toast, useConfirm } from "@/components/ui";
import { LevelMeter } from "@/components/voice";
import { AiLabel } from "@/components/common/AiLabel";
import { MIC_HELP } from "./audio";
import { getEngine, useCapture, type CaptureSnapshot } from "./capture";
import { clock, hasIndicScript, languageFromLabel, MODE_LABEL, type SegmentItem } from "./meta";
import { isOffRecordMarker } from "./transcript";

/* -------------------------------------------------------------------------- */
/* Status                                                                      */
/* -------------------------------------------------------------------------- */

function statusOf(s: CaptureSnapshot): { label: string; tone: "danger" | "warning" | "info" | "neutral"; live?: boolean } {
  switch (s.phase) {
    case "preparing":
      return { label: "Getting ready", tone: "neutral" };
    case "paused":
      return { label: "Paused", tone: "warning" };
    case "finishing":
      return { label: "Finishing", tone: "info" };
    case "processing":
      return { label: "Writing the summary", tone: "info" };
    case "needs_attention":
      return { label: "Needs your attention", tone: "warning" };
    case "failed":
      return { label: "Couldn't finish", tone: "danger" };
    default:
      if (s.kind === "file") return { label: "Transcribing the recording", tone: "info" };
      if (s.offRecord) return { label: "Off the record", tone: "warning" };
      if (s.simulating) return { label: "Sample consultation", tone: "info", live: true };
      if (s.mic === "unavailable") return { label: "Microphone off", tone: "warning" };
      return { label: s.sessionType === "dictation" ? "Dictating" : "Recording", tone: "danger", live: true };
  }
}

const pillTone = {
  danger: "border-danger-border bg-danger-soft text-danger",
  warning: "border-warning-border bg-warning-soft text-warning",
  info: "border-info-border bg-info-soft text-info",
  neutral: "border-border bg-surface-muted text-fg-muted",
} as const;

function StatusPill({ s }: { s: CaptureSnapshot }) {
  const st = statusOf(s);
  return (
    <span className={cn("inline-flex h-8 items-center gap-2 rounded-full border px-3 text-sm font-semibold", pillTone[st.tone])} role="status" aria-live="polite">
      {st.live ? (
        <span className="relative flex size-2.5">
          <span className="absolute inline-flex size-full animate-ping rounded-full bg-current opacity-50" />
          <span className="relative inline-flex size-2.5 rounded-full bg-current" />
        </span>
      ) : s.offRecord ? (
        <EyeOff className="size-4" />
      ) : s.phase === "paused" ? (
        <Pause className="size-4" />
      ) : s.phase === "finishing" || s.phase === "processing" || s.kind === "file" ? (
        <Loader2 className="size-4 animate-spin" />
      ) : null}
      {st.label}
    </span>
  );
}

function ConnectionNote({ s }: { s: CaptureSnapshot }) {
  if (s.kind === "file" || s.phase === "processing" || s.phase === "finishing") return null;
  if (s.connection === "open") {
    return (
      <span className="inline-flex items-center gap-1.5 text-2xs text-fg-subtle">
        <Wifi className="size-3 text-success" aria-hidden /> Captions connected
      </span>
    );
  }
  if (s.connection === "connecting") return <span className="text-2xs text-fg-subtle">Connecting…</span>;
  const text =
    s.connection === "reconnecting"
      ? "Reconnecting. Audio is being kept on this computer."
      : s.connection === "slow_route"
        ? "Captions are slower: sending audio over a backup route."
        : "Live captions are offline. Audio is being sent in parts and kept on this computer.";
  return (
    <span className="inline-flex items-center gap-1.5 text-2xs text-warning">
      <WifiOff className="size-3" aria-hidden /> {text}
    </span>
  );
}

/* -------------------------------------------------------------------------- */
/* Captions                                                                    */
/* -------------------------------------------------------------------------- */

function Caption({ seg, sessionLang }: { seg: SegmentItem; sessionLang: string }) {
  if (isOffRecordMarker(seg)) {
    return (
      <li className="flex items-center gap-3 py-1 text-xs text-warning">
        <span className="h-px flex-1 border-t border-dashed border-warning/50" />
        <span className="inline-flex items-center gap-1.5 font-medium">
          <EyeOff className="size-3.5" /> Off the record from {clock(seg.start_time)}
        </span>
        <span className="h-px flex-1 border-t border-dashed border-warning/50" />
      </li>
    );
  }
  const text = (seg.edited_text || seg.original_text || "").trim();
  if (!text) return null;
  const english = (seg.translated_text || "").trim();
  const showEnglish = english && english !== text;
  const lang = hasIndicScript(text) ? languageTag(languageFromLabel(seg.language) === "en" ? sessionLang : languageFromLabel(seg.language)) : "en-IN";
  return (
    <li className="flex gap-3">
      <span className="tnum w-11 shrink-0 pt-1 text-xs text-fg-subtle">{clock(seg.start_time)}</span>
      <div className="min-w-0">
        <p className="text-xs font-medium text-fg-muted">{seg.speaker}</p>
        <p lang={lang} className="text-md leading-7 text-fg">
          {text}
        </p>
        {showEnglish && (
          <p lang="en-IN" className="mt-0.5 text-sm leading-relaxed text-fg-subtle">
            {english}
          </p>
        )}
      </div>
    </li>
  );
}

function Captions({ segments, sessionLang, active }: { segments: SegmentItem[]; sessionLang: string; active: boolean }) {
  const ref = React.useRef<HTMLDivElement>(null);
  const [stuck, setStuck] = React.useState(true);

  const onScroll = () => {
    const el = ref.current;
    if (!el) return;
    setStuck(el.scrollHeight - el.scrollTop - el.clientHeight < 40);
  };

  React.useEffect(() => {
    const el = ref.current;
    if (el && stuck) el.scrollTop = el.scrollHeight;
  }, [segments.length, stuck]);

  return (
    <div className="relative">
      <div ref={ref} onScroll={onScroll} className="scroll-thin max-h-[min(46vh,440px)] min-h-[180px] overflow-y-auto px-5 py-4" aria-live="polite" aria-label="Live captions">
        {segments.length === 0 ? (
          <div className="flex min-h-[148px] flex-col items-center justify-center text-center">
            <span className="mb-2 flex size-9 items-center justify-center rounded-full bg-surface-sunken text-fg-subtle">
              <Mic className="size-4" />
            </span>
            <p className="text-sm font-medium text-fg">{active ? "Listening" : "Nothing captured"}</p>
            <p className="mt-0.5 max-w-xs text-xs text-fg-subtle">
              {active ? "Captions appear here a few seconds after each person speaks." : "No speech was captured in this session."}
            </p>
          </div>
        ) : (
          <ol className="space-y-4">
            {segments.map((s) => (
              <Caption key={s.id} seg={s} sessionLang={sessionLang} />
            ))}
          </ol>
        )}
      </div>
      {!stuck && segments.length > 0 && (
        <button
          type="button"
          onClick={() => setStuck(true)}
          className="absolute bottom-3 left-1/2 inline-flex -translate-x-1/2 items-center gap-1.5 rounded-full border border-border bg-surface px-3 py-1 text-xs font-medium text-fg-muted shadow-md hover:text-fg"
        >
          <ChevronsDown className="size-3.5" /> Jump to latest
        </button>
      )}
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* The live panel                                                              */
/* -------------------------------------------------------------------------- */

export function LiveCapture({ onLeave }: { onLeave: () => void }) {
  const s = useCapture();
  const { systemStatus } = useAuth();
  const demo = !!systemStatus?.demo_mode;
  const confirm = useConfirm();
  const engine = getEngine();
  const [stopping, setStopping] = React.useState(false);

  const capturing = s.phase === "capturing" || s.phase === "paused";
  const working = s.phase === "finishing" || s.phase === "processing";
  const isMic = s.kind === "mic";

  const onFinish = async () => {
    if (!engine) return;
    const empty = s.segments.filter((x) => !isOffRecordMarker(x)).length === 0 && s.pending === 0;
    const audioAtRisk = empty && engine.hasRetainedAudio() && s.kind === "mic";
    const ok = await confirm(
      audioAtRisk
        ? {
            title: "Nothing could be turned into text",
            description:
              "The recording didn't come through as a transcript, so there is nothing to summarise. Save the audio to this computer first, so it isn't lost.",
            confirmLabel: "Save audio and end",
            tone: "danger",
          }
        : empty
          ? {
              title: "End without a summary?",
              description: "Nothing has been captured yet, so there is nothing to summarise. The session will end.",
              confirmLabel: "End session",
              tone: "danger",
            }
          : {
              title: "End the consultation?",
              description: "We'll write the summary from what was captured. You can review and edit it before it goes into the case file.",
              confirmLabel: "End and write summary",
            },
    );
    if (ok && audioAtRisk && engine.saveAudio()) toast.success("Audio saved to this computer");
    if (!ok) return;
    setStopping(true);
    void engine.finish().finally(() => setStopping(false));
  };

  const onFinishAnyway = async () => {
    const ok = await confirm({
      title: "Finish without these parts?",
      description: "Some of the audio could not be sent. If you finish now, that part will be missing from the transcript. Save the audio first if you may need it.",
      confirmLabel: "Finish anyway",
      tone: "danger",
    });
    if (ok) void engine?.finishAnyway();
  };

  const onSave = () => {
    if (engine?.saveAudio()) toast.success("Audio saved to this computer");
    else toast.error("There's no audio to save");
  };

  const dur = clock(s.seconds);
  const sessionLangName = languageName(s.language);

  return (
    <Card className="overflow-hidden">
      {/* ---------------- header ---------------- */}
      <div className={cn("border-b border-border px-5 py-4", s.offRecord ? "bg-warning-soft/60" : "bg-surface")}>
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-3">
          <div className="flex min-w-0 flex-wrap items-center gap-3">
            <StatusPill s={s} />
            {isMic && s.phase !== "needs_attention" && (
              <span className="tnum text-2xl font-semibold tracking-tight text-fg" aria-label={`Recorded so far ${dur}`}>
                {dur}
              </span>
            )}
            {isMic && s.mic === "on" && capturing && (
              <span className={cn("flex items-center gap-2 text-fg-subtle", s.phase === "paused" || s.offRecord ? "opacity-40" : "text-success")} aria-label="Microphone level">
                <LevelMeter level={s.level} bars={5} className="h-6" />
              </span>
            )}
          </div>

          {capturing && isMic && (
            <div className="flex flex-wrap items-center gap-2">
              <Tooltip content={s.phase === "paused" ? "Carry on recording" : "Stop recording for a moment"}>
                <Button variant="secondary" onClick={() => (s.phase === "paused" ? engine?.resume() : engine?.pause())} disabled={s.mic !== "on"}>
                  {s.phase === "paused" ? <Play /> : <Pause />}
                  {s.phase === "paused" ? "Resume" : "Pause"}
                </Button>
              </Tooltip>
              <Tooltip content="Nothing is captured while this is on. The gap is marked in the transcript.">
                <label
                  className={cn(
                    "inline-flex h-9 cursor-pointer items-center gap-2.5 rounded-md border px-3 text-base font-medium shadow-xs transition-colors",
                    s.offRecord ? "border-warning-border bg-warning-soft text-warning" : "border-border-strong/80 bg-surface text-fg hover:border-border-strong hover:bg-surface-muted",
                  )}
                >
                  <EyeOff className="size-4" aria-hidden />
                  Off the record
                  <Switch size="sm" checked={s.offRecord} onCheckedChange={(v) => engine?.setOffRecord(v)} aria-label="Off the record" disabled={s.mic !== "on"} />
                </label>
              </Tooltip>
              {demo && (
                <Button variant="secondary" onClick={() => !engine?.simulate() && toast.message("Captions are still connecting", { description: "Try again in a moment." })} disabled={s.simulating || s.connection !== "open"}>
                  <PlayCircle />
                  {s.simulating ? "Simulating…" : "Simulate a consultation"}
                </Button>
              )}
              <Button variant="primary" onClick={() => void onFinish()} loading={stopping}>
                <CircleStop />
                Finish and write summary
              </Button>
            </div>
          )}
        </div>

        <div className="mt-2.5 flex flex-wrap items-center gap-y-1 text-xs text-fg-subtle">
          {[
            <span key="mode">{s.sessionType ? MODE_LABEL[s.sessionType] : "Consultation"}</span>,
            <span key="lang">{sessionLangName}</span>,
            s.caseTitle ? (
              <span key="case" className="max-w-[16rem] truncate">
                {s.caseTitle}
              </span>
            ) : null,
            isMic ? <ConnectionNote key="conn" s={s} /> : null,
          ]
            .filter(Boolean)
            .map((node, i, all) => (
              <span key={i} className="inline-flex items-center">
                {node}
                {i < all.length - 1 && (
                  <span aria-hidden className="mx-2.5">
                    ·
                  </span>
                )}
              </span>
            ))}
        </div>

        {s.kind === "file" && s.progress && s.progress.total > 0 && (
          <div className="mt-4">
            <Progress value={(s.progress.done / s.progress.total) * 100} />
            <p className="mt-1.5 text-xs text-fg-subtle">
              Transcribing part {Math.min(s.progress.done + 1, s.progress.total)} of {s.progress.total}
            </p>
          </div>
        )}
      </div>

      {/* ---------------- notices ---------------- */}
      <div className="space-y-2.5 empty:hidden px-5 pt-4">
        {s.offRecord && (
          <Notice tone="warning" icon={<EyeOff />} title="Off the record: nothing is being captured">
            Anything said now will not be recorded or transcribed. Switch it off to carry on.
          </Notice>
        )}

        {isMic && s.mic === "unavailable" && s.micProblem && (
          <Notice
            tone="warning"
            icon={<MicOff />}
            title={MIC_HELP[s.micProblem].title}
            action={
              <Button variant="secondary" size="xs" onClick={() => void engine?.retryMicrophone()}>
                Try again
              </Button>
            }
          >
            {MIC_HELP[s.micProblem].body}
            {demo && " You can run the sample consultation instead."}
          </Notice>
        )}

        {s.alert && !s.offRecord && s.phase === "capturing" && (
          <Notice tone="warning" icon={<AlertTriangle />} title={`Audio check · ${clock(s.alert.at)}`} onDismiss={() => engine?.dismissAlert()}>
            {s.alert.message}
          </Notice>
        )}

        {s.phase === "needs_attention" && (
          <Notice
            tone="warning"
            title={s.failedParts > 1 ? `${s.failedParts} parts of the audio couldn't be sent` : "Part of the audio couldn't be sent"}
            action={
              <div className="flex flex-wrap items-center justify-end gap-2">
                <Button variant="secondary" size="xs" onClick={() => engine?.retryFailed()}>
                  <RotateCw /> Try again
                </Button>
                <Button variant="secondary" size="xs" onClick={onSave}>
                  <HardDriveDownload /> Save audio
                </Button>
                <Button variant="danger-ghost" size="xs" onClick={() => void onFinishAnyway()}>
                  Finish anyway
                </Button>
              </div>
            }
          >
            {s.kind === "file" ? "The rest of the recording was transcribed." : "Your audio is safe on this computer. Check the connection and try again."}
            {s.error ? ` ${s.error}` : ""}
          </Notice>
        )}

        {s.phase === "failed" && (
          <Notice
            tone="danger"
            title={s.kind === "file" && s.segments.length === 0 ? "We couldn't transcribe that file" : "We couldn't write the summary"}
            action={
              <div className="flex flex-wrap items-center justify-end gap-2">
                {s.kind !== "file" && (
                  <Button variant="secondary" size="xs" onClick={() => void engine?.retrySummary()}>
                    <RotateCw /> Try again
                  </Button>
                )}
                <Button variant="ghost" size="xs" onClick={onLeave}>
                  Leave it for now
                </Button>
              </div>
            }
          >
            {s.error || "Something went wrong."} {s.kind !== "file" && "The transcript is safe, and you can try again whenever you like."}
          </Notice>
        )}

        {working && (
          <div className="rounded-lg border border-info-border bg-info-soft/60 px-3.5 py-3">
            <div className="flex items-center gap-2.5 text-sm font-medium text-fg">
              <Loader2 className="size-4 animate-spin text-info" aria-hidden />
              {s.phase === "finishing" ? "Sending the last of the audio…" : "Writing the summary…"}
            </div>
            <p className="mt-1 text-xs text-fg-muted">This usually takes under a minute. You can switch to another part of the case; it will be waiting here.</p>
          </div>
        )}
      </div>

      {/* ---------------- captions ---------------- */}
      <Captions segments={s.segments} sessionLang={s.language} active={capturing || s.phase === "preparing"} />

      {/* ---------------- footer ---------------- */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border bg-surface-muted/60 px-5 py-2.5">
        <AiLabel />
        <span className="text-2xs text-fg-subtle">
          {isMic && s.pending > 0 ? `Sending audio… ${s.pending} ${s.pending === 1 ? "part" : "parts"} left` : isMic && s.segments.length > 0 ? "All audio delivered" : ""}
        </span>
      </div>
    </Card>
  );
}
