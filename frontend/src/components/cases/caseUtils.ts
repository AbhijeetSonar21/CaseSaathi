import { daysFromToday, formatDate } from "@/lib/utils";
import type { CaseSummary } from "@/lib/types";

/** The case fields captured by the create / edit form. All values are plain strings (dates as YYYY-MM-DD). */
export interface CaseDraft {
  case_number: string;
  title: string;
  court: string;
  case_type: string;
  judge: string;
  language: string;
  next_hearing_date: string;
  client_name: string;
  client_phone: string;
  client_email: string;
  client_language: string;
}

export type CaseDraftKey = keyof CaseDraft;

export const EMPTY_CASE_DRAFT: CaseDraft = {
  case_number: "",
  title: "",
  court: "",
  case_type: "",
  judge: "",
  language: "hi",
  next_hearing_date: "",
  client_name: "",
  client_phone: "",
  client_email: "",
  client_language: "",
};

export const CASE_TYPE_SUGGESTIONS = [
  "Civil suit",
  "Partition suit",
  "Property / land dispute",
  "Injunction",
  "Recovery suit",
  "Criminal complaint",
  "Bail application",
  "Cheque bounce (NI Act s.138)",
  "Matrimonial / family",
  "Maintenance",
  "Writ petition",
  "Consumer complaint",
  "Commercial dispute",
  "Arbitration",
  "Labour / service matter",
  "Appeal",
];

export const COURT_SUGGESTIONS = [
  "Supreme Court of India",
  "Bombay High Court",
  "Telangana High Court",
  "District Court",
  "Family Court",
  "Consumer Disputes Redressal Commission",
];

/** The 10-digit mobile number inside whatever was typed or spoken (drops +91 / spaces / dashes). */
export function phoneDigits(raw: string): string {
  let d = (raw || "").replace(/\D/g, "");
  if (d.length > 10 && d.startsWith("91")) d = d.slice(2);
  if (d.length > 10 && d.startsWith("0")) d = d.slice(1);
  return d.slice(0, 10);
}

/** "+919820012345" or "+91-9822012345" → "9820012345" for editing. */
export function phoneForEdit(stored?: string | null): string {
  return phoneDigits(stored || "");
}

/** A short, tidy form of a dictated value: no trailing full stop, single spaces. */
export function cleanDictation(text: string): string {
  return text.replace(/\s+/g, " ").trim().replace(/[.。]+$/, "");
}

export function isValidEmail(v: string) {
  return /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(v.trim());
}

export type CaseErrors = Partial<Record<CaseDraftKey, string>>;

/** Client-side checks that mirror the server rules. Returns {} when everything is fine. */
export function validateCaseDraft(d: CaseDraft): CaseErrors {
  const e: CaseErrors = {};
  if (!d.case_number.trim()) e.case_number = "Enter the case number";
  if (!d.title.trim()) e.title = "Enter a title for the matter";
  if (!d.court.trim()) e.court = "Enter the court";
  if (!d.case_type.trim()) e.case_type = "Enter the type of case";
  if (!d.client_name.trim()) e.client_name = "Enter the client's name";
  if (d.client_phone && phoneDigits(d.client_phone).length !== 10) e.client_phone = "Enter a 10-digit mobile number";
  if (d.client_email.trim() && !isValidEmail(d.client_email)) e.client_email = "Enter a valid email address";
  return e;
}

/* -------------------------------------------------------------------------- */
/* Dates                                                                       */
/* -------------------------------------------------------------------------- */

/** Today's date in India as YYYY-MM-DD. */
export function todayIST(): string {
  return new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
}

