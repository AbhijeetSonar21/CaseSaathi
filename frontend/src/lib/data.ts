"use client";

/**
 * Data layer: SWR over apiFetch.
 *
 *   const { data, error, isLoading, mutate } = useApi<CaseSummary[]>("/api/cases");
 *
 * - Each screen loads only what it shows, and refreshes only what an action changed
 *   (invalidate("/api/cases/123/tasks")), instead of reloading the whole case.
 * - Errors are ApiError with a user-safe message.
 */

import useSWR, { mutate as globalMutate, type SWRConfiguration } from "swr";
import { apiFetch, ApiError } from "@/lib/api";

export const fetcher = <T,>(path: string) => apiFetch<T>(path);

export function useApi<T>(path: string | null | undefined | false, config?: SWRConfiguration<T, ApiError>) {
  return useSWR<T, ApiError>(path || null, fetcher, {
    revalidateOnFocus: false,
    shouldRetryOnError: (err: unknown) => !(err instanceof ApiError) || err.status >= 500 || err.status === 0,
    errorRetryCount: 2,
    keepPreviousData: true,
    ...config,
  });
}

/** Revalidate every cached request whose path starts with any of the prefixes. */
export function invalidate(...prefixes: string[]) {
  return globalMutate((key) => typeof key === "string" && prefixes.some((p) => key === p || key.startsWith(p.endsWith("/") ? p : p + "/") || key.startsWith(p + "?")));
}

/** Canonical API paths for a case, so screens agree on cache keys. */
export const caseApi = (caseId: string) => ({
  detail: `/api/cases/${caseId}`,
  participants: `/api/cases/${caseId}/participants`,
  consultations: `/api/cases/${caseId}/consultations`,
  facts: `/api/cases/${caseId}/facts`,
  timeline: `/api/cases/${caseId}/timeline`,
  hearings: `/api/cases/${caseId}/hearings`,
  tasks: `/api/cases/${caseId}/tasks`,
  documents: `/api/cases/${caseId}/documents`,
  legalDocs: `/api/cases/${caseId}/legal-docs`,
  handovers: `/api/cases/${caseId}/handovers`,
  clientUpdates: `/api/cases/${caseId}/client-updates`,
  history: (entityType?: string, entityId?: string) => {
    const q = new URLSearchParams();
    if (entityType) q.set("entity_type", entityType);
    if (entityId) q.set("entity_id", entityId);
    const s = q.toString();
    return `/api/cases/${caseId}/history${s ? `?${s}` : ""}`;
  },
  activity: `/api/cases/${caseId}/activity`,
});

/** Refresh everything cached for one case (use sparingly; prefer targeted invalidate). */
export function invalidateCase(caseId: string) {
  return invalidate(`/api/cases/${caseId}`);
}
