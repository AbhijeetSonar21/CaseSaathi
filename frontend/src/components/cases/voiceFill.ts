import { apiFetch, ApiError } from "@/lib/api";
import { normalizeLanguage, FALLBACK_LANGUAGES } from "@/lib/languages";
import type { VoiceCommandPreview } from "@/lib/types";
import { cleanDictation, parseSpokenDate, phoneDigits, type CaseDraft, type CaseDraftKey } from "./caseUtils";

/**
 * Voice-first case creation: turn one spoken (or typed) description into form values.
 *
 * Order of attempts, first that yields anything wins:
 *  1. POST /api/voice/fill          { form: "case", transcript }           → { fields: { key: { value, evidence, confidence: "clear" | "check" } } }
 *  2. POST /api/cases/voice-command { command_text }                       → case_fields on a "create_case" reading
 *  3. a small on-device reader for the obvious details (case number, phone, email, court, dates, "X vs Y")
 *
 * Whatever the source, `check` lists the fields the advocate should look at before saving.
 */
export interface FillResult {
  values: Partial<CaseDraft>;
  /** Fields that were guessed and deserve a second look. */
  check: CaseDraftKey[];
  via: "server" | "command" | "device";
}

const FIELD_ALIASES: Record<CaseDraftKey, string[]> = {
  case_number: ["case_number", "number", "case_no", "case_num"],
  title: ["title", "matter_title", "matter", "case_title"],
  court: ["court"],
  case_type: ["case_type", "type", "matter_type"],
  judge: ["judge"],
  language: ["language", "case_language", "primary_language"],
  next_hearing_date: ["next_hearing_date", "next_date", "hearing_date", "next_hearing"],
  client_name: ["client_name", "client", "party_name"],
  client_phone: ["client_phone", "phone", "mobile", "client_mobile"],
  client_email: ["client_email", "email"],
  client_language: ["client_language"],
};

const FIELD_SPEC: { key: CaseDraftKey; label: string; type: string }[] = [
  { key: "case_number", label: "Case number", type: "text" },
  { key: "title", label: "Matter title", type: "text" },
  { key: "court", label: "Court", type: "text" },
  { key: "case_type", label: "Case type", type: "text" },
  { key: "judge", label: "Judge", type: "text" },
  { key: "language", label: "Language of the case", type: "language" },
  { key: "next_hearing_date", label: "Next hearing date", type: "date" },
  { key: "client_name", label: "Client name", type: "text" },
  { key: "client_phone", label: "Client mobile", type: "phone" },
  { key: "client_email", label: "Client email", type: "email" },
  { key: "client_language", label: "Client's language", type: "language" },
];

type RawValue = string | number | null | undefined | { value?: string | number | null; confidence?: string | number | null; evidence?: string | null };

function readRaw(v: RawValue): { value: string; check: boolean } | null {
  if (v === null || v === undefined) return null;
  if (typeof v === "string" || typeof v === "number") {
    const s = String(v).trim();
    return s ? { value: s, check: false } : null;
  }
  const s = v.value === null || v.value === undefined ? "" : String(v.value).trim();
  if (!s) return null;
  const c = v.confidence;
  const check = c === "check" || c === "low" || c === "medium" || (typeof c === "number" && c < 0.7);
  return { value: s, check };
}

/** Map an arbitrary server object of fields onto the form, normalising each value. */
export function normalizeFields(raw: Record<string, RawValue> | null | undefined, via: FillResult["via"]): FillResult | null {
  if (!raw || typeof raw !== "object") return null;
  const values: Partial<CaseDraft> = {};
  const check: CaseDraftKey[] = [];
  (Object.keys(FIELD_ALIASES) as CaseDraftKey[]).forEach((key) => {
    const hit = FIELD_ALIASES[key].map((a) => raw[a]).find((x) => readRaw(x) !== null);
    const r = readRaw(hit);
    if (!r) return;
    let value = r.value;
    if (key === "client_phone") value = phoneDigits(value);
    else if (key === "language" || key === "client_language") {
      const code = normalizeLanguage(value);
      if (!FALLBACK_LANGUAGES.some((l) => l.code === code)) return;
      value = code;
    } else if (key === "next_hearing_date") {
      const iso = parseSpokenDate(value);
      if (!iso) return;
      value = iso;
    } else value = cleanDictation(value);
    if (!value) return;
    values[key] = value;
    if (r.check) check.push(key);
  });
  return Object.keys(values).length ? { values, check, via } : null;
}

