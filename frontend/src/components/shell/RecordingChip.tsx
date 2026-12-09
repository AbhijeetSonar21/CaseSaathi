"use client";

import * as React from "react";
import { useRouter } from "next/navigation";
import { Loader2 } from "lucide-react";
import { formatTimeMMSS } from "@/lib/api";
import { cn } from "@/lib/utils";
import { Tooltip } from "@/components/ui";
import { isBusyPhase, useCapture, type CaptureSnapshot } from "@/components/case/consultations/capture";

/** Plain label for the consultation recorder's current state. */
export function recordingLabel(s: CaptureSnapshot) {
  switch (s.phase) {
    case "preparing":
      return "Starting…";
    case "capturing":
      return s.offRecord ? "Off the record" : "Recording";
    case "paused":
      return "Paused";
    case "finishing":
      return "Finishing…";
    case "needs_attention":
      return "Needs attention";
    case "processing":
      return "Writing summary…";
    default:
      return "";
  }
}

/** Whether a consultation is being recorded or processed anywhere in the app (the recorder outlives page changes). */
export function useActiveRecording() {
  const snap = useCapture();
  return isBusyPhase(snap.phase) ? snap : null;
}

/**
 * Top-bar chip shown on every page while a consultation is being recorded, so the advocate can
 * move around the app and always find the way back to the live session.
 */
export function RecordingChip() {
  const snap = useActiveRecording();
  const router = useRouter();
  if (!snap || !snap.caseId) return null;
  const live = snap.phase === "capturing" && !snap.offRecord;
  const working = snap.phase === "finishing" || snap.phase === "processing" || snap.phase === "preparing";
  const attention = snap.phase === "needs_attention";
  return (
    <Tooltip content={`Open the consultation${snap.caseTitle ? ` · ${snap.caseTitle}` : ""}`}>
      <button
        type="button"
        onClick={() => router.push(`/cases/${snap.caseId}?tab=consultations${snap.consultationId ? `&session=${snap.consultationId}` : ""}`)}
        className={cn(
          "flex h-9 max-w-[280px] items-center gap-2 rounded-full border px-3 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
          attention
            ? "border-warning/40 bg-warning-soft text-warning hover:bg-warning-soft/80"
            : live
              ? "border-danger/30 bg-danger-soft text-danger hover:bg-danger-soft/80"
              : "border-border bg-surface-muted text-fg-muted hover:bg-surface-sunken",
        )}
        aria-live="polite"
      >
        {working ? (
          <Loader2 className="size-3.5 animate-spin" aria-hidden />
        ) : (
          <span className="relative flex size-2" aria-hidden>
            {live && <span className="absolute inline-flex size-full animate-ping rounded-full bg-danger opacity-60" />}
            <span className={cn("relative inline-flex size-2 rounded-full", live ? "bg-danger" : attention ? "bg-warning" : "bg-fg-subtle")} />
          </span>
        )}
        <span className="whitespace-nowrap">{recordingLabel(snap)}</span>
        {(snap.phase === "capturing" || snap.phase === "paused") && (
          <span className="tnum text-xs opacity-80">{formatTimeMMSS(snap.seconds)}</span>
        )}
        {snap.caseTitle && <span className="hidden min-w-0 truncate text-xs font-normal opacity-80 md:inline">· {snap.caseTitle}</span>}
      </button>
    </Tooltip>
  );
}
