"use client";

import * as React from "react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  Archive,
  ArchiveRestore,
  CalendarClock,
  ChevronLeft,
  Landmark,
  Languages,
  Lock,
  MessageSquareText,
  Mic,
  MoreHorizontal,
  PencilLine,
  RotateCcw,
  Trash2,
  User,
  Users,
} from "lucide-react";
import { apiFetch, errorMessage } from "@/lib/api";
import { invalidate } from "@/lib/data";
import { forgetRecentCase, rememberRecentCase } from "@/lib/recent";
import { languageName } from "@/lib/languages";
import { cn, daysFromToday, formatDate, pluralize } from "@/lib/utils";
import {
  AvatarStack,
  Badge,
  Button,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  EmptyState,
  Kbd,
  Notice,
  Skeleton,
  SkeletonText,
  Tooltip,
  toast,
  useConfirm,
} from "@/components/ui";
import { invalidateCaseIndex } from "@/components/shell/CommandPalette";
import { AssistantProvider, useAssistant } from "./assistant/AssistantContext";
import { CaseProvider, useCase } from "./CaseContext";
import { SectionActionsSlotProvider } from "./SectionActions";
import { useActiveRecording } from "@/components/shell/RecordingChip";
import { SECTION_GROUPS, SECTIONS, getSection, type SectionId } from "./sections";

/* -------------------------------------------------------------------------- */
/* Sections are loaded on demand and isolated by an error boundary.            */
/* -------------------------------------------------------------------------- */

const loading = () => (
  <div className="space-y-4">
    <Skeleton className="h-8 w-56" />
    <SkeletonText lines={6} />
  </div>
);

const SECTION_COMPONENTS: Record<SectionId, React.ComponentType> = {
  overview: dynamic(() => import("./sections/OverviewSection"), { loading }),
  map: dynamic(() => import("./mindmap/MapSection"), { loading }),
  insights: dynamic(() => import("./sections/InsightsSection"), { loading }),
  consultations: dynamic(() => import("./sections/ConsultationsSection"), { loading }),
  brief: dynamic(() => import("./sections/BriefSection"), { loading }),
  facts: dynamic(() => import("./sections/FactsSection"), { loading }),
  timeline: dynamic(() => import("./sections/TimelineSection"), { loading }),
  documents: dynamic(() => import("./sections/DocumentsSection"), { loading }),
  hearings: dynamic(() => import("./sections/HearingsSection"), { loading }),
  drafting: dynamic(() => import("./sections/DraftingSection"), { loading }),
  tasks: dynamic(() => import("./sections/TasksSection"), { loading }),
  handover: dynamic(() => import("./sections/HandoverSection"), { loading }),
  client_updates: dynamic(() => import("./sections/ClientUpdatesSection"), { loading }),
  activity: dynamic(() => import("./sections/ActivitySection"), { loading }),
};

const AssistantPanel = dynamic(() => import("./assistant/AssistantPanel"), { ssr: false });

/** The panel is loaded the first time it is opened and then stays mounted, so it can slide in and out. */
function AssistantHost() {
  const { isOpen } = useAssistant();
  const [everOpened, setEverOpened] = React.useState(false);
  React.useEffect(() => {
    if (isOpen) setEverOpened(true);
  }, [isOpen]);
  return everOpened || isOpen ? <AssistantPanel /> : null;
}
const CaseDetailsSheet = dynamic(() => import("./CaseDetailsSheet"), { ssr: false });
const CaseTeamSheet = dynamic(() => import("./CaseTeamSheet"), { ssr: false });

class SectionBoundary extends React.Component<{ children: React.ReactNode; resetKey: string }, { error: Error | null }> {
  state = { error: null as Error | null };
  static getDerivedStateFromError(error: Error) {
    return { error };
  }
  componentDidUpdate(prev: { resetKey: string }) {
    if (prev.resetKey !== this.props.resetKey && this.state.error) this.setState({ error: null });
  }
  componentDidCatch(error: Error) {
    console.error("Section crashed", error);
  }
  render() {
    if (this.state.error) {
      return (
        <Notice
          tone="danger"
          title="This section couldn't be displayed"
          action={
            <Button size="sm" variant="secondary" onClick={() => this.setState({ error: null })}>
              Try again
            </Button>
          }
        >
          The rest of the case is unaffected. If this keeps happening, reload the page.
        </Notice>
      );
    }
    return this.props.children;
  }
}

