import type { TaskItem } from "@/lib/types";

/** A task from GET /api/tasks (across all of the person's cases), with the fields the list endpoint adds. */
export interface AllTask extends TaskItem {
  case_id: string;
  assigned_to_name?: string | null;
  updated_at?: string | null;
  version_count?: number;
  last_changed_by?: string | null;
  last_changed_at?: string | null;
  last_change_source?: string | null;
}

/** A task still waiting for a decision: suggested earlier and not yet confirmed. */
export function isUnconfirmedSuggestion(t: Pick<TaskItem, "source" | "ai_confirmed">) {
  return t.source === "ai_suggested" && t.ai_confirmed === false;
}
