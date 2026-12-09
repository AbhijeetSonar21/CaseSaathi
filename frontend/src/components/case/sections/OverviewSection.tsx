"use client";

import * as React from "react";
import dynamic from "next/dynamic";
import { ChevronDown, ClipboardCheck } from "lucide-react";
import { useAuth } from "@/context/AuthContext";
import { useApi } from "@/lib/data";
import { cn, formatDate, pluralize } from "@/lib/utils";
import { useCase } from "@/components/case/CaseContext";
import { Card, Sheet, SheetBody, SheetContent, SheetHeader } from "@/components/ui";
import { ClosedNotice, useCanChange } from "@/components/case/facts/common";
import type { HearingRow, TaskRow } from "@/components/case/facts/types";
import { isOverdueUpdate, splitHearings } from "@/components/case/hearings/hearingUtils";
import { PostHearingSheet } from "@/components/case/hearings/PostHearingSheet";
import { SummaryGate } from "@/components/case/brief/SummaryGate";
import { isConfirmed, isDraft, sortBriefs } from "@/components/case/brief/briefUtils";
import { isSuggestion } from "@/components/case/tasks/taskUtils";
import type { ClientUpdateRecord } from "@/components/case/client-updates/model";
import type { HandoverRecord } from "@/components/case/handover/model";
import { AskCase } from "@/components/case/overview/AskCase";
import { Attention, type AttentionItem } from "@/components/case/overview/Attention";
import { ActivityCard, MissingDocsCard, QuestionsCard, StatusSummary, TasksCard, TeamCard, type ActivityRow } from "@/components/case/overview/Cards";
import { QuickActions } from "@/components/case/overview/QuickActions";
import { NextHearingCard } from "@/components/case/overview/NextHearingCard";

const CaseTeamSheet = dynamic(() => import("../CaseTeamSheet"), { ssr: false });

const TWO_UP = "grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-1 xl:grid-cols-2";