/* -------------------------------------------------------------------------- */
/* Navigation                                                                  */
/* -------------------------------------------------------------------------- */

function useSectionBadges(): Partial<Record<SectionId, { value: number; tone: "neutral" | "warning" | "danger" }>> {
  const { data } = useCase();
  if (!data?.stats) return {};
  const s = data.stats;
  return {
    facts: s.unverified_facts_count ? { value: s.unverified_facts_count, tone: "warning" } : undefined,
    tasks: s.overdue_tasks_count
      ? { value: s.overdue_tasks_count, tone: "danger" }
      : s.pending_tasks_count
        ? { value: s.pending_tasks_count, tone: "neutral" }
        : undefined,
    documents: s.missing_documents_count ? { value: s.missing_documents_count, tone: "warning" } : undefined,
    consultations: s.consultations_count ? { value: s.consultations_count, tone: "neutral" } : undefined,
  } as Partial<Record<SectionId, { value: number; tone: "neutral" | "warning" | "danger" }>>;
}

const badgeTone = {
  neutral: "bg-surface-sunken text-fg-muted",
  warning: "bg-warning-soft text-warning",
  danger: "bg-danger-soft text-danger",
};

function CaseNav() {
  const { section, setSection } = useCase();
  const badges = useSectionBadges();
  const stripRef = React.useRef<HTMLElement>(null);
  // Keep the active tab visible in the horizontal strip (deep links often land on a far tab).
  React.useEffect(() => {
    const strip = stripRef.current;
    const el = strip?.querySelector<HTMLElement>('[aria-current="page"]');
    if (!strip || !el || strip.scrollWidth <= strip.clientWidth) return;
    const target = el.offsetLeft - (strip.clientWidth - el.offsetWidth) / 2;
    strip.scrollTo({ left: Math.max(0, target), behavior: "smooth" });
  }, [section]);
  return (
    <>
      {/* Desktop: grouped vertical nav */}
      <nav aria-label="Case sections" className="sticky top-topbar hidden h-[calc(100vh-56px)] w-56 shrink-0 overflow-y-auto border-r border-border bg-surface px-3 py-4 xl:block">
        {SECTION_GROUPS.map((g) => {
          const items = SECTIONS.filter((s) => s.group === g.id);
          return (
            <div key={g.id} className={cn(g.id !== "main" && "mt-4", g.id === "log" && "border-t border-border pt-3")}>
              {g.label && <p className="px-2.5 pb-1 text-2xs font-semibold uppercase tracking-wider text-fg-faint">{g.label}</p>}
              {items.map((s) => {
                const Icon = s.icon;
                const active = section === s.id;
                const b = badges[s.id];
                return (
                  <button
                    key={s.id}
                    type="button"
                    onClick={() => setSection(s.id)}
                    aria-current={active ? "page" : undefined}
                    className={cn(
                      "group flex h-9 w-full items-center gap-2.5 rounded-md px-2.5 text-sm transition-colors",
                      active ? "bg-primary-soft font-medium text-primary" : "text-fg-muted hover:bg-surface-sunken hover:text-fg",
                    )}
                  >
                    <Icon className={cn("size-4 shrink-0", active ? "text-primary" : "text-fg-subtle group-hover:text-fg-muted")} />
                    <span className="flex-1 truncate text-left">{s.label}</span>
                    {b && <span className={cn("tnum rounded-full px-1.5 py-px text-2xs font-semibold", badgeTone[b.tone])}>{b.value}</span>}
                  </button>
                );
              })}
            </div>
          );
        })}
      </nav>

      {/* Smaller screens: horizontal scrollable tabs */}
      <nav ref={stripRef} aria-label="Case sections" className="scroll-thin sticky top-topbar z-20 flex gap-1 overflow-x-auto border-b border-border bg-surface px-4 xl:hidden">
        {SECTIONS.map((s) => {
          const active = section === s.id;
          const b = badges[s.id];
          return (
            <button
              key={s.id}
              type="button"
              onClick={() => setSection(s.id)}
              aria-current={active ? "page" : undefined}
              className={cn(
                "relative flex h-11 shrink-0 items-center gap-1.5 px-2.5 text-sm transition-colors",
                active ? "font-medium text-primary" : "text-fg-muted hover:text-fg",
              )}
            >
              {s.label}
              {b && <span className={cn("tnum rounded-full px-1.5 text-2xs font-semibold", badgeTone[b.tone])}>{b.value}</span>}
              {active && <span className="absolute inset-x-2 bottom-0 h-0.5 rounded-full bg-primary" />}
            </button>
          );
        })}
      </nav>
    </>
  );
}

