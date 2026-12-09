import { formatDateTime } from "@/lib/utils";
import { clock, durationSeconds, formatDuration, MODE_LABEL, type ConsultationRow, type SegmentItem } from "./meta";

/**
 * A transcript is read as one document: paragraphs of speech (speaker + time inline),
 * with "off the record" stretches shown as a quiet divider. These helpers turn the stored
 * segments into that document, and into text for copying and downloading.
 */

export interface TurnBlock {
  kind: "turn";
  key: string;
  speaker: string;
  start: number;
  end: number;
  segs: SegmentItem[];
}
export interface GapBlock {
  kind: "gap";
  key: string;
  start: number;
  end: number;
}
export type TranscriptBlock = TurnBlock | GapBlock;

const OFF_RECORD = "[OFF THE RECORD";
const MAX_PARA_CHARS = 560;
const MAX_PARA_SECONDS = 80;

export function isOffRecordMarker(s: Pick<SegmentItem, "original_text" | "kind" | "is_off_record_gap">): boolean {
  return !!s.is_off_record_gap || s.kind === "off_record_gap" || (s.original_text || "").toUpperCase().includes(OFF_RECORD);
}

/** How the words are shown: as spoken, or as the advocate sees them (their correction, else the English rendering, else as spoken). */
export type TextMode = "spoken" | "display";

export function segmentText(s: SegmentItem, mode: TextMode, translated?: Map<string, string> | null): string {
  const t = translated?.get(s.id) ?? translated?.get(s.source_segment_id);
  if (t) return t.trim();
  if (mode === "display") return (s.edited_text || s.translated_text || s.original_text || "").trim();
  return (s.edited_text || s.original_text || "").trim();
}

function isEmptySpeech(text: string) {
  return !text || text.toLowerCase() === "(no speech detected)";
}

export function buildBlocks(segments: SegmentItem[], mode: TextMode = "spoken"): TranscriptBlock[] {
  const sorted = [...segments].sort((a, b) => a.segment_index - b.segment_index);
  const blocks: TranscriptBlock[] = [];
  let gapStart: number | null = null;
  let gapMarkerEnd = 0;
  let afterGap = false;

  const closeGap = (nextStart: number | null) => {
    if (gapStart === null) return;
    const end = nextStart !== null && nextStart > gapStart ? nextStart : gapMarkerEnd;
    blocks.push({ kind: "gap", key: `gap-${gapStart}`, start: gapStart, end: Math.max(end, gapStart) });
    gapStart = null;
    afterGap = true;
  };

  for (const seg of sorted) {
    if (isOffRecordMarker(seg)) {
      closeGap(seg.start_time);
      gapStart = Number(seg.start_time || 0);
      gapMarkerEnd = Number(seg.end_time || gapStart);
      continue;
    }
    const text = segmentText(seg, mode);
    if (isEmptySpeech(text)) continue;
    closeGap(seg.start_time);
    const speaker = (seg.speaker || "Speaker").trim() || "Speaker";
    const last = blocks[blocks.length - 1];
    const chars = last && last.kind === "turn" ? last.segs.reduce((n, s) => n + segmentText(s, mode).length, 0) : 0;
    const canMerge =
      last &&
      last.kind === "turn" &&
      !afterGap &&
      last.speaker === speaker &&
      chars + text.length <= MAX_PARA_CHARS &&
      Number(seg.end_time || 0) - last.start < MAX_PARA_SECONDS;
    if (canMerge && last.kind === "turn") {
      last.segs.push(seg);
      last.end = Number(seg.end_time || last.end);
    } else {
      blocks.push({
        kind: "turn",
        key: `turn-${seg.source_segment_id || seg.id}`,
        speaker,
        start: Number(seg.start_time || 0),
        end: Number(seg.end_time || 0),
        segs: [seg],
      });
    }
    afterGap = false;
  }
  closeGap(null);
  return blocks;
}

