/** Response of GET /api/home: what is waiting, what was handed over, what the team did lately. */

export type WaitingKind = "summary" | "draft" | "client_update" | "facts" | "handover";

export interface WaitingItem {
  kind: WaitingKind;
  id: string;
  /** Case workspace section to open (?tab=). */
  tab: string;
  title: string;
  detail?: string;
  at?: string | null;
  /** Created by the person asking (a draft they started, a handover they wrote). */
  mine?: boolean;
  count?: number;
  language?: string;
  case_id: string;
  case_number: string;
  case_title: string;
}

export interface HandoverToRead {
  id: string;
  tab: string;
  title: string;
  detail?: string;
  released_at?: string | null;
  case_id: string;
  case_number: string;
  case_title: string;
}

export interface TeamActivityItem {
  id: string;
  who: string;
  role: string;
  what: string;
  case_id?: string | null;
  case_number?: string | null;
  case_title?: string | null;
  at?: string | null;
}

export interface HomeData {
  today: string;
  waiting: WaitingItem[];
  handovers: HandoverToRead[];
  recent: TeamActivityItem[];
}

/**
 * How many things wait on this person, counted the way the Today page lists them (so the sidebar and the page agree).
 * A senior counts decisions (plus one line for suggested tasks to review); a junior counts handovers to read and
 * what there is to prepare. A paralegal's count (documents to collect) comes from the case list, not from here.
 */
export function waitingCount(role: string | undefined, home: HomeData | undefined, hasSuggestedTasks: boolean): number {
  if (!home) return 0;
  if (role === "senior_advocate") return home.waiting.length + (hasSuggestedTasks ? 1 : 0);
  if (role === "junior_advocate") return home.handovers.length + home.waiting.filter((w) => w.kind === "draft" || w.kind === "summary" || w.kind === "facts").length;
  return 0;
}
