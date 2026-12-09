import {
  BookOpenText,
  CalendarRange,
  CheckCircle2,
  CheckSquare,
  FileText,
  Gavel,
  Landmark,
  MessageSquareText,
  Mic,
  UserRoundCheck,
  type LucideIcon,
} from "lucide-react";
import { languageName } from "@/lib/languages";
import { formatDate } from "@/lib/utils";
import type { SectionId } from "../sections";
import type { Citation } from "./types";

export type SourceKind =
  "transcript" | "document" | "fact" | "hearing" | "task" | "summary" | "timeline" | "handover" | "client_update" | "case" | "other";

interface KindMeta {
  label: string;
  icon: LucideIcon;
  /** Text of the "open" action in the hover card. */
  open: string;
}

const META: Record<SourceKind, KindMeta> = {
  transcript: { label: "Consultation", icon: Mic, open: "Open in the transcript" },
  document: { label: "Document", icon: FileText, open: "Open the document" },
  fact: { label: "Verified fact", icon: CheckCircle2, open: "Open the fact" },
  hearing: { label: "Hearing", icon: Gavel, open: "Open the hearing" },
  task: { label: "Task", icon: CheckSquare, open: "Open the task" },
  summary: { label: "Case summary", icon: BookOpenText, open: "Open the case brief" },
  timeline: { label: "Timeline", icon: CalendarRange, open: "Open the timeline" },
  handover: { label: "Handover", icon: UserRoundCheck, open: "Open the handover" },
  client_update: { label: "Client update", icon: MessageSquareText, open: "Open the client update" },
  case: { label: "Case details", icon: Landmark, open: "Open the overview" },
  other: { label: "Record", icon: FileText, open: "Open" },
};

export function sourceKind(c: Pick<Citation, "source_type">): SourceKind {
  const t = (c.source_type || "").toLowerCase();
  if (t === "transcript" || t === "consultation") return "transcript";
  if (t in META) return t as SourceKind;
  return "other";
}

export function kindMeta(c: Pick<Citation, "source_type">): KindMeta {
  return META[sourceKind(c)];
}

function mmss(c: Citation): string {
  if (c.location && /^\d{1,2}:\d{2}/.test(c.location)) return c.location;
  if (typeof c.start_time === "number") {
    const s = Math.max(0, Math.floor(c.start_time));
    return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
  }
  return "";
}

function pageText(c: Citation): string {
  if (c.page) return `p. ${c.page}`;
  const m = /^p\.?\s*(\d+)/i.exec(c.location || "");
  return m ? `p. ${m[1]}` : "";
}

/** "Client update (hi)" becomes "Client update · Hindi": codes mean nothing to a reader. */
function tidyLabel(label: string): string {
  return label.replace(/\s*\(([a-z]{2,3})\)\s*$/i, (_m, code: string) => {
    const name = languageName(code);
    return name && name.toLowerCase() !== code.toLowerCase() ? ` · ${name}` : "";
  });
}

/** Short chip text: "Consultation · 24 Nov 2026 · 01:05", "Sale deed.pdf · p. 3". */
export function chipLabel(c: Citation): string {
  const kind = sourceKind(c);
  switch (kind) {
    case "transcript": {
      const when = c.record_date ? formatDate(c.record_date) : c.source_label.replace(/^Session\s*#?\d+\s*·\s*/i, "");
      return ["Consultation", when && when !== "—" ? when : "", mmss(c)].filter(Boolean).join(" · ");
    }
    case "document":
      return [c.source_label, pageText(c)].filter(Boolean).join(" · ");
    case "fact":
      return "Verified fact";
    case "hearing":
      return tidyLabel(c.source_label || "Hearing");
    case "timeline":
      return c.location ? `Timeline · ${c.location}` : "Timeline";
    case "handover":
      return tidyLabel(c.source_label || "Handover");
    case "client_update":
      return tidyLabel(c.source_label || "Client update");
    case "summary":
      return "Case summary";
    case "case":
      return "Case details";
    case "task":
      return "Task";
    default:
      return c.source_label || "Record";
  }
}

/** Where in the source this is: "Client · 01:05", "Page 3". Shown in the hover card. */
export function whereText(c: Citation): string {
  const kind = sourceKind(c);
  if (kind === "transcript") return [c.speaker, mmss(c)].filter(Boolean).join(" · ");
  if (kind === "document") return pageText(c) ? `Page ${pageText(c).replace("p. ", "")}` : "";
  return "";
}

/* -------------------------------------------------------------------------- */
/* Deep links                                                                  */
/* -------------------------------------------------------------------------- */

/** Every deep-link parameter other sections use; cleared so an old highlight never lingers. */
const ALL_LINK_PARAMS = [
  "session",
  "seg",
  "doc",
  "page",
  "fact",
  "task",
  "hearing",
  "draft",
  "handover",
  "update",
  "start",
  "hearing_date",
  "purpose",
];

export function linkParams(extra: Record<string, string | null | undefined>): Record<string, string | null> {
  const out: Record<string, string | null> = {};
  for (const k of ALL_LINK_PARAMS) out[k] = null;
  for (const [k, v] of Object.entries(extra)) out[k] = v ?? null;
  return out;
}

export interface LinkTarget {
  section: SectionId;
  params: Record<string, string | null>;
}

export function targetFor(c: Citation): LinkTarget {
  switch (sourceKind(c)) {
    case "transcript":
      return { section: "consultations", params: linkParams({ session: c.consultation_id || c.source_id, seg: c.segment_id }) };
    case "document":
      return { section: "documents", params: linkParams({ doc: c.document_id || c.source_id, page: c.page ? String(c.page) : null }) };
    case "fact":
      return { section: "facts", params: linkParams({ fact: c.fact_id || c.source_id }) };
    case "hearing":
      return { section: "hearings", params: linkParams({ hearing: c.hearing_id || c.source_id }) };
    case "task":
      return { section: "tasks", params: linkParams({ task: c.task_id || c.source_id }) };
    case "handover":
      return { section: "handover", params: linkParams({ handover: c.handover_id || c.source_id }) };
    case "client_update":
      return { section: "client_updates", params: linkParams({ update: c.client_update_id || c.source_id }) };
    case "timeline":
      return { section: "timeline", params: linkParams({}) };
    case "summary":
      return { section: "brief", params: linkParams({}) };
    case "case":
    default:
      // Case details live on the overview.
      return { section: "overview", params: linkParams({}) };
  }
}