export function addDaysISO(iso: string, days: number): string {
  const d = new Date(`${iso}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}

/** "Today", "Tomorrow", "in 6 days", "3 days ago". */
export function relativeDay(days: number | null): string {
  if (days === null) return "";
  if (days === 0) return "Today";
  if (days === 1) return "Tomorrow";
  if (days === -1) return "Yesterday";
  if (days > 1 && days < 60) return `in ${days} days`;
  if (days < -1 && days > -60) return `${-days} days ago`;
  const months = Math.round(Math.abs(days) / 30);
  return days > 0 ? `in ${months} months` : `${months} months ago`;
}

export type DateTone = "overdue" | "soon" | "normal" | "none";

export function dateTone(days: number | null, soonWithin = 3): DateTone {
  if (days === null) return "none";
  if (days < 0) return "overdue";
  if (days <= soonWithin) return "soon";
  return "normal";
}

/** "Tue 15 Dec" for compact lists. */
export function formatDayShort(iso?: string | null): string {
  if (!iso) return "";
  const d = new Date(`${iso}T00:00:00+05:30`);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short", timeZone: "Asia/Kolkata" });
}

const MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"];
const WEEKDAYS = ["sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday"];

function pad(n: number) {
  return String(n).padStart(2, "0");
}

function monthIndex(word: string): number {
  const w = word.toLowerCase().slice(0, 3);
  return MONTHS.indexOf(w);
}

/** Choose a year for a day+month said without one: the next time that date comes round. */
function inferYear(month: number, day: number): number {
  const today = todayIST();
  const y = Number(today.slice(0, 4));
  const candidate = `${y}-${pad(month + 1)}-${pad(day)}`;
  return candidate >= today ? y : y + 1;
}

/**
 * Read a date out of dictated or typed words: "15 January 2027", "January 15th", "15/01/2027",
 * "2027-01-15", "tomorrow", "day after tomorrow", "next Friday", "in 2 weeks". Returns YYYY-MM-DD or null.
 */
export function parseSpokenDate(input: string): string | null {
  const text = (input || "").toLowerCase().replace(/,/g, " ").replace(/\s+/g, " ").trim();
  if (!text) return null;
  const today = todayIST();

  let m = /\b(\d{4})-(\d{2})-(\d{2})\b/.exec(text);
  if (m) return `${m[1]}-${m[2]}-${m[3]}`;

  m = /\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})\b/.exec(text);
  if (m) {
    const y = m[3].length === 2 ? 2000 + Number(m[3]) : Number(m[3]);
    return `${y}-${pad(Number(m[2]))}-${pad(Number(m[1]))}`;
  }

  m = /\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?(jan\w*|feb\w*|mar\w*|apr\w*|may|jun\w*|jul\w*|aug\w*|sep\w*|oct\w*|nov\w*|dec\w*)(?:\s+(\d{4}))?/.exec(text);
  if (m && monthIndex(m[2]) >= 0) {
    const mi = monthIndex(m[2]);
    const day = Number(m[1]);
    return `${m[3] ? Number(m[3]) : inferYear(mi, day)}-${pad(mi + 1)}-${pad(day)}`;
  }

  m = /\b(jan\w*|feb\w*|mar\w*|apr\w*|may|jun\w*|jul\w*|aug\w*|sep\w*|oct\w*|nov\w*|dec\w*)\s+(\d{1,2})(?:st|nd|rd|th)?(?:\s+(\d{4}))?/.exec(text);
  if (m && monthIndex(m[1]) >= 0) {
    const mi = monthIndex(m[1]);
    const day = Number(m[2]);
    return `${m[3] ? Number(m[3]) : inferYear(mi, day)}-${pad(mi + 1)}-${pad(day)}`;
  }

  if (/\bday after tomorrow\b/.test(text)) return addDaysISO(today, 2);
  if (/\btomorrow\b/.test(text)) return addDaysISO(today, 1);
  if (/\btoday\b/.test(text)) return today;

  m = /\bin (\d+) (day|days|week|weeks|month|months)\b/.exec(text);
  if (m) {
    const n = Number(m[1]);
    return addDaysISO(today, m[2].startsWith("week") ? n * 7 : m[2].startsWith("month") ? n * 30 : n);
  }

  m = /\b(?:(next|this|coming)\s+)?(sunday|monday|tuesday|wednesday|thursday|friday|saturday)\b/.exec(text);
  if (m) {
    const target = WEEKDAYS.indexOf(m[2]);
    const todayDow = new Date(`${today}T00:00:00Z`).getUTCDay();
    let diff = (target - todayDow + 7) % 7;
    if (diff === 0) diff = 7;
    // "next Friday" said on a Wednesday means the Friday of next week.
    if (m[1] === "next" && target > todayDow) diff += 7;
    return addDaysISO(today, diff);
  }
  return null;
}

/* -------------------------------------------------------------------------- */
/* Case rows                                                                   */
/* -------------------------------------------------------------------------- */

export type CaseBucket = "active" | "closed" | "trash";

export function bucketOf(c: CaseSummary): CaseBucket {
  if (c.deleted_at) return "trash";
  return c.status === "closed" ? "closed" : "active";
}

export interface TeamMember {
  user_id?: string;
  full_name: string;
  role?: string;
}

/** The list endpoint may carry the team on each case (`participants`); absent today, so treat it as optional. */
export function teamOf(c: CaseSummary): TeamMember[] {
  const raw = (c as unknown as { participants?: TeamMember[]; team?: TeamMember[] }).participants ?? (c as unknown as { team?: TeamMember[] }).team;
  return Array.isArray(raw) ? raw.filter((p) => p && p.full_name) : [];
}

export function nextDateLabel(iso?: string | null) {
  const days = daysFromToday(iso);
  return { days, date: iso ? formatDate(iso) : "", rel: relativeDay(days), tone: dateTone(days) };
}

export function caseHeading(c: Pick<CaseSummary, "case_number" | "title">) {
  return `${c.case_number} · ${c.title}`;
}

/** Plain labels for the role a person holds on one case. */
export function caseRoleLabel(role?: string | null): string {
  switch (role) {
    case "lead_advocate":
      return "Lead advocate";
    case "assisting_advocate":
      return "Assisting advocate";
    case "senior_advocate":
      return "Senior advocate";
    case "junior_advocate":
      return "Junior advocate";
    case "paralegal":
      return "Paralegal";
    default:
      return role ? role.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase()) : "Team member";
  }
}
