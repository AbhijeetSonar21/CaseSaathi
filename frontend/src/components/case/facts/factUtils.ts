import type { FactRow } from "./types";

export type FactFilter = "unverified" | "verified" | "rejected" | "all";

export const STATUS_LABEL: Record<string, string> = {
  unverified: "To verify",
  verified: "Verified",
  rejected: "Rejected",
};

/** Mirrors the server rule for "unclear" facts (placeholders and very short filler without any number). */
export function isNoise(f: FactRow): boolean {
  if (f.verification_status !== "unverified") return false;
  const text = (f.statement || "").trim();
  if (text.toLowerCase() === "(no speech detected)") return true;
  const words = text.split(/\s+/).filter(Boolean);
  return words.length < 4 && (f.category === "fact" || f.category === "claim") && !/\d/.test(text);
}

/** Facts that can safely be verified together: they have a transcript line and were not flagged as needing confirmation. */
export function bulkEligible(f: FactRow): boolean {
  return f.verification_status === "unverified" && f.source_basis !== "missing_needs_confirmation" && f.provenance !== "missing" && !!f.source_quote;
}

const ACTION_VERB: Record<string, string> = {
  verified: "Verified",
  rejected: "Rejected",
  edited: "Edited",
  restored: "Restored",
  created: "Added",
  reopened: "Sent back for checking",
  deleted: "Removed",
};

export interface ChangeLine {
  verb: string;
  name?: string | null;
  at?: string | null;
  source?: string | null;
}

/** One line that says who last did what to this fact, falling back to where it came from. */
export function changeLine(f: FactRow): ChangeLine {
  if (f.last_action && (f.last_changed_by || f.last_changed_at)) {
    const aiMade = f.last_action === "created" && !f.last_changed_by;
    if (aiMade) return { verb: "Extracted from the consultation", at: f.last_changed_at ?? f.created_at };
    return {
      verb: ACTION_VERB[f.last_action] ?? "Edited",
      name: f.last_changed_by,
      at: f.last_changed_at,
      source: f.last_change_source && !["ai", "restore"].includes(f.last_change_source) ? f.last_change_source : null,
    };
  }
  if (f.verified_by_name || f.verified_at) {
    return {
      verb: f.verification_status === "rejected" ? "Rejected" : "Verified",
      name: f.verified_by_name,
      at: f.verified_at,
    };
  }
  return { verb: "Extracted from the consultation", at: f.created_at };
}
