import { formatRelative } from "@/lib/utils";
import type { DraftSummary } from "./draft-types";

/**
 * Short codes the server attaches to a draft or a suggestion ("the standard wording is in English",
 * "this translation is a preview") turned into sentences an advocate can act on.
 */
const NOTES: Record<string, string> = {
  standard_clauses_in_english: "The standard wording (verification, signature lines) is in English. Use Translate to convert it.",
  body_in_english: "Some paragraphs are still in English. Translate them before filing.",
  body_not_translated: "The standard parts were translated, but the paragraphs could not be. Check this copy before using it.",
  translation_preview: "This translation is a rough first version. Read it carefully before relying on it.",
  translation_unavailable: "The translation could not be done just now. Please try again in a moment.",
};

/** A readable sentence for a warning, whether the server sent a short code or already a plain sentence. */
export function plainNote(note: string): string {
  const n = (note ?? "").trim();
  if (!n) return "";
  if (NOTES[n]) return NOTES[n];
  if (/^[a-z0-9_]+$/.test(n)) return "Check this part of the document before relying on it.";
  return n;
}

/** Notes without blanks and repeats. */
export function plainNotes(notes: ReadonlyArray<string> | undefined | null): string[] {
  const out: string[] = [];
  for (const n of notes ?? []) {
    const p = plainNote(n);
    if (p && !out.includes(p)) out.push(p);
  }
  return out;
}

/** Details of a draft that people can correct in the "Details" panel, in the order they read on the page. */
export const FIELD_LABELS: Array<{ key: string; label: string; hint?: string; wide?: boolean }> = [
  { key: "court_name", label: "Court", wide: true },
  { key: "case_number", label: "Case number" },
  { key: "case_type", label: "Type of case", wide: true },
  { key: "judge", label: "Judge" },
  { key: "plaintiff", label: "First party" },
  { key: "defendant", label: "Opposite party" },
  { key: "client_name", label: "Client" },
  { key: "client_address", label: "Client's address", wide: true },
  { key: "deponent_name", label: "Deponent's name" },
  { key: "deponent_role", label: "Deponent is the" },
  { key: "deponent_age", label: "Deponent's age", hint: "For example 52" },
  { key: "deponent_occupation", label: "Deponent's occupation" },
  { key: "deponent_address", label: "Deponent's address", wide: true },
  { key: "advocate_name", label: "Advocate" },
  { key: "place", label: "Place" },
  { key: "date", label: "Date" },
  { key: "next_hearing_date", label: "Next hearing" },
];

/** Text the server leaves where a detail is missing: "[Deponent's age]". */
export const isPlaceholderValue = (v: string | undefined | null) => /^\s*\[[^\]]*[A-Za-zऀ-෿][^\]]*\]\s*$/.test(v ?? "");

/* ------------------------------ who wrote it ------------------------------ */

type Authored = Pick<
  DraftSummary,
  "created_by" | "created_by_name" | "created_at" | "updated_by" | "updated_by_name" | "updated_at" | "finalized_by_name" | "finalized_at" | "status"
>;

const ms = (v?: string | null) => (v ? new Date(v).getTime() : NaN);

/** Someone other than the author saved the latest version. */
const editedByOther = (d: Authored) => !!d.updated_by && d.updated_by !== d.created_by && !!d.updated_by_name;

/** "Drafted by Adv. Rahul Verma · edited by Adv. Priya Sharma 2 hours ago" or "… · Finalised by … 3 days ago". */
export function authorLine(d: Authored): string {
  const drafted = d.created_by_name ? `Drafted by ${d.created_by_name}` : "Drafted";
  if (d.status === "finalized") return `${drafted} · Finalised${d.finalized_by_name ? ` by ${d.finalized_by_name}` : ""} ${formatRelative(d.finalized_at ?? d.updated_at)}`;
  if (editedByOther(d)) return `${drafted} · edited by ${d.updated_by_name} ${formatRelative(d.updated_at)}`;
  if (ms(d.updated_at) - ms(d.created_at) > 60_000) return `${drafted} · edited ${formatRelative(d.updated_at)}`;
  return `${drafted} ${formatRelative(d.created_at)}`;
}

/** The two lines shown under "Drafted by" in the list: the author, and what happened last. */
export function authorCells(d: Authored): { name: string | null; note: string | null } {
  let note: string | null = null;
  if (d.status === "finalized") note = `Finalised${d.finalized_by_name ? ` by ${d.finalized_by_name}` : ""}`;
  else if (editedByOther(d)) note = `Edited by ${d.updated_by_name}`;
  return { name: d.created_by_name ?? null, note };
}

/** Share of the letters in a text that are Latin (0 to 1); Indian scripts and Urdu count as other letters. */
export function latinShare(text: string): number {
  const latin = text.match(/[A-Za-z]/g)?.length ?? 0;
  const other = text.match(/[\u0600-\u06FF\u0900-\u0DFF]/g)?.length ?? 0;
  return latin + other ? latin / (latin + other) : 0;
}

/** A paragraph that is written in English although the document is in another language. */
export const looksEnglish = (text: string) => text.trim().length > 20 && latinShare(text) > 0.7;
