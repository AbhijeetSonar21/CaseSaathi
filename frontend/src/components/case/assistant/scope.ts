/**
 * What a question is about. The assistant answers from one case's records; a question can be narrowed to a single
 * document of the case, or to the handover notes. The scope travels with every question so a conversation can
 * move between them without mixing the answers.
 */
export type AssistantScope =
  | { kind: "case" }
  | { kind: "document"; id: string; name: string }
  | { kind: "handover" };

export const CASE_SCOPE: AssistantScope = { kind: "case" };

export function scopeKey(scope?: AssistantScope | null): string {
  if (!scope || scope.kind === "case") return "case";
  return scope.kind === "document" ? `doc:${scope.id}` : "handover";
}

export function sameScope(a?: AssistantScope | null, b?: AssistantScope | null): boolean {
  return scopeKey(a) === scopeKey(b);
}

export function scopeLabel(scope?: AssistantScope | null): string {
  if (!scope || scope.kind === "case") return "Whole case";
  return scope.kind === "document" ? scope.name : "Handover notes";
}

/** Questions worth asking first, by scope. They never depend on one case's contents. */
export function starterQuestions(scope: AssistantScope): string[] {
  if (scope.kind === "document") {
    return [
      "Summarise this document in a few lines.",
      "Which dates and amounts does it mention?",
      "Who are the parties and what does each claim?",
      "Is anything in it unclear or missing?",
    ];
  }
  if (scope.kind === "handover") {
    return [
      "What do I need to do before the next hearing?",
      "Which documents are still missing?",
      "What did the senior advocate ask me to do?",
    ];
  }
  return [
    "When is the next hearing, and what is it for?",
    "What did the court direct at the last hearing?",
    "What did the client tell us happened?",
    "Which documents are still missing?",
    "What tasks are pending or overdue?",
  ];
}

export const ASK_EVENT = "casesaathi:ask";

export interface AskEventDetail {
  question?: string;
  scope?: AssistantScope;
}

/**
 * Open the case assistant from anywhere (including code that has no access to the provider), optionally with a
 * question and a scope. Does nothing when no case is open.
 *
 *   askAssistant("Which documents are missing?");
 *   askAssistant("Summarise this", { kind: "document", id, name });
 *   window.dispatchEvent(new CustomEvent("casesaathi:ask", { detail: { question } }));
 */
export function askAssistant(question?: string, scope?: AssistantScope) {
  if (typeof window === "undefined") return;
  window.dispatchEvent(new CustomEvent<AskEventDetail>(ASK_EVENT, { detail: { question, scope } }));
}
