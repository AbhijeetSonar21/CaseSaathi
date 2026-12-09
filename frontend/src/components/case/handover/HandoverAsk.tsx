"use client";

import * as React from "react";
import { MessageSquareText } from "lucide-react";
import { Card, CardHeader } from "@/components/ui";
import { Composer } from "../assistant/Composer";
import { TurnView } from "../assistant/AnswerView";
import { useCaseChat } from "../assistant/useCaseChat";
import { useCase } from "../CaseContext";

const STARTERS = [
  "What do I need to do before the next hearing?",
  "Which documents are still missing?",
  "What did the senior advocate ask me to do?",
];

/** Questions about the handover, answered from this case's records with the same sources as the main assistant. */
export function HandoverAsk() {
  const { caseId, isClosed, isTrashed } = useCase();
  const chat = useCaseChat({ caseId, endpoint: `/api/cases/${caseId}/handovers/qa` });
  const { turns, ask } = chat;

  return (
    <Card>
      <CardHeader
        icon={<MessageSquareText />}
        title="Ask about this handover"
        description="Answered from this case's records, with sources."
      />
      <div className="space-y-5 px-5 py-4">
        {turns.length === 0 ? (
          <div className="flex flex-wrap gap-2">
            {STARTERS.map((s) => (
              <button
                key={s}
                type="button"
                onClick={() => ask(s)}
                className="rounded-full border border-border bg-surface px-3 py-1.5 text-left text-xs text-fg-muted transition-colors hover:border-primary-border hover:bg-primary-soft hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              >
                {s}
              </button>
            ))}
          </div>
        ) : (
          <div className="space-y-6">
            {turns.map((t, i) => (
              <TurnView
                key={t.id}
                turn={t}
                onAsk={ask}
                onRetry={() => chat.retry(t.id)}
                showFollowUps={i === turns.length - 1}
                readOnly={isClosed || isTrashed}
              />
            ))}
          </div>
        )}
        <Composer
          onSend={ask}
          loading={chat.loading}
          onStop={chat.stop}
          placeholder="Ask about this handover, in any language…"
          aria-label="Ask about this handover"
        />
      </div>
    </Card>
  );
}
