import type { HearingRow } from "@/components/case/facts/types";
import { daysFromToday, formatDate } from "@/lib/utils";

/** The first line of a hearing's notes holds its purpose when it is short; anything longer is plain notes. */
export function splitNotes(notes?: string | null): { purpose: string; rest: string } {
  const text = (notes ?? "").trim();
  if (!text) return { purpose: "", rest: "" };
  const [first, ...others] = text.split("\n");
  if (first.length > 140) return { purpose: "", rest: text };
  return { purpose: first.trim(), rest: others.join("\n").trim() };
}

/** For display: dates written as 2026-12-09 inside a purpose read as "9 Dec 2026". */
export function displayPurpose(purpose: string): string {
  return purpose.replace(/\b(\d{4}-\d{2}-\d{2})\b/g, (m) => formatDate(m, m));
}

export const HEARING_STATUS_OPTIONS = [
  { value: "scheduled", label: "Scheduled" },
  { value: "completed", label: "Heard" },
  { value: "adjourned", label: "Adjourned" },
];

export const HEARING_STATUS_LABEL: Record<string, string> = {
  scheduled: "Scheduled",
  completed: "Heard",
  adjourned: "Adjourned",
};

export const HEARING_STATUS_TONE: Record<string, "info" | "success" | "warning" | "neutral"> = {
  scheduled: "info",
  completed: "success",
  adjourned: "warning",
};

/** Upcoming = still scheduled on or after today (India time). Everything else is history. */
export function isUpcoming(h: Pick<HearingRow, "status" | "hearing_date">): boolean {
  if (h.status !== "scheduled") return false;
  const d = daysFromToday(h.hearing_date);
  return d !== null && d >= 0;
}

/** A hearing that was scheduled, whose date has gone by, and that nobody has recorded yet. */
export function isOverdueUpdate(h: Pick<HearingRow, "status" | "hearing_date">): boolean {
  if (h.status !== "scheduled") return false;
  const d = daysFromToday(h.hearing_date);
  return d !== null && d < 0;
}

export function splitHearings(list: HearingRow[]) {
  const upcoming = list.filter(isUpcoming).sort((a, b) => a.hearing_date.localeCompare(b.hearing_date));
  const past = list.filter((h) => !isUpcoming(h)).sort((a, b) => b.hearing_date.localeCompare(a.hearing_date));
  return { upcoming, past };
}

export const EXAMPLE_DICTATION =
  "Today before the court, opposing counsel asked for time to file a reply to our injunction application. The judge directed both sides to file the survey sketch and the 7/12 extract within 10 days. Interim status quo order continued until the next date, which is in two weeks. Pending: collect the certified 7/12 extract from the tehsildar office and file the compliance affidavit.";
