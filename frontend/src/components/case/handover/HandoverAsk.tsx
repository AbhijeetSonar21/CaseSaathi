"use client";

import * as React from "react";
import { MessageSquareText } from "lucide-react";
import { Button } from "@/components/ui";
import { useAssistant } from "../assistant/AssistantContext";
import { starterQuestions, type AssistantScope } from "../assistant/scope";

const HANDOVER_SCOPE: AssistantScope = { kind: "handover" };

/**
 * Questions about the handover now go to the same assistant as everything else, already narrowed to the handover
 * notes (change that in the question box). This is only the way in: a short line with a few good first questions.
 */
export function HandoverAsk() {
  const assistant = useAssistant();
  return (
    <section aria-label="Ask about this handover" className="rounded-xl border border-border bg-surface-muted/60 px-5 py-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <h3 className="text-md font-semibold text-fg">Questions about this handover?</h3>
          <p className="mt-0.5 text-sm text-fg-subtle">Ask in any language. Answers come from this case&apos;s records, with sources.</p>
        </div>
        <Button variant="secondary" onClick={() => assistant.open({ scope: HANDOVER_SCOPE })}>
          <MessageSquareText />
          Ask
        </Button>
      </div>
      <ul className="mt-3 flex flex-wrap gap-2">
        {starterQuestions(HANDOVER_SCOPE).map((q) => (
          <li key={q}>
            <button
              type="button"
              onClick={() => assistant.open({ question: q, scope: HANDOVER_SCOPE })}
              className="rounded-full border border-border bg-surface px-3 py-1.5 text-left text-xs text-fg-muted transition-colors hover:border-primary-border hover:bg-primary-soft hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              {q}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
