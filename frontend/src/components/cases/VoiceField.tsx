"use client";

import * as React from "react";
import { DictateButton } from "@/components/voice";
import { Input, type InputProps } from "@/components/ui";
import type { DictationContext } from "@/lib/voice";

export interface VoiceFieldProps extends Omit<InputProps, "value" | "onChange" | "trailing"> {
  value: string;
  onValueChange: (v: string) => void;
  /** Called when the value came from the microphone (so the caller can record "dictated" as the edit source). */
  onDictated?: () => void;
  /** Turn dictated text into the stored value (strip full stops, keep digits only, …). */
  transform?: (spoken: string) => string;
  contextHint?: DictationContext;
  languageHint?: string;
  output?: "english" | "spoken";
  tooltip?: string;
}

/** A single-line field with a microphone: speak instead of typing. */
export const VoiceField = React.forwardRef<HTMLInputElement, VoiceFieldProps>(function VoiceField(
  { value, onValueChange, onDictated, transform, contextHint = "case", languageHint, output = "english", tooltip, disabled, ...props },
  ref,
) {
  return (
    <Input
      ref={ref}
      value={value}
      disabled={disabled}
      onChange={(e) => onValueChange(e.target.value)}
      trailing={
        <DictateButton
          size="xs"
          contextHint={contextHint}
          languageHint={languageHint}
          output={output}
          disabled={disabled}
          tooltip={tooltip ?? "Speak this"}
          onText={(t) => {
            onValueChange(transform ? transform(t) : t.trim());
            onDictated?.();
          }}
        />
      }
      {...props}
    />
  );
});
