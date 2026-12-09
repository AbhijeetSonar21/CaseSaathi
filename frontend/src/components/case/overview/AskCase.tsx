"use client";

import * as React from "react";
import { ArrowUp, MessageSquareText } from "lucide-react";
import { Button, Card, Input } from "@/components/ui";
import { DictateButton } from "@/components/voice";
import { useCase } from "@/components/case/CaseContext";

const EXAMPLES = ["What is the current status of the case?", "Which documents are still missing?", "What did the client say about the dates?"];

/** Type or say a question; the case assistant opens with it. */
export function AskCase() {
  const { openAssistant } = useCase();
  const [q, setQ] = React.useState("");
  const ask = (text: string) => {
    const t = text.trim();
    if (!t) return;
    setQ("");
    openAssistant(t);
  };
  return (
    <Card className="flex h-full flex-col p-5">
      <div className="flex items-center gap-2.5">
        <span className="flex size-8 items-center justify-center rounded-lg border border-border bg-surface-muted text-fg-muted">
          <MessageSquareText className="size-4" />
        </span>
        <div>
          <h3 className="text-md font-semibold text-fg">Ask about this case</h3>
          <p className="text-xs text-fg-subtle">Answers come from this case's records, with sources.</p>
        </div>
      </div>
      <form
        className="mt-4"
        onSubmit={(e) => {
          e.preventDefault();
          ask(q);
        }}
      >
        <Input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Ask, or say it in your language"
          aria-label="Ask about this case"
          className="[&_input]:pr-[4.5rem]"
          trailing={
            <span className="flex items-center gap-0.5">
              <DictateButton size="xs" contextHint="qa" tooltip="Say your question" onText={ask} />
              <Button type="submit" size="icon-xs" variant="primary" disabled={!q.trim()} aria-label="Ask">
                <ArrowUp />
              </Button>
            </span>
          }
        />
      </form>
      <ul className="mt-3 flex flex-wrap gap-1.5">
        {EXAMPLES.map((e) => (
          <li key={e}>
            <button
              type="button"
              onClick={() => ask(e)}
              className="rounded-full border border-border bg-surface-muted px-2.5 py-1 text-xs text-fg-muted transition-colors hover:border-primary-border hover:bg-primary-soft hover:text-primary"
            >
              {e}
            </button>
          </li>
        ))}
      </ul>
    </Card>
  );
}
