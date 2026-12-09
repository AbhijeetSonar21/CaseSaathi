"use client";

import * as React from "react";
import { MessageSquareText } from "lucide-react";
import { Kbd } from "@/components/ui";
import { useAssistant } from "@/components/case/assistant/AssistantContext";

/**
 * The overview's way into the case assistant. It looks like a question box but is a doorway: typing and speaking
 * happen in the assistant's own question box (one place, one microphone), so nothing is entered twice.
 */
export function AskCase() {
  const assistant = useAssistant();
  return (
    <section aria-label="Ask about this case">
      <button
        type="button"
        onClick={() => assistant.open()}
        className="group flex h-12 w-full items-center gap-3 rounded-xl border border-border-strong/70 bg-surface px-4 text-left shadow-xs transition-[border-color,box-shadow] hover:border-primary-border hover:shadow-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
      >
        <MessageSquareText className="size-4 shrink-0 text-fg-subtle transition-colors group-hover:text-primary" aria-hidden />
        <span className="min-w-0 flex-1 truncate text-base text-fg-subtle">Ask about this case, in any language…</span>
        <span className="hidden items-center gap-1 text-fg-faint sm:flex" aria-hidden>
          <Kbd>⌘</Kbd>
          <Kbd>J</Kbd>
        </span>
      </button>
    </section>
  );
}
