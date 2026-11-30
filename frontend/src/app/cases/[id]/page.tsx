"use client";

import React, { Suspense, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import {
  Archive,
  ArrowLeft,
  Calendar,
  CheckCircle2,
  CheckSquare,
  FileText,
  FileWarning,
  HelpCircle,
  Lock,
  Mic,
  RefreshCw,
  RotateCcw,
  ShieldCheck,
  Sparkles,
  Trash2,
  UserPlus,
  Users,
  Volume2,
  X,
} from "lucide-react";
import AppShell from "@/components/AppShell";
import AudioConsultationPanel from "@/components/AudioConsultationPanel";
import VerificationSplitView from "@/components/VerificationSplitView";
import DraftDocumentsTab from "@/components/tabs/DraftDocumentsTab";
import HearingsTab from "@/components/tabs/HearingsTab";
import TasksTab from "@/components/tabs/TasksTab";
import DocumentsTab from "@/components/tabs/DocumentsTab";
import CaseQATab from "@/components/tabs/CaseQATab";
import HandoverTab from "@/components/tabs/HandoverTab";
import ClientUpdatesTab from "@/components/tabs/ClientUpdatesTab";
import { useAuth } from "@/context/AuthContext";
import { apiFetch, formatTimeMMSS, getApiBaseUrl, getStoredToken } from "@/lib/api";
import {
  BriefInfo,
  CaseDetail,
  CaseFactItem,
  ClientUpdateItem,
  ConsultationItem,
  DocumentItem,
  GeneratedDocItem,
  HandoverItem,
  HearingItem,
  SnapshotItem,
  TaskItem,
  TimelineEventItem,
  UserProfile,
} from "@/lib/types";

type TabId =
  | "overview"
  | "consultations"
  | "snapshot"
  | "facts"
  | "timeline"
  | "legal_docs"
  | "hearings"
  | "documents"
  | "tasks"
  | "handover"
  | "qa"
  | "client_updates";

const TABS: Array<{ id: TabId; label: string }> = [
  { id: "overview", label: "Overview" },
  { id: "consultations", label: "Consultations" },
  { id: "snapshot", label: "Case Snapshot" },
  { id: "facts", label: "Facts" },
  { id: "timeline", label: "Timeline" },
  { id: "legal_docs", label: "Draft Documents" },
  { id: "hearings", label: "Hearings" },
  { id: "documents", label: "Documents" },
  { id: "tasks", label: "Tasks" },
  { id: "handover", label: "Handover" },
  { id: "qa", label: "Case Q&A" },
  { id: "client_updates", label: "Client Updates" },
];

function CaseWorkspaceInner() {
  const params = useParams<{ id: string }>();
  const searchParams = useSearchParams();
  const router = useRouter();
  const { user, loading: authLoading } = useAuth();

  const caseId = params.id;
  const initialTab = (searchParams.get("tab") as TabId) || "overview";

  const [activeTab, setActiveTab] = useState<TabId>(initialTab);
  const [caseDetail, setCaseDetail] = useState<CaseDetail | null>(null);
  const [consultations, setConsultations] = useState<ConsultationItem[]>([]);
  const [selectedConsult, setSelectedConsult] = useState<ConsultationItem | null>(
    null
  );
  const [facts, setFacts] = useState<CaseFactItem[]>([]);
  const [timeline, setTimeline] = useState<TimelineEventItem[]>([]);
  const [legalDocs, setLegalDocs] = useState<GeneratedDocItem[]>([]);
  const [hearings, setHearings] = useState<HearingItem[]>([]);
  const [documents, setDocuments] = useState<DocumentItem[]>([]);
  const [tasks, setTasks] = useState<TaskItem[]>([]);
  const [handovers, setHandovers] = useState<HandoverItem[]>([]);
  const [clientUpdates, setClientUpdates] = useState<ClientUpdateItem[]>([]);
  const [audioBlobUrl, setAudioBlobUrl] = useState<string | null>(null);
  const [firmUsers, setFirmUsers] = useState<UserProfile[]>([]);
  const [selectedUserIdToAdd, setSelectedUserIdToAdd] = useState("");
  const [addingParticipant, setAddingParticipant] = useState(false);
  const [lifecycleBusy, setLifecycleBusy] = useState(false);
  const [summaryEditMap, setSummaryEditMap] = useState<Record<string, string>>({});
  const [summaryGuidance, setSummaryGuidance] = useState("");
  const [confirmingSummary, setConfirmingSummary] = useState(false);
  const [regeneratingSummary, setRegeneratingSummary] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadAllCaseData = useCallback(async () => {
    if (!caseId) return;
    try {
      const [
        detail,
        consults,
        factList,
        tlList,
        hrList,
        docList,
        taskList,
        hoList,
        updList,
        legalDocList,
      ] = await Promise.all([
        apiFetch<CaseDetail>(`/api/cases/${caseId}`),
        apiFetch<ConsultationItem[]>(`/api/cases/${caseId}/consultations`),
        apiFetch<CaseFactItem[]>(`/api/cases/${caseId}/facts`),
        apiFetch<TimelineEventItem[]>(`/api/cases/${caseId}/timeline`),
        apiFetch<HearingItem[]>(`/api/cases/${caseId}/hearings`),
        apiFetch<DocumentItem[]>(`/api/cases/${caseId}/documents`),
        apiFetch<TaskItem[]>(`/api/cases/${caseId}/tasks`),
        apiFetch<HandoverItem[]>(`/api/cases/${caseId}/handovers`),
        apiFetch<ClientUpdateItem[]>(`/api/cases/${caseId}/client-updates`),
        apiFetch<GeneratedDocItem[]>(`/api/cases/${caseId}/legal-docs`),
      ]);
      setCaseDetail(detail);
      setConsultations(consults);
      setFacts(factList);
      setTimeline(tlList);
      setHearings(hrList);
      setDocuments(docList);
      setTasks(taskList);
      setHandovers(hoList);
      setClientUpdates(updList);
      setLegalDocs(legalDocList);

      if (consults[0]) {
        const fullC = await apiFetch<ConsultationItem>(
          `/api/consultations/${consults[0].id}`
        );
        setSelectedConsult(fullC);
      }
      const users = await apiFetch<UserProfile[]>("/api/auth/users").catch(
        () => []
      );
      setFirmUsers(users);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load case");
    } finally {
      setLoading(false);
    }
  }, [caseId]);

  useEffect(() => {
    if (!authLoading && !user) {
      router.replace("/login");
      return;
    }
    if (user) {
      loadAllCaseData();
    }
  }, [authLoading, user, router, loadAllCaseData]);

  const handleSelectConsultation = async (cId: string) => {
    setAudioBlobUrl(null);
    const full = await apiFetch<ConsultationItem>(`/api/consultations/${cId}`);
    setSelectedConsult(full);
  };

  const handlePlayAudio = async (cId: string) => {
    const token = getStoredToken();
    const res = await fetch(`${getApiBaseUrl()}/api/consultations/${cId}/audio`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!res.ok) return;
    const blob = await res.blob();
    setAudioBlobUrl(URL.createObjectURL(blob));
  };

  const handleAddParticipant = async () => {
    if (!selectedUserIdToAdd) return;
    const targetUser = firmUsers.find((u) => u.id === selectedUserIdToAdd);
    const assignedRole =
      targetUser?.role === "paralegal" ? "paralegal" : "assisting_advocate";
    setAddingParticipant(true);
    try {
      await apiFetch(`/api/cases/${caseId}/participants`, {
        method: "POST",
        body: JSON.stringify({
          user_id: selectedUserIdToAdd,
          role: assignedRole,
        }),
      });
      setSelectedUserIdToAdd("");
      await loadAllCaseData();
    } finally {
      setAddingParticipant(false);
    }
  };

  const handleRemoveParticipant = async (participantUserId: string) => {
    await apiFetch(`/api/cases/${caseId}/participants/${participantUserId}`, {
      method: "DELETE",
    });
    await loadAllCaseData();
  };

  const handleToggleCaseClose = async () => {
    if (!caseDetail) return;
    setLifecycleBusy(true);
    try {
      const endpoint =
        caseDetail.status === "closed"
          ? `/api/cases/${caseId}/reopen`
          : `/api/cases/${caseId}/close`;
      await apiFetch(endpoint, { method: "POST" });
      await loadAllCaseData();
    } finally {
      setLifecycleBusy(false);
    }
  };

  const handleMoveCaseToTrash = async () => {
    setLifecycleBusy(true);
    try {
      await apiFetch(`/api/cases/${caseId}/trash`, { method: "POST" });
      router.push("/");
    } finally {
      setLifecycleBusy(false);
    }
  };

  const handleConfirmSummaryFromPage = async (brief: BriefInfo) => {
    setConfirmingSummary(true);
    setError(null);
    try {
      const editedText = (summaryEditMap[brief.id] ?? brief.summary).trim();
      await apiFetch(`/api/briefs/${brief.id}/confirm`, {
        method: "POST",
        body: JSON.stringify({ summary: editedText }),
      });
      await loadAllCaseData();
      setActiveTab("snapshot");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to confirm summary");
    } finally {
      setConfirmingSummary(false);
    }
  };

  const handleRegenerateSummaryFromPage = async (brief: BriefInfo) => {
    setRegeneratingSummary(true);
    setError(null);
    try {
      const res = await apiFetch<{ summary: string }>(
        `/api/briefs/${brief.id}/regenerate-summary`,
        {
          method: "POST",
          body: JSON.stringify({ guidance_notes: summaryGuidance.trim() || null }),
        }
      );
      setSummaryEditMap((prev) => ({ ...prev, [brief.id]: res.summary }));
      await loadAllCaseData();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to regenerate summary");
    } finally {
      setRegeneratingSummary(false);
    }
  };

  const renderSourceBadge = (basis: SnapshotItem["source_basis"]) => {
    if (basis === "explicitly_mentioned") {
      return (
        <span className="shrink-0 rounded bg-sky-100 px-2 py-0.5 text-[10px] font-bold text-sky-900">
          Explicitly Mentioned
        </span>
      );
    }
    if (basis === "ai_inferred") {
      return (
        <span className="shrink-0 rounded bg-violet-100 px-2 py-0.5 text-[10px] font-bold text-violet-900">
          AI-Inferred
        </span>
      );
    }
    return (
      <span className="shrink-0 rounded bg-rose-100 px-2 py-0.5 text-[10px] font-bold text-rose-900">
        Needs Confirmation
      </span>
    );
  };

  const latestBrief = caseDetail?.briefs?.[0] || null;
  const draftBrief =
    caseDetail?.briefs?.find((b) => b.summary_status === "draft") || null;
  const confirmedBrief =
    caseDetail?.briefs?.find((b) => b.summary_status === "confirmed") ||
    (latestBrief && latestBrief.summary_status !== "draft" ? latestBrief : null);
  const activeSnapshot = confirmedBrief?.structured_snapshot?.snapshot || null;
  const verifiedFactsCount = facts.filter(
    (f) => f.verification_status === "verified"
  ).length;

  if (authLoading || !user) return null;

  return (
    <AppShell onTaskCreatedFromVoice={() => loadAllCaseData()}>
      {loading ? (
        <div className="rounded-2xl border border-slate-200 bg-white p-12 text-center text-sm text-slate-600">
          Loading Case Workspace...
        </div>
      ) : error || !caseDetail ? (
        <div className="rounded-2xl border border-red-200 bg-red-50 p-8 text-center">
          <p className="font-bold text-red-800">{error || "Case not found"}</p>
          <Link
            href="/"
            className="mt-4 inline-block rounded-xl bg-navy-900 px-4 py-2 text-xs font-bold text-white"
          >
            Back to Cases
          </Link>
        </div>
      ) : (
        <div className="space-y-5">
          {/* Sticky Case Header */}
          <div className="rounded-2xl border border-slate-200 bg-navy-900 p-5 text-white shadow-lg">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <Link
                href="/"
                className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-300 hover:text-white"
              >
                <ArrowLeft className="h-4 w-4" />
                All Cases
              </Link>
              <div className="flex flex-wrap items-center gap-2">
                <span className="rounded-lg bg-amber-500 px-2.5 py-1 text-xs font-bold text-navy-950">
                  {caseDetail.case_number}
                </span>
                <span
                  className={`rounded-lg px-2.5 py-1 text-xs font-bold uppercase ${
                    caseDetail.status === "closed"
                      ? "bg-slate-600 text-slate-100"
                      : "bg-emerald-600/30 text-emerald-200"
                  }`}
                >
                  {caseDetail.status}
                </span>
                <span className="rounded-lg bg-slate-800 px-2.5 py-1 text-xs font-semibold uppercase text-slate-200">
                  {caseDetail.language}
                </span>
                {caseDetail.next_hearing_date && (
                  <span className="inline-flex items-center gap-1.5 rounded-lg bg-sky-500/20 px-3 py-1 text-xs font-bold text-sky-200">
                    <Calendar className="h-3.5 w-3.5" />
                    Next Hearing: {caseDetail.next_hearing_date}
                  </span>
                )}
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-4">
              <div>
                <h1 className="text-xl font-extrabold sm:text-2xl">
                  {caseDetail.title}
                </h1>
                <p className="mt-1 text-xs text-slate-300">
                  {caseDetail.court} • Client:{" "}
                  <strong className="text-white">
                    {caseDetail.client?.name || "—"}
                  </strong>
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  disabled={lifecycleBusy}
                  onClick={handleToggleCaseClose}
                  className="flex min-h-[44px] items-center gap-1.5 rounded-xl border border-slate-600 bg-navy-800 px-3.5 py-2 text-xs font-bold text-slate-100 hover:bg-slate-700 disabled:opacity-50"
                >
                  {caseDetail.status === "closed" ? (
                    <>
                      <RotateCcw className="h-4 w-4 text-emerald-400" />
                      Reopen Case
                    </>
                  ) : (
                    <>
                      <Archive className="h-4 w-4 text-amber-300" />
                      Close Case
                    </>
                  )}
                </button>
                <button
                  type="button"
                  disabled={lifecycleBusy}
                  onClick={handleMoveCaseToTrash}
                  className="flex min-h-[44px] items-center gap-1.5 rounded-xl border border-red-500/50 bg-red-950/60 px-3.5 py-2 text-xs font-bold text-red-200 hover:bg-red-900/70 disabled:opacity-50"
                >
                  <Trash2 className="h-4 w-4" />
                  Trash
                </button>
                <button
                  type="button"
                  onClick={() => setActiveTab("consultations")}
                  className="flex min-h-[46px] items-center gap-2 rounded-xl bg-amber-500 px-4 py-2 text-sm font-bold text-navy-950 shadow hover:bg-amber-400"
                >
                  <Mic className="h-4 w-4" />
                  Start Voice Consultation
                </button>
              </div>
            </div>
          </div>

          {/* Scrollable Workspace Tabs */}
          <div className="custom-scroll flex gap-1.5 overflow-x-auto rounded-2xl border border-slate-200 bg-white p-2 shadow-sm">
            {TABS.map((t) => {
              const badge =
                t.id === "facts" && caseDetail.stats.unverified_facts_count > 0
                  ? caseDetail.stats.unverified_facts_count
                  : t.id === "tasks" && caseDetail.stats.pending_tasks_count > 0
                  ? caseDetail.stats.pending_tasks_count
                  : t.id === "legal_docs" && legalDocs.length > 0
                  ? legalDocs.length
                  : t.id === "snapshot" && draftBrief
                  ? "!"
                  : null;
              return (
                <button
                  key={t.id}
                  type="button"
                  onClick={() => setActiveTab(t.id)}
                  className={`flex min-h-[42px] shrink-0 items-center gap-1.5 rounded-xl px-3.5 py-2 text-xs font-bold transition ${
                    activeTab === t.id
                      ? "bg-navy-900 text-white shadow"
                      : "text-slate-700 hover:bg-slate-100"
                  }`}
                >
                  {t.label}
                  {badge !== null && (
                    <span
                      className={`rounded-full px-1.5 py-0.5 text-[10px] ${
                        activeTab === t.id
                          ? "bg-amber-500 text-navy-950"
                          : "bg-amber-100 text-amber-900"
                      }`}
                    >
                      {badge}
                    </span>
                  )}
                </button>
              );
            })}
          </div>

          {/* Tab Content */}
          {activeTab === "overview" && (
            <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
              <div className="space-y-5 lg:col-span-8">
                {/* 4 At-a-glance cards */}
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                  <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
                    <div className="flex items-center gap-2 text-xs font-bold uppercase text-sky-800">
                      <Calendar className="h-4 w-4" />
                      Next Hearing Date
                    </div>
                    <div className="mt-2 text-xl font-extrabold text-slate-900">
                      {caseDetail.next_hearing_date || "Not Scheduled"}
                    </div>
                    <button
                      type="button"
                      onClick={() => setActiveTab("hearings")}
                      className="mt-2 text-xs font-bold text-amber-700 hover:underline"
                    >
                      Dictate Post-Hearing Update →
                    </button>
                  </div>

                  <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
                    <div className="flex items-center gap-2 text-xs font-bold uppercase text-amber-800">
                      <CheckSquare className="h-4 w-4" />
                      Overdue / Pending Tasks
                    </div>
                    <div className="mt-2 text-xl font-extrabold text-slate-900">
                      {caseDetail.stats.pending_tasks_count} Pending{" "}
                      {caseDetail.stats.overdue_tasks_count > 0 && (
                        <span className="text-sm text-red-700">
                          ({caseDetail.stats.overdue_tasks_count} Overdue)
                        </span>
                      )}
                    </div>
                    <button
                      type="button"
                      onClick={() => setActiveTab("tasks")}
                      className="mt-2 text-xs font-bold text-amber-700 hover:underline"
                    >
                      Manage Tasks →
                    </button>
                  </div>
                </div>

                {/* Pending Draft Summary Gate OR Latest Confirmed Summary */}
                {draftBrief && (
                  <div className="rounded-2xl border-2 border-amber-400 bg-amber-50/60 p-5 shadow-sm">
                    <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <span className="rounded-full bg-navy-900 px-2.5 py-0.5 text-[10px] font-bold text-amber-300">
                          Step 3 • Confirmation Required
                        </span>
                        <h3 className="mt-1 text-base font-extrabold text-slate-900">
                          Review &amp; Confirm Draft Case Summary
                        </h3>
                      </div>
                      <span className="rounded-full bg-amber-100 px-2.5 py-0.5 text-[11px] font-bold text-amber-900">
                        AI-assisted: advocate to verify
                      </span>
                    </div>
                    <textarea
                      rows={5}
                      value={summaryEditMap[draftBrief.id] ?? draftBrief.summary}
                      onChange={(e) =>
                        setSummaryEditMap((prev) => ({
                          ...prev,
                          [draftBrief.id]: e.target.value,
                        }))
                      }
                      className="w-full rounded-xl border border-amber-300 bg-white p-3 text-sm leading-relaxed text-slate-800"
                    />
                    <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-1 flex-wrap items-center gap-2">
                        <input
                          type="text"
                          placeholder="Optional guidance note to regenerate summary..."
                          value={summaryGuidance}
                          onChange={(e) => setSummaryGuidance(e.target.value)}
                          className="min-w-[200px] flex-1 rounded-xl border border-slate-300 bg-white px-3 py-1.5 text-xs"
                        />
                        <button
                          type="button"
                          disabled={regeneratingSummary}
                          onClick={() => handleRegenerateSummaryFromPage(draftBrief)}
                          className="inline-flex min-h-[38px] items-center gap-1.5 rounded-xl border border-amber-400 bg-white px-3 py-1.5 text-xs font-bold text-amber-950 hover:bg-amber-100 disabled:opacity-50"
                        >
                          <RefreshCw
                            className={`h-3.5 w-3.5 ${
                              regeneratingSummary ? "animate-spin" : ""
                            }`}
                          />
                          Regenerate
                        </button>
                      </div>
                      <button
                        type="button"
                        disabled={confirmingSummary}
                        onClick={() => handleConfirmSummaryFromPage(draftBrief)}
                        className="inline-flex min-h-[40px] items-center gap-1.5 rounded-xl bg-emerald-700 px-4 py-2 text-xs font-bold text-white hover:bg-emerald-800 disabled:opacity-50"
                      >
                        <CheckCircle2 className="h-4 w-4" />
                        {confirmingSummary
                          ? "Extracting Snapshot..."
                          : "Confirm Summary & Generate Case Snapshot"}
                      </button>
                    </div>
                  </div>
                )}

                {confirmedBrief && (
                  <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                    <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                      <h3 className="text-base font-bold text-slate-900">
                        Confirmed Case Summary
                      </h3>
                      <span className="rounded-full bg-emerald-100 px-2.5 py-0.5 text-[11px] font-bold text-emerald-900">
                        Confirmed by Advocate
                      </span>
                    </div>
                    <p className="whitespace-pre-line text-sm leading-relaxed text-slate-700">
                      {confirmedBrief.summary}
                    </p>
                    <div className="mt-3 flex flex-wrap gap-3 border-t border-slate-100 pt-3">
                      <button
                        type="button"
                        onClick={() => setActiveTab("snapshot")}
                        className="text-xs font-bold text-navy-900 hover:underline"
                      >
                        Open 12-Part Case Snapshot →
                      </button>
                      <button
                        type="button"
                        onClick={() => setActiveTab("legal_docs")}
                        className="text-xs font-bold text-amber-700 hover:underline"
                      >
                        Draft Legal Documents →
                      </button>
                    </div>
                  </div>
                )}

                {/* Open Follow-Up Questions */}
                <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                  <h3 className="mb-3 flex items-center gap-2 text-base font-bold text-slate-900">
                    <HelpCircle className="h-4 w-4 text-amber-600" />
                    Open Follow-Up Questions
                  </h3>
                  {caseDetail.follow_up_questions.length === 0 ? (
                    <p className="text-xs text-slate-500">No open questions.</p>
                  ) : (
                    <ul className="list-disc space-y-1.5 pl-5 text-sm text-slate-700">
                      {caseDetail.follow_up_questions.map((q, idx) => (
                        <li key={idx}>{q}</li>
                      ))}
                    </ul>
                  )}
                </div>
              </div>

              <div className="space-y-5 lg:col-span-4">
                {/* Missing Documents Alert */}
                <div className="rounded-2xl border-2 border-red-200 bg-red-50 p-5">
                  <h3 className="mb-2 flex items-center gap-2 text-sm font-extrabold text-red-900">
                    <FileWarning className="h-4 w-4" />
                    Missing Documents ({caseDetail.missing_documents.length})
                  </h3>
                  <ul className="list-disc space-y-1.5 pl-4 text-xs font-medium text-red-900">
                    {caseDetail.missing_documents.map((d, idx) => (
                      <li key={idx}>{d}</li>
                    ))}
                  </ul>
                  <button
                    type="button"
                    onClick={() => setActiveTab("documents")}
                    className="mt-3 text-xs font-bold text-red-800 underline"
                  >
                    Upload Document →
                  </button>
                </div>

                {/* Participants */}
                <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                  <h3 className="mb-3 flex items-center gap-2 text-sm font-bold text-slate-900">
                    <Users className="h-4 w-4 text-navy-900" />
                    Case Team ({caseDetail.participants.length})
                  </h3>
                  <div className="space-y-2">
                    {caseDetail.participants.map((p) => (
                      <div
                        key={p.id}
                        className="flex items-center justify-between gap-2 rounded-xl bg-slate-50 px-3 py-2 text-xs"
                      >
                        <div className="min-w-0">
                          <div className="truncate font-bold text-slate-900">
                            {p.full_name}
                          </div>
                          <div className="truncate text-slate-500">{p.email}</div>
                        </div>
                        <div className="flex items-center gap-1.5">
                          <span className="rounded bg-slate-200 px-2 py-0.5 font-semibold text-slate-800">
                            {p.role.replace("_", " ")}
                          </span>
                          {user.role === "senior_advocate" &&
                            p.user_id !== user.id && (
                              <button
                                type="button"
                                onClick={() => handleRemoveParticipant(p.user_id)}
                                title="Remove from case"
                                className="rounded p-1 text-slate-400 hover:bg-red-50 hover:text-red-600"
                              >
                                <X className="h-3.5 w-3.5" />
                              </button>
                            )}
                        </div>
                      </div>
                    ))}
                  </div>

                  {user.role === "senior_advocate" && (
                    <div className="mt-4 border-t border-slate-100 pt-3">
                      <label className="mb-1.5 block text-[11px] font-bold uppercase tracking-wide text-slate-600">
                        Assign Team Member to Case
                      </label>
                      <div className="flex gap-2">
                        <select
                          value={selectedUserIdToAdd}
                          onChange={(e) => setSelectedUserIdToAdd(e.target.value)}
                          className="min-w-0 flex-1 rounded-xl border border-slate-300 px-2.5 py-2 text-xs"
                        >
                          <option value="">Select junior / staff...</option>
                          {firmUsers
                            .filter(
                              (u) =>
                                !caseDetail.participants.some(
                                  (p) => p.user_id === u.id
                                )
                            )
                            .map((u) => (
                              <option key={u.id} value={u.id}>
                                {u.full_name} ({u.role.replace("_", " ")})
                              </option>
                            ))}
                        </select>
                        <button
                          type="button"
                          disabled={!selectedUserIdToAdd || addingParticipant}
                          onClick={handleAddParticipant}
                          className="inline-flex min-h-[36px] shrink-0 items-center gap-1 rounded-xl bg-navy-900 px-3 py-1.5 text-xs font-bold text-white hover:bg-navy-800 disabled:opacity-40"
                        >
                          <UserPlus className="h-3.5 w-3.5 text-amber-400" />
                          Add
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              </div>
            </div>
          )}

          {activeTab === "consultations" && (
            <div className="space-y-6">
              <AudioConsultationPanel
                caseId={caseId}
                caseLanguage={caseDetail.language}
                onSessionCompleted={async () => {
                  await loadAllCaseData();
                  setActiveTab("snapshot");
                }}
              />

              {/* Past Consultations & Transcripts */}
              <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                <h3 className="mb-3 text-base font-bold text-slate-900">
                  Recorded Sessions ({consultations.length})
                </h3>
                <div className="mb-4 flex flex-wrap gap-2">
                  {consultations.map((c, idx) => (
                    <button
                      key={c.id}
                      type="button"
                      onClick={() => handleSelectConsultation(c.id)}
                      className={`rounded-xl border px-3.5 py-2 text-xs font-bold ${
                        selectedConsult?.id === c.id
                          ? "border-navy-900 bg-navy-900 text-white"
                          : "border-slate-200 bg-slate-50 text-slate-800"
                      }`}
                    >
                      Session #{consultations.length - idx} •{" "}
                      {c.session_type.replaceAll("_", " ")} ({c.segments_count} segs)
                    </button>
                  ))}
                </div>

                {selectedConsult && (
                  <div className="space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-slate-100 p-3 text-xs">
                      <div className="flex items-center gap-2 font-semibold text-slate-700">
                        {selectedConsult.can_play_audio ? (
                          <Volume2 className="h-4 w-4 text-emerald-700" />
                        ) : (
                          <Lock className="h-4 w-4 text-amber-700" />
                        )}
                        <span>{selectedConsult.audio_permission_note}</span>
                      </div>
                      {selectedConsult.can_play_audio && (
                        <button
                          type="button"
                          onClick={() => handlePlayAudio(selectedConsult.id)}
                          className="rounded-lg bg-navy-900 px-3 py-1.5 font-bold text-white"
                        >
                          Play Audio
                        </button>
                      )}
                    </div>

                    {audioBlobUrl && (
                      <audio controls src={audioBlobUrl} className="w-full" />
                    )}

                    <div className="space-y-2.5">
                      {(selectedConsult.segments || []).map((s) => (
                        <div
                          key={s.id}
                          className="rounded-xl border border-slate-200 p-3.5 text-sm"
                        >
                          <div className="mb-1 flex items-center gap-2 text-xs">
                            <span className="rounded bg-slate-200 px-2 py-0.5 font-bold">
                              {s.source_segment_id} • {formatTimeMMSS(s.start_time)}
                            </span>
                            <span className="font-bold text-navy-900">
                              {s.speaker}
                            </span>
                            <span className="rounded bg-amber-100 px-2 py-0.5 font-bold text-amber-900">
                              {s.language}
                            </span>
                          </div>
                          <p className="font-medium text-slate-900">
                            {s.original_text}
                          </p>
                          {s.translated_text &&
                            s.translated_text !== s.original_text && (
                              <p className="mt-1 text-xs text-slate-600">
                                EN: {s.translated_text}
                              </p>
                            )}
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            </div>
          )}

          {activeTab === "snapshot" && (
            <div className="space-y-5">
              {draftBrief && (
                <div className="rounded-2xl border-2 border-amber-400 bg-amber-50/70 p-5 shadow-sm">
                  <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <span className="rounded-full bg-navy-900 px-2.5 py-0.5 text-[10px] font-bold text-amber-300">
                        Step 3 • Confirmation Gate
                      </span>
                      <h3 className="mt-1 text-base font-extrabold text-slate-900">
                        Confirm Draft Case Summary to Generate / Refresh Case Snapshot
                      </h3>
                    </div>
                    <span className="rounded-full bg-amber-100 px-2.5 py-0.5 text-[11px] font-bold text-amber-900">
                      AI-assisted: advocate to verify
                    </span>
                  </div>
                  <textarea
                    rows={5}
                    value={summaryEditMap[draftBrief.id] ?? draftBrief.summary}
                    onChange={(e) =>
                      setSummaryEditMap((prev) => ({
                        ...prev,
                        [draftBrief.id]: e.target.value,
                      }))
                    }
                    className="w-full rounded-xl border border-amber-300 bg-white p-3 text-sm leading-relaxed text-slate-800"
                  />
                  <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-1 flex-wrap items-center gap-2">
                      <input
                        type="text"
                        placeholder="Optional guidance notes for AI regeneration..."
                        value={summaryGuidance}
                        onChange={(e) => setSummaryGuidance(e.target.value)}
                        className="min-w-[200px] flex-1 rounded-xl border border-slate-300 bg-white px-3 py-1.5 text-xs"
                      />
                      <button
                        type="button"
                        disabled={regeneratingSummary}
                        onClick={() => handleRegenerateSummaryFromPage(draftBrief)}
                        className="inline-flex min-h-[38px] items-center gap-1.5 rounded-xl border border-amber-400 bg-white px-3 py-1.5 text-xs font-bold text-amber-950 hover:bg-amber-100 disabled:opacity-50"
                      >
                        <RefreshCw
                          className={`h-3.5 w-3.5 ${
                            regeneratingSummary ? "animate-spin" : ""
                          }`}
                        />
                        Regenerate Summary
                      </button>
                    </div>
                    <button
                      type="button"
                      disabled={confirmingSummary}
                      onClick={() => handleConfirmSummaryFromPage(draftBrief)}
                      className="inline-flex min-h-[42px] items-center gap-1.5 rounded-xl bg-emerald-700 px-5 py-2 text-xs font-bold text-white hover:bg-emerald-800 disabled:opacity-50"
                    >
                      <CheckCircle2 className="h-4 w-4" />
                      {confirmingSummary
                        ? "Extracting 12-Part Snapshot..."
                        : "Confirm Summary & Generate Case Snapshot"}
                    </button>
                  </div>
                </div>
              )}

              {!activeSnapshot ? (
                <div className="rounded-2xl border border-slate-200 bg-white p-10 text-center">
                  <Sparkles className="mx-auto mb-3 h-10 w-10 text-amber-500" />
                  <h3 className="text-base font-bold text-slate-900">
                    12-Part Structured Case Snapshot Not Generated Yet
                  </h3>
                  <p className="mt-1 text-sm text-slate-600">
                    Record a voice consultation and confirm the coherent AI Case
                    Summary first to unlock all 12 structured legal sections.
                  </p>
                  <button
                    type="button"
                    onClick={() => setActiveTab("consultations")}
                    className="mt-4 inline-flex items-center gap-2 rounded-xl bg-navy-900 px-5 py-2.5 text-xs font-bold text-white hover:bg-navy-800"
                  >
                    <Mic className="h-4 w-4 text-amber-400" />
                    Go to Voice Consultation →
                  </button>
                </div>
              ) : (
                <div className="space-y-5">
                  {/* Snapshot Sections 1, 2 & 11 Header Card */}
                  <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                    <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-200 pb-4">
                      <div>
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="rounded-full bg-navy-900 px-3 py-1 text-[11px] font-bold text-amber-300">
                            Step 4 • 12-Part Structured Case Snapshot
                          </span>
                          <span className="rounded-full bg-emerald-100 px-3 py-1 text-[11px] font-bold text-emerald-900">
                            Summary Confirmed
                          </span>
                        </div>
                        <h3 className="mt-2 text-xl font-extrabold text-slate-900">
                          1. {activeSnapshot.case_title}
                        </h3>
                        <p className="mt-0.5 text-xs font-semibold text-slate-600">
                          2. Case Type: {activeSnapshot.case_type}
                        </p>
                      </div>
                      <div className="flex flex-wrap gap-2">
                        <button
                          type="button"
                          onClick={() => setActiveTab("facts")}
                          className="rounded-xl border border-slate-300 px-3.5 py-2 text-xs font-bold text-slate-800 hover:bg-slate-50"
                        >
                          Verify Line Facts →
                        </button>
                        <button
                          type="button"
                          onClick={() => setActiveTab("legal_docs")}
                          className="inline-flex items-center gap-1.5 rounded-xl bg-navy-900 px-4 py-2 text-xs font-bold text-white hover:bg-navy-800"
                        >
                          <FileText className="h-3.5 w-3.5 text-amber-400" />
                          Step 5: Draft Legal Documents →
                        </button>
                      </div>
                    </div>

                    <div className="mt-4 rounded-xl bg-slate-50 p-3.5">
                      <div className="text-[11px] font-bold uppercase tracking-wide text-slate-500">
                        11. Current Case Status / Stage
                      </div>
                      <p className="mt-1 text-sm font-bold text-slate-900">
                        {activeSnapshot.current_case_status}
                      </p>
                    </div>
                  </div>

                  {/* Sections 3, 4 & 10 */}
                  <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
                    <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                      <h4 className="mb-2 text-xs font-extrabold uppercase tracking-wide text-navy-900">
                        3. Parties Involved
                      </h4>
                      <ul className="list-disc space-y-1.5 pl-4 text-xs text-slate-800">
                        {activeSnapshot.parties_involved.map((p, idx) => (
                          <li key={idx}>{p}</li>
                        ))}
                      </ul>
                    </div>

                    <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                      <h4 className="mb-2 text-xs font-extrabold uppercase tracking-wide text-navy-900">
                        4. Important People &amp; Roles
                      </h4>
                      <ul className="list-disc space-y-1.5 pl-4 text-xs text-slate-800">
                        {activeSnapshot.important_people_and_roles.map((r, idx) => (
                          <li key={idx}>{r}</li>
                        ))}
                      </ul>
                    </div>

                    <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                      <h4 className="mb-2 text-xs font-extrabold uppercase tracking-wide text-amber-800">
                        10. Important Highlights
                      </h4>
                      <ul className="list-disc space-y-1.5 pl-4 text-xs text-slate-800">
                        {activeSnapshot.important_highlights.map((h, idx) => (
                          <li key={idx}>{h}</li>
                        ))}
                      </ul>
                    </div>
                  </div>

                  {/* Section 5: Dates & Timeline */}
                  <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                    <h4 className="mb-3 text-xs font-extrabold uppercase tracking-wide text-navy-900">
                      5. Important Dates &amp; Timeline of Events
                    </h4>
                    {activeSnapshot.important_dates_and_timeline.length === 0 ? (
                      <p className="text-xs text-slate-500">
                        No dates recorded yet.
                      </p>
                    ) : (
                      <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2">
                        {activeSnapshot.important_dates_and_timeline.map((d, idx) => (
                          <div
                            key={idx}
                            className="flex items-start gap-2.5 rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs"
                          >
                            <span className="shrink-0 rounded bg-navy-900 px-2 py-0.5 font-bold text-amber-300">
                              {d.date_text}
                            </span>
                            <span className="text-slate-800">{d.description}</span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  {/* Sections 6, 7, 8 & 9 with source_basis transparency badges */}
                  <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                    {[
                      {
                        title: "6. Key Facts of the Case",
                        items: activeSnapshot.key_facts,
                      },
                      {
                        title: "7. Main Allegations / Claims",
                        items: activeSnapshot.main_allegations_and_claims,
                      },
                      {
                        title: "8. Important Evidence & Documents",
                        items: activeSnapshot.important_evidence_and_documents,
                      },
                      {
                        title: "9. Key Legal Issues",
                        items: activeSnapshot.key_legal_issues,
                      },
                    ].map((sec) => (
                      <div
                        key={sec.title}
                        className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm"
                      >
                        <h4 className="mb-3 text-xs font-extrabold uppercase tracking-wide text-navy-900">
                          {sec.title}
                        </h4>
                        {sec.items.length === 0 ? (
                          <p className="text-xs text-slate-500">None identified.</p>
                        ) : (
                          <div className="space-y-2">
                            {sec.items.map((item, idx) => (
                              <div
                                key={idx}
                                className="flex items-start justify-between gap-2 rounded-xl bg-slate-50 p-3 text-xs"
                              >
                                <span className="leading-relaxed text-slate-900">
                                  {item.statement}
                                </span>
                                {renderSourceBadge(item.source_basis)}
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>

                  {/* Section 12: Missing Information & Suggested Follow-ups */}
                  <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
                    <div className="rounded-2xl border-2 border-rose-200 bg-rose-50/60 p-5">
                      <h4 className="mb-2 text-xs font-extrabold uppercase tracking-wide text-rose-900">
                        12. Missing Info / To Confirm
                      </h4>
                      <ul className="list-disc space-y-1.5 pl-4 text-xs font-medium text-rose-950">
                        {activeSnapshot.missing_information.map((m, idx) => (
                          <li key={idx}>{m}</li>
                        ))}
                      </ul>
                    </div>

                    <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                      <h4 className="mb-2 text-xs font-extrabold uppercase tracking-wide text-slate-800">
                        Follow-Up Questions
                      </h4>
                      <ul className="list-disc space-y-1.5 pl-4 text-xs text-slate-700">
                        {activeSnapshot.follow_up_questions.map((q, idx) => (
                          <li key={idx}>{q}</li>
                        ))}
                      </ul>
                    </div>

                    <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                      <h4 className="mb-2 text-xs font-extrabold uppercase tracking-wide text-slate-800">
                        Suggested Next Tasks
                      </h4>
                      <ul className="list-disc space-y-1.5 pl-4 text-xs text-slate-700">
                        {activeSnapshot.suggested_tasks.map((t, idx) => (
                          <li key={idx}>{t}</li>
                        ))}
                      </ul>
                    </div>
                  </div>
                </div>
              )}
            </div>
          )}

          {activeTab === "timeline" && (
            <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
              <div className="mb-4 flex items-center justify-between">
                <div>
                  <h3 className="text-lg font-bold text-slate-900">
                    Chronological Case Timeline
                  </h3>
                  <p className="text-xs text-slate-600">
                    Populated strictly by verified facts &amp; confirmed court hearings.
                  </p>
                </div>
                <ShieldCheck className="h-5 w-5 text-emerald-700" />
              </div>

              {timeline.length === 0 ? (
                <p className="text-sm text-slate-500">
                  No verified timeline events yet. Approve facts in the Facts tab to
                  populate the timeline.
                </p>
              ) : (
                <div className="relative space-y-4 border-l-2 border-navy-900/20 pl-5">
                  {timeline.map((ev) => (
                    <div
                      key={ev.id}
                      className="relative rounded-xl border border-slate-200 bg-slate-50 p-4"
                    >
                      <span className="absolute -left-[27px] top-4 h-3 w-3 rounded-full border-2 border-white bg-navy-900" />
                      <div className="mb-1 flex flex-wrap items-center gap-2">
                        <span className="rounded-md bg-navy-900 px-2.5 py-0.5 text-xs font-bold text-amber-300">
                          {ev.date_text}
                        </span>
                        {ev.is_approximate && (
                          <span className="rounded-md bg-amber-100 px-2 py-0.5 text-[11px] font-bold text-amber-900">
                            Approximate Date
                          </span>
                        )}
                        <span className="text-xs font-semibold uppercase text-slate-500">
                          {ev.source_type}
                        </span>
                      </div>
                      <p className="text-sm font-medium text-slate-900">
                        {ev.description}
                      </p>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {activeTab === "facts" && (
            <VerificationSplitView
              facts={facts}
              caseLanguage={caseDetail.language}
              onFactUpdated={() => loadAllCaseData()}
            />
          )}

          {activeTab === "legal_docs" && (
            <DraftDocumentsTab
              caseId={caseId}
              hasConfirmedSummary={!!confirmedBrief}
              verifiedFactsCount={verifiedFactsCount}
              docs={legalDocs}
              onRefresh={() => loadAllCaseData()}
            />
          )}

          {activeTab === "hearings" && (
            <HearingsTab
              caseId={caseId}
              caseLanguage={caseDetail.language}
              hearings={hearings}
              onConfirmed={() => loadAllCaseData()}
            />
          )}

          {activeTab === "documents" && (
            <DocumentsTab
              caseId={caseId}
              documents={documents}
              onUploaded={() => loadAllCaseData()}
            />
          )}

          {activeTab === "tasks" && (
            <TasksTab
              caseId={caseId}
              caseLanguage={caseDetail.language}
              tasks={tasks}
              onRefresh={() => loadAllCaseData()}
            />
          )}

          {activeTab === "handover" && (
            <HandoverTab
              caseId={caseId}
              userRole={user.role}
              handovers={handovers}
              onRefresh={() => loadAllCaseData()}
            />
          )}

          {activeTab === "qa" && (
            <CaseQATab
              caseId={caseId}
              caseTitle={caseDetail.title}
              caseLanguage={caseDetail.language}
            />
          )}

          {activeTab === "client_updates" && (
            <ClientUpdatesTab
              caseId={caseId}
              defaultLanguage={caseDetail.client?.language || caseDetail.language}
              userRole={user.role}
              updates={clientUpdates}
              onRefresh={() => loadAllCaseData()}
            />
          )}
        </div>
      )}
    </AppShell>
  );
}

export default function CaseWorkspacePage() {
  return (
    <Suspense
      fallback={
        <div className="flex min-h-screen items-center justify-center bg-slate-50 text-sm font-semibold text-slate-600">
          Loading Case Workspace...
        </div>
      }
    >
      <CaseWorkspaceInner />
    </Suspense>
  );
}
