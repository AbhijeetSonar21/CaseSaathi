import {
  AlertTriangle,
  ArrowLeftRight,
  Briefcase,
  Building2,
  CalendarClock,
  CheckSquare,
  Ellipsis,
  Eye,
  FileQuestion,
  FileSearch,
  FileText,
  Flag,
  Gavel,
  Landmark,
  ListChecks,
  MessageSquareText,
  Mic,
  Scale,
  ShieldCheck,
  Target,
  User,
  UserRoundCheck,
  type LucideIcon,
} from "lucide-react";
import type { ClusterId, EdgeKind } from "./types";

/**
 * Calm, muted tints per cluster (60-30-10: neutrals and navy carry the screen, the royal blue is kept for the selected node).
 * `accent` colours icons and labels, `soft` fills hulls and icon chips, `border` outlines them.
 */
export interface ClusterTone {
  accent: string;
  soft: string;
  border: string;
}

export const CLUSTER_TONE: Record<ClusterId, ClusterTone> = {
  people: { accent: "#475569", soft: "#F1F5F9", border: "#CBD5E1" },
  issues: { accent: "#6B5CA5", soft: "#F5F3FA", border: "#DDD7EE" },
  facts: { accent: "#0F766E", soft: "#EEF7F6", border: "#C9E4E1" },
  evidence: { accent: "#8A5A24", soft: "#FBF6EE", border: "#EADBC2" },
  events: { accent: "#0E7490", soft: "#EDF6F9", border: "#C6E1E9" },
  tasks: { accent: "#3F7A4D", soft: "#F0F7F1", border: "#CDE3D1" },
  risks: { accent: "#A5473E", soft: "#FBF1EF", border: "#EDCFCA" },
};

export const CLUSTER_ORDER: ClusterId[] = ["people", "issues", "facts", "evidence", "events", "tasks", "risks"];

export const NODE_ICON: Record<string, LucideIcon> = {
  case: Scale,
  client: User,
  opposite_party: User,
  party: User,
  advocate: Briefcase,
  judge: Gavel,
  court: Landmark,
  witness: Eye,
  police_station: ShieldCheck,
  counsel: Briefcase,
  official: Building2,
  person: User,
  issue: Scale,
  claim: Flag,
  opposing_claim: Flag,
  relief: Target,
  fact: ListChecks,
  evidence: FileSearch,
  document: FileText,
  consultation: Mic,
  event: CalendarClock,
  hearing: Gavel,
  client_update: MessageSquareText,
  task: CheckSquare,
  handover: UserRoundCheck,
  gap: FileQuestion,
  risk: AlertTriangle,
  contradiction: ArrowLeftRight,
  more: Ellipsis,
};

/** Plain names for what a node is, shown in the side panel. */
export const NODE_TYPE_LABEL: Record<string, string> = {
  case: "The case",
  client: "Client",
  opposite_party: "Opposite party",
  party: "Other party",
  advocate: "Team member",
  judge: "Judge",
  court: "Court",
  witness: "Witness",
  police_station: "Police station",
  counsel: "Counsel",
  official: "Official",
  person: "Person involved",
  issue: "Key issue",
  claim: "Claim",
  opposing_claim: "Opposite party's version",
  relief: "Relief sought",
  fact: "Fact",
  evidence: "Evidence noted",
  document: "Document",
  consultation: "Consultation",
  event: "Event",
  hearing: "Hearing",
  client_update: "Client update",
  task: "Task",
  handover: "Handover",
  gap: "Gap",
  risk: "Needs attention",
  contradiction: "Versions differ",
  more: "More records",
};

export type StatusTone = "success" | "warning" | "danger" | "info" | "neutral";

const STATUS_TONE: Record<string, StatusTone> = {
  verified: "success",
  confirmed: "success",
  completed: "success",
  on_file: "success",
  acknowledged: "success",
  sent: "success",
  approved: "success",
  held: "success",
  unverified: "warning",
  to_confirm: "warning",
  draft: "warning",
  attention: "warning",
  adjourned: "warning",
  overdue: "danger",
  missing: "danger",
  scheduled: "info",
  in_progress: "info",
  pending: "neutral",
  released: "info",
};

export function statusTone(status: string | null): StatusTone {
  return (status && STATUS_TONE[status]) || "neutral";
}

export const TONE_DOT: Record<StatusTone, string> = {
  success: "#15803D",
  warning: "#B45309",
  danger: "#B91C1C",
  info: "#0369A1",
  neutral: "#94A3B8",
};

export const TONE_BADGE: Record<StatusTone, string> = {
  success: "bg-success-soft text-success border-success-border",
  warning: "bg-warning-soft text-warning border-warning-border",
  danger: "bg-danger-soft text-danger border-danger-border",
  info: "bg-info-soft text-info border-info-border",
  neutral: "bg-surface-sunken text-fg-muted border-border",
};

export interface EdgeStyle {
  color: string;
  dash?: string;
  /** How the link reads in the legend. */
  hint: string;
}

export const EDGE_STYLE: Record<EdgeKind, EdgeStyle> = {
  part_of: { color: "#94A3B8", hint: "Belongs to the case" },
  alleges: { color: "#6B5CA5", hint: "Says, claims or asks for" },
  supports: { color: "#0F766E", hint: "Backs up, dates or answers" },
  contradicts: { color: "#B91C1C", dash: "6 4", hint: "Versions that do not agree" },
  evidences: { color: "#8A5A24", hint: "A paper or consultation that shows it" },
  filed_at: { color: "#475569", hint: "Where it was filed or is heard" },
  scheduled: { color: "#0E7490", hint: "Dates, hearings and deadlines" },
  assigned_to: { color: "#3F7A4D", hint: "Who has to act" },
  mentions: { color: "#94A3B8", dash: "2 4", hint: "Named in" },
  flags: { color: "#B45309", dash: "4 3", hint: "A gap or risk that affects it" },
};
