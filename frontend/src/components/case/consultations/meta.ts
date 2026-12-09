import type { BriefInfo, SummarySections, TranscriptSegment } from "@/lib/types";
import { normalizeLanguage } from "@/lib/languages";

/* -------------------------------------------------------------------------- */
/* Shapes returned by the consultation endpoints (a superset of lib/types)    */
/* -------------------------------------------------------------------------- */

export type SessionType = "dictation" | "live_no_audio" | "full_recording";
export type ConsultationStatus = "recording" | "processing" | "completed" | "failed" | "abandoned";

export interface ConsultationRow {
  id: string;
  case_id: string;
  advocate_id: string;
  advocate_name?: string | null;
  session_type: SessionType;
  consent_status: "pending" | "granted" | "declined";
  consent_language?: string | null;
  consent_timestamp_utc?: string | null;
  status: ConsultationStatus | string;
  started_at?: string | null;
  ended_at?: string | null;
  has_audio: boolean;
  can_play_audio: boolean;
  audio_permission_note?: string;
  segments_count: number;
  /** Plain-language reason when a session failed or was cancelled. */
  processing_error?: string | null;
  off_the_record?: boolean;
  duration_seconds?: number | null;
  brief_id?: string | null;
  can_retry?: boolean;
  consent_locked?: boolean;
  /** The client declined: offer dictation instead. */
  offer_dictation?: boolean;
}

export interface SegmentItem extends TranscriptSegment {
  kind?: "speech" | "off_record_gap" | "system";
  is_off_record_gap?: boolean;
  edited?: boolean;
  language_code?: string | null;
  version_count?: number;
  last_changed_by?: string | null;
  last_changed_at?: string | null;
  last_change_source?: string | null;
}

/** The transcript as one readable document, as the server builds it (optionally translated). */
export interface TranscriptTurn {
  speaker: string;
  start: number;
  end: number;
  start_label: string;
  text: string;
  original_text: string;
  segment_ids: string[];
  language?: string | null;
  edited?: boolean;
}
export interface TranscriptGapItem {
  start: number;
  end: number;
  label: string;
  after_turn: number;
}
export interface TranscriptDocData {
  consultation_id: string;
  case_number: string;
  case_title: string;
  session_type: SessionType;
  started_at?: string | null;
  duration_seconds: number;
  participants: string[];
  language: string;
  turns: TranscriptTurn[];
  off_record_gaps: TranscriptGapItem[];
  reading_language: string | null;
  translated: boolean;
  translation_note: string | null;
  ai_label?: string;
}

export type BriefDetail = BriefInfo & { case_id?: string };

export interface ConsultationDetail extends ConsultationRow {
  segments: SegmentItem[];
  briefs: BriefDetail[];
}

/** What the server returns when a summary has been written (stop, regenerate). */
export interface DraftSummary {
  brief_id: string;
  consultation_id?: string;
  summary: string;
  summary_status?: string;
  summary_sections?: SummarySections | null;
  parties?: string[];
  ai_label?: string;
}

/* -------------------------------------------------------------------------- */
/* Labels                                                                      */
/* -------------------------------------------------------------------------- */

export const MODE_LABEL: Record<SessionType, string> = {
  full_recording: "Recorded meeting",
  live_no_audio: "Live transcript",
  dictation: "Dictation",
};

export const MODE_DETAIL: Record<SessionType, string> = {
  full_recording: "The conversation is transcribed and the audio is kept. Only you can play it back.",
  live_no_audio: "The conversation is transcribed as you talk. The audio is not kept.",
  dictation: "You speak your own notes. No client audio is captured, so no consent is needed.",
};

export type StatusTone = "neutral" | "success" | "warning" | "danger" | "info" | "primary";

export interface SessionStatus {
  key: "recording" | "left_open" | "processing" | "review" | "confirmed" | "transcript_only" | "failed" | "cancelled" | "declined";
  label: string;
  tone: StatusTone;
  /** Show a pulsing dot (live recording). */
  live?: boolean;
  hint: string;
}

export function pickBrief<T extends { summary_status?: string; created_at?: string | null }>(briefs?: T[] | null): T | undefined {
  if (!briefs?.length) return undefined;
  return [...briefs].sort((a, b) => (b.created_at || "").localeCompare(a.created_at || ""))[0];
}