/* -------------------------------------------------------------------------- */
/* Strategy 3: read the obvious details on this device                         */
/* -------------------------------------------------------------------------- */

const LANGUAGE_WORDS = FALLBACK_LANGUAGES.filter((l) => l.code !== "en").map((l) => l.name);

const TYPE_RULES: [RegExp, string][] = [
  [/\b(cheque bounce|dishonou?red cheque|138)\b/i, "Cheque bounce (NI Act s.138)"],
  [/\b(divorce|matrimonial|custody|maintenance|domestic violence)\b/i, "Matrimonial / family"],
  [/\bpartition\b/i, "Partition suit"],
  [/\b(bail)\b/i, "Bail application"],
  [/\b(writ)\b/i, "Writ petition"],
  [/\bconsumer\b/i, "Consumer complaint"],
  [/\b(arbitration)\b/i, "Arbitration"],
  [/\b(criminal|fir|complaint case)\b/i, "Criminal complaint"],
  [/\b(land|property|encroachment|possession|boundary|plot|injunction|eviction|tenant)\b/i, "Property / land dispute"],
  [/\b(recovery|money suit|dues)\b/i, "Recovery suit"],
  [/\b(civil)\b/i, "Civil suit"],
];

const NAME_WORD = "[A-Z][a-zA-Z.'’-]+";

export function readCaseFromText(textIn: string): FillResult | null {
  const text = (textIn || "").replace(/\s+/g, " ").trim();
  if (!text) return null;
  const values: Partial<CaseDraft> = {};
  const check: CaseDraftKey[] = [];

  const num = /\b([A-Z]{1,8}(?:\.[A-Z]{1,4})*\s?\/\s?\d{1,6}\s?\/\s?\d{2,4})\b/.exec(text) || /\b(?:no\.?|number)\s*(\d{1,6}\s?\/\s?\d{4})\b/i.exec(text);
  if (num) values.case_number = num[1].replace(/\s+/g, "");

  const email = /[\w.+-]+@[\w-]+\.[\w.-]+/.exec(text);
  if (email) values.client_email = email[0];

  const phone = /(?:\+?91[\s-]?)?\b([6-9]\d{4}[\s-]?\d{5})\b/.exec(text);
  if (phone) values.client_phone = phoneDigits(phone[1]);

  const court = new RegExp(`((?:${NAME_WORD}\\s+){0,4}(?:${NAME_WORD}\\s+)?(?:Court|Tribunal|Commission|Forum)(?:,?\\s+${NAME_WORD})?)`).exec(text);
  if (court) {
    values.court = court[1].replace(/^(?:the|at|in|before)\s+/i, "").replace(/,$/, "").trim();
    if (/^(?:The|At|In|Before|Court)$/i.test(values.court)) delete values.court;
  }

  const vs = new RegExp(`(${NAME_WORD}(?:\\s+${NAME_WORD}){0,2})\\s+(?:vs\\.?|versus|v\\.|against)\\s+(${NAME_WORD}(?:\\s+${NAME_WORD}){0,2})`).exec(text);
  if (vs) {
    values.title = `${vs[1]} vs. ${vs[2]}`;
    check.push("title");
  }

  const client =
    new RegExp(`\\bclient(?:'s name)?(?:\\s+is|\\s+name is|\\s+named|,|:)?\\s+(?:Mr\\.?|Mrs\\.?|Ms\\.?|Smt\\.?|Shri|Sri)?\\s*(${NAME_WORD}(?:\\s+${NAME_WORD}){0,2})`).exec(text) ||
    new RegExp(`\\b(?:new case|case)\\s+for\\s+(?:Mr\\.?|Mrs\\.?|Ms\\.?|Smt\\.?|Shri|Sri)?\\s*(${NAME_WORD}(?:\\s+${NAME_WORD}){0,2})`).exec(text);
  if (client) {
    values.client_name = client[1].trim();
    check.push("client_name");
  }

  for (const [re, label] of TYPE_RULES) {
    if (re.test(text)) {
      values.case_type = label;
      check.push("case_type");
      break;
    }
  }

  const lang = new RegExp(`\\b(${LANGUAGE_WORDS.join("|")})\\b`, "i").exec(text);
  if (lang) {
    values.language = normalizeLanguage(lang[1]);
  }

  const dateChunk = /(?:next (?:hearing|date)|hearing|listed|adjourned to|date)[^.]*$/i.exec(text)?.[0] ?? text;
  const date = parseSpokenDate(dateChunk) ?? parseSpokenDate(text);
  if (date && /\b(next|hearing|date|listed|adjourn|on|by)\b/i.test(text)) values.next_hearing_date = date;

  const judge = new RegExp(`\\b(?:Hon'?ble\\s+)?(?:Justice|Judge)\\s+(${NAME_WORD}(?:\\s+${NAME_WORD}){0,2})`).exec(text);
  if (judge) values.judge = `${/Justice/.test(judge[0]) ? "Justice" : "Hon'ble Judge"} ${judge[1]}`;

  return Object.keys(values).length ? { values, check: Array.from(new Set(check)), via: "device" } : null;
}

