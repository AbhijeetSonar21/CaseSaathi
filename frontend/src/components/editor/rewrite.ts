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
  /** The service could not really make this change (sample mode); the replacement is the original, unchanged. */
  preview?: boolean;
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

/* -------------------------------------------------------------------------- */
/* Long text: the server changes up to about this much in one go, so a longer   */
/* passage (a whole document) is changed part by part and put back together.   */
/* -------------------------------------------------------------------------- */

export const MAX_REWRITE_CHARS = 11_000;
const PART_CHARS = 8_000;

interface Part {
  /** What goes between the previous part and this one when they are put back together. */
  sep: string;
  text: string;
}

/** Cut at paragraph ends where possible, and at sentence ends inside a paragraph that is too long on its own. */
export function splitIntoParts(text: string, size = PART_CHARS): Part[] {
  const parts: Part[] = [];
  let cur = "";
  const flush = () => {
    if (cur) parts.push({ sep: parts.length ? "\n" : "", text: cur });
    cur = "";
  };
  for (const line of text.split("\n")) {
    if (line.length > size) {
      flush();
      let rest = line;
      let first = true;
      while (rest.length > size) {
        const window = rest.slice(0, size);
        let cut = Math.max(window.lastIndexOf(". "), window.lastIndexOf("। "), window.lastIndexOf("? "), window.lastIndexOf("! "));
        if (cut < size * 0.4) cut = window.lastIndexOf(" ");
        cut = cut <= 0 ? size : cut + 1;
        parts.push({ sep: first ? (parts.length ? "\n" : "") : " ", text: rest.slice(0, cut).trim() });
        rest = rest.slice(cut).trim();
        first = false;
      }
      if (rest) parts.push({ sep: first ? (parts.length ? "\n" : "") : " ", text: rest });
      continue;
    }
    if (cur && cur.length + line.length + 1 > size) flush();
    cur = cur ? `${cur}\n${line}` : line;
  }
  flush();
  return parts;
}

/** Same as requestRewrite for text of any length. `onProgress(done, total)` is called before each part. */
export async function requestRewriteInParts(
  fetcher: SuggestionFetcher,
  req: RewriteRequest,
  signal?: AbortSignal,
  onProgress?: (part: number, total: number) => void,
): Promise<RewriteResult & { parts: number }> {
  const parts = splitIntoParts(req.text);
  let out = "";
  const warnings = new Set<string>();
  const notes = new Set<string>();
  for (let i = 0; i < parts.length; i++) {
    onProgress?.(i + 1, parts.length);
    const res = await fetcher(
      { ...req, text: parts[i].text, before: i === 0 ? req.before : undefined, after: i === parts.length - 1 ? req.after : undefined },
      signal,
    );
    if (!res.replacement) throw new Error("No suggestion came back. Try again, or change a smaller part of the text.");
    out += (i === 0 ? "" : parts[i].sep) + res.replacement.trim();
    res.warnings?.forEach((w) => warnings.add(w));
    res.notes?.forEach((n) => notes.add(n));
  }
  return { replacement: out, notes: Array.from(notes), warnings: Array.from(warnings), parts: parts.length };
}