/* -------------------------------------------------------------------------- */
/* Header                                                                      */
/* -------------------------------------------------------------------------- */

function NextHearing({ date }: { date?: string | null }) {
  if (!date) return <span className="text-fg-subtle">No hearing scheduled</span>;
  const d = daysFromToday(date);
  const rel = d === null ? "" : d === 0 ? "today" : d === 1 ? "tomorrow" : d > 0 ? `in ${d} days` : `${Math.abs(d)} days ago`;
  return (
    <span className={cn(d !== null && d >= 0 && d <= 3 ? "font-medium text-warning" : "text-fg")}>
      {formatDate(date)}
      {rel && <span className="ml-1 font-normal text-fg-subtle">({rel})</span>}
    </span>
  );
}

function CaseHeader({ onEdit, onTeam }: { onEdit: () => void; onTeam: () => void }) {
  const router = useRouter();
  const confirm = useConfirm();
  const { data, caseId, can, isClosed, isTrashed, refresh, openAssistant, setSection, section } = useCase();
  const [busy, setBusy] = React.useState(false);
  const recording = useActiveRecording();

  if (!data) return null;

  const lifecycle = async (
    action: "close" | "reopen" | "trash" | "restore" | "permanent",
  ) => {
    const copy = {
      close: {
        title: "Close this case?",
        description: "It moves to Closed cases. Everything stays available and you can reopen it at any time.",
        confirmLabel: "Close case",
        done: "Case closed",
      },
      reopen: { title: "Reopen this case?", description: "It moves back to Active cases.", confirmLabel: "Reopen", done: "Case reopened" },
      trash: {
        title: "Move to trash?",
        description: "The case is hidden from everyone on it. You can restore it from Trash.",
        confirmLabel: "Move to trash",
        done: "Moved to trash",
      },
      restore: { title: "Restore this case?", description: "It returns to Active cases.", confirmLabel: "Restore", done: "Case restored" },
      permanent: {
        title: "Delete permanently?",
        description:
          "This erases the consultations, recordings, transcripts, facts, briefs, hearings, documents, tasks, handovers and client updates of this case. The audit trail keeps a record that it was deleted. This can't be undone.",
        confirmLabel: "Delete permanently",
        done: "Case deleted",
      },
    }[action];
    const ok = await confirm({
      title: copy.title,
      description: copy.description,
      confirmLabel: copy.confirmLabel,
      tone: action === "permanent" || action === "trash" ? "danger" : "default",
      typeToConfirm: action === "permanent" ? data.case_number : undefined,
    });
    if (!ok) return;
    setBusy(true);
    try {
      if (action === "permanent") {
        await apiFetch(`/api/cases/${caseId}/permanent`, { method: "DELETE" });
      } else {
        await apiFetch(`/api/cases/${caseId}/${action}`, { method: "POST" });
      }
      toast.success(copy.done, { description: `${data.case_number} · ${data.title}` });
      invalidateCaseIndex();
      invalidate("/api/cases");
      if (action === "permanent" || action === "trash") {
        forgetRecentCase(caseId);
        router.push(action === "trash" ? "/?bucket=trash" : "/");
      } else {
        await refresh();
      }
    } catch (err) {
      toast.error("That didn't work", { description: errorMessage(err) });
    } finally {
      setBusy(false);
    }
  };

  const team = (data.participants ?? []).map((p) => p.full_name);

  return (
    <header className="border-b border-border bg-surface px-4 pb-5 pt-4 lg:px-8">
      <Link
        href={isTrashed ? "/?bucket=trash" : isClosed ? "/?bucket=closed" : "/"}
        className="mb-1.5 -ml-1 inline-flex items-center gap-1 rounded px-1 text-sm text-fg-subtle transition-colors hover:text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
      >
        <ChevronLeft className="size-3.5" aria-hidden />
        {isTrashed ? "Trash" : isClosed ? "Closed cases" : "Cases"}
      </Link>

      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-3 lg:flex-nowrap">
        <div className="min-w-0 flex-1 basis-[18rem]">
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-xl font-semibold tracking-tight text-fg lg:text-2xl">{data.title}</h1>
            {isTrashed ? (
              <Badge tone="danger" dot>
                In trash
              </Badge>
            ) : isClosed ? (
              <Badge tone="neutral" dot>
                Closed
              </Badge>
            ) : (
              <Badge tone="success" dot>
                Active
              </Badge>
            )}
          </div>
          <dl className="mt-2 flex flex-wrap items-center gap-x-5 gap-y-1.5 text-sm text-fg-muted">
            <div className="flex items-center gap-1.5">
              <dt className="sr-only">Case number</dt>
              <dd className="tnum font-medium text-fg">{data.case_number}</dd>
            </div>
            <div className="flex items-center gap-1.5">
              <Landmark className="size-3.5 text-fg-subtle" aria-hidden />
              <dt className="sr-only">Court</dt>
              <dd>
                {data.court}
                {data.case_type ? <span className="text-fg-subtle"> · {data.case_type}</span> : null}
              </dd>
            </div>
            {data.client?.name && (
              <div className="flex items-center gap-1.5">
                <User className="size-3.5 text-fg-subtle" aria-hidden />
                <dt className="sr-only">Client</dt>
                <dd>{data.client.name}</dd>
              </div>
            )}
            <div className="flex items-center gap-1.5">
              <CalendarClock className="size-3.5 text-fg-subtle" aria-hidden />
              <dt className="sr-only">Next hearing</dt>
              <dd>
                <NextHearing date={data.next_hearing_date} />
              </dd>
            </div>
            <div className="flex items-center gap-1.5">
              <Languages className="size-3.5 text-fg-subtle" aria-hidden />
              <dt className="sr-only">Client language</dt>
              <dd>{languageName(data.client?.language || data.language)}</dd>
            </div>
            {team.length > 0 && (
              <div className="flex items-center gap-1.5">
                <dt className="sr-only">Team</dt>
                <dd>
                  <Tooltip content={team.join(", ")}>
                    <button type="button" onClick={onTeam} className="flex items-center gap-1.5 rounded-md hover:text-fg">
                      <AvatarStack names={team} max={4} size="sm" />
                      <span className="text-xs">{pluralize(team.length, "member")}</span>
                    </button>
                  </Tooltip>
                </dd>
              </div>
            )}
          </dl>
        </div>

        <div className="flex items-center gap-2 lg:shrink-0">
          {/* The Overview has its own, larger way in to the assistant: one entry point per screen. */}
          {section !== "overview" && (
            <Tooltip content="Ask about this case" shortcut="⌘J">
              <Button variant="secondary" onClick={() => openAssistant()} aria-label="Ask about this case">
                <MessageSquareText />
                Ask
              </Button>
            </Tooltip>
          )}
          {!isTrashed && !isClosed && recording?.caseId === caseId ? (
            <Button variant="secondary" onClick={() => setSection("consultations")} aria-label="Open the consultation being recorded">
              <span className="relative flex size-2" aria-hidden>
                <span className="absolute inline-flex size-full animate-ping rounded-full bg-danger opacity-60" />
                <span className="relative inline-flex size-2 rounded-full bg-danger" />
              </span>
              <span className="sm:hidden">Live</span>
              <span className="hidden sm:inline">Consultation in progress</span>
            </Button>
          ) : !isTrashed && !isClosed && !recording && section !== "consultations" ? (
            // One main action per screen: here it is the blue one on the Overview; elsewhere the section's own action is.
            <Button variant={section === "overview" ? "primary" : "secondary"} onClick={() => setSection("consultations", { start: "1" })} aria-label="Record consultation">
              <Mic />
              <span className="sm:hidden">Record</span>
              <span className="hidden sm:inline">Record consultation</span>
            </Button>
          ) : null}
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="ghost" size="icon" aria-label="More case actions" disabled={busy}>
                <MoreHorizontal />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-56">
              {can.editDetails && !isTrashed && (
                <DropdownMenuItem onSelect={onEdit}>
                  <PencilLine /> Edit case details
                </DropdownMenuItem>
              )}
              <DropdownMenuItem onSelect={onTeam}>
                <Users /> {can.manageTeam ? "Manage team" : "View team"}
              </DropdownMenuItem>
              {can.lifecycle && (
                <>
                  <DropdownMenuSeparator />
                  {isTrashed ? (
                    <DropdownMenuItem onSelect={() => void lifecycle("restore")}>
                      <ArchiveRestore /> Restore case
                    </DropdownMenuItem>
                  ) : isClosed ? (
                    <DropdownMenuItem onSelect={() => void lifecycle("reopen")}>
                      <RotateCcw /> Reopen case
                    </DropdownMenuItem>
                  ) : (
                    <DropdownMenuItem onSelect={() => void lifecycle("close")}>
                      <Lock /> Close case
                    </DropdownMenuItem>
                  )}
                  {!isTrashed && (
                    <DropdownMenuItem tone="danger" onSelect={() => void lifecycle("trash")}>
                      <Archive /> Move to trash
                    </DropdownMenuItem>
                  )}
                </>
              )}
              {can.deletePermanently && isTrashed && (
                <DropdownMenuItem tone="danger" onSelect={() => void lifecycle("permanent")}>
                  <Trash2 /> Delete permanently
                </DropdownMenuItem>
              )}
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </div>

      {isTrashed && (
        <Notice tone="warning" className="mt-4" title="This case is in the trash">
          It's hidden from the case list. Restore it to keep working on it.
        </Notice>
      )}
    </header>
  );
}

