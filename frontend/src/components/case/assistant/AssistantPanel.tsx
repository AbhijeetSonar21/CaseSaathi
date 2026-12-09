"use client";

import * as React from "react";
import { Maximize2, MessageSquareText, Minimize2, SquarePen, X } from "lucide-react";
import { cn } from "@/lib/utils";
import { Button, Tooltip, toast } from "@/components/ui";
import { useCase } from "../CaseContext";
import { useAssistant, type AssistantMode } from "./AssistantContext";
import { TurnView } from "./AnswerView";
import { Composer } from "./Composer";
import { ScopeChip } from "./ScopeChip";
import { CASE_SCOPE, starterQuestions, type AssistantScope } from "./scope";

const MODE_COPY: Record<AssistantMode, { next: string; tip: string }> = {
  dock: { next: "wide", tip: "Make it wider" },
  wide: { next: "focus", tip: "Full screen" },
  focus: { next: "dock", tip: "Back to the side panel" },
};

/** Width of the panel by mode. On a phone it is always the full screen. */
const WIDTH: Record<AssistantMode, string> = {
  dock: "w-full lg:w-[420px] min-[1440px]:w-[460px]",
  wide: "w-full lg:w-[min(720px,62vw)]",
  focus: "w-full",
};

function placeholderFor(scope: AssistantScope) {
  if (scope.kind === "document") return "Ask about this document, in any language…";
  if (scope.kind === "handover") return "Ask about this handover, in any language…";
  return "Ask about this case, in any language…";
}

function introFor(scope: AssistantScope) {
  if (scope.kind === "document") {
    return {
      title: "Ask this document",
      body: `Answers come only from ${scope.name}, with the page beside every statement. Ask in English, Hindi, Marathi, Telugu or any language you work in.`,
    };
  }
  if (scope.kind === "handover") {
    return {
      title: "Ask about the handover",
      body: "Answers come from this case's records and the handover notes, with the source beside every statement.",
    };
  }
  return {
    title: "Ask anything about this case",
    body: "Answers come only from this case's consultations, documents, verified facts and hearings, with the source beside every statement. Ask in English, Hindi, Marathi, Telugu or any language you work in.",
  };
}

/**
 * "Ask about this case": the one place to put a question to the case file, by typing or speaking.
 * Docked beside the page, wider for long answers, or full screen to focus; the choice is remembered. The conversation
 * belongs to this case, lives in the AssistantProvider and survives closing the panel.
 */
