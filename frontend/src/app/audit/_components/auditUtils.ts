import { humanize } from "@/lib/utils";

/** One row of GET /api/audit (the server writes the plain-language line; we only lay it out). */
export interface AuditRow {
  id: string;
  user_id: string;
  user_name: string;
  user_email?: string;
  user_role: string;
  case_id?: string | null;
  case_number?: string | null;
  case_title?: string | null;
  case_erased?: boolean;
  action: string;
  action_label?: string;
  description?: string;
  entity_type?: string | null;
  entity_id?: string | null;
  details?: Record<string, unknown> | null;
  ip_address?: string | null;
  created_at?: string | null;
}

export interface AuditPage {
  items: AuditRow[];
  total: number;
}

/** Plain-language names for every kind of entry, for the "What happened" filter. */
export const ACTION_LABELS: Record<string, string> = {
  processing_changed: "Processing location changed",
  roles_changed: "Roles & permissions changed",
  user_login: "Signed in",
  login_failed: "Failed sign-in",
  user_registered: "Account created",
  team_member_created: "Team member added",
  case_created: "Case created",
  case_viewed: "Case opened",
  permission_changed: "Access changed",
  case_closed: "Case closed",
  case_reopened: "Case reopened",
  case_trashed: "Case moved to Trash",
  case_restored: "Case restored",
  case_permanently_deleted: "Case permanently deleted",
  case_data_erased: "Case records erased",
  consultation_started: "Consultation started",
  consultation_stopped: "Consultation ended",
  consultation_abandoned: "Consultation cancelled",
  consent_recorded: "Consent recorded",
  summary_generated: "Summary prepared",
  summary_failed: "Summary could not be prepared",
  summary_edited: "Summary edited",
  summary_confirmed_snapshot_extracted: "Summary confirmed",
  snapshot_edited: "Snapshot edited",
  audio_playback: "Recording played",
  audio_uploaded: "Audio added",
  transcript_viewed: "Transcript opened",
  transcript_exported: "Transcript downloaded",
  segment_edited: "Transcript corrected",
  off_the_record_toggled: "Off the record changed",
  fact_created: "Fact added",
  fact_edited: "Fact edited",
  fact_verified: "Fact verified",
  fact_rejected: "Fact rejected",
  fact_reopened: "Fact sent back for verification",
  facts_bulk_verified: "Facts verified together",
  facts_noise_cleared: "Unclear facts removed",
  record_restored: "Earlier version restored",
  history_viewed: "Change history opened",
  hearing_updated: "Hearing recorded",
  task_created: "Task created",
  task_updated: "Task changed",
  task_deleted: "Task deleted",
  case_qa_queried: "Question asked",
  handover_generated: "Handover drafted",
  handover_released: "Handover released",
  handover_acknowledged: "Handover acknowledged",
  handover_qa_queried: "Handover question asked",
  document_uploaded: "Document uploaded",
  document_downloaded: "Document downloaded",
  missing_document_received: "Document marked received",
  missing_document_not_needed: "Document marked not needed",
  missing_document_reopened: "Document put back on the list",
  client_update_generated: "Client update drafted",
  client_update_approved: "Client update approved",
  legal_doc_generated: "Draft created",
  legal_doc_updated: "Draft edited",
  legal_doc_finalized: "Draft finalized",
  legal_doc_deleted: "Draft deleted",
  legal_doc_exported: "Draft exported",
  audit_viewed: "Audit trail opened",
  audit_exported: "Audit trail exported",
};

export const ACTION_OPTIONS = Object.entries(ACTION_LABELS)
  .map(([value, label]) => ({ value, label }))
  .sort((a, b) => a.label.localeCompare(b.label));

export function actionLabel(row: Pick<AuditRow, "action" | "action_label">) {
  return row.action_label || ACTION_LABELS[row.action] || humanize(row.action);
}

/** How much attention an entry deserves at a glance. Most are routine. */
export type EntryTone = "danger" | "warning" | "neutral";

const DANGER = new Set(["login_failed", "case_permanently_deleted", "case_data_erased", "summary_failed"]);
const WARNING = new Set([
  "case_trashed",
  "fact_rejected",
  "task_deleted",
  "legal_doc_deleted",
  "record_restored",
  "permission_changed",
  "audit_exported",
  "transcript_exported",
  "off_the_record_toggled",
]);

export function entryTone(action: string): EntryTone {
  if (DANGER.has(action)) return "danger";
  if (WARNING.has(action)) return "warning";
  return "neutral";
}

const ENTITY_NOUN: Record<string, string> = {
  fact: "fact",
  task: "task",
  hearing: "hearing",
  legal_doc: "draft",
  handover: "handover",
  client_update: "client update",
  document: "document",
  consultation: "consultation",
  consultation_summary: "case brief",
  snapshot: "case brief",
  transcript_segment: "transcript",
  case: "case",
};

export function entityNoun(type?: string | null) {
  return (type && ENTITY_NOUN[type]) || (type ? humanize(type).toLowerCase() : "record");
}

