"use client";

import * as React from "react";
import { MessageSquareText, SquarePen, X } from "lucide-react";
import { useAuth } from "@/context/AuthContext";
import { Button, Tooltip, toast } from "@/components/ui";
import { useCase } from "../CaseContext";
import { TurnView } from "./AnswerView";
import { Composer } from "./Composer";
import { useCaseChat } from "./useCaseChat";

/**
 * Starting points that make sense on any matter. Each is answered from the case's own records,
 * so nothing here depends on one case's contents.
 */
const STARTERS = [
  "When is the next hearing, and what is it for?",
  "What did the court direct at the last hearing?",
  "What did the client tell us happened?",
  "Which documents are still missing?",
  "What tasks are pending or overdue?",
];

/**
 * "Ask about this case": the one place to put a question to the case file.
 * Docked beside the page on wide screens (the page makes room for it), floating over it on laptops,
 * full screen on phones. The conversation belongs to this case and survives closing the panel.
 */
export default function AssistantPanel() {
  const { caseId, data, closeAssistant, pendingQuestion, consumePendingQuestion, isClosed, isTrashed } = useCase();
  const { user } = useAuth();
  const chat = useCaseChat({ caseId, endpoint: `/api/cases/${caseId}/qa`, persistFor: user?.id ?? "me" });
  const scrollRef = React.useRef<HTMLDivElement | null>(null);
  const composerRef = React.useRef<HTMLTextAreaElement | null>(null);
  const turnRefs = React.useRef(new Map<string, HTMLDivElement>());
  const panelRef = React.useRef<HTMLElement | null>(null);

  const { turns, ask } = chat;

  // A question that arrived from a link, the command bar or a voice command.
  const consumed = React.useRef<string | null>(null);
  React.useEffect(() => {
    if (!pendingQuestion) {
      consumed.current = null;
      return;
    }
    if (consumed.current === pendingQuestion) return;
    consumed.current = pendingQuestion;
    const q = consumePendingQuestion();
    if (q) ask(q);
    // If the panel is torn down and set up again straight away (development double-mount), ask again.
    return () => {
      consumed.current = null;
    };
  }, [pendingQuestion, consumePendingQuestion, ask]);

  // Focus the question box on screens with a keyboard (a phone would pop its keyboard up uninvited).
  React.useEffect(() => {
    if (window.matchMedia("(min-width: 1024px)").matches) composerRef.current?.focus();
  }, []);

  // Keep the newest question in view; when its answer lands, bring the start of the answer into view.
  const last = turns[turns.length - 1];
  const lastId = last?.id;
  const lastStatus = last?.status;
  React.useEffect(() => {
    if (!lastId) return;
    const el = turnRefs.current.get(lastId);
    const box = scrollRef.current;
    if (!el || !box) return;
    if (lastStatus === "done") box.scrollTo({ top: Math.max(0, el.offsetTop - 12), behavior: "smooth" });
    else box.scrollTo({ top: box.scrollHeight, behavior: "smooth" });
  }, [lastId, lastStatus]);

  const newConversation = () => {
    const before = chat.reset();
    if (before.length) {
      toast("Conversation cleared", { action: { label: "Undo", onClick: () => chat.restore(before) } });
    }
    composerRef.current?.focus();
  };

  return (
    <aside
      ref={panelRef}
      role="complementary"
      aria-label="Ask about this case"
      onKeyDown={(e) => {
        if (e.key === "Escape" && !e.defaultPrevented && panelRef.current?.contains(e.target as Node)) closeAssistant();
      }}
      className="fixed inset-0 z-40 flex flex-col border-border bg-surface animate-in slide-in-from-right duration-300 lg:inset-y-0 lg:left-auto lg:right-0 lg:w-[420px] lg:border-l lg:shadow-lg min-[1440px]:w-[460px]"
    >
      {/* On wide screens the page narrows to make room for the panel instead of hiding behind it. */}
      <style>{`@media (min-width:1600px){html{padding-right:460px}}`}</style>

      <header className="flex shrink-0 items-center gap-3 border-b border-border px-4 py-3">
        <span className="flex size-8 shrink-0 items-center justify-center rounded-lg border border-border bg-surface-muted text-fg-muted">
          <MessageSquareText className="size-4" />
        </span>
        <div className="min-w-0 flex-1">
          <h2 className="truncate text-md font-semibold leading-5 text-fg">Ask about this case</h2>
          <p className="truncate text-2xs text-fg-subtle">
            {data ? `${data.case_number} · this case's records only` : "This case's records only"}
          </p>
        </div>
        <Tooltip content="New conversation">
          <Button variant="ghost" size="icon-sm" onClick={newConversation} disabled={turns.length === 0} aria-label="New conversation">
            <SquarePen />
          </Button>
        </Tooltip>
        <Tooltip content="Close" shortcut="Esc">
          <Button variant="ghost" size="icon-sm" onClick={closeAssistant} aria-label="Close">
            <X />
          </Button>
        </Tooltip>
      </header>

      <div ref={scrollRef} className="scroll-thin relative min-h-0 flex-1 overflow-y-auto px-4 py-5 sm:px-5">
        {turns.length === 0 ? (
          <div className="mx-auto max-w-[380px] pt-4">
            <div className="text-center">
              <span className="mx-auto flex size-11 items-center justify-center rounded-xl border border-border bg-surface-muted text-fg-subtle shadow-xs">
                <MessageSquareText className="size-5" />
              </span>
              <h3 className="mt-3 text-md font-semibold text-fg">Ask anything about this case</h3>
              <p className="mt-1 text-sm leading-relaxed text-fg-subtle">
                Answers come only from this case&apos;s consultations, documents, verified facts and hearings, with the source beside every
                statement. Ask in English, Hindi, Marathi, Telugu or any language you work in.
              </p>
            </div>
            <ul className="mt-6 space-y-2" aria-label="Questions to start with">
              {STARTERS.map((s) => (
                <li key={s}>
                  <button
                    type="button"
                    onClick={() => ask(s)}
                    className="w-full rounded-lg border border-border bg-surface px-3.5 py-2.5 text-left text-sm text-fg-muted shadow-xs transition-colors hover:border-primary-border hover:bg-primary-soft hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  >
                    {s}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        ) : (
          <div className="space-y-7">
            {turns.map((t, i) => (
              <div
                key={t.id}
                ref={(el) => {
                  if (el) turnRefs.current.set(t.id, el);
                  else turnRefs.current.delete(t.id);
                }}
              >
                <TurnView
                  turn={t}
                  onAsk={ask}
                  onRetry={() => chat.retry(t.id)}
                  showFollowUps={i === turns.length - 1}
                  readOnly={isClosed || isTrashed}
                />
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="shrink-0 border-t border-border bg-surface-muted/50 px-4 pb-4 pt-3 sm:px-5">
        <Composer
          ref={composerRef}
          onSend={ask}
          loading={chat.loading}
          onStop={chat.stop}
          placeholder="Ask about this case, in any language…"
        />
        <p className="mt-2 text-center text-2xs text-fg-faint">Check important answers against the sources before you rely on them.</p>
      </div>
    </aside>
  );
}
