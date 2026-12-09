import type { CaseFactItem, HearingItem, TaskItem, TimelineEventItem } from "@/lib/types";

/** Who changed it, how and when: returned on every versioned record. */
export interface Provenance {
  version_count?: number;
  last_changed_by?: string | null;
  last_changed_at?: string | null;
  last_change_source?: string | null;
  last_action?: string | null;
}

export interface FactSourceQuote {
  speaker: string;
  language: string;
  original_text: string;
  translated_text?: string | null;
  edited_text?: string | null;
  start_time: number;
  end_time: number;
  source_segment_id?: string;
  consultation_id?: string;
}

export interface FactRow extends Omit<CaseFactItem, "source_quote">, Provenance {
  consultation_id?: string | null;
  verified_by_name?: string | null;
  created_at?: string | null;
  provenance?: "linked" | "missing";
  rejection_reason?: string | null;
  is_edited?: boolean;
  original_statement?: string | null;
  source_quote?: FactSourceQuote | null;
}

export interface TaskRow extends TaskItem, Provenance {
  assigned_to_name?: string | null;
  updated_at?: string | null;
}

export interface TimelineRow extends TimelineEventItem {
  consultation_id?: string | null;
  date_precision?: "day" | "month" | "year" | string;
}

export type HearingRow = HearingItem;

export interface HearingMutationResult extends HearingItem {
  case_next_hearing_date?: string | null;
}
