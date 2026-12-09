"use client";

import { ApiError, UNAUTHORIZED_EVENT, errorMessage, getApiBaseUrl, getStoredToken } from "@/lib/api";
import { useApi } from "@/lib/data";
import type {
  DocFinding,
  DocIR,
  DocOp,
  DocTypesResponse,
  DraftFull,
  DraftSummary,
  EditSourceKind,
  ReviseResponse,
} from "./draft-types";

/* -------------------------------------------------------------------------- */
/* paths                                                                       */
/* -------------------------------------------------------------------------- */

export const draftPaths = (caseId: string) => ({
  list: `/api/cases/${caseId}/legal-docs`,
  generate: `/api/cases/${caseId}/legal-docs/generate`,
  one: (id: string) => `/api/cases/${caseId}/legal-docs/${id}`,
  revise: (id: string) => `/api/cases/${caseId}/legal-docs/${id}/revise`,
  translate: (id: string) => `/api/cases/${caseId}/legal-docs/${id}/translate`,
  finalize: (id: string) => `/api/cases/${caseId}/legal-docs/${id}/finalize`,
  reopen: (id: string) => `/api/cases/${caseId}/legal-docs/${id}/reopen`,
  lint: (id: string) => `/api/cases/${caseId}/legal-docs/${id}/lint`,
  previewPdf: (id: string) => `/api/cases/${caseId}/legal-docs/${id}/preview.pdf`,
  export: (id: string, format: "docx" | "pdf" | "txt") => `/api/cases/${caseId}/legal-docs/${id}/export?format=${format}`,
});

export const DOC_TYPES_PATH = "/api/legal-doc-types";

/* -------------------------------------------------------------------------- */
/* errors that keep the server's code and extras                                */
/* -------------------------------------------------------------------------- */

export class DocApiError extends ApiError {
  code: string;
  body: Record<string, unknown>;
  constructor(message: string, status: number, code: string, body: Record<string, unknown>) {
    super(message, status, body);
    this.name = "DocApiError";
    this.code = code;
    this.body = body;
  }
  get findings(): DocFinding[] {
    return Array.isArray(this.body.findings) ? (this.body.findings as DocFinding[]) : [];
  }
  get unacknowledged(): string[] {
    return Array.isArray(this.body.unacknowledged) ? (this.body.unacknowledged as string[]) : [];
  }
  get isStale() {
    return this.code === "stale_version";
  }
}

const FALLBACK: Record<number, string> = {
  400: "That request couldn't be processed.",
  401: "Your session has ended. Please sign in again.",
  403: "You don't have access to this.",
  404: "We couldn't find that. It may have been moved or deleted.",
  409: "This was changed by someone else. Reload to see the latest version.",
  413: "That is too large.",
  422: "Some details are missing or invalid.",
  429: "Too many requests right now. Please wait a moment and try again.",
  500: "Something went wrong on our side. Please try again.",
  502: "The service is temporarily unavailable. Please try again.",
  503: "The service is busy right now. Please try again in a moment.",
  504: "That took too long. Please try again.",
};

interface DocFetchOptions {
  method?: "GET" | "POST" | "PATCH" | "DELETE";
  body?: unknown;
  timeoutMs?: number;
  signal?: AbortSignal;
  blob?: boolean;
}

/** fetch with the user's sign-in, returning JSON (or a Blob), throwing DocApiError with the server's code. */
export async function docFetch<T>(path: string, opts: DocFetchOptions = {}): Promise<T> {
  const { method = "GET", body, timeoutMs = 120_000, signal, blob } = opts;
  const token = getStoredToken();
  const headers = new Headers();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (body !== undefined) headers.set("Content-Type", "application/json");
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  if (signal) {
    if (signal.aborted) ctrl.abort();
    else signal.addEventListener("abort", () => ctrl.abort(), { once: true });
  }
  let res: Response;
  try {
    res = await fetch(`${getApiBaseUrl()}${path}`, { method, headers, body: body !== undefined ? JSON.stringify(body) : undefined, signal: ctrl.signal });
  } catch (err) {
    clearTimeout(timer);
    if (signal?.aborted) throw err;
    if ((err as Error)?.name === "AbortError") throw new ApiError("That took too long. Please try again.", 504);
    throw new ApiError("Can't reach CaseSaathi. Check your connection and try again.", 0);
  }
  clearTimeout(timer);
  if (!res.ok) {
    let parsed: Record<string, unknown> = {};
    try {
      const j = await res.json();
      parsed = typeof j === "object" && j ? (j as Record<string, unknown>) : {};
    } catch {
      /* non-JSON error */
    }
    if (res.status === 401 && token && typeof window !== "undefined") window.dispatchEvent(new CustomEvent(UNAUTHORIZED_EVENT));
    let message = typeof parsed.detail === "string" ? parsed.detail : "";
    if (!message && Array.isArray(parsed.detail)) message = "Some details are missing or invalid.";
    throw new DocApiError(message || FALLBACK[res.status] || `Request failed (${res.status})`, res.status, String(parsed.code ?? ""), parsed);
  }
  if (blob) return (await res.blob()) as unknown as T;
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  return (text ? JSON.parse(text) : undefined) as T;
}

