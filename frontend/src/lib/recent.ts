"use client";

import * as React from "react";

const KEY = "casesaathi_recent_cases";
const EVENT = "casesaathi:recent-cases";
const MAX = 6;

export interface RecentCase {
  id: string;
  title: string;
  case_number: string;
}

export function readRecentCases(): RecentCase[] {
  if (typeof window === "undefined") return [];
  try {
    const raw = localStorage.getItem(KEY);
    const list = raw ? (JSON.parse(raw) as RecentCase[]) : [];
    return Array.isArray(list) ? list.filter((c) => c && c.id) : [];
  } catch {
    return [];
  }
}

/** Call when a case workspace is opened. */
export function rememberRecentCase(c: RecentCase) {
  if (typeof window === "undefined" || !c?.id) return;
  const next = [c, ...readRecentCases().filter((x) => x.id !== c.id)].slice(0, MAX);
  localStorage.setItem(KEY, JSON.stringify(next));
  window.dispatchEvent(new CustomEvent(EVENT));
}

/** Call when a case is trashed or deleted. */
export function forgetRecentCase(id: string) {
  if (typeof window === "undefined") return;
  localStorage.setItem(KEY, JSON.stringify(readRecentCases().filter((x) => x.id !== id)));
  window.dispatchEvent(new CustomEvent(EVENT));
}

export function useRecentCases() {
  const [list, setList] = React.useState<RecentCase[]>([]);
  React.useEffect(() => {
    const update = () => setList(readRecentCases());
    update();
    window.addEventListener(EVENT, update);
    window.addEventListener("storage", update);
    return () => {
      window.removeEventListener(EVENT, update);
      window.removeEventListener("storage", update);
    };
  }, []);
  return list;
}

export const ROLE_LABELS: Record<string, string> = {
  senior_advocate: "Senior Advocate",
  junior_advocate: "Junior Advocate",
  paralegal: "Paralegal",
};

export function roleLabel(role?: string | null) {
  return (role && ROLE_LABELS[role]) || "Member";
}

/** Prefill handed from a voice command to the New Case form. */
export const NEW_CASE_PREFILL_KEY = "casesaathi_new_case_prefill";
