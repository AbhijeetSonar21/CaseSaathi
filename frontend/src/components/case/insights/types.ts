/**
 * Shapes returned by /api/cases/{id}/insights/*. Everything shown comes from this case's own records; the only
 * outside material is the web research result, which is labelled as such.
 */
import type { UserRole } from "@/lib/types";
import type { Citation } from "../assistant/types";

export type Severity = "info" | "attention" | "important";

/** Same shape as the assistant's Citation, so SourceChip works unchanged. */
export type InsightCitation = Citation;

export type ObservationKind = "contradiction" | "gap" | "inconsistency" | "prepare" | "question";

export interface Observation {
  id: string;
  kind: ObservationKind;
  title: string;
  detail: string;
  severity: Severity;
  citations: InsightCitation[];
}

export type RecommendationKind = "document" | "task" | "filing" | "client" | "preparation" | "research";

export interface Recommendation {
  id: string;
  title: string;
  reason: string;
  due_date: string | null;
  due_label: string | null;
  priority: "high" | "medium" | "low";
  kind: RecommendationKind;
  task_id: string | null;
  sources: InsightCitation[];
}

export interface InsightsPermissions {
  analysis: boolean;
  steps: boolean;
  related: boolean;
  research: boolean;
}

export interface InsightsAnalysis {
  case_id: string;
  generated_at: string | null;
  stale: boolean;
  sample: boolean;
  summary: string;
  observations: Observation[];
  recommendations: Recommendation[];
  permissions: InsightsPermissions;
  ai_label: string;
}

export interface RelatedHearing {
  date: string;
  status: string;
  outcome: string;
}

export interface RelatedMatter {
  case_id: string;
  case_number: string;
  title: string;
  court: string;
  case_type: string;
  status: string;
  client_name: string;
  relevance: "high" | "medium" | "low";
  reasons: string[];
  what_happened: {
    status_line: string;
    hearings: RelatedHearing[];
    filed: string[];
    next_hearing: string | null;
  };
  may_carry_over: string[];
}

export interface RelatedResponse {
  case_id: string;
  matters: RelatedMatter[];
  allowed: boolean;
  note: string | null;
}

export interface ResearchSource {
  title: string;
  url: string;
}

export interface ResearchResult {
  id: string;
  query: string;
  available: boolean;
  sample: boolean;
  message: string | null;
  summary: string;
  sources: ResearchSource[];
  generated_at: string | null;
  label: string;
}

/* -------------------------------------------------------------------------- */

/** What each role may see, used until the server's own answer arrives (the server decides in the end). */
export function defaultPermissions(role?: UserRole | null): InsightsPermissions {
  if (role === "paralegal") return { analysis: false, steps: true, related: false, research: false };
  if (role === "senior_advocate" || role === "junior_advocate") return { analysis: true, steps: true, related: true, research: true };
  return { analysis: false, steps: false, related: false, research: false };
}

const SEVERITY_ORDER: Record<Severity, number> = { important: 0, attention: 1, info: 2 };

export function sortObservations(list: Observation[]): Observation[] {
  return [...list].sort((a, b) => SEVERITY_ORDER[a.severity] - SEVERITY_ORDER[b.severity]);
}

const PRIORITY_ORDER: Record<Recommendation["priority"], number> = { high: 0, medium: 1, low: 2 };

/** Dated steps first (soonest first), then by priority. */
export function sortRecommendations(list: Recommendation[]): Recommendation[] {
  return [...list].sort((a, b) => {
    if (a.due_date && b.due_date && a.due_date !== b.due_date) return a.due_date.localeCompare(b.due_date);
    if (a.due_date && !b.due_date) return -1;
    if (!a.due_date && b.due_date) return 1;
    return PRIORITY_ORDER[a.priority] - PRIORITY_ORDER[b.priority];
  });
}

export const KIND_LABEL: Record<ObservationKind, string> = {
  contradiction: "Doesn't add up",
  inconsistency: "Dates and amounts",
  gap: "Missing",
  prepare: "Points to prepare for",
  question: "Ask the client",
};

export const RELEVANCE_LABEL: Record<RelatedMatter["relevance"], string> = {
  high: "Closely related",
  medium: "Related",
  low: "Some overlap",
};

/** Citations carry their own 1..n marker; renumber defensively so chips never repeat a number. */
export function numbered(citations: InsightCitation[] | undefined | null): InsightCitation[] {
  return (citations ?? []).map((c, i) => ({ ...c, marker: i + 1 }));
}

/* -------------------------------------------------------------------------- */
/* Defensive normalising: a missing list never breaks the page.                */
/* -------------------------------------------------------------------------- */

export function normalizeAnalysis(raw: InsightsAnalysis | undefined | null): InsightsAnalysis | undefined {
  if (!raw) return undefined;
  return {
    ...raw,
    summary: raw.summary ?? "",
    observations: (raw.observations ?? []).map((o) => ({ ...o, detail: o.detail ?? "", citations: o.citations ?? [] })),
    recommendations: (raw.recommendations ?? []).map((r) => ({ ...r, reason: r.reason ?? "", sources: r.sources ?? [] })),
    permissions: raw.permissions ?? { analysis: true, steps: true, related: true, research: true },
    ai_label: raw.ai_label ?? "",
  };
}

export function normalizeRelated(raw: RelatedResponse | undefined | null): RelatedResponse | undefined {
  if (!raw) return undefined;
  return {
    ...raw,
    matters: (raw.matters ?? []).map((m) => ({
      ...m,
      reasons: m.reasons ?? [],
      may_carry_over: m.may_carry_over ?? [],
      what_happened: {
        status_line: m.what_happened?.status_line ?? "",
        hearings: m.what_happened?.hearings ?? [],
        filed: m.what_happened?.filed ?? [],
        next_hearing: m.what_happened?.next_hearing ?? null,
      },
    })),
  };
}

export function normalizeResearch(raw: ResearchResult): ResearchResult {
  return { ...raw, summary: raw.summary ?? "", sources: (raw.sources ?? []).filter((s) => s && s.url), label: raw.label ?? "" };
}
