"use client";

import * as React from "react";
import { Loader2, Mic, Square, X } from "lucide-react";
import { useAuth } from "@/context/AuthContext";
import { cn } from "@/lib/utils";
import { silentWav, transcribeAudio, useRecorder, type DictationContext } from "@/lib/voice";
import { Button, Input, Textarea, Tooltip, toast, type InputProps, type TextareaProps } from "@/components/ui";

/* -------------------------------------------------------------------------- */
/* useDictation: record → transcribe → text                                   */
/* -------------------------------------------------------------------------- */

/**
 * Which transcript to insert:
 * - "spoken": exactly what was said, in the language it was said (long-form writing, notes, questions)
 * - "english": English rendering (short structured fields such as titles, names, commands)
 */
export type DictationOutput = "spoken" | "english";

const ENGLISH_CONTEXTS: DictationContext[] = ["task", "command", "case", "hearing"];

export function useDictation({
  onText,
  contextHint,
  languageHint,
  output,
}: {
  onText: (text: string) => void;
  contextHint?: DictationContext;
  languageHint?: string;
  output?: DictationOutput;
}) {
  const { systemStatus } = useAuth();
  const demo = !!systemStatus?.demo_mode;
  const [transcribing, setTranscribing] = React.useState(false);
  const prefer: DictationOutput = output ?? (contextHint && ENGLISH_CONTEXTS.includes(contextHint) ? "english" : "spoken");

  const send = React.useCallback(
    async (wav: Blob) => {
      setTranscribing(true);
      try {
        const res = await transcribeAudio(wav, { contextHint, languageHint });
        const text = (prefer === "spoken" ? res.original_text || res.text : res.translated_text || res.text || res.original_text)?.trim();
        if (text) onText(text);
        else toast.warning("We didn't catch that", { description: res.warning || "Try speaking a little closer to the microphone." });
      } catch (err) {
        toast.error("Couldn't transcribe", { description: err instanceof Error ? err.message : undefined });
      } finally {
        setTranscribing(false);
      }
    },
    [contextHint, languageHint, onText, prefer],
  );

  const recorder = useRecorder({
    onComplete: (wav) => send(wav),
    onUnavailable: async () => {
      if (demo) {
        await send(silentWav());
      } else {
        toast.error("Microphone unavailable", { description: "Allow microphone access in your browser to dictate." });
      }
    },
    onTooShort: () => {
      if (demo) void send(silentWav());
      else toast.message("Recording too short", { description: "Hold on for at least a second while you speak." });
    },
  });

  return { ...recorder, transcribing, busy: transcribing || recorder.isBusy };
}

/* -------------------------------------------------------------------------- */
/* Level meter                                                                 */
/* -------------------------------------------------------------------------- */

export function LevelMeter({ level, className, bars = 4 }: { level: number; className?: string; bars?: number }) {
  return (
    <span className={cn("flex h-3.5 items-center gap-[2px]", className)} aria-hidden>
      {Array.from({ length: bars }).map((_, i) => {
        const weight = [0.55, 1, 0.8, 0.45, 0.7][i % 5];
        const h = Math.max(0.18, Math.min(1, level * 1.6 * weight + 0.12));
        return <span key={i} className="w-[2.5px] rounded-full bg-current transition-[height] duration-75" style={{ height: `${h * 100}%` }} />;
      })}
    </span>
  );
}

