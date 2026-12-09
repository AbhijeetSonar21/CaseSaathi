"use client";

import * as React from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useAuth } from "@/context/AuthContext";
import { caseApi, invalidate, useApi } from "@/lib/data";
import type { ApiError } from "@/lib/api";
import type { CaseDetail } from "@/lib/types";
import { normalizeSection, type SectionId } from "./sections";

export interface CasePermissions {
  /** Verify / reject facts, confirm summaries. */
  verify: boolean;
  /** Approve client updates, release handovers, finalise drafts. */
  approve: boolean;
  /** Close, reopen, trash, restore. */
  lifecycle: boolean;
  /** Permanently delete. */
  deletePermanently: boolean;
  manageTeam: boolean;
  editDetails: boolean;
}

interface CaseContextValue {
  caseId: string;
  data: CaseDetail | undefined;
  error: ApiError | undefined;
  isLoading: boolean;
  /** Refresh the case header/detail only. */
  refresh: () => Promise<unknown>;
  /** Refresh every cached request for this case. */
  refreshAll: () => Promise<unknown>;
  api: ReturnType<typeof caseApi>;
  can: CasePermissions;
  isClosed: boolean;
  isTrashed: boolean;
  /** Current section (from ?tab=). */
  section: SectionId;
  setSection: (s: SectionId, extra?: Record<string, string | null>) => void;
  /** Unified case assistant panel. */
  assistantOpen: boolean;
  openAssistant: (question?: string) => void;
  closeAssistant: () => void;
  pendingQuestion: string | null;
  consumePendingQuestion: () => string | null;
  /** Language the user wants to read case content in ("original" = as written). */
  readIn: string;
  setReadIn: (lang: string) => void;
}

const CaseContext = React.createContext<CaseContextValue | null>(null);

export function CaseProvider({ caseId, children }: { caseId: string; children: React.ReactNode }) {
  const router = useRouter();
  const params = useSearchParams();
  const { user } = useAuth();
  const api = React.useMemo(() => caseApi(caseId), [caseId]);
  const { data, error, isLoading, mutate } = useApi<CaseDetail>(api.detail);

  const section = normalizeSection(params.get("tab"));
  const [assistantOpen, setAssistantOpen] = React.useState(false);
  const [pendingQuestion, setPendingQuestion] = React.useState<string | null>(null);
  const [readIn, setReadInState] = React.useState<string>("original");

  // Deep links: ?ask=… opens the assistant with a question; ?tab=qa (old links) opens it too; ?read=te sets the reading language.
  React.useEffect(() => {
    const ask = params.get("ask");
    const tab = params.get("tab");
    const read = params.get("read");
    if (ask || tab === "qa") {
      setPendingQuestion(ask || null);
      setAssistantOpen(true);
    }
    if (read) setReadInState(read);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const setSection = React.useCallback(
    (s: SectionId, extra?: Record<string, string | null>) => {
      const q = new URLSearchParams(Array.from(params.entries()));
      q.set("tab", s);
      q.delete("ask");
      if (extra) for (const [k, v] of Object.entries(extra)) v === null ? q.delete(k) : q.set(k, v);
      router.push(`/cases/${caseId}?${q.toString()}`, { scroll: false });
    },
    [params, router, caseId],
  );

  const role = user?.role;
  const can: CasePermissions = {
    verify: role === "senior_advocate" || role === "junior_advocate",
    approve: role === "senior_advocate",
    lifecycle: role === "senior_advocate" || role === "junior_advocate",
    deletePermanently: role === "senior_advocate",
    manageTeam: role === "senior_advocate",
    editDetails: role === "senior_advocate" || role === "junior_advocate",
  };

  const value: CaseContextValue = {
    caseId,
    data,
    error,
    isLoading,
    refresh: () => mutate(),
    refreshAll: () => invalidate(`/api/cases/${caseId}`),
    api,
    can,
    isClosed: data?.status === "closed",
    isTrashed: !!data?.deleted_at,
    section,
    setSection,
    assistantOpen,
    openAssistant: (q) => {
      setPendingQuestion(q ?? null);
      setAssistantOpen(true);
    },
    closeAssistant: () => setAssistantOpen(false),
    pendingQuestion,
    consumePendingQuestion: () => {
      const q = pendingQuestion;
      setPendingQuestion(null);
      return q;
    },
    readIn,
    setReadIn: setReadInState,
  };

  return <CaseContext.Provider value={value}>{children}</CaseContext.Provider>;
}

export function useCase() {
  const ctx = React.useContext(CaseContext);
  if (!ctx) throw new Error("useCase must be used inside CaseProvider");
  return ctx;
}