export function turnText(block: TurnBlock, mode: TextMode, translated?: Map<string, string> | null): string {
  return block.segs
    .map((s) => segmentText(s, mode, translated))
    .filter(Boolean)
    .join(" ");
}

/* -------------------------------------------------------------------------- */
/* Plain-text document (copy + .txt download)                                  */
/* -------------------------------------------------------------------------- */

export const TRANSCRIPT_FOOTER = "AI-assisted transcript · Advocate to verify";

export interface TranscriptMeta {
  caseNumber?: string;
  caseTitle?: string;
  recordedBy?: string | null;
  languageName?: string;
}

export function renderTranscriptText(
  c: ConsultationRow,
  segments: SegmentItem[],
  mode: TextMode,
  meta: TranscriptMeta,
  translated?: Map<string, string> | null,
  whole?: string | null,
): string {
  const lines: string[] = ["CONSULTATION TRANSCRIPT", ""];
  const dur = durationSeconds(c, segments);
  if (meta.caseNumber || meta.caseTitle) lines.push(`Case: ${[meta.caseNumber, meta.caseTitle].filter(Boolean).join(" · ")}`);
  lines.push(`Session: ${formatDateTime(c.started_at)}`);
  lines.push(`Mode: ${MODE_LABEL[c.session_type] ?? c.session_type}`);
  if (dur) lines.push(`Duration: ${formatDuration(dur)}`);
  if (meta.recordedBy) lines.push(`Recorded by: ${meta.recordedBy}`);
  if (meta.languageName) lines.push(`Language: ${meta.languageName}`);
  lines.push("", "-".repeat(60), "");

  if (whole) {
    lines.push(whole.trim(), "");
  } else {
    for (const b of buildBlocks(segments, mode)) {
      if (b.kind === "gap") lines.push(`— Off the record (${clock(b.start)}–${clock(b.end)}) —`, "");
      else lines.push(`[${clock(b.start)}] ${b.speaker}`, turnText(b, mode, translated), "");
    }
  }
  lines.push("-".repeat(60), TRANSCRIPT_FOOTER, "");
  return lines.join("\n");
}

export function safeFilePart(value: string) {
  return value.replace(/[^A-Za-z0-9]+/g, "-").replace(/^-+|-+$/g, "") || "case";
}

export function transcriptFilename(caseNumber: string | undefined, startedAt: string | null | undefined, ext: string) {
  const day = startedAt
    ? new Date(startedAt).toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" })
    : "session";
  return `${safeFilePart(caseNumber || "case")}_consultation_${day}.${ext}`;
}

export function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

/* -------------------------------------------------------------------------- */
/* Translated transcripts                                                      */
/* -------------------------------------------------------------------------- */

/** The translation service returns `fields.segments: [{ id, text, … }]`. Map each segment id to its words. */
export function translatedSegments(fields: unknown): Map<string, string> | null {
  if (!fields || typeof fields !== "object") return null;
  const list = (fields as { segments?: unknown }).segments;
  if (!Array.isArray(list)) return null;
  const map = new Map<string, string>();
  for (const item of list) {
    if (!item || typeof item !== "object") continue;
    const o = item as { id?: unknown; segment_id?: unknown; source_segment_id?: unknown; text?: unknown };
    const text = typeof o.text === "string" ? o.text.trim() : "";
    if (!text) continue;
    for (const id of [o.id, o.segment_id, o.source_segment_id]) if (typeof id === "string") map.set(id, text);
  }
  return map.size ? map : null;
}

/** The translated summary text, wherever the service put it. */
export function translatedSummary(fields: unknown): string | null {
  if (!fields || typeof fields !== "object") return null;
  const f = fields as Record<string, unknown>;
  const sections = f.summary_sections as Record<string, unknown> | undefined;
  const candidates = [f.summary, sections?.narrative_summary, f.narrative_summary, f.content, f.text];
  const hit = candidates.find((v) => typeof v === "string" && v.trim());
  return (hit as string | undefined) ?? null;
}
