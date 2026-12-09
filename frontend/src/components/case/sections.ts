import {
  BookOpenText,
  CalendarRange,
  CheckSquare,
  FilePen,
  FolderOpen,
  Gavel,
  History,
  LayoutDashboard,
  Lightbulb,
  ListChecks,
  MessageSquareText,
  Mic,
  UserRoundCheck,
  Waypoints,
  type LucideIcon,
} from "lucide-react";

export type SectionId =
  | "overview"
  | "map"
  | "insights"
  | "consultations"
  | "brief"
  | "facts"
  | "timeline"
  | "documents"
  | "hearings"
  | "drafting"
  | "tasks"
  | "handover"
  | "client_updates"
  | "activity";

export interface SectionDef {
  id: SectionId;
  label: string;
  icon: LucideIcon;
  group: "main" | "file" | "court" | "people" | "log";
  /** One-line purpose, shown as the section subtitle. */
  description: string;
}

export const SECTION_GROUPS: { id: SectionDef["group"]; label: string | null }[] = [
  { id: "main", label: null },
  { id: "file", label: "Case file" },
  { id: "court", label: "Court" },
  { id: "people", label: "Team & client" },
  { id: "log", label: null },
];

export const SECTIONS: SectionDef[] = [
  { id: "overview", label: "Overview", icon: LayoutDashboard, group: "main", description: "Where the matter stands and what needs attention." },
  { id: "map", label: "Case map", icon: Waypoints, group: "main", description: "The whole matter at a glance: people, issues, facts, papers, dates and gaps, and how they connect." },
  { id: "insights", label: "Insights", icon: Lightbulb, group: "main", description: "What stands out in this matter, next steps, and what your other matters can teach." },
  { id: "consultations", label: "Consultations", icon: Mic, group: "file", description: "Record or dictate, then review the summary before it enters the case file." },
  { id: "brief", label: "Case brief", icon: BookOpenText, group: "file", description: "The structured brief of the matter, built from confirmed consultations." },
  { id: "facts", label: "Facts", icon: ListChecks, group: "file", description: "Every fact with its source. Verify before it is used in drafts or updates." },
  { id: "timeline", label: "Timeline", icon: CalendarRange, group: "file", description: "Verified events in date order." },
  { id: "documents", label: "Documents", icon: FolderOpen, group: "file", description: "Files for this matter. Text in them is searchable from the assistant." },
  { id: "hearings", label: "Hearings", icon: Gavel, group: "court", description: "Hearing history, orders and the next date." },
  { id: "drafting", label: "Drafting", icon: FilePen, group: "court", description: "Court-formatted drafts from the verified record, in your court's format." },
  { id: "tasks", label: "Tasks", icon: CheckSquare, group: "people", description: "Follow-ups, reminders and directions to act on." },
  { id: "handover", label: "Handover", icon: UserRoundCheck, group: "people", description: "Brief a junior with everything they need, in their language." },
  { id: "client_updates", label: "Client updates", icon: MessageSquareText, group: "people", description: "Plain-language updates for the client, approved before sharing." },
  { id: "activity", label: "Activity", icon: History, group: "log", description: "Who changed what, and when." },
];

/** Old ?tab= values still work. */
const LEGACY: Record<string, SectionId> = {
  snapshot: "brief",
  legal_docs: "drafting",
  drafts: "drafting",
  qa: "overview",
  audit: "activity",
  history: "activity",
  log: "activity",
  draft: "drafting",
  documents_tab: "documents",
  docs: "documents",
  updates: "client_updates",
  client: "client_updates",
  handovers: "handover",
  consultation: "consultations",
  sessions: "consultations",
  hearing: "hearings",
  task: "tasks",
  fact: "facts",
  summary: "brief",
};

export function normalizeSection(value: string | null | undefined): SectionId {
  if (!value) return "overview";
  // Accept hyphens and capitals in hand-written links: "client-updates" → "client_updates".
  const key = value.trim().toLowerCase().replace(/-/g, "_");
  if (LEGACY[key]) return LEGACY[key];
  if (LEGACY[value]) return LEGACY[value];
  return (SECTIONS.find((s) => s.id === key)?.id ?? "overview") as SectionId;
}

export function getSection(id: SectionId) {
  return SECTIONS.find((s) => s.id === id)!;
}