function mmss(s: number) {
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

/* -------------------------------------------------------------------------- */
/* DictateButton                                                               */
/* -------------------------------------------------------------------------- */

interface DictateButtonProps {
  onText: (text: string) => void;
  contextHint?: DictationContext;
  languageHint?: string;
  output?: DictationOutput;
  /** "icon" = square mic button; "label" = mic + text */
  variant?: "icon" | "label";
  label?: string;
  size?: "xs" | "sm" | "md";
  disabled?: boolean;
  className?: string;
  tooltip?: string;
}

export function DictateButton({
  onText,
  contextHint,
  languageHint,
  variant = "icon",
  label = "Dictate",
  size = "sm",
  disabled,
  className,
  tooltip = "Dictate",
  output,
}: DictateButtonProps) {
  const d = useDictation({ onText, contextHint, languageHint, output });

  React.useEffect(() => {
    if (!d.isRecording) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") void d.cancel();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [d]);

  if (d.isRecording) {
    return (
      <span className={cn("inline-flex items-center gap-1", className)}>
        <button
          type="button"
          onClick={() => void d.stop()}
          className={cn(
            "inline-flex items-center gap-2 rounded-md bg-danger px-2.5 font-medium text-white shadow-xs transition-colors hover:bg-danger-hover",
            size === "xs" ? "h-7 text-xs" : size === "sm" ? "h-8 text-sm" : "h-9 text-base",
          )}
          aria-label="Stop and transcribe"
        >
          <span className="relative flex size-2">
            <span className="absolute inline-flex size-full animate-ping rounded-full bg-white/70" />
            <span className="relative inline-flex size-2 rounded-full bg-white" />
          </span>
          <LevelMeter level={d.level} />
          <span className="tnum text-xs">{mmss(d.seconds)}</span>
          <Square className="size-3 fill-current" />
        </button>
        <Tooltip content="Discard" shortcut="Esc">
          <Button type="button" variant="ghost" size={size === "md" ? "icon-sm" : "icon-xs"} onClick={() => void d.cancel()} aria-label="Discard recording">
            <X />
          </Button>
        </Tooltip>
      </span>
    );
  }

  const busy = d.busy;
  const btnSize = variant === "icon" ? (size === "xs" ? "icon-xs" : size === "sm" ? "icon-sm" : "icon") : size;
  const button = (
    <Button
      type="button"
      variant={variant === "icon" ? "ghost" : "soft"}
      size={btnSize}
      onClick={() => void d.start()}
      disabled={disabled || busy}
      className={cn(variant === "icon" && "text-fg-subtle hover:text-primary", className)}
      aria-label={busy ? "Transcribing" : tooltip}
    >
      {busy ? <Loader2 className="animate-spin" /> : <Mic />}
      {variant === "label" && <span>{busy ? "Transcribing…" : label}</span>}
    </Button>
  );
  return variant === "icon" && !busy ? <Tooltip content={tooltip}>{button}</Tooltip> : button;
}

/* -------------------------------------------------------------------------- */
/* VoiceInput / VoiceTextarea: fields with a built-in mic                      */
/* -------------------------------------------------------------------------- */

function appendText(current: string, addition: string) {
  const a = addition.trim();
  if (!current.trim()) return a;
  return /[\s\n]$/.test(current) ? current + a : `${current} ${a}`;
}

export interface VoiceInputProps extends Omit<InputProps, "onChange" | "value" | "trailing"> {
  value: string;
  onValueChange: (v: string) => void;
  contextHint?: DictationContext;
  languageHint?: string;
  output?: DictationOutput;
  /** replace = dictation replaces the value; append = adds to it */
  dictationMode?: "replace" | "append";
}

export const VoiceInput = React.forwardRef<HTMLInputElement, VoiceInputProps>(
  ({ value, onValueChange, contextHint, languageHint, output, dictationMode = "replace", ...props }, ref) => (
    <Input
      ref={ref}
      value={value}
      onChange={(e) => onValueChange(e.target.value)}
      trailing={
        <DictateButton
          size="xs"
          contextHint={contextHint}
          languageHint={languageHint}
          output={output}
          disabled={props.disabled}
          onText={(t) => onValueChange(dictationMode === "append" ? appendText(value, t) : t)}
        />
      }
      {...props}
    />
  ),
);
VoiceInput.displayName = "VoiceInput";

export interface VoiceTextareaProps extends Omit<TextareaProps, "onChange" | "value"> {
  value: string;
  onValueChange: (v: string) => void;
  contextHint?: DictationContext;
  languageHint?: string;
  dictationMode?: "replace" | "append";
  output?: DictationOutput;
  /** Extra controls rendered in the bottom toolbar, left of the mic. */
  toolbar?: React.ReactNode;
  dictateLabel?: string;
}

export const VoiceTextarea = React.forwardRef<HTMLTextAreaElement, VoiceTextareaProps>(
  (
    { value, onValueChange, contextHint, languageHint, output, dictationMode = "append", toolbar, dictateLabel = "Dictate", className, ...props },
    ref,
  ) => (
    <div className="group/vt relative rounded-md">
      <Textarea
        ref={ref}
        value={value}
        onChange={(e) => onValueChange(e.target.value)}
        className={cn("pb-11", className)}
        {...props}
      />
      <div className="pointer-events-none absolute inset-x-1.5 bottom-1.5 flex items-center justify-end gap-1">
        <div className="pointer-events-auto flex items-center gap-1">
          {toolbar}
          <DictateButton
            variant="label"
            size="xs"
            label={dictateLabel}
            contextHint={contextHint}
            languageHint={languageHint}
            output={output}
            disabled={props.disabled}
            onText={(t) => onValueChange(dictationMode === "append" ? appendText(value, t) : t)}
          />
        </div>
      </div>
    </div>
  ),
);
VoiceTextarea.displayName = "VoiceTextarea";