/* -------------------------------------------------------------------------- */
/* Orchestration                                                               */
/* -------------------------------------------------------------------------- */

let fillEndpointMissing = false;

export async function fillCaseFromSpeech(text: string): Promise<FillResult | null> {
  const input = text.trim();
  if (!input) return null;

  if (!fillEndpointMissing) {
    try {
      const res = await apiFetch<Record<string, unknown>>("/api/voice/fill", {
        method: "POST",
        body: JSON.stringify({ form: "case", transcript: input, text: input, fields: FIELD_SPEC }),
        timeoutMs: 40_000,
      });
      const bag = (res?.fields ?? res?.values ?? res?.case_fields ?? res) as Record<string, RawValue>;
      const hit = normalizeFields(bag, "server");
      if (hit) return hit;
    } catch (err) {
      if (err instanceof ApiError && (err.status === 404 || err.status === 405)) fillEndpointMissing = true;
    }
  }

  try {
    const res = await apiFetch<VoiceCommandPreview>("/api/cases/voice-command", {
      method: "POST",
      body: JSON.stringify({ command_text: `Start a new case: ${input}` }),
      timeoutMs: 40_000,
    });
    if (res?.case_fields) {
      const hit = normalizeFields(res.case_fields as Record<string, RawValue>, "command");
      if (hit) return hit;
    }
  } catch {
    // fall through to the on-device reader
  }

  return readCaseFromText(input);
}

/** Values handed over from a spoken command through sessionStorage (see NEW_CASE_PREFILL_KEY). */
export function readPrefill(raw: string | null): { fill: FillResult | null; transcript: string } {
  if (!raw) return { fill: null, transcript: "" };
  try {
    const parsed = JSON.parse(raw) as { fields?: Record<string, RawValue>; case_fields?: Record<string, RawValue>; transcript?: string } & Record<string, RawValue>;
    const bag = parsed.fields ?? parsed.case_fields ?? (parsed as Record<string, RawValue>);
    const fill = normalizeFields(bag as Record<string, RawValue>, "command");
    return { fill, transcript: typeof parsed.transcript === "string" ? parsed.transcript : "" };
  } catch {
    return { fill: null, transcript: "" };
  }
}