export function sessionStatus(
  c: Pick<ConsultationRow, "status" | "consent_status">,
  brief: { summary_status?: string } | undefined,
  isLiveHere: boolean,
): SessionStatus {
  if (isLiveHere) return { key: "recording", label: "Recording", tone: "danger", live: true, hint: "This session is being recorded now." };
  if (c.consent_status === "declined") {
    return { key: "declined", label: "Client declined", tone: "neutral", hint: "The client did not agree to be recorded. Nothing was captured." };
  }
  switch (c.status) {
    case "recording":
      return { key: "left_open", label: "Not finished", tone: "warning", hint: "This session was not ended. Finish it to write the summary." };
    case "processing":
      return { key: "processing", label: "Writing summary", tone: "info", hint: "The summary is being prepared." };
    case "failed":
      return { key: "failed", label: "Couldn't finish", tone: "danger", hint: "The summary could not be written. The transcript is safe." };
    case "abandoned":
      return { key: "cancelled", label: "Nothing captured", tone: "neutral", hint: "This session ended without anything being captured." };
    default:
      if (brief?.summary_status === "confirmed") return { key: "confirmed", label: "Confirmed", tone: "success", hint: "The summary is confirmed and in the case file." };
      if (brief) return { key: "review", label: "Summary to review", tone: "warning", hint: "Review and confirm the summary before it enters the case file." };
      return { key: "transcript_only", label: "Transcript only", tone: "neutral", hint: "A transcript exists. No summary has been written yet." };
  }
}

/* -------------------------------------------------------------------------- */
/* Formatting                                                                  */
/* -------------------------------------------------------------------------- */

export function durationSeconds(c: ConsultationRow, segments?: SegmentItem[]): number | null {
  let best = 0;
  if (typeof c.duration_seconds === "number" && c.duration_seconds > 0) best = c.duration_seconds;
  else if (c.started_at && c.ended_at) {
    const s = (new Date(c.ended_at).getTime() - new Date(c.started_at).getTime()) / 1000;
    if (s > 0 && s < 12 * 3600) best = s;
  }
  // A transcribed recording is as long as its last words, even when it was processed in seconds.
  if (segments?.length) {
    const last = Math.max(...segments.filter((s) => s.speaker !== "System").map((s) => s.end_time || 0), 0);
    if (last > best) best = last;
  }
  return best >= 1 ? best : null;
}

export function formatDuration(seconds?: number | null): string {
  if (!seconds || seconds <= 0) return "—";
  const total = Math.round(seconds);
  if (total < 60) return `${total} sec`;
  const m = Math.floor(total / 60);
  if (m < 60) return `${m} min`;
  const h = Math.floor(m / 60);
  const rem = m % 60;
  return rem ? `${h} h ${String(rem).padStart(2, "0")} min` : `${h} h`;
}

/** 03:07 (or 1:03:07 past an hour): for transcript timestamps. */
export function clock(seconds?: number | null): string {
  const s = Math.max(0, Math.floor(seconds || 0));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  const pad = (n: number) => String(n).padStart(2, "0");
  return h > 0 ? `${h}:${pad(m)}:${pad(sec)}` : `${pad(m)}:${pad(sec)}`;
}

/** "HI-EN" → "hi", "EN" → "en", "MR-EN" → "mr". */
export function languageFromLabel(label?: string | null): string {
  if (!label) return "en";
  const first = label.split(/[-_ ]/)[0];
  return normalizeLanguage(first);
}

// Indian scripts (Devanagari to Sinhala), Arabic script (Urdu, Sindhi, Kashmiri), Ol Chiki (Santali), Meitei Mayek (Manipuri).
const NON_LATIN = /[\u0900-\u0DFF\u0600-\u06FF\u0750-\u077F\u1C50-\u1C7F\uABC0-\uABFF]/;
export function hasIndicScript(text: string): boolean {
  return NON_LATIN.test(text);
}

/* -------------------------------------------------------------------------- */
/* Consent wording                                                             */
/* -------------------------------------------------------------------------- */

export interface ConsentText {
  title: string;
  body: string;
}
export type ConsentCopy = Record<string, ConsentText>;

/** Used only when the wording can't be loaded from the server. */
export const FALLBACK_CONSENT: ConsentCopy = {
  en: {
    title: "Client recording and transcription consent",
    body: "With your permission, CaseSaathi will record and write down today's legal consultation so that your advocate has accurate notes. Only the advocate handling this session can listen to stored audio. You may say no at any time, with no effect on your legal representation.",
  },
};

export const CONSENT_AGREE_LABEL = "Client agrees. Start";
