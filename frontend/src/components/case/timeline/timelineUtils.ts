import type { TimelineRow } from "@/components/case/facts/types";

export type TimelineKind = "all" | "consultation" | "hearing";

export interface TimelineYear {
  /** "2022", or "undated" for events without a usable date. */
  key: string;
  label: string;
  events: TimelineRow[];
}

/** The date the event belongs to, or null when the record has no usable date. */
export function eventDate(e: TimelineRow): Date | null {
  const raw = e.event_date;
  if (!raw) return null;
  const d = new Date(`${raw.slice(0, 10)}T00:00:00+05:30`);
  return Number.isNaN(d.getTime()) ? null : d;
}

export function precisionOf(e: TimelineRow): "day" | "month" | "year" {
  const p = e.date_precision;
  if (p === "day" || p === "month" || p === "year") return p;
  return e.is_approximate ? "year" : "day";
}

/** "17 Nov 2026", "March 2022" or "2021", written in the reading language. */
export function formatEventDate(e: TimelineRow, locale: string): string {
  const d = eventDate(e);
  if (!d) return e.date_text || "No date";
  const opts: Intl.DateTimeFormatOptions = { timeZone: "Asia/Kolkata" };
  const p = precisionOf(e);
  try {
    if (p === "year") return new Intl.DateTimeFormat(locale, { ...opts, year: "numeric" }).format(d);
    if (p === "month") return new Intl.DateTimeFormat(locale, { ...opts, month: "long", year: "numeric" }).format(d);
    return new Intl.DateTimeFormat(locale, { ...opts, day: "numeric", month: "short", year: "numeric" }).format(d);
  } catch {
    return e.date_text;
  }
}

export function monthKey(e: TimelineRow): string | null {
  const p = precisionOf(e);
  return p !== "year" && e.event_date ? e.event_date.slice(0, 7) : null;
}

export function formatMonth(key: string, locale: string): string {
  const d = new Date(`${key}-01T00:00:00+05:30`);
  try {
    return new Intl.DateTimeFormat(locale, { month: "long", timeZone: "Asia/Kolkata" }).format(d);
  } catch {
    return key;
  }
}

/** Oldest first, grouped by year. Undated events go last. */
export function groupByYear(events: TimelineRow[]): TimelineYear[] {
  const dated = events.filter((e) => eventDate(e));
  const undated = events.filter((e) => !eventDate(e));
  const sorted = [...dated].sort((a, b) => eventDate(a)!.getTime() - eventDate(b)!.getTime());
  const years = new Map<string, TimelineRow[]>();
  for (const e of sorted) {
    const y = e.event_date!.slice(0, 4);
    years.set(y, [...(years.get(y) ?? []), e]);
  }
  const out: TimelineYear[] = Array.from(years.entries()).map(([y, rows]) => ({ key: y, label: y, events: rows }));
  if (undated.length) out.push({ key: "undated", label: "No date", events: undated });
  return out;
}