export default function AssistantPanel() {
  const { data, isClosed, isTrashed } = useCase();
  const { isOpen, mode, scope, setScope, close, cycleMode, setMode, chat, focusTick } = useAssistant();
  const scrollRef = React.useRef<HTMLDivElement | null>(null);
  const composerRef = React.useRef<HTMLTextAreaElement | null>(null);
  const turnRefs = React.useRef(new Map<string, HTMLDivElement>());
  const panelRef = React.useRef<HTMLElement | null>(null);
  const { turns } = chat;
  const focusMode = mode === "focus";

  // Put the cursor in the question box (not on a phone, where the keyboard would pop up uninvited).
  React.useEffect(() => {
    if (!isOpen) return;
    if (!window.matchMedia("(min-width: 1024px)").matches) return;
    const t = window.setTimeout(() => composerRef.current?.focus(), 60);
    return () => window.clearTimeout(t);
  }, [isOpen, focusTick]);

  // Keep the newest question in view; when its answer lands, bring the start of the answer into view.
  const last = turns[turns.length - 1];
  const lastId = last?.id;
  const lastStatus = last?.status;
  React.useEffect(() => {
    if (!lastId || !isOpen) return;
    const el = turnRefs.current.get(lastId);
    const box = scrollRef.current;
    if (!el || !box) return;
    if (lastStatus === "done") box.scrollTo({ top: Math.max(0, el.offsetTop - 12), behavior: "smooth" });
    else box.scrollTo({ top: box.scrollHeight, behavior: "smooth" });
  }, [lastId, lastStatus, isOpen, mode]);

  const newConversation = () => {
    const before = chat.reset();
    if (before.length) {
      toast("Conversation cleared", { action: { label: "Undo", onClick: () => chat.restore(before) } });
    }
    composerRef.current?.focus();
  };

  const starters = starterQuestions(scope);
  const intro = introFor(scope);
  const column = cn("mx-auto w-full", focusMode ? "max-w-[760px]" : "max-w-none");

  return (
    <aside
      ref={panelRef}
      role="complementary"
      aria-label="Ask about this case"
      aria-hidden={!isOpen}
      data-mode={mode}
      onKeyDown={(e) => {
        if (e.key !== "Escape" || e.defaultPrevented || !panelRef.current?.contains(e.target as Node)) return;
        // Escape steps down: full screen → side panel → closed.
        if (focusMode) setMode("dock");
        else close();
      }}
      className={cn(
        "fixed inset-y-0 right-0 z-40 flex flex-col border-border bg-surface shadow-lg",
        "transition-[transform,width,visibility] duration-300 ease-out motion-reduce:transition-none",
        focusMode ? "border-l-0 bg-canvas" : "lg:border-l",
        WIDTH[mode],
        isOpen ? "visible translate-x-0" : "invisible translate-x-full",
      )}
    >
      {/* On wide screens the page narrows to make room for the docked panel instead of hiding behind it. */}
      {isOpen && mode === "dock" && <style>{`@media (min-width:1600px){html{padding-right:460px}}`}</style>}

      <header className={cn("flex shrink-0 items-center gap-3 border-b border-border px-4 py-3", focusMode && "bg-surface")}>
        <span className="flex size-8 shrink-0 items-center justify-center rounded-lg border border-border bg-surface-muted text-fg-muted">
          <MessageSquareText className="size-4" />
        </span>
        <div className="min-w-0 flex-1">
          <h2 className="truncate text-md font-semibold leading-5 text-fg">Ask about this case</h2>
          <p className="truncate text-2xs text-fg-subtle">
            {data ? `${data.case_number} · ` : ""}
            {scope.kind === "document" ? scope.name : scope.kind === "handover" ? "handover notes" : "this case's records only"}
          </p>
        </div>
        <Tooltip content="New conversation">
          <Button variant="ghost" size="icon-sm" onClick={newConversation} disabled={turns.length === 0} aria-label="New conversation">
            <SquarePen />
          </Button>
        </Tooltip>
        <Tooltip content={MODE_COPY[mode].tip} shortcut="⌘⇧E">
          <Button
            variant="ghost"
            size="icon-sm"
            onClick={cycleMode}
            aria-label={MODE_COPY[mode].tip}
            className="hidden lg:inline-flex"
          >
            {focusMode ? <Minimize2 /> : <Maximize2 />}
          </Button>
        </Tooltip>
        <Tooltip content="Close" shortcut="Esc">
          <Button variant="ghost" size="icon-sm" onClick={close} aria-label="Close">
            <X />
          </Button>
        </Tooltip>
      </header>

      <div ref={scrollRef} className="scroll-thin relative min-h-0 flex-1 overflow-y-auto px-4 py-5 sm:px-6">
        <div className={column}>
          {turns.length === 0 ? (
            <div className={cn("mx-auto pt-4", focusMode ? "max-w-[520px] pt-10" : "max-w-[380px]")}>
              <div className="text-center">
                <span className="mx-auto flex size-11 items-center justify-center rounded-xl border border-border bg-surface-muted text-fg-subtle shadow-xs">
                  <MessageSquareText className="size-5" />
                </span>
                <h3 className="mt-3 text-md font-semibold text-fg">{intro.title}</h3>
                <p className="mt-1 text-sm leading-relaxed text-fg-subtle">{intro.body}</p>
              </div>
              <ul className="mt-6 space-y-2" aria-label="Questions to start with">
                {starters.map((s) => (
                  <li key={s}>
                    <button
                      type="button"
                      onClick={() => chat.ask(s, scope)}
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
                    onAsk={(q) => chat.ask(q, t.scope ?? CASE_SCOPE)}
                    onRetry={() => chat.retry(t.id)}
                    showFollowUps={i === turns.length - 1}
                    readOnly={isClosed || isTrashed}
                  />
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      <div className={cn("shrink-0 border-t border-border px-4 pb-4 pt-3 sm:px-6", focusMode ? "bg-surface" : "bg-surface-muted/50")}>
        <div className={column}>
          <Composer
            ref={composerRef}
            onSend={(q) => chat.ask(q, scope)}
            loading={chat.loading}
            onStop={chat.stop}
            placeholder={placeholderFor(scope)}
            toolbar={<ScopeChip scope={scope} onChange={setScope} />}
          />
          <p className="mt-2 text-center text-2xs text-fg-faint">Check important answers against the sources before you rely on them.</p>
        </div>
      </div>
    </aside>
  );
}
