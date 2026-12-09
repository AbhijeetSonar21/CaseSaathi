"use client";

import * as React from "react";
import { apiFetch, errorMessage } from "@/lib/api";
import { CASE_SCOPE, sameScope, type AssistantScope } from "./scope";
import { normalizeAnswer, stripMarkers, type Turn } from "./types";

const STORE_PREFIX = "casesaathi_assistant_v1";
const MAX_TURNS = 30;

function uid() {
  return typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `t${Date.now()}${Math.random().toString(16).slice(2)}`;
}

function load(key: string | null): Turn[] {
  if (!key || typeof window === "undefined") return [];
  try {
    const raw = window.sessionStorage.getItem(key);
    const list = raw ? (JSON.parse(raw) as Turn[]) : [];
    // A question that was still being answered when the page closed can't be resumed.
    return Array.isArray(list) ? list.filter((t) => t && t.id && t.status === "done" && t.answer) : [];
  } catch {
    return [];
  }
}

function save(key: string | null, turns: Turn[]) {
  if (!key || typeof window === "undefined") return;
  try {
    const done = turns.filter((t) => t.status === "done").slice(-MAX_TURNS);
    if (done.length) window.sessionStorage.setItem(key, JSON.stringify(done));
    else window.sessionStorage.removeItem(key);
  } catch {
    // storage full or blocked: the conversation simply isn't remembered
  }
}

export interface UseCaseChatOptions {
  caseId: string;
  /** Remember the conversation for this browser tab. */
  persistFor?: string | null;
}

/** Whole-case and single-document questions go to the case endpoint; handover questions to the handover one. */
function endpointFor(caseId: string, scope: AssistantScope) {
  return scope.kind === "handover" ? `/api/cases/${caseId}/handovers/qa` : `/api/cases/${caseId}/qa`;
}

/**
 * One conversation about one case. Each question carries its scope (whole case, one document, handover notes);
 * answers come back with sources. The last few turns *of the same scope* are sent along so "and the previous
 * order?" is understood without a document's answers leaking into a whole-case question.
 */
export function useCaseChat({ persistFor, caseId }: UseCaseChatOptions) {
  const storeKey = persistFor ? `${STORE_PREFIX}:${caseId}:${persistFor}` : null;
  const [turns, setTurns] = React.useState<Turn[]>(() => load(storeKey));
  const turnsRef = React.useRef(turns);
  turnsRef.current = turns;
  const controllers = React.useRef(new Map<string, AbortController>());

  // Switching case or user loads that conversation instead. When only the user became known (a page opened
  // straight from a link), the question already asked stays on screen rather than being wiped.
  const last = React.useRef({ storeKey, caseId });
  React.useEffect(() => {
    if (last.current.storeKey === storeKey) return;
    const sameCase = last.current.caseId === caseId;
    last.current = { storeKey, caseId };
    const loaded = load(storeKey);
    setTurns((prev) => (sameCase ? [...loaded, ...prev.filter((t) => !loaded.some((l) => l.id === t.id))] : loaded));
  }, [storeKey, caseId]);

  React.useEffect(() => {
    save(storeKey, turns);
  }, [storeKey, turns]);

  React.useEffect(() => {
    const map = controllers.current;
    return () => {
      map.forEach((c) => c.abort());
      map.clear();
    };
  }, []);

  const patch = React.useCallback((id: string, p: Partial<Turn>) => {
    setTurns((prev) => prev.map((t) => (t.id === id ? { ...t, ...p } : t)));
  }, []);

  const run = React.useCallback(
    async (id: string, question: string, scope: AssistantScope) => {
      const history = turnsRef.current
        .filter((t) => t.id !== id && t.status === "done" && t.answer?.text && sameScope(t.scope, scope))
        .slice(-3)
        .flatMap((t) => [
          { role: "user" as const, content: t.question.slice(0, 600) },
          { role: "assistant" as const, content: stripMarkers(t.answer!.text).slice(0, 600) },
        ]);
      const controller = new AbortController();
      controllers.current.set(id, controller);
      try {
        const raw = await apiFetch<unknown>(endpointFor(caseId, scope), {
          method: "POST",
          body: JSON.stringify({
            question,
            history: history.length ? history : undefined,
            document_id: scope.kind === "document" ? scope.id : undefined,
          }),
          timeoutMs: 85_000,
          signal: controller.signal,
        });
        patch(id, { status: "done", answer: normalizeAnswer(raw), error: undefined });
      } catch (err) {
        if (controller.signal.aborted) {
          setTurns((prev) => prev.filter((t) => t.id !== id));
          return;
        }
        patch(id, { status: "error", error: errorMessage(err, "We couldn't get an answer just now.") });
      } finally {
        controllers.current.delete(id);
      }
    },
    [caseId, patch],
  );

  const ask = React.useCallback(
    (question: string, scope: AssistantScope = CASE_SCOPE) => {
      const q = question.trim();
      if (!q) return null;
      const id = uid();
      const turn: Turn = { id, question: q, scope, status: "loading", at: Date.now() };
      setTurns((prev) => [...prev, turn].slice(-MAX_TURNS));
      void run(id, q, scope);
      return id;
    },
    [run],
  );

  const retry = React.useCallback(
    (id: string) => {
      const t = turnsRef.current.find((x) => x.id === id);
      if (!t) return;
      patch(id, { status: "loading", error: undefined, answer: undefined });
      void run(id, t.question, t.scope ?? CASE_SCOPE);
    },
    [patch, run],
  );

  /** Stop waiting for the answer that is still being prepared. */
  const stop = React.useCallback(() => {
    controllers.current.forEach((c) => c.abort());
  }, []);

  const reset = React.useCallback(() => {
    controllers.current.forEach((c) => c.abort());
    const before = turnsRef.current;
    setTurns([]);
    return before;
  }, []);

  const restore = React.useCallback((previous: Turn[]) => setTurns(previous), []);

  const loading = turns.some((t) => t.status === "loading");
  return { turns, ask, retry, stop, reset, restore, loading };
}
