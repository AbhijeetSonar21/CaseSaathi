import type { BriefInfo, CaseSnapshotData, SnapshotItem } from "@/lib/types";

/** Newest first. */
export function sortBriefs(briefs: BriefInfo[] | undefined): BriefInfo[] {
  return [...(briefs ?? [])].sort((a, b) => String(b.created_at ?? "").localeCompare(String(a.created_at ?? "")));
}

export const isDraft = (b: BriefInfo) => b.summary_status === "draft";
export const isConfirmed = (b: BriefInfo) => b.summary_status === "confirmed";

export function hasSnapshot(b?: BriefInfo | null): boolean {
  const s = b?.structured_snapshot?.snapshot;
  return !!s && typeof s === "object" && Object.keys(s).length > 0;
}

/* ---- editing helpers: lists become one line per item ---- */

export function listToLines(list: string[] | undefined | null): string {
  return (list ?? []).join("\n");
}

export function linesToList(text: string): string[] {
  return text
    .split("\n")
    .map((l) => l.replace(/^\s*[-•*]\s+/, "").trim())
    .filter(Boolean);
}

export function itemsToLines(items: SnapshotItem[] | undefined | null): string {
  return (items ?? []).map((i) => i.statement).join("\n");
}

/**
 * Turns edited lines back into items. Items keep their source (transcript line and timing) when their
 * wording is edited in place or left alone; lines that are new have no source of their own.
 */
export function linesToItems(text: string, original: SnapshotItem[]): SnapshotItem[] {
  const lines = linesToList(text);
  if (lines.length === original.length) return lines.map((statement, i) => ({ ...original[i], statement }));
  const pool = [...original];
  return lines.map((statement) => {
    const at = pool.findIndex((o) => o.statement.trim() === statement);
    if (at >= 0) return pool.splice(at, 1)[0];
    return { statement, source_basis: "explicitly_mentioned" } as SnapshotItem;
  });
}

export type SnapshotKey = keyof CaseSnapshotData;
