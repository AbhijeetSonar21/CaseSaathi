"use client";

import * as React from "react";
import { apiFetch, errorMessage } from "@/lib/api";
import { useApi } from "@/lib/data";
import { normalizeAnalysis, normalizeRelated, normalizeResearch, type InsightsAnalysis, type RelatedResponse, type ResearchResult } from "./types";

export const insightsApi = (caseId: string) => ({
  analysis: `/api/cases/${caseId}/insights/analysis`,
  related: `/api/cases/${caseId}/insights/related`,
  research: `/api/cases/${caseId}/insights/research`,
});

/** Stages shown while the analysis is prepared (on this computer it takes 10 to 25 seconds). */
export const STAGES = [
  "Reading the case file…",
  "Checking dates, amounts and documents…",
  "Looking at your other matters…",
  "Preparing next steps…",
];

const STAGE_MS = 4500;

/** Index of the stage to show: advances on a timer while `active`, then holds on the last one. */
export function useStage(active: boolean): number {
  const [stage, setStage] = React.useState(0);
  React.useEffect(() => {
    if (!active) {
      setStage(0);
      return;
    }
    const t = setInterval(() => setStage((s) => Math.min(s + 1, STAGES.length - 1)), STAGE_MS);
    return () => clearInterval(t);
  }, [active]);
  return stage;
}

export function useAnalysis(caseId: string) {
  const api = insightsApi(caseId);
  const { data: raw, error, isLoading, mutate } = useApi<InsightsAnalysis>(api.analysis);
  const data = React.useMemo(() => normalizeAnalysis(raw), [raw]);
  const [preparing, setPreparing] = React.useState(false);
  const [prepareError, setPrepareError] = React.useState<string | null>(null);

  const prepare = React.useCallback(async () => {
    setPreparing(true);
    setPrepareError(null);
    try {
      const fresh = await apiFetch<InsightsAnalysis>(api.analysis, { method: "POST", timeoutMs: 170_000 });
      await mutate(fresh, { revalidate: false });
    } catch (err) {
      setPrepareError(errorMessage(err, "The insights couldn't be prepared just now. Please try again."));
    } finally {
      setPreparing(false);
    }
  }, [api.analysis, mutate]);

  return { data, error, isLoading, preparing, prepareError, prepare, reload: () => mutate() };
}

export function useRelated(caseId: string, enabled: boolean) {
  const api = insightsApi(caseId);
  const res = useApi<RelatedResponse>(enabled ? api.related : null);
  const data = React.useMemo(() => normalizeRelated(res.data), [res.data]);
  return { ...res, data };
}

export function useResearch(caseId: string, enabled: boolean) {
  const api = insightsApi(caseId);
  const { data, mutate } = useApi<{ items: ResearchResult[] }>(enabled ? api.research : null);
  const [running, setRunning] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [current, setCurrent] = React.useState<ResearchResult | null>(null);

  const run = React.useCallback(
    async (query: string) => {
      setRunning(true);
      setError(null);
      try {
        const body = query.trim() ? { query: query.trim() } : {};
        const res = await apiFetch<ResearchResult>(api.research, { method: "POST", body: JSON.stringify(body), timeoutMs: 90_000 });
        setCurrent(normalizeResearch(res));
        void mutate();
      } catch (err) {
        setError(errorMessage(err, "The search couldn't be completed just now. Please try again."));
      } finally {
        setRunning(false);
      }
    },
    [api.research, mutate],
  );

  const earlier = React.useMemo(() => (data?.items ?? []).map(normalizeResearch), [data?.items]);
  // What to show: the result just fetched, else the newest saved one.
  const shown = current ?? earlier[0] ?? null;
  return { earlier, shown, setCurrent, running, error, run };
}