/** Where the record an entry is about lives in the case workspace. Null when there's nothing to open. */
export function recordLink(row: Pick<AuditRow, "case_id" | "case_erased" | "entity_type" | "entity_id" | "action">): { href: string; label: string } | null {
  if (!row.case_id || row.case_erased) return null;
  if (row.action.endsWith("_deleted") || row.action === "case_permanently_deleted") return null;
  const base = `/cases/${row.case_id}`;
  const id = row.entity_id ? encodeURIComponent(row.entity_id) : "";
  const withId = (tab: string, key: string) => `${base}?tab=${tab}${id ? `&${key}=${id}` : ""}`;
  const t = row.entity_type ?? "";
  const noun = entityNoun(t);
  switch (t) {
    case "fact":
      return { href: withId("facts", "fact"), label: `Open ${noun}` };
    case "task":
      return { href: withId("tasks", "task"), label: `Open ${noun}` };
    case "hearing":
      return { href: withId("hearings", "hearing"), label: `Open ${noun}` };
    case "legal_doc":
      return { href: withId("drafting", "draft"), label: `Open ${noun}` };
    case "handover":
      return { href: withId("handover", "handover"), label: `Open ${noun}` };
    case "client_update":
      return { href: withId("client_updates", "update"), label: `Open ${noun}` };
    case "document":
      return { href: withId("documents", "doc"), label: `Open ${noun}` };
    case "consultation":
    case "transcript_segment":
      return { href: withId("consultations", "session"), label: `Open ${noun}` };
    case "consultation_summary":
    case "snapshot":
      return { href: `${base}?tab=brief`, label: "Open case brief" };
    default:
      return null;
  }
}

const SOURCE_LABELS: Record<string, string> = {
  manual: "Typed",
  voice: "Spoken",
  ai: "Prepared by CaseSaathi",
  ai_suggested: "Suggested by CaseSaathi",
  selection_edit: "Selection rewrite",
  system: "Automatic",
  restore: "Restored from history",
};

export function sourceLabel(source?: string | null) {
  if (!source) return null;
  return SOURCE_LABELS[source] ?? humanize(source);
}

const HIDDEN_KEYS = new Set(["case_ref", "entity_type", "operation", "source", "case_number", "title_hash"]);
const ID_KEY = /(^|_)ids?$/i;

const VALUE_LABELS: Record<string, string> = {
  demo_quick_login: "Quick sign-in",
  password: "Password",
  full_recording: "Full recording",
  live_no_audio: "Live, no audio kept",
  dictation: "Dictation",
  upload: "Uploaded audio",
};

function plain(v: unknown): string | null {
  if (v === null || v === undefined || v === "") return null;
  if (typeof v === "boolean") return v ? "Yes" : "No";
  if (typeof v === "number") return String(v);
  if (typeof v === "string") {
    if (VALUE_LABELS[v]) return VALUE_LABELS[v];
    // Codes such as "senior_advocate" read better as words.
    if (/^[a-z][a-z0-9]*(_[a-z0-9]+)+$/.test(v)) return humanize(v);
    return v.length > 280 ? `${v.slice(0, 277)}…` : v;
  }
  if (Array.isArray(v)) {
    const parts = v.map(plain).filter((x): x is string => !!x);
    return parts.length ? parts.join(", ") : null;
  }
  if (typeof v === "object") {
    const parts = Object.entries(v as Record<string, unknown>)
      .filter(([k, x]) => !ID_KEY.test(k) && x !== 0)
      .map(([k, x]) => {
        const s = plain(x);
        return s ? `${humanize(k)}: ${s}` : null;
      })
      .filter((x): x is string => !!x);
    return parts.length ? parts.join(" · ") : null;
  }
  return null;
}

/** Details a person can read: no internal ids, no raw JSON. */
export function detailEntries(details?: Record<string, unknown> | null): { label: string; value: string }[] {
  if (!details) return [];
  const out: { label: string; value: string }[] = [];
  for (const [k, v] of Object.entries(details)) {
    if (HIDDEN_KEYS.has(k) || ID_KEY.test(k)) continue;
    const value = plain(v);
    if (value) out.push({ label: humanize(k), value });
  }
  return out;
}

/* ------------------------------- dates (IST) ------------------------------- */

const IST = "Asia/Kolkata";

export function istDayKey(iso?: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleDateString("en-CA", { timeZone: IST });
}

export function timeOfDay(iso?: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit", timeZone: IST });
}

export function dayHeading(dayKey: string, today: string): string {
  if (!dayKey) return "Earlier";
  const d = new Date(`${dayKey}T00:00:00+05:30`);
  const long = d.toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long", year: "numeric", timeZone: IST });
  const diff = Math.round((new Date(`${today}T00:00:00+05:30`).getTime() - d.getTime()) / 86_400_000);
  if (diff === 0) return `Today · ${long}`;
  if (diff === 1) return `Yesterday · ${long}`;
  return long;
}
