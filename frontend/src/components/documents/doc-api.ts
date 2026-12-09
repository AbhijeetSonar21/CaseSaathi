"use client";

import useSWR from "swr";
import { ApiError, apiFetch } from "@/lib/api";
import { useApi } from "@/lib/data";
import { normalizeLanguage } from "@/lib/languages";

/** `GET /api/documents/{id}/pages`: page count and the text of every page. */
export interface DocumentPagesResponse {
  document_id: string;
  filename: string;
  kind: "pdf" | "word" | "tiff" | "image" | "text" | "other";
  file_type?: string | null;
  page_count: number;
  viewable: boolean;
  view_url: string;
  text_source: "pdf" | "ocr" | "mixed" | "stored" | "none" | string;
  ocr_status?: string | null;
  language?: string | null;
  readable: boolean;
  pages: { page: number; text: string; chars: number }[];
}

export const documentViewPath = (id: string) => `/api/documents/${id}/view`;
export const documentPagesPath = (id: string) => `/api/documents/${id}/pages`;

export function useDocumentPages(id: string | null | undefined) {
  return useApi<DocumentPagesResponse>(id ? documentPagesPath(id) : null, { revalidateOnFocus: false });
}

interface TranslateTextsResponse {
  translations: string[];
  source_language: string;
  target_language: string;
  needs_review: boolean[];
}

const MAX_TEXTS = 100;
const MAX_TOTAL = 110_000;

/** Translate page texts for reading (nothing is changed on the record). */
export function usePageTranslation(caseId: string | undefined, key: string, texts: string[] | null, readIn: string, sourceLanguage?: string | null) {
  const target = readIn === "original" ? null : normalizeLanguage(readIn);
  const same = !!target && !!sourceLanguage && normalizeLanguage(sourceLanguage) === target;
  const active = !!caseId && !!target && !same && !!texts && texts.some((t) => t.trim());
  const swr = useSWR<{ texts: string[]; needsReview: boolean; cut: boolean }, ApiError>(
    active ? ["/api/translate", key, target] : null,
    async () => {
      // Only pages with text are sent, within the server's limits; the rest are marked as left out.
      const idx: number[] = [];
      let total = 0;
      let cut = false;
      for (let i = 0; i < (texts as string[]).length; i++) {
        const t = (texts as string[])[i];
        if (!t.trim()) continue;
        if (idx.length >= MAX_TEXTS || total + t.length > MAX_TOTAL || t.length > 20_000) {
          cut = true;
          continue;
        }
        idx.push(i);
        total += t.length;
      }
      const res = await apiFetch<TranslateTextsResponse>("/api/translate", {
        method: "POST",
        body: JSON.stringify({
          texts: idx.map((i) => (texts as string[])[i]),
          target_language: target,
          source_language: sourceLanguage ? normalizeLanguage(sourceLanguage) : undefined,
          case_id: caseId,
        }),
        timeoutMs: 120_000,
      });
      const out = (texts as string[]).map(() => "");
      idx.forEach((pageIndex, n) => (out[pageIndex] = res.translations[n] ?? ""));
      return { texts: out, needsReview: res.needs_review.some(Boolean), cut };
    },
    { revalidateOnFocus: false, shouldRetryOnError: false },
  );
  return {
    texts: active ? swr.data?.texts ?? null : null,
    needsReview: !!swr.data?.needsReview,
    cut: !!swr.data?.cut,
    loading: active && swr.isLoading,
    error: active ? swr.error ?? null : null,
    retry: () => swr.mutate(),
  };
}
