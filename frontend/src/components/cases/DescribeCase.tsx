"use client";

import * as React from "react";
import { Loader2, Mic, Sparkles, Square, X } from "lucide-react";
import { AiLabel } from "@/components/common/AiLabel";
import { LevelMeter, useDictation } from "@/components/voice";
import { Button, Notice, Textarea, Tooltip } from "@/components/ui";
import { fillCaseFromSpeech, type FillResult } from "./voiceFill";

function mmss(s: number) {
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

export interface DescribeCaseProps {
  /** Start recording as soon as this mounts (`?new=voice`). */
  autoRecord?: boolean;
  /** Text spoken earlier (from a voice command), shown as what was heard. */
  initialText?: string;
  /** Number of details already filled in from a voice command. */
  initialFilled?: number;
  disabled?: boolean;
  onFilled: (result: FillResult, heard: string) => void;
}

/**
 * Voice-first case creation. Speak once, or type a description, and the form below is filled in.
 * Nothing is saved until the advocate reviews it and presses Create case.
 */
export function DescribeCase({ autoRecord, initialText = "", initialFilled = 0, disabled, onFilled }: DescribeCaseProps) {
  const [text, setText] = React.useState(initialText);
  const [filling, setFilling] = React.useState(false);
  const [outcome, setOutcome] = React.useState<{ filled: number; none: boolean } | null>(initialFilled ? { filled: initialFilled, none: false } : null);

  const run = React.useCallback(
    async (heard: string) => {
      if (!heard.trim()) return;
      setFilling(true);
      setOutcome(null);
      try {
        const result = await fillCaseFromSpeech(heard);
        if (result) {
          onFilled(result, heard);
          setOutcome({ filled: Object.keys(result.values).length, none: false });
        } else {
          setOutcome({ filled: 0, none: true });
        }
      } finally {
        setFilling(false);
      }
    },
    [onFilled],
  );

  const d = useDictation({
    contextHint: "case",
    output: "english",
    onText: (t) => {
      setText(t);
      void run(t);
    },
  });

  const started = React.useRef(false);
  React.useEffect(() => {
    if (autoRecord && !started.current) {
      started.current = true;
      void d.start();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [autoRecord]);

  React.useEffect(() => {
    if (!d.isRecording) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && void d.cancel();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [d]);

  const busy = d.busy || filling;

  return (
    <section aria-labelledby="describe-case-title" className="rounded-xl border border-border bg-surface-muted p-4">
      <div className="flex items-start gap-3">
        <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-navy-slate text-white [&_svg]:size-[18px]">
          <Mic />
        </span>
        <div className="min-w-0 flex-1">
          <h3 id="describe-case-title" className="text-sm font-semibold text-fg">
            Describe the case
          </h3>
          <p className="mt-0.5 text-sm text-fg-subtle">
            Say the case number, court, client and next date, in any language. The form fills itself.
          </p>
        </div>
      </div>

      <div className="mt-3 flex flex-wrap items-center gap-2">
        {d.isRecording ? (
          <>
            <button
              type="button"
              onClick={() => void d.stop()}
              className="inline-flex h-9 items-center gap-2.5 rounded-md bg-danger px-3 text-sm font-medium text-white shadow-xs transition-colors hover:bg-danger-hover"
              aria-label="Stop and fill the form"
            >
              <span className="relative flex size-2">
                <span className="absolute inline-flex size-full animate-ping rounded-full bg-white/70" />
                <span className="relative inline-flex size-2 rounded-full bg-white" />
              </span>
              Listening
              <LevelMeter level={d.level} />
              <span className="tnum text-xs opacity-90">{mmss(d.seconds)}</span>
              <Square className="size-3 fill-current" />
            </button>
            <Tooltip content="Discard" shortcut="Esc">
              <Button variant="ghost" size="icon-sm" onClick={() => void d.cancel()} aria-label="Discard recording">
                <X />
              </Button>
            </Tooltip>
            <span className="text-xs text-fg-subtle">Tap to stop when you&apos;re done.</span>
          </>
        ) : (
          <>
            <Button variant="soft" onClick={() => void d.start()} disabled={disabled || busy} aria-label="Speak the case details">
              {busy ? <Loader2 className="animate-spin" /> : <Mic />}
              {d.transcribing ? "Listening back…" : filling ? "Filling the form…" : outcome && !outcome.none ? "Speak again" : "Speak the details"}
            </Button>
            {text.trim() && !busy && (
              <Button variant="secondary" onClick={() => void run(text)} disabled={disabled}>
                <Sparkles /> Fill the form
              </Button>
            )}
          </>
        )}
      </div>

      <Textarea
        value={text}
        onChange={(e) => setText(e.target.value)}
        disabled={disabled || d.isRecording || busy}
        rows={2}
        aria-label="Case description"
        placeholder="…or type it here. For example: New case for Ramesh Patil, land dispute at Pune District Court, number RCS/2026/510, Hindi, next date 15 January."
        className="mt-3 min-h-[64px] bg-surface text-sm"
      />

      {outcome && !outcome.none && (
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
          <Notice tone="success" className="flex-1 py-2">
            Filled {outcome.filled} {outcome.filled === 1 ? "detail" : "details"} from what you said. Please review them below.
          </Notice>
          <AiLabel />
        </div>
      )}
      {outcome?.none && (
        <Notice tone="warning" className="mt-3 py-2">
          We couldn&apos;t pick out any case details. Try saying the case number, court and client name, or fill the form below.
        </Notice>
      )}
    </section>
  );
}