/* -------------------------------------------------------------------------- */

function WorkspaceBody() {
  const { data, error, isLoading, section, caseId } = useCase();
  const [editOpen, setEditOpen] = React.useState(false);
  const [teamOpen, setTeamOpen] = React.useState(false);
  const [actionsNode, setActionsNode] = React.useState<HTMLDivElement | null>(null);

  React.useEffect(() => {
    if (data?.id) rememberRecentCase({ id: data.id, title: data.title, case_number: data.case_number });
  }, [data?.id, data?.title, data?.case_number]);

  React.useEffect(() => {
    if (data?.title) document.title = `${data.title} · CaseSaathi`;
  }, [data?.title]);

  if (isLoading && !data) {
    return (
      <div className="px-4 py-6 lg:px-8">
        <Skeleton className="h-4 w-40" />
        <Skeleton className="mt-3 h-8 w-[420px] max-w-full" />
        <Skeleton className="mt-3 h-4 w-[560px] max-w-full" />
        <div className="mt-8">
          <SkeletonText lines={8} />
        </div>
      </div>
    );
  }

  if (!data) {
    return (
      <div className="px-4 py-16 lg:px-8">
        <EmptyState
          icon={<Lock />}
          title={error?.status === 404 ? "Case not found" : error?.status === 403 ? "You don't have access to this case" : "Couldn't open this case"}
          description={
            error?.status === 404
              ? "It may have been deleted, or the link is wrong."
              : error?.status === 403
                ? "Ask the senior advocate on the case to add you to the team."
                : error?.message || "Check your connection and try again."
          }
          action={
            <Button asChild variant="secondary">
              <Link href="/">Back to cases</Link>
            </Button>
          }
        />
      </div>
    );
  }

  const Section = SECTION_COMPONENTS[section];
  const def = getSection(section);

  return (
    <>
      <CaseHeader onEdit={() => setEditOpen(true)} onTeam={() => setTeamOpen(true)} />
      <div className="flex min-w-0 flex-1 flex-col xl:flex-row">
        <CaseNav />
        <section className="min-w-0 flex-1 px-4 py-6 lg:px-8" aria-labelledby="section-title">
          <div className={cn("mx-auto", section === "map" ? "max-w-none" : "max-w-[1120px]")}>
            <div className={cn("flex flex-wrap items-start justify-between gap-x-4 gap-y-3", section === "overview" ? "sr-only" : "mb-5")}>
              <div className="min-w-0">
                <h2 id="section-title" className="text-lg font-semibold text-fg">
                  {def.label}
                </h2>
                <p className="mt-0.5 text-sm text-fg-subtle">{def.description}</p>
              </div>
              <div ref={setActionsNode} className="flex flex-wrap items-center gap-2 empty:hidden" />
            </div>
            <SectionActionsSlotProvider node={actionsNode}>
              <SectionBoundary resetKey={`${caseId}:${section}`}>
                <Section />
              </SectionBoundary>
            </SectionActionsSlotProvider>
          </div>
        </section>
      </div>
      <AssistantHost />
      {editOpen && <CaseDetailsSheet open={editOpen} onOpenChange={setEditOpen} />}
      {teamOpen && <CaseTeamSheet open={teamOpen} onOpenChange={setTeamOpen} />}
    </>
  );
}

export function CaseWorkspace({ caseId }: { caseId: string }) {
  return (
    <AssistantProvider caseId={caseId}>
      <CaseProvider caseId={caseId}>
        <div className="flex min-h-[calc(100vh-56px)] flex-col">
          <WorkspaceBody />
        </div>
      </CaseProvider>
    </AssistantProvider>
  );
}
