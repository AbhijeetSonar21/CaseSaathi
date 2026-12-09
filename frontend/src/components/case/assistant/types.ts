/**
 * Answer shapes for "Ask about this case". The server answers from one case's records only and
 * returns numbered citations; this file turns whatever arrives into one tidy shape for the UI.
 */

import type { AssistantScope } from "./scope";

export type SupportLevel = "high" | "medium" | "low";

export type AnswerOutcome = "answered" | "not_found" | "out_of_scope";

export interface Citation {
  /** The [n] used in the answer text. */
  marker: number;
  /** transcript | document | fact | hearing | task | summary | timeline | handover | client_update | case */
  source_type: string;
  source_label: string;
  /** "01:05", "p.3", "Verified fact" … */
  location: string;
  /** Verbatim words from the record. */
  quote: string;
  /** English rendering of the quote when the record is in another language. */
  quote_english?: string | null;
  /** Consultation, document, fact, hearing … the citation points at. */
  source_id?: string | null;
  passage_id?: string | null;
  /** The record the citation points at, by kind. */
  consultation_id?: string | null;
  document_id?: string | null;
  fact_id?: string | null;
  hearing_id?: string | null;
  task_id?: string | null;
  handover_id?: string | null;
  client_update_id?: string | null;
  timeline_event_id?: string | null;
  /** Which transcript line it is. */
  segment_id?: string | null;
  start_time?: number | null;
  end_time?: number | null;
  page?: number | null;
  speaker?: string | null;
  record_date?: string | null;
}

export interface Answer {
  outcome: AnswerOutcome;
  found: boolean;
  text: string;
  language: string;
  citations: Citation[];
  support: SupportLevel | null;
  supportNote: string | null;
  followUps: string[];
}

export type TurnStatus = "loading" | "done" | "error";

export interface Turn {
  id: string;
  question: string;
  /** What the question was about; missing means the whole case. */
  scope?: AssistantScope;
  status: TurnStatus;
  answer?: Answer;
  error?: string;
  at: number;
}

/* -------------------------------------------------------------------------- */

type Raw = Record<string, unknown>;

function asString(v: unknown): string {
  return typeof v === "string" ? v : "";
}

function asNumber(v: unknown): number | null {
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

function normalizeCitation(raw: Raw, index: number): Citation {
  return {
    marker: asNumber(raw.marker) ?? asNumber(raw.n) ?? asNumber(raw.ref) ?? index + 1,
    source_type: asString(raw.source_type) || asString(raw.kind) || asString(raw.type) || "other",
    source_label: asString(raw.source_label) || asString(raw.label) || asString(raw.title),
    location: asString(raw.location),
    quote: asString(raw.quote) || asString(raw.text) || asString(raw.snippet),
    quote_english: asString(raw.quote_english) || null,
    source_id: asString(raw.source_id) || null,
    passage_id: asString(raw.passage_id) || null,
    consultation_id: asString(raw.consultation_id) || null,
    document_id: asString(raw.document_id) || null,
    fact_id: asString(raw.fact_id) || null,
    hearing_id: asString(raw.hearing_id) || null,
    task_id: asString(raw.task_id) || null,
    handover_id: asString(raw.handover_id) || null,
    client_update_id: asString(raw.client_update_id) || null,
    timeline_event_id: asString(raw.timeline_event_id) || null,
    segment_id: asString(raw.segment_id) || null,
    start_time: asNumber(raw.start_time),
    end_time: asNumber(raw.end_time),
    page: asNumber(raw.page),
    speaker: asString(raw.speaker) || null,
    record_date: asString(raw.record_date) || null,
  };
}

function normalizeSupport(raw: Raw): { level: SupportLevel | null; note: string | null } {
  const c = (raw.confidence ?? raw.support ?? raw.support_level) as unknown;
  let level: unknown = null;
  let note: unknown = null;
  if (c && typeof c === "object") {
    level = (c as Raw).level;
    note = (c as Raw).note;
  } else if (typeof c === "string") {
    level = c;
  }
  const l = String(level ?? "").toLowerCase();
  return {
    level: l === "high" || l === "medium" || l === "low" ? l : null,
    note: typeof note === "string" && note.trim() ? note.trim() : null,
  };
}

/** Turn the server response into the shape the UI renders. Never throws. */
export function normalizeAnswer(input: unknown): Answer {
  const raw = (input && typeof input === "object" ? input : {}) as Raw;
  const found = raw.found_in_records !== false;
  const declared = asString(raw.outcome);
  const outcome: AnswerOutcome =
    declared === "out_of_scope" ? "out_of_scope" : declared === "not_found" || !found ? "not_found" : "answered";
  const citeRaw = (raw.citations ?? raw.evidence ?? raw.sources) as unknown;
  const citations = Array.isArray(citeRaw)
    ? citeRaw.filter((c) => c && typeof c === "object").map((c, i) => normalizeCitation(c as Raw, i))
    : [];
  const { level, note } = normalizeSupport(raw);
  const follow = (raw.follow_ups ?? raw.followups ?? raw.suggested_questions) as unknown;
  return {
    outcome,
    found: outcome === "answered",
    text: asString(raw.answer).trim(),
    language: asString(raw.answer_language) || "en",
    citations: outcome === "answered" ? citations : [],
    support: outcome === "answered" ? level : null,
    supportNote: outcome === "answered" ? note : null,
    followUps: Array.isArray(follow) ? follow.filter((f): f is string => typeof f === "string" && !!f.trim()).slice(0, 4) : [],
  };
}

/** Answer text with the [1] markers removed (for copying and for conversation history). */
export function stripMarkers(text: string): string {
  return text
    .replace(/\s*[\[(]\s*E\d+(?:\s*[,;]\s*E?\d+)*\s*[\])]/g, "")
    .replace(/\s*\[\d+\](?:\s*,?\s*\[\d+\])*/g, "")
    .replace(/[ \t]+([.,;:])/g, "$1")
    .replace(/[ \t]{2,}/g, " ")
    .trim();
}
