"use client";

import * as React from "react";
import { ArrowUp, Square } from "lucide-react";
import { Button, Tooltip } from "@/components/ui";
import { DictateButton } from "@/components/voice";
import { cn } from "@/lib/utils";

function appendText(current: string, addition: string) {
  const a = addition.trim();
  if (!current.trim()) return a;
  return /\s$/.test(current) ? current + a : `${current} ${a}`;
}

/**
 * Question box: type or speak (the question stays in the language it was spoken in), review, send.
 * Enter sends, Shift+Enter adds a line.
 */
export const Composer = React.forwardRef<
  HTMLTextAreaElement,
  {
    onSend: (text: string) => void;
    loading?: boolean;
    onStop?: () => void;
    placeholder?: string;
    disabled?: boolean;
    autoFocus?: boolean;
    className?: string;
    "aria-label"?: string;
  }
>(function Composer(
  { onSend, loading, onStop, placeholder = "Ask a question…", disabled, autoFocus, className, "aria-label": ariaLabel },
  ref,
) {
  const [value, setValue] = React.useState("");
  const inner = React.useRef<HTMLTextAreaElement | null>(null);
  React.useImperativeHandle(ref, () => inner.current as HTMLTextAreaElement);

  const resize = React.useCallback(() => {
    const el = inner.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 132)}px`;
  }, []);
  React.useLayoutEffect(resize, [value, resize]);

  const send = () => {
    const q = value.trim();
    if (!q || loading || disabled) return;
    onSend(q);
    setValue("");
  };

  const armed = value.trim().length > 0 && !loading && !disabled;

  return (
    <div
      className={cn(
        "rounded-xl border border-border-strong/80 bg-surface shadow-xs transition-[border-color,box-shadow]",
        "focus-within:border-primary focus-within:shadow-focus",
        className,
      )}
    >
      <textarea
        ref={inner}
        value={value}
        rows={1}
        autoFocus={autoFocus}
        disabled={disabled}
        maxLength={2000}
        aria-label={ariaLabel ?? placeholder}
        placeholder={placeholder}
        onChange={(e) => setValue(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            send();
          }
        }}
        className="scroll-thin block max-h-[132px] min-h-[44px] w-full resize-none rounded-xl bg-transparent px-3.5 pb-1 pt-3 text-base leading-relaxed text-fg outline-none placeholder:text-fg-faint disabled:cursor-not-allowed"
      />
      <div className="flex items-center gap-1 px-2 pb-2">
        <DictateButton
          variant="label"
          size="xs"
          label="Speak"
          contextHint="qa"
          output="spoken"
          tooltip="Speak your question in any language"
          disabled={disabled || loading}
          onText={(t) => {
            setValue((v) => appendText(v, t));
            window.setTimeout(() => inner.current?.focus(), 0);
          }}
        />
        <span className="ml-auto hidden pr-1 text-2xs text-fg-faint sm:inline">Enter to send · Shift+Enter for a new line</span>
        {loading ? (
          <Button variant="secondary" size="xs" onClick={onStop} aria-label="Stop waiting for the answer" className="ml-auto sm:ml-0">
            <Square className="fill-current" />
            Stop
          </Button>
        ) : (
          <Tooltip content="Send" shortcut="↵">
            <Button
              variant={armed ? "primary" : "ghost"}
              size="icon-xs"
              onClick={send}
              disabled={!armed}
              aria-label="Send question"
              className="ml-auto sm:ml-0"
            >
              <ArrowUp />
            </Button>
          </Tooltip>
        )}
      </div>
    </div>
  );
});
