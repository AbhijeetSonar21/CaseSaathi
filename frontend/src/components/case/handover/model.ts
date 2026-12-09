"use client";

import * as React from "react";
import { useAuth } from "@/context/AuthContext";
import { guessLanguage } from "../assistant/lang";
import { useCase } from "../CaseContext";
import type { HandoverItem } from "@/lib/types";

/** A handover as the API returns it (`GET /api/handovers/{id}`). */
export interface HandoverRecord extends HandoverItem {
  /** Language the senior wrote the instructions in. */
  language?: string | null;
  senior_name?: string | null;
  junior_name?: string | null;
  recipient_name?: string | null;
  released_by?: string | null;
  released_by_name?: string | null;
  acknowledged_by?: string | null;
  acknowledged_by_name?: string | null;
  updated_at?: string | null;
  /** Written from the case records when the handover is generated. */
  pending_items?: string[] | null;
  key_parties?: string[] | null;
  critical_notes?: string[] | null;
  /** The case package is live while a draft and frozen at release. */
  package_frozen?: boolean;
}

export type HandoverStatus = HandoverItem["status"];

export const STATUS_LABEL: Record<HandoverStatus, string> = {
  draft: "Draft",
  released: "Released",
  acknowledged: "Acknowledged",
};

export const STATUS_TONE: Record<HandoverStatus, "warning" | "info" | "success"> = {
  draft: "warning",
  released: "info",
  acknowledged: "success",
};

/** Names of the people on this case, by user id. */
export function usePeople() {
  const { data } = useCase();
  return React.useMemo(() => {
    const map = new Map<string, { name: string; role: string }>();
    for (const p of data?.participants ?? []) map.set(p.user_id, { name: p.full_name, role: p.user_role });
    return map;
  }, [data?.participants]);
}

export function useMe() {
  const { user, can } = useAuth();
  return { user, isSenior: user?.role === "senior_advocate", canWrite: can("write_handovers") };
}

/** The language a handover's own text is written in (the server's record, else the script it is written in). */
export function handoverLanguage(h: HandoverRecord): string {
  if (h.language) return h.language;
  return guessLanguage(h.senior_instructions || h.case_background);
}

/**
 * The compiled background is stored as one text block:
 *   "<background>\n\nVerified Facts Summary: …\n\nTimeline: …\n\nCritical Notes: a • b • c"
 * Split it back into labelled parts so it reads as a briefing, not a wall of text.
 */
export interface BackgroundPart {
  key: "background" | "facts" | "timeline" | "notes" | "other";
  title: string;
  text: string;
  bullets?: string[];
}

const LEADS: [RegExp, BackgroundPart["key"], string][] = [
  [/^verified facts summary\s*:\s*/i, "facts", "Verified facts"],
  [/^timeline\s*:\s*/i, "timeline", "Timeline"],
  [/^critical notes\s*:\s*/i, "notes", "Points to watch"],
];

export function parseBackground(text?: string | null): BackgroundPart[] {
  const raw = (text ?? "").trim();
  if (!raw) return [];
  const parts: BackgroundPart[] = [];
  const blocks = raw.split(/\n{2,}/);
  blocks.forEach((block, i) => {
    const b = block.trim();
    if (!b) return;
    const lead = LEADS.find(([re]) => re.test(b));
    if (lead) {
      const body = b.replace(lead[0], "").trim();
      const bullets =
        lead[1] === "notes"
          ? body
              .split(/\s*•\s*/)
              .map((s) => s.trim())
              .filter(Boolean)
          : undefined;
      parts.push({ key: lead[1], title: lead[2], text: body, bullets: bullets && bullets.length > 1 ? bullets : undefined });
    } else if (i === 0) {
      parts.push({ key: "background", title: "Background", text: b });
    } else {
      parts.push({ key: "other", title: "", text: b });
    }
  });
  return parts;
}
