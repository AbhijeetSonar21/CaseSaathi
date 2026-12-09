"use client";

import { apiFetch } from "@/lib/api";
import { invalidate, useApi } from "@/lib/data";
import type { TemplateSummary } from "./template-types";

/**
 * The firm's default court format for a kind of document, optionally for one court only.
 * It is kept on the server, so everybody in the firm starts from the same layout.
 */
export interface DefaultFormat {
  template: TemplateSummary | null;
  /** "court" = chosen for the case's court, "type" = for the whole kind of document. */
  scope: "court" | "type" | null;
}

export const defaultFormatPath = (docType: string, court?: string | null) =>
  `/api/templates/default?doc_type=${encodeURIComponent(docType)}${court ? `&court=${encodeURIComponent(court)}` : ""}`;

/** The format a new draft of this kind would start in (null while loading or when there is none). */
export function useDefaultFormat(docType: string | null | undefined, court?: string | null, enabled = true) {
  return useApi<DefaultFormat>(enabled && docType ? defaultFormatPath(docType, court) : null, { revalidateOnFocus: false });
}

/** Make a format the default (for one court, or every court when `court` is empty) or stop using it as one. */
export async function setFormatDefault(templateId: string, on: boolean, court?: string | null) {
  const body: Record<string, unknown> = { is_default: on };
  if (on && court !== undefined) body.default_court = (court ?? "").trim();
  const res = await apiFetch<TemplateSummary>(`/api/templates/${templateId}`, { method: "PATCH", body: JSON.stringify(body) });
  await invalidate("/api/templates");
  return res;
}

/** "Default for affidavits" / "Default for affidavits · Pune Civil Court". */
export function defaultLabel(t: Pick<TemplateSummary, "doc_type_label" | "default_court">): { title: string; court: string | null } {
  const kind = (t.doc_type_label ?? "documents").toLowerCase();
  const plural = /s$/.test(kind) ? kind : `${kind}s`;
  return { title: `Default for ${plural}`, court: t.default_court?.trim() || null };
}

/** Defaults used to live in each browser. They live on the server now: forget the old local copy. */
export function dropLocalFormatDefaults() {
  try {
    window.localStorage.removeItem("casesaathi_court_format_defaults");
  } catch {
    /* storage unavailable: nothing to forget */
  }
}
