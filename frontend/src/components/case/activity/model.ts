import type { SectionId } from "../sections";
import { linkParams } from "../assistant/sources";

export interface ActivityItem {
  id: string;
  /** "version" = a change to a record (can be compared); "audit" = an event (released, opened, exported …). */
  kind: "version" | "audit";
  at: string;
  actor_id?: string | null;
  actor_name?: string | null;
  actor_role?: string | null;
  entity_type?: string | null;
  entity_id?: string | null;
  entity_label?: string | null;
  action: string;
  source?: string | null;
  source_label?: string | null;
  version?: number | null;
  note?: string | null;
  summary?: string | null;
  headline?: string | null;
  /** Plain kind of action ("created", "edited", "deleted" …) and its label, from newer backends. */
  action_kind?: string | null;
  action_label?: string | null;
  changed_labels?: string[] | null;
}

export interface ActivityPage {
  items: ActivityItem[];
  next_cursor?: string | null;
}

const IST = "Asia/Kolkata";

/** The dropdown choices, as the server describes them (`GET /api/activity/options`). */
export interface ActivityOptions {
  entity_types: { value: string; label: string }[];
  actions: { value: string; label: string }[];
}

const SINGULAR: Record<string, string> = {
  fact: "Fact",
  consultation_summary: "Consultation summary",
  snapshot: "Case brief",
  transcript_segment: "Transcript line",
  consultation: "Consultation",
  document: "Document",
  legal_doc: "Draft",
  hearing: "Hearing",
  task: "Task",
  handover: "Handover",
  client_update: "Client update",
  timeline_event: "Timeline event",
  case: "Case details",
  template: "Court format",
};

/** The server's wording for a kind of record, except where the screens use a different name for the same thing. */
const SCREEN_NAME: Record<string, string> = { snapshot: "Case brief" };

export function recordLabel(type?: string | null, labels?: Record<string, string>): string {
  if (!type) return "";
  return SCREEN_NAME[type] ?? labels?.[type] ?? SINGULAR[type] ?? type.replace(/_/g, " ");
}

/* ----------------------------- how it was done ----------------------------- */

/** The summary of a change carries "· dictated" at the end; the source is shown as its own marker instead. */
const SOURCE_SUFFIX = /\s·\s(typed|dictated|suggested by casesaathi|quick rewrite|restored|automatic|imported)\s*$/i;

export const SOURCE_PHRASE: Record<string, string> = {
  voice: "by voice",
  ai: "suggested by CaseSaathi",
  selection_edit: "quick rewrite",
  restore: "restored from history",
  import: "imported",
  system: "automatic",
};

/** The sentence without the source suffix and without the case number (we are already inside the case). */
export function cleanSummary(item: ActivityItem, caseNumber?: string | null): string {
  let s = (item.summary || item.headline || item.action_label || item.action).trim();
  s = s.replace(SOURCE_SUFFIX, "");
  if (caseNumber) {
    const esc = caseNumber.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    s = s.replace(new RegExp(`\\s+in\\s+${esc}$`), "");
  }
  return s;
}

/* ------------------------------- time and days ------------------------------ */

export function istDayKey(iso: string): string {
  return new Date(iso).toLocaleDateString("en-CA", { timeZone: IST });
}

export function formatClock(iso: string): string {
  return new Date(iso).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit", hour12: true, timeZone: IST }).toLowerCase();
}

export function dayLabel(key: string): string {
  const today = new Date().toLocaleDateString("en-CA", { timeZone: IST });
  const yesterday = new Date(Date.now() - 86_400_000).toLocaleDateString("en-CA", { timeZone: IST });
  if (key === today) return "Today";
  if (key === yesterday) return "Yesterday";
  const d = new Date(`${key}T12:00:00+05:30`);
  return d.toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short", year: "numeric", timeZone: IST });
}

export function groupByDay(items: ActivityItem[]): { key: string; label: string; items: ActivityItem[] }[] {
  const groups: { key: string; label: string; items: ActivityItem[] }[] = [];
  for (const it of items) {
    const key = istDayKey(it.at);
    const last = groups[groups.length - 1];
    if (last && last.key === key) last.items.push(it);
    else groups.push({ key, label: dayLabel(key), items: [it] });
  }
  return groups;
}

/* ------------------------------- record links ------------------------------- */

export interface RecordTarget {
  section: SectionId;
  params: Record<string, string | null>;
  label: string;
}

/** Where to open the record an entry is about. null when there is nowhere sensible to go. */
export function recordTarget(item: ActivityItem): RecordTarget | null {
  const id = item.entity_id || null;
  // A deleted record has nowhere to open.
  const kind = (item.action_kind || item.action || "").toLowerCase();
  if (kind === "deleted" || kind.endsWith("_deleted") || kind === "erased" || kind.endsWith("_erased")) return null;
  switch (item.entity_type) {
    case "fact":
      return { section: "facts", params: linkParams({ fact: id }), label: "Open fact" };
    case "task":
      return { section: "tasks", params: linkParams({ task: id }), label: "Open task" };
    case "hearing":
      return { section: "hearings", params: linkParams({ hearing: id }), label: "Open hearing" };
    case "handover":
      return { section: "handover", params: linkParams({ handover: id }), label: "Open handover" };
    case "client_update":
      return { section: "client_updates", params: linkParams({ update: id }), label: "Open update" };
    case "legal_doc":
      return { section: "drafting", params: linkParams({ draft: id }), label: "Open draft" };
    case "document":
      return { section: "documents", params: linkParams({ doc: id }), label: "Open document" };
    case "consultation":
      return { section: "consultations", params: linkParams({ session: id }), label: "Open consultation" };
    case "transcript_segment":
      return { section: "consultations", params: linkParams({}), label: "Open consultations" };
    case "consultation_summary":
    case "snapshot":
      return { section: "brief", params: linkParams({}), label: "Open case brief" };
    case "timeline_event":
      return { section: "timeline", params: linkParams({}), label: "Open timeline" };
    case "case":
      return { section: "overview", params: linkParams({}), label: "Open overview" };
    default:
      return null;
  }
}

/** Only changes to a record (version rows) can be compared; events (opened, exported, released ...) have no before and after. */
export function canViewChanges(item: ActivityItem): boolean {
  return item.kind === "version" && !!item.entity_id && !!item.entity_type;
}

/** What changed, in the server's plain words, when the sentence itself doesn't already say. */
export function changedWhat(item: ActivityItem, sentence: string): string {
  // For a release, approval or status change the sentence says it all; "what changed" helps when wording or content did.
  if (item.kind !== "version" || !["edited", "restored", "regenerated", "translated"].includes(item.action_kind ?? "")) return "";
  const labels = (item.changed_labels ?? []).filter(Boolean);
  if (!labels.length) return "";
  const lower = sentence.toLowerCase();
  const missing = labels.filter((l) => !lower.includes(l.toLowerCase()));
  return missing.length ? missing.join(", ") : "";
}