export default function OverviewSection() {
  const { api, data, can, setSection, isLoading } = useCase();
  const { user } = useAuth();
  const canChange = useCanChange();

  const { data: hearings } = useApi<HearingRow[]>(api.hearings);
  const { data: tasks } = useApi<TaskRow[]>(api.tasks);
  const { data: updates } = useApi<ClientUpdateRecord[]>(api.clientUpdates);
  const { data: handovers } = useApi<HandoverRecord[]>(api.handovers);
  const { data: activity, isLoading: activityLoading } = useApi<{ items: ActivityRow[] }>(`${api.activity}?limit=5`);

  const [recordOpen, setRecordOpen] = React.useState(false);
  const [recordDate, setRecordDate] = React.useState<string | null>(null);
  const [gateOpen, setGateOpen] = React.useState(false);
  const [teamOpen, setTeamOpen] = React.useState(false);
  const [more, setMore] = React.useState(false);

  const briefs = React.useMemo(() => sortBriefs(data?.briefs), [data?.briefs]);
  const confirmed = briefs.find(isConfirmed) ?? null;
  const draft = briefs.find(isDraft) ?? null;

  const { upcoming } = React.useMemo(() => splitHearings(hearings ?? []), [hearings]);
  const caseDate = data?.next_hearing_date ?? null;
  const nextHearing = upcoming.find((h) => h.hearing_date === caseDate) ?? upcoming[0] ?? null;
  const nextDate = caseDate ?? nextHearing?.hearing_date ?? null;
  const unrecorded = (hearings ?? []).filter(isOverdueUpdate).sort((a, b) => b.hearing_date.localeCompare(a.hearing_date))[0] ?? null;

  const stats = data?.stats;
  const suggested = (tasks ?? []).filter(isSuggestion).length;
  const awaitingApproval = (updates ?? []).filter((u) => u.status === "draft").length;
  const unacknowledged = (handovers ?? []).filter((h) => h.status === "released" && !h.acknowledged_at);
  const forMe = unacknowledged.filter((h) => h.junior_id === user?.id);

  const openRecord = (date?: string | null) => {
    setRecordDate(date ?? null);
    setRecordOpen(true);
  };

  /* ---- what is waiting ---- */
  const attention: AttentionItem[] = [];
  if (draft) {
    attention.push({
      key: "summary",
      tone: "warning",
      icon: "summary",
      title: can.verify ? "A consultation summary is waiting for your confirmation" : "A consultation summary is waiting for an advocate to confirm",
      onOpen: () => setGateOpen(true),
    });
  }
  if (unrecorded && canChange) {
    attention.push({
      key: "hearing",
      tone: "danger",
      icon: "hearing",
      title: `The hearing on ${formatDate(unrecorded.hearing_date)} hasn't been recorded`,
      detail: "Say what happened; the next date and tasks are filled in.",
      onOpen: () => openRecord(unrecorded.hearing_date),
    });
  }
  if ((stats?.overdue_tasks_count ?? 0) > 0) {
    attention.push({
      key: "overdue",
      tone: "danger",
      icon: "overdue",
      title: `${pluralize(stats!.overdue_tasks_count, "task")} overdue`,
      detail: data?.overdue_tasks?.[0]?.title,
      onOpen: () => setSection("tasks"),
    });
  }
  if ((stats?.unverified_facts_count ?? 0) > 0) {
    attention.push({
      key: "facts",
      tone: "warning",
      icon: "facts",
      title: `${pluralize(stats!.unverified_facts_count, "fact")} ${stats!.unverified_facts_count === 1 ? "is" : "are"} waiting ${can.verify ? "to be verified" : "for an advocate to verify"}`,
      onOpen: () => setSection("facts"),
    });
  }
  if (suggested > 0) {
    attention.push({
      key: "suggested",
      tone: "info",
      icon: "suggested",
      title: `${pluralize(suggested, "suggested task")} to review`,
      detail: "From your consultations.",
      onOpen: () => setSection("tasks"),
    });
  }
  if ((data?.missing_documents?.length ?? 0) > 0) {
    attention.push({
      key: "documents",
      tone: "warning",
      icon: "documents",
      title: `${pluralize(data!.missing_documents.length, "document")} missing`,
      detail: data!.missing_documents[0],
      onOpen: () => setSection("documents"),
    });
  }
  if (awaitingApproval > 0) {
    attention.push({
      key: "updates",
      tone: "info",
      icon: "updates",
      title: `${pluralize(awaitingApproval, "client update")} ${can.approve ? "awaiting your approval" : "awaiting senior approval"}`,
      onOpen: () => setSection("client_updates"),
    });
  }
  if (unacknowledged.length > 0) {
    attention.push({
      key: "handover",
      tone: "info",
      icon: "handover",
      title: forMe.length > 0 ? `${pluralize(forMe.length, "handover")} for you to acknowledge` : `${pluralize(unacknowledged.length, "handover")} not acknowledged yet`,
      onOpen: () => setSection("handover"),
    });
  }

  return (
    <div className="space-y-6">
      <ClosedNotice />

      <AskCase />

      {/* Where it stands and the next court date: one card, one glance. */}
      <Card className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,21rem),1fr))] gap-x-10 gap-y-6 p-5">
        <NextHearingCard
          date={nextDate}
          hearing={nextHearing}
          court={data?.court}
          judge={data?.judge}
          canRecord={canChange}
          onOpen={() => setSection("hearings")}
          onRecord={() => openRecord(null)}
        />
        <StatusSummary confirmed={confirmed} draft={draft} onOpenBrief={() => setSection("brief")} />
      </Card>

      <Attention items={attention} loading={isLoading && !data} />

      <QuickActions canChange={canChange} />

      {/* Everything else about the case, one click away. */}
      <div>
        <button
          type="button"
          onClick={() => setMore((v) => !v)}
          aria-expanded={more}
          className="inline-flex items-center gap-1.5 rounded-md px-1 py-1 text-sm font-medium text-fg-muted transition-colors hover:text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          <ChevronDown className={cn("size-4 transition-transform", more && "rotate-180")} aria-hidden />
          {more ? "Show less" : "More about this case"}
          {!more && <span className="text-xs font-normal text-fg-subtle">Tasks, missing documents, open questions, activity and team</span>}
        </button>
        {more && (
          <div className="mt-3 space-y-4 animate-in fade-in-0 slide-in-from-top-1 duration-200">
            <div className={TWO_UP}>
              <TasksCard
                pending={data?.pending_tasks ?? []}
                overdue={data?.overdue_tasks ?? []}
                openCount={stats?.pending_tasks_count ?? 0}
                overdueCount={stats?.overdue_tasks_count ?? 0}
                onOpenTask={(t) => setSection("tasks", { task: t.id })}
                onOpenAll={() => setSection("tasks")}
              />
              <MissingDocsCard items={data?.missing_documents ?? []} canUpload={canChange} onUpload={() => setSection("documents")} />
            </div>
            <div className={TWO_UP}>
              <QuestionsCard items={data?.follow_up_questions ?? []} />
              <ActivityCard items={activity?.items ?? []} loading={activityLoading} onOpen={() => setSection("activity")} />
            </div>
            <div className={TWO_UP}>
              <TeamCard members={data?.participants ?? []} canManage={can.manageTeam} onOpen={() => setTeamOpen(true)} />
            </div>
          </div>
        )}
      </div>

      <PostHearingSheet open={recordOpen} onOpenChange={setRecordOpen} defaultDate={recordDate} />

      <Sheet open={gateOpen && !!draft} onOpenChange={setGateOpen}>
        <SheetContent size="lg">
          <SheetHeader title="Review and confirm the summary" description="Confirm to build the brief and the facts to verify." icon={<ClipboardCheck />} />
          <SheetBody>
            {draft && (
              <SummaryGate
                bare
                brief={draft}
                onConfirmed={() => {
                  setGateOpen(false);
                  setSection("brief");
                }}
              />
            )}
          </SheetBody>
        </SheetContent>
      </Sheet>

      {teamOpen && <CaseTeamSheet open={teamOpen} onOpenChange={setTeamOpen} />}
    </div>
  );
}
