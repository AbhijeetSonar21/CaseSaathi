"use client";

import * as React from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useAuth } from "@/context/AuthContext";
import { caseApi, invalidate, useApi } from "@/lib/data";
import type { ApiError } from "@/lib/api";
import type { CaseDetail } from "@/lib/types";
import { useAssistant } from "./assistant/AssistantContext";
import type { AssistantScope } from "./assistant/scope";
import { normalizeSection, type SectionId } from "./sections";

export interface CasePermissions {
  /** Verify / reject facts, confirm summaries. */
  verify: boolean;
  /** Approve client updates, release handovers, finalise drafts. */
  approve: boolean;
  /** Close, reopen, trash, restore. */
  lifecycle: boolean;
  /** Remove a hearing from the court calendar. */
  deleteHearings: boolean;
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
  /** The case assistant (see useAssistant for the full API: scope, width, conversation). */
  assistantOpen: boolean;
  openAssistant: (question?: string, scope?: AssistantScope) => void;
  closeAssistant: () => void;
  /** Language the user wants to read case content in ("original" = as written). */
  readIn: string;
  setReadIn: (lang: string) => void;
}

const CaseContext = React.createContext<CaseContextValue | null>(null);

export function CaseProvider({ caseId, children }: { caseId: string; children: React.ReactNode }) {
  const router = useRouter();
  const params = useSearchParams();
  const { user, can: has } = useAuth();
  const api = React.useMemo(() => caseApi(caseId), [caseId]);
  const { data, error, isLoading, mutate } = useApi<CaseDetail>(api.detail);

  const section = normalizeSection(params.get("tab"));
  const assistant = useAssistant();
  const [readIn, setReadInState] = React.useState<string>("original");

  // Deep link: ?read=te sets the reading language. (?ask=… and ?tab=qa open the assistant: see AssistantProvider.)
  React.useEffect(() => {
    const read = params.get("read");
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

  // What this person's role may do comes from Team & roles (the standard access is the same as it has always been).
  const can: CasePermissions = {
    verify: has("verify_facts"),
    approve: has("approve_client_updates"),
    lifecycle: has("edit_cases") || has("trash_cases"),
    deleteHearings: has("delete_hearings"),
    deletePermanently: has("erase_cases"),
    manageTeam: has("manage_case_team"),
    editDetails: has("edit_cases"),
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
    assistantOpen: assistant.isOpen,
    openAssistant: (question, scope) => assistant.open({ question, scope }),
    closeAssistant: assistant.close,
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