/* -------------------------------------------------------------------------- */
/* reads                                                                       */
/* -------------------------------------------------------------------------- */

export function useDocTypes() {
  return useApi<DocTypesResponse>(DOC_TYPES_PATH);
}

export function useDraftList(caseId: string) {
  return useApi<DraftSummary[]>(draftPaths(caseId).list);
}

/* -------------------------------------------------------------------------- */
/* writes                                                                      */
/* -------------------------------------------------------------------------- */

export interface GenerateBody {
  doc_type: string;
  language?: string;
  template_id?: string | null;
  /** Write it in the standard layout even when a default court format exists. */
  no_template?: boolean;
  custom_instructions?: string;
  deponent_name?: string;
}

export const generateDraft = (caseId: string, body: GenerateBody, signal?: AbortSignal) =>
  docFetch<DraftFull>(draftPaths(caseId).generate, { method: "POST", body, timeoutMs: 180_000, signal });

export const fetchDraft = (caseId: string, id: string, lint = true) =>
  docFetch<DraftFull>(`${draftPaths(caseId).one(id)}${lint ? "" : "?lint=false"}`);

export interface SaveBody {
  base_version: number;
  source?: EditSourceKind;
  note?: string;
  title?: string;
  ir?: DocIR;
  ops?: DocOp[];
  template_id?: string;
  clear_template?: boolean;
}

export const saveDraft = (caseId: string, id: string, body: SaveBody) =>
  docFetch<DraftFull>(draftPaths(caseId).one(id), { method: "PATCH", body, timeoutMs: 60_000 });

export interface ReviseBody {
  base_version?: number;
  block_ids?: string[];
  selection?: { block_id: string; start: number; end: number; text?: string };
  instruction?: string;
  action?: "rephrase" | "formal" | "shorter" | "longer" | "fix_grammar" | "translate" | "custom";
  target_language?: string;
  replace_with?: string;
}

export const reviseDraft = (caseId: string, id: string, body: ReviseBody, signal?: AbortSignal) =>
  docFetch<ReviseResponse>(draftPaths(caseId).revise(id), { method: "POST", body, timeoutMs: 90_000, signal });

export const translateDraft = (caseId: string, id: string, target_language: string) =>
  docFetch<DraftFull>(draftPaths(caseId).translate(id), { method: "POST", body: { target_language }, timeoutMs: 180_000 });

export const finalizeDraft = (caseId: string, id: string, body: { base_version?: number; acknowledge?: string[]; acknowledge_all?: boolean; note?: string }) =>
  docFetch<DraftFull>(draftPaths(caseId).finalize(id), { method: "POST", body, timeoutMs: 60_000 });

export const reopenDraft = (caseId: string, id: string, body: { base_version?: number; note?: string } = {}) =>
  docFetch<DraftFull>(draftPaths(caseId).reopen(id), { method: "POST", body });

export const deleteDraft = (caseId: string, id: string) => docFetch<{ deleted: boolean; id: string }>(draftPaths(caseId).one(id), { method: "DELETE" });

export const fetchPreviewPdf = (caseId: string, id: string, signal?: AbortSignal) =>
  docFetch<Blob>(draftPaths(caseId).previewPdf(id), { blob: true, timeoutMs: 120_000, signal });

export function draftErrorMessage(err: unknown, fallback?: string) {
  return errorMessage(err, fallback);
}
