"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  AlertTriangle,
  Archive,
  Calendar,
  CheckSquare,
  FileWarning,
  FolderCheck,
  Mic,
  Plus,
  RotateCcw,
  Scale,
  Trash2,
  UserPlus,
  X,
} from "lucide-react";
import AppShell from "@/components/AppShell";
import { useAuth } from "@/context/AuthContext";
import { apiFetch } from "@/lib/api";
import { CaseSummary, UserRole } from "@/lib/types";

export default function DashboardPage() {
  const { user, loading: authLoading } = useAuth();
  const router = useRouter();

  const [cases, setCases] = useState<CaseSummary[]>([]);
  const [trashedCases, setTrashedCases] = useState<CaseSummary[]>([]);
  const [bucket, setBucket] = useState<"active" | "closed" | "trash">("active");
  const [busyCaseId, setBusyCaseId] = useState<string | null>(null);
  const [confirmDeleteCase, setConfirmDeleteCase] = useState<CaseSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [showNewModal, setShowNewModal] = useState(false);

  // Create case form
  const [caseNumber, setCaseNumber] = useState("");
  const [title, setTitle] = useState("");
  const [court, setCourt] = useState("Pune Civil Court");
  const [caseType, setCaseType] = useState("Civil Suit");
  const [language, setLanguage] = useState("hi");
  const [clientName, setClientName] = useState("");
  const [clientPhone, setClientPhone] = useState("");
  const [creating, setCreating] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  // Add Junior / Team Member modal (Senior Advocate only)
  const [showTeamModal, setShowTeamModal] = useState(false);
  const [memberName, setMemberName] = useState("");
  const [memberEmail, setMemberEmail] = useState("");
  const [memberPhone, setMemberPhone] = useState("");
  const [memberPassword, setMemberPassword] = useState("");
  const [memberRole, setMemberRole] = useState<UserRole>("junior_advocate");
  const [memberLang, setMemberLang] = useState("en");
  const [memberCaseId, setMemberCaseId] = useState("");
  const [addingMember, setAddingMember] = useState(false);
  const [teamError, setTeamError] = useState<string | null>(null);
  const [teamSuccess, setTeamSuccess] = useState<string | null>(null);

  const fetchCases = useCallback(async () => {
    setLoading(true);
    try {
      const [allCases, trashList] = await Promise.all([
        apiFetch<CaseSummary[]>("/api/cases?bucket=all"),
        apiFetch<CaseSummary[]>("/api/cases?bucket=trash"),
      ]);
      setCases(allCases);
      setTrashedCases(trashList);
    } catch {
      // handled gracefully
    } finally {
      setLoading(false);
    }
  }, []);

  const handleCloseCase = async (caseId: string) => {
    setBusyCaseId(caseId);
    try {
      await apiFetch(`/api/cases/${caseId}/close`, { method: "POST" });
      await fetchCases();
    } finally {
      setBusyCaseId(null);
    }
  };

  const handleReopenCase = async (caseId: string) => {
    setBusyCaseId(caseId);
    try {
      await apiFetch(`/api/cases/${caseId}/reopen`, { method: "POST" });
      await fetchCases();
    } finally {
      setBusyCaseId(null);
    }
  };

  const handleMoveToTrash = async (caseId: string) => {
    setBusyCaseId(caseId);
    try {
      await apiFetch(`/api/cases/${caseId}/trash`, { method: "POST" });
      await fetchCases();
    } finally {
      setBusyCaseId(null);
    }
  };

  const handleRestoreFromTrash = async (caseId: string) => {
    setBusyCaseId(caseId);
    try {
      await apiFetch(`/api/cases/${caseId}/restore`, { method: "POST" });
      await fetchCases();
    } finally {
      setBusyCaseId(null);
    }
  };

  const handlePermanentDelete = async () => {
    if (!confirmDeleteCase) return;
    setBusyCaseId(confirmDeleteCase.id);
    try {
      await apiFetch(`/api/cases/${confirmDeleteCase.id}/permanent`, {
        method: "DELETE",
      });
      setConfirmDeleteCase(null);
      await fetchCases();
    } finally {
      setBusyCaseId(null);
    }
  };

  useEffect(() => {
    if (!authLoading && !user) {
      router.replace("/login");
      return;
    }
    if (user) {
      fetchCases();
    }
  }, [authLoading, user, router, fetchCases]);

  const handleCreateCase = async (e: React.FormEvent) => {
    e.preventDefault();
    setCreating(true);
    setFormError(null);
    const clientPhoneDigits = clientPhone.replace(/\D/g, "");
    if (clientPhoneDigits.length > 0 && clientPhoneDigits.length !== 10) {
      setFormError("Client mobile number must be exactly 10 digits.");
      setCreating(false);
      return;
    }
    try {
      const created = await apiFetch<CaseSummary>("/api/cases", {
        method: "POST",
        body: JSON.stringify({
          case_number: caseNumber,
          title,
          court,
          case_type: caseType,
          language,
          client_name: clientName,
          client_phone: clientPhoneDigits || null,
          client_language: language,
        }),
      });
      setShowNewModal(false);
      setCaseNumber("");
      setTitle("");
      setClientName("");
      setClientPhone("");
      router.push(`/cases/${created.id}`);
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "Could not create case");
    } finally {
      setCreating(false);
    }
  };

  const handleAddTeamMember = async (e: React.FormEvent) => {
    e.preventDefault();
    setAddingMember(true);
    setTeamError(null);
    setTeamSuccess(null);
    const digits = memberPhone.replace(/\D/g, "");
    if (digits.length !== 10) {
      setTeamError("Mobile number must be exactly 10 digits.");
      setAddingMember(false);
      return;
    }
    try {
      await apiFetch("/api/auth/users", {
        method: "POST",
        body: JSON.stringify({
          full_name: memberName,
          email: memberEmail,
          phone: memberPhone,
          password: memberPassword,
          role: memberRole,
          preferred_language: memberLang,
          assign_case_id: memberCaseId || null,
        }),
      });
      setTeamSuccess(
        `Created ${memberName} (${memberEmail} • ${memberPhone}). They can now sign in on /login.`
      );
      setMemberName("");
      setMemberEmail("");
      setMemberPhone("");
      setMemberPassword("");
      setMemberCaseId("");
      await fetchCases();
    } catch (err) {
      setTeamError(
        err instanceof Error ? err.message : "Could not create team member"
      );
    } finally {
      setAddingMember(false);
    }
  };

  if (authLoading || !user) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-50 text-sm font-semibold text-slate-600">
        Loading CaseSaathi Workspace...
      </div>
    );
  }

  const activeCases = cases.filter((c) => c.status !== "closed");
  const closedCases = cases.filter((c) => c.status === "closed");
  const visibleCases =
    bucket === "active"
      ? activeCases
      : bucket === "closed"
      ? closedCases
      : trashedCases;

  const totalPending = activeCases.reduce(
    (acc, c) => acc + c.stats.pending_tasks_count,
    0
  );
  const totalUnverified = activeCases.reduce(
    (acc, c) => acc + c.stats.unverified_facts_count,
    0
  );
  const totalOverdue = activeCases.reduce(
    (acc, c) => acc + c.stats.overdue_tasks_count,
    0
  );

  return (
    <AppShell onTaskCreatedFromVoice={() => fetchCases()}>
      <div className="space-y-6">
        {/* Top Action Row */}
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h1 className="text-2xl font-extrabold text-slate-900">
              Active Case Matters
            </h1>
            <p className="text-sm text-slate-600">
              Scoped to cases assigned to{" "}
              <span className="font-semibold text-slate-900">{user.full_name}</span>
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            {activeCases[0] && (
              <Link
                href={`/cases/${activeCases[0].id}?tab=consultations`}
                className="flex min-h-[46px] items-center gap-2 rounded-xl bg-amber-500 px-4 py-2.5 text-sm font-bold text-navy-950 shadow hover:bg-amber-400"
              >
                <Mic className="h-4 w-4" />
                Voice Consultation
              </Link>
            )}
            {user.role === "senior_advocate" && (
              <button
                type="button"
                onClick={() => {
                  setTeamError(null);
                  setTeamSuccess(null);
                  setShowTeamModal(true);
                }}
                className="flex min-h-[46px] items-center gap-2 rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-bold text-slate-900 shadow-sm hover:bg-slate-100"
              >
                <UserPlus className="h-4 w-4 text-navy-900" />
                Add Junior / Staff
              </button>
            )}
            <button
              type="button"
              onClick={() => setShowNewModal(true)}
              className="flex min-h-[46px] items-center gap-2 rounded-xl bg-navy-900 px-4 py-2.5 text-sm font-bold text-white shadow hover:bg-navy-800"
            >
              <Plus className="h-4 w-4 text-amber-400" />
              New Case
            </button>
          </div>
        </div>

        {/* Summary KPI Cards */}
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
            <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">
              Active Cases
            </div>
            <div className="mt-1 text-2xl font-extrabold text-slate-900">
              {activeCases.length}
            </div>
          </div>
          <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
            <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">
              Pending Tasks
            </div>
            <div className="mt-1 text-2xl font-extrabold text-slate-900">
              {totalPending}
            </div>
          </div>
          <div className="rounded-2xl border border-red-200 bg-red-50 p-4 shadow-sm">
            <div className="text-xs font-semibold uppercase tracking-wide text-red-700">
              Overdue Tasks
            </div>
            <div className="mt-1 text-2xl font-extrabold text-red-800">
              {totalOverdue}
            </div>
          </div>
          <div className="rounded-2xl border border-amber-200 bg-amber-50 p-4 shadow-sm">
            <div className="text-xs font-semibold uppercase tracking-wide text-amber-800">
              Facts to Verify
            </div>
            <div className="mt-1 text-2xl font-extrabold text-amber-900">
              {totalUnverified}
            </div>
          </div>
        </div>

        {/* Bucket Switcher: Active / Closed / Trash Bin */}
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-2 shadow-sm">
          <div className="flex flex-wrap gap-1.5">
            <button
              type="button"
              onClick={() => setBucket("active")}
              className={`flex min-h-[42px] items-center gap-2 rounded-xl px-4 py-2 text-xs font-bold transition ${
                bucket === "active"
                  ? "bg-navy-900 text-white shadow"
                  : "text-slate-700 hover:bg-slate-100"
              }`}
            >
              <Scale className="h-4 w-4" />
              Active Cases ({activeCases.length})
            </button>
            <button
              type="button"
              onClick={() => setBucket("closed")}
              className={`flex min-h-[42px] items-center gap-2 rounded-xl px-4 py-2 text-xs font-bold transition ${
                bucket === "closed"
                  ? "bg-navy-900 text-white shadow"
                  : "text-slate-700 hover:bg-slate-100"
              }`}
            >
              <FolderCheck className="h-4 w-4" />
              Closed Cases ({closedCases.length})
            </button>
            <button
              type="button"
              onClick={() => setBucket("trash")}
              className={`flex min-h-[42px] items-center gap-2 rounded-xl px-4 py-2 text-xs font-bold transition ${
                bucket === "trash"
                  ? "bg-red-700 text-white shadow"
                  : "text-red-700 hover:bg-red-50"
              }`}
            >
              <Trash2 className="h-4 w-4" />
              Trash Bin ({trashedCases.length})
            </button>
          </div>
          {bucket === "trash" && trashedCases.length > 0 && (
            <span className="px-3 text-xs font-medium text-slate-600">
              Restore a case or permanently delete all of its database records &amp; files.
            </span>
          )}
        </div>

        {/* Cases List */}
        {loading ? (
          <div className="rounded-2xl border border-slate-200 bg-white p-10 text-center text-sm text-slate-500">
            Loading cases...
          </div>
        ) : visibleCases.length === 0 ? (
          <div className="rounded-2xl border border-slate-200 bg-white p-10 text-center">
            {bucket === "trash" ? (
              <Trash2 className="mx-auto mb-3 h-10 w-10 text-slate-400" />
            ) : bucket === "closed" ? (
              <Archive className="mx-auto mb-3 h-10 w-10 text-slate-400" />
            ) : (
              <Scale className="mx-auto mb-3 h-10 w-10 text-slate-400" />
            )}
            <p className="text-base font-bold text-slate-800">
              {bucket === "trash"
                ? "Trash Bin is empty"
                : bucket === "closed"
                ? "No closed cases yet"
                : "No active cases"}
            </p>
            <p className="mt-1 text-sm text-slate-600">
              {bucket === "trash"
                ? "Cases moved to the Trash Bin appear here until restored or permanently deleted."
                : bucket === "closed"
                ? "When a matter concludes, mark it Closed to archive it cleanly out of Active Cases."
                : "Create a new case or ask the Senior Advocate to add you as a participant."}
            </p>
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            {visibleCases.map((c) => (
              <div
                key={c.id}
                className={`flex flex-col justify-between rounded-2xl border bg-white p-5 shadow-sm transition hover:shadow-md ${
                  bucket === "trash"
                    ? "border-red-200"
                    : bucket === "closed"
                    ? "border-slate-300 bg-slate-50/40"
                    : "border-slate-200 hover:border-navy-700"
                }`}
              >
                <div>
                  <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className="rounded-lg bg-navy-900 px-2.5 py-1 text-xs font-bold text-amber-300">
                        {c.case_number}
                      </span>
                      {c.status === "closed" && (
                        <span className="rounded-lg bg-slate-200 px-2.5 py-1 text-xs font-bold uppercase text-slate-800">
                          Closed
                        </span>
                      )}
                      {c.deleted_at && (
                        <span className="rounded-lg bg-red-100 px-2.5 py-1 text-xs font-bold uppercase text-red-800">
                          In Trash
                        </span>
                      )}
                    </div>
                    <div className="flex items-center gap-2">
                      <span className="rounded-lg bg-slate-100 px-2.5 py-1 text-xs font-bold uppercase text-slate-700">
                        Lang: {c.language}
                      </span>
                      {c.next_hearing_date && !c.deleted_at && (
                        <span className="inline-flex items-center gap-1 rounded-lg bg-sky-50 px-2.5 py-1 text-xs font-bold text-sky-900">
                          <Calendar className="h-3.5 w-3.5" />
                          Next: {c.next_hearing_date}
                        </span>
                      )}
                    </div>
                  </div>

                  {c.deleted_at ? (
                    <div className="text-lg font-extrabold text-slate-900">
                      {c.title}
                    </div>
                  ) : (
                    <Link
                      href={`/cases/${c.id}`}
                      className="block text-lg font-extrabold text-slate-900 hover:text-amber-700"
                    >
                      {c.title}
                    </Link>
                  )}
                  <p className="mt-1 text-xs font-medium text-slate-600">
                    {c.court} • Client:{" "}
                    <span className="font-bold text-slate-800">
                      {c.client?.name || "—"}
                    </span>
                  </p>

                  {c.latest_brief_summary && (
                    <p className="mt-3 line-clamp-2 text-xs leading-relaxed text-slate-600">
                      {c.latest_brief_summary}
                    </p>
                  )}

                  {/* Alerts Row */}
                  <div className="mt-4 flex flex-wrap gap-2">
                    {c.stats.unverified_facts_count > 0 && (
                      <span className="inline-flex items-center gap-1 rounded-lg bg-amber-100 px-2.5 py-1 text-xs font-bold text-amber-900">
                        <AlertTriangle className="h-3.5 w-3.5" />
                        {c.stats.unverified_facts_count} facts to verify
                      </span>
                    )}
                    {c.stats.missing_documents_count > 0 && (
                      <span className="inline-flex items-center gap-1 rounded-lg bg-red-50 px-2.5 py-1 text-xs font-bold text-red-800">
                        <FileWarning className="h-3.5 w-3.5" />
                        {c.stats.missing_documents_count} missing docs
                      </span>
                    )}
                    <span className="inline-flex items-center gap-1 rounded-lg bg-slate-100 px-2.5 py-1 text-xs font-semibold text-slate-700">
                      <CheckSquare className="h-3.5 w-3.5" />
                      {c.stats.pending_tasks_count} tasks
                    </span>
                  </div>
                </div>

                <div className="mt-5 flex flex-wrap items-center gap-2 border-t border-slate-100 pt-4">
                  {bucket === "trash" ? (
                    <>
                      <button
                        type="button"
                        disabled={busyCaseId === c.id}
                        onClick={() => handleRestoreFromTrash(c.id)}
                        className="flex min-h-[42px] flex-1 items-center justify-center gap-1.5 rounded-xl bg-navy-900 px-4 py-2 text-xs font-bold text-white hover:bg-navy-800 disabled:opacity-50"
                      >
                        <RotateCcw className="h-4 w-4 text-amber-400" />
                        Restore Case
                      </button>
                      <button
                        type="button"
                        disabled={busyCaseId === c.id}
                        onClick={() => setConfirmDeleteCase(c)}
                        className="flex min-h-[42px] items-center justify-center gap-1.5 rounded-xl bg-red-700 px-4 py-2 text-xs font-bold text-white hover:bg-red-800 disabled:opacity-50"
                      >
                        <Trash2 className="h-4 w-4" />
                        Delete Permanently
                      </button>
                    </>
                  ) : (
                    <>
                      <Link
                        href={`/cases/${c.id}`}
                        className="flex min-h-[42px] flex-1 items-center justify-center rounded-xl bg-navy-900 px-4 py-2 text-xs font-bold text-white hover:bg-navy-800"
                      >
                        Open Workspace
                      </Link>
                      {bucket === "active" ? (
                        <>
                          <Link
                            href={`/cases/${c.id}?tab=consultations`}
                            className="flex min-h-[42px] items-center justify-center gap-1.5 rounded-xl border border-amber-400 bg-amber-50 px-3.5 py-2 text-xs font-bold text-amber-950 hover:bg-amber-100"
                          >
                            <Mic className="h-4 w-4 text-amber-700" />
                            Record
                          </Link>
                          <button
                            type="button"
                            disabled={busyCaseId === c.id}
                            onClick={() => handleCloseCase(c.id)}
                            title="Mark Case as Closed"
                            className="flex min-h-[42px] items-center justify-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-bold text-slate-700 hover:bg-slate-100 disabled:opacity-50"
                          >
                            <Archive className="h-4 w-4" />
                            Close
                          </button>
                        </>
                      ) : (
                        <button
                          type="button"
                          disabled={busyCaseId === c.id}
                          onClick={() => handleReopenCase(c.id)}
                          className="flex min-h-[42px] items-center justify-center gap-1.5 rounded-xl border border-emerald-300 bg-emerald-50 px-3.5 py-2 text-xs font-bold text-emerald-900 hover:bg-emerald-100 disabled:opacity-50"
                        >
                          <RotateCcw className="h-4 w-4" />
                          Reopen
                        </button>
                      )}
                      <button
                        type="button"
                        disabled={busyCaseId === c.id}
                        onClick={() => handleMoveToTrash(c.id)}
                        title="Move Case to Trash Bin"
                        className="flex min-h-[42px] items-center justify-center rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-red-700 hover:bg-red-100 disabled:opacity-50"
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Create Case Modal */}
      {showNewModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/70 p-4 backdrop-blur-sm">
          <div className="w-full max-w-lg rounded-2xl bg-white shadow-2xl">
            <div className="flex items-center justify-between rounded-t-2xl bg-navy-900 px-5 py-4 text-white">
              <h3 className="text-base font-bold">Create New Case Matter</h3>
              <button
                type="button"
                onClick={() => setShowNewModal(false)}
                className="rounded-lg p-1 hover:bg-slate-800"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <form onSubmit={handleCreateCase} className="space-y-3.5 p-5">
              {formError && (
                <div className="rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700">
                  {formError}
                </div>
              )}
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block text-xs font-semibold text-slate-600">
                    Case Number
                  </label>
                  <input
                    required
                    placeholder="RCS/2026/510"
                    value={caseNumber}
                    onChange={(e) => setCaseNumber(e.target.value)}
                    className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs font-semibold text-slate-600">
                    Primary Language
                  </label>
                  <select
                    value={language}
                    onChange={(e) => setLanguage(e.target.value)}
                    className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
                  >
                    <option value="hi">Hindi (HI / HI-EN)</option>
                    <option value="mr">Marathi (MR / MR-EN)</option>
                    <option value="te">Telugu (TE / TE-EN)</option>
                    <option value="ta">Tamil (TA / TA-EN)</option>
                    <option value="en">English (EN)</option>
                  </select>
                </div>
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-600">
                  Matter Title
                </label>
                <input
                  required
                  placeholder="Kulkarni vs. Joshi — Property Partition"
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block text-xs font-semibold text-slate-600">
                    Court
                  </label>
                  <input
                    required
                    value={court}
                    onChange={(e) => setCourt(e.target.value)}
                    className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs font-semibold text-slate-600">
                    Case Type
                  </label>
                  <input
                    required
                    value={caseType}
                    onChange={(e) => setCaseType(e.target.value)}
                    className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block text-xs font-semibold text-slate-600">
                    Client Name
                  </label>
                  <input
                    required
                    placeholder="Sunil Kulkarni"
                    value={clientName}
                    onChange={(e) => setClientName(e.target.value)}
                    className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs font-semibold text-slate-600">
                    Client Phone (10 digits, Optional)
                  </label>
                  <input
                    type="tel"
                    inputMode="numeric"
                    maxLength={10}
                    pattern="\d{10}"
                    placeholder="9876543210"
                    value={clientPhone}
                    onChange={(e) =>
                      setClientPhone(
                        e.target.value.replace(/\D/g, "").slice(0, 10)
                      )
                    }
                    className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
              </div>
              <div className="flex justify-end gap-3 pt-2">
                <button
                  type="button"
                  onClick={() => setShowNewModal(false)}
                  className="min-h-[42px] rounded-xl border border-slate-300 px-4 py-2 text-sm font-semibold"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={creating}
                  className="min-h-[42px] rounded-xl bg-navy-900 px-5 py-2 text-sm font-bold text-white"
                >
                  {creating ? "Creating..." : "Create Case"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Add Junior / Team Member Modal */}
      {showTeamModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/70 p-4 backdrop-blur-sm">
          <div className="w-full max-w-lg rounded-2xl bg-white shadow-2xl">
            <div className="flex items-center justify-between rounded-t-2xl bg-navy-900 px-5 py-4 text-white">
              <div className="flex items-center gap-2">
                <UserPlus className="h-5 w-5 text-amber-400" />
                <h3 className="text-base font-bold">
                  Onboard Junior Advocate / Staff
                </h3>
              </div>
              <button
                type="button"
                onClick={() => setShowTeamModal(false)}
                className="rounded-lg p-1 hover:bg-slate-800"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <form onSubmit={handleAddTeamMember} className="space-y-3.5 p-5">
              {teamError && (
                <div className="rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700">
                  {teamError}
                </div>
              )}
              {teamSuccess && (
                <div className="rounded-lg bg-emerald-50 px-3 py-2 text-xs font-semibold text-emerald-800">
                  {teamSuccess}
                </div>
              )}
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-600">
                  Full Name
                </label>
                <input
                  required
                  placeholder="Adv. Vikram Deshpande"
                  value={memberName}
                  onChange={(e) => setMemberName(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-xs font-semibold text-slate-600">
                    Login Email (Unique)
                  </label>
                  <input
                    required
                    type="email"
                    placeholder="vikram@chambers.in"
                    value={memberEmail}
                    onChange={(e) => setMemberEmail(e.target.value)}
                    className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs font-semibold text-slate-600">
                    Mobile Number (10 digits, Unique)
                  </label>
                  <input
                    required
                    type="tel"
                    inputMode="numeric"
                    maxLength={10}
                    pattern="\d{10}"
                    placeholder="9876543210"
                    value={memberPhone}
                    onChange={(e) =>
                      setMemberPhone(
                        e.target.value.replace(/\D/g, "").slice(0, 10)
                      )
                    }
                    className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-600">
                  Temporary Password (min 6 chars)
                </label>
                <input
                  required
                  minLength={6}
                  type="password"
                  placeholder="••••••"
                  value={memberPassword}
                  onChange={(e) => setMemberPassword(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block text-xs font-semibold text-slate-600">
                    Role
                  </label>
                  <select
                    value={memberRole}
                    onChange={(e) => setMemberRole(e.target.value as UserRole)}
                    className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
                  >
                    <option value="junior_advocate">Junior Advocate</option>
                    <option value="paralegal">Paralegal</option>
                    <option value="senior_advocate">Senior Advocate</option>
                  </select>
                </div>
                <div>
                  <label className="mb-1 block text-xs font-semibold text-slate-600">
                    Language
                  </label>
                  <select
                    value={memberLang}
                    onChange={(e) => setMemberLang(e.target.value)}
                    className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
                  >
                    <option value="en">English</option>
                    <option value="hi">Hindi</option>
                    <option value="mr">Marathi</option>
                    <option value="te">Telugu</option>
                    <option value="ta">Tamil</option>
                  </select>
                </div>
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-600">
                  Assign to Case Immediately (Optional)
                </label>
                <select
                  value={memberCaseId}
                  onChange={(e) => setMemberCaseId(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
                >
                  <option value="">— Do not assign to a case yet —</option>
                  {cases.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.case_number} — {c.title}
                    </option>
                  ))}
                </select>
              </div>
              <div className="flex justify-end gap-3 pt-2">
                <button
                  type="button"
                  onClick={() => setShowTeamModal(false)}
                  className="min-h-[42px] rounded-xl border border-slate-300 px-4 py-2 text-sm font-semibold"
                >
                  Close
                </button>
                <button
                  type="submit"
                  disabled={addingMember}
                  className="min-h-[42px] rounded-xl bg-navy-900 px-5 py-2 text-sm font-bold text-white disabled:opacity-50"
                >
                  {addingMember ? "Creating..." : "Create Account"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
      {/* Permanent Delete Confirmation Modal */}
      {confirmDeleteCase && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/70 p-4 backdrop-blur-sm">
          <div className="w-full max-w-md rounded-2xl bg-white shadow-2xl">
            <div className="flex items-center justify-between rounded-t-2xl bg-red-700 px-5 py-4 text-white">
              <div className="flex items-center gap-2">
                <Trash2 className="h-5 w-5" />
                <h3 className="text-base font-bold">Permanently Delete Case?</h3>
              </div>
              <button
                type="button"
                onClick={() => setConfirmDeleteCase(null)}
                className="rounded-lg p-1 hover:bg-red-800"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="space-y-3 p-5 text-sm text-slate-700">
              <p className="font-bold text-slate-900">
                {confirmDeleteCase.case_number} — {confirmDeleteCase.title}
              </p>
              <p className="text-xs leading-relaxed text-red-800">
                This action <strong>cannot be undone</strong>. It will permanently
                erase all consultations, transcript segments, extracted facts,
                briefs, timeline events, hearings, uploaded documents &amp; audio
                files, tasks, handovers, and client updates for this case.
              </p>
              <div className="flex justify-end gap-3 pt-2">
                <button
                  type="button"
                  onClick={() => setConfirmDeleteCase(null)}
                  className="min-h-[42px] rounded-xl border border-slate-300 px-4 py-2 text-xs font-bold text-slate-700"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  disabled={busyCaseId === confirmDeleteCase.id}
                  onClick={handlePermanentDelete}
                  className="min-h-[42px] rounded-xl bg-red-700 px-4 py-2 text-xs font-bold text-white hover:bg-red-800 disabled:opacity-50"
                >
                  {busyCaseId === confirmDeleteCase.id
                    ? "Deleting..."
                    : "Yes, Delete All Records"}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </AppShell>
  );
}
