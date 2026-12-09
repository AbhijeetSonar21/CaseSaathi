import { apiFetch } from "@/lib/api";

export type RewriteAction = "rephrase" | "formal" | "simpler" | "shorter" | "longer" | "fix_grammar" | "translate" | "custom" | "spoken";

export const QUICK_ACTIONS: { action: RewriteAction; label: string; hint: string }[] = [
  { action: "rephrase", label: "Rephrase", hint: "Say it differently, same meaning" },
  { action: "formal", label: "Formal", hint: "Court-appropriate, formal tone" },
  { action: "simpler", label: "Simpler", hint: "Plain language a client understands" },
  { action: "shorter", label: "Shorter", hint: "Tighten without losing facts" },
  { action: "longer", label: "Expand", hint: "Add detail already in the record" },
  { action: "fix_grammar", label: "Fix grammar", hint: "Spelling, grammar and punctuation only" },
];

export type EditorSurface = "summary" | "draft" | "handover" | "client_update" | "note" | "snapshot" | "fact" | "other";

export interface RewriteRequest {
  text: string;
  before?: string;
  after?: string;
  action: RewriteAction;
  instruction?: string;
  target_language?: string;
  case_id?: string;
  surface?: EditorSurface;
}

export interface RewriteResult {
  replacement: string;
  language?: string;
  notes?: string[];
  warnings?: string[];
}

/** Default suggestion source: the shared rewrite endpoint. */
export async function requestRewrite(req: RewriteRequest, signal?: AbortSignal): Promise<RewriteResult> {
  const res = await apiFetch<RewriteResult>("/api/ai/rewrite", {
    method: "POST",
    body: JSON.stringify({
      ...req,
      before: req.before?.slice(-800),
      after: req.after?.slice(0, 800),
    }),
    signal,
    timeoutMs: 60_000,
  });
  return { ...res, replacement: (res?.replacement ?? "").trim() };
}

export type SuggestionFetcher = (req: RewriteRequest, signal?: AbortSignal) => Promise<RewriteResult>;
