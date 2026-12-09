"use client";

import * as React from "react";
import { useSearchParams } from "next/navigation";
import { useAuth } from "@/context/AuthContext";
import { ASK_EVENT, CASE_SCOPE, type AskEventDetail, type AssistantScope } from "./scope";
import { useCaseChat } from "./useCaseChat";

/** Side panel next to the page, a wider panel, or the whole screen for long answers. */
export type AssistantMode = "dock" | "wide" | "focus";

const MODE_KEY = "casesaathi_assistant_mode_v1";
const MODES: AssistantMode[] = ["dock", "wide", "focus"];

function readMode(): AssistantMode {
  if (typeof window === "undefined") return "dock";
  try {
    const v = window.localStorage.getItem(MODE_KEY);
    return MODES.includes(v as AssistantMode) ? (v as AssistantMode) : "dock";
  } catch {
    return "dock";
  }
}

export interface OpenAssistantOptions {
  /** Asked straight away. Without a scope it is a whole-case question. */
  question?: string;
  /** What to ask about. Without a question this only changes what the next question is about. */
  scope?: AssistantScope;
}

interface AssistantValue {
  isOpen: boolean;
  mode: AssistantMode;
  setMode: (m: AssistantMode) => void;
  /** dock → wide → focus → dock */
  cycleMode: () => void;
  scope: AssistantScope;
  setScope: (s: AssistantScope) => void;
  /** Open the assistant, optionally asking a question and/or choosing what it is about. */
  open: (opts?: OpenAssistantOptions) => void;
  close: () => void;
  toggle: () => void;
  /** The one conversation of this case (all scopes). */
  chat: ReturnType<typeof useCaseChat>;
  /** Changes whenever the composer should take focus (opening, new scope). */
  focusTick: number;
}

const AssistantContext = React.createContext<AssistantValue | null>(null);

/**
 * The case assistant: one conversation, one panel, one way in. Any screen of the case can open it:
 *
 *   const assistant = useAssistant();
 *   assistant.open({ question: "Which documents are missing?" });
 *   assistant.open({ question: "Summarise this", scope: { kind: "document", id, name } });
 *
 * Code outside the provider can use `askAssistant(question, scope)` or dispatch the "casesaathi:ask" window event.
 * ⌘J (Ctrl+J) opens and closes it; ⌘⇧E (Ctrl+Shift+E) widens it.
 */
export function AssistantProvider({ caseId, children }: { caseId: string; children: React.ReactNode }) {
  const params = useSearchParams();
  const { user } = useAuth();
  const chat = useCaseChat({ caseId, persistFor: user?.id ?? "me" });
  const [isOpen, setIsOpen] = React.useState(false);
  const [mode, setModeState] = React.useState<AssistantMode>("dock");
  const [scope, setScopeState] = React.useState<AssistantScope>(CASE_SCOPE);
  const [focusTick, setFocusTick] = React.useState(0);

  // The remembered width of the panel (read after mount so the first render matches the server's).
  React.useEffect(() => setModeState(readMode()), []);

  const setMode = React.useCallback((m: AssistantMode) => {
    setModeState(m);
    try {
      window.localStorage.setItem(MODE_KEY, m);
    } catch {
      // not remembered, still works
    }
  }, []);

  const cycleMode = React.useCallback(() => setMode(MODES[(MODES.indexOf(mode) + 1) % MODES.length]), [mode, setMode]);

  // A new case starts with a clean scope (a document of the previous case can't be asked about here).
  const lastCase = React.useRef(caseId);
  React.useEffect(() => {
    if (lastCase.current === caseId) return;
    lastCase.current = caseId;
    setScopeState(CASE_SCOPE);
    setIsOpen(false);
  }, [caseId]);

  const chatRef = React.useRef(chat);
  chatRef.current = chat;

  const open = React.useCallback((opts?: OpenAssistantOptions) => {
    const q = opts?.question?.trim();
    const next = opts?.scope ?? (q ? CASE_SCOPE : undefined);
    if (next) setScopeState(next);
    setIsOpen(true);
    setFocusTick((n) => n + 1);
    if (q) chatRef.current.ask(q, next ?? CASE_SCOPE);
  }, []);

  const close = React.useCallback(() => setIsOpen(false), []);
  const toggle = React.useCallback(() => setIsOpen((v) => !v), []);

  const setScope = React.useCallback((s: AssistantScope) => {
    setScopeState(s);
    setFocusTick((n) => n + 1);
  }, []);

  // Deep links: ?ask=… opens it with a question; old ?tab=qa links open it empty.
  const handled = React.useRef(false);
  React.useEffect(() => {
    if (handled.current) return;
    const ask = params.get("ask");
    const tab = params.get("tab");
    if (!ask && tab !== "qa") return;
    // Deferred, so a development double-mount doesn't abort the question that was just sent.
    const t = window.setTimeout(() => {
      handled.current = true;
      open({ question: ask ?? undefined });
    }, 0);
    return () => window.clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Other parts of the app (case map, insights, command bar) ask through a window event.
  React.useEffect(() => {
    const onAsk = (e: Event) => {
      const d = ((e as CustomEvent<AskEventDetail>).detail ?? {}) as AskEventDetail;
      open({ question: d.question, scope: d.scope });
    };
    window.addEventListener(ASK_EVENT, onAsk);
    return () => window.removeEventListener(ASK_EVENT, onAsk);
  }, [open]);

  // ⌘J opens and closes; ⌘⇧E widens (only while it is open).
  React.useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.metaKey || e.ctrlKey) || e.altKey) return;
      const k = e.key.toLowerCase();
      if (k === "j" && !e.shiftKey) {
        e.preventDefault();
        setIsOpen((v) => !v);
        setFocusTick((n) => n + 1);
      } else if (k === "e" && e.shiftKey && isOpen) {
        e.preventDefault();
        cycleMode();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [isOpen, cycleMode]);

  const value = React.useMemo<AssistantValue>(
    () => ({ isOpen, mode, setMode, cycleMode, scope, setScope, open, close, toggle, chat, focusTick }),
    [isOpen, mode, setMode, cycleMode, scope, setScope, open, close, toggle, chat, focusTick],
  );

  return <AssistantContext.Provider value={value}>{children}</AssistantContext.Provider>;
}

export function useAssistant() {
  const ctx = React.useContext(AssistantContext);
  if (!ctx) throw new Error("useAssistant must be used inside AssistantProvider");
  return ctx;
}

/** Same as useAssistant, but null outside a case (for components that also appear elsewhere). */
export function useOptionalAssistant() {
  return React.useContext(AssistantContext);
}
