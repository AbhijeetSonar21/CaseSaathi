"use client";

import * as React from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { FilePen, LayoutTemplate, Lock, Plus, Search } from "lucide-react";
import { downloadFile } from "@/lib/api";
import { invalidate } from "@/lib/data";
import { useAuth } from "@/context/AuthContext";
import { pluralize } from "@/lib/utils";
import { Button, EmptyState, Input, Notice, Segmented, Skeleton, toast, useConfirm } from "@/components/ui";
import { useCase } from "@/components/case/CaseContext";
import { SectionActions } from "@/components/case/SectionActions";
import { DraftTable } from "@/components/case/drafting/DraftList";
import { DraftEditor } from "@/components/case/drafting/DraftEditor";
import { NewDraftDialog } from "@/components/case/drafting/NewDraftDialog";
import { AiLabel } from "@/components/common/AiLabel";
import { deleteDraft, draftErrorMessage, draftPaths, useDraftList } from "@/components/documents/draft-api";
import type { DraftSummary } from "@/components/documents/draft-types";

type StatusFilter = "all" | "draft" | "finalized";

export default function DraftingSection() {
  const { caseId, data, isClosed, isTrashed, setSection } = useCase();
  const { user } = useAuth();
  const confirm = useConfirm();
  const params = useSearchParams();
  const list = useDraftList(caseId);

  const [newOpen, setNewOpen] = React.useState(false);
  const [query, setQuery] = React.useState("");
  const [status, setStatus] = React.useState<StatusFilter>("all");

  const readOnly = isClosed || isTrashed;
  const isAdvocate = user?.role === "senior_advocate" || user?.role === "junior_advocate";
  const hasRecord = !!data && (data.stats.verified_facts_count > 0 || data.briefs.some((b) => b.summary_status === "confirmed"));

  const people = React.useMemo(() => new Map((data?.participants ?? []).map((p) => [p.user_id, p.full_name])), [data?.participants]);
  const creatorName = React.useCallback((id: string) => (id === user?.id ? "You" : people.get(id) ?? null), [people, user?.id]);

  const draftParam = params.get("draft");
  const openDraft = (id: string) => setSection("drafting", { draft: id });
  const closeDraft = () => setSection("drafting", { draft: null });
  const refreshList = React.useCallback(() => void invalidate(draftPaths(caseId).list), [caseId]);

  const exportFrom = async (d: DraftSummary, format: "docx" | "pdf") => {
    const label = format === "docx" ? "Word" : "PDF";
    const id = toast.loading(`Preparing the ${label} file…`);
    try {
      await downloadFile(draftPaths(caseId).export(d.id, format), `${d.title}.${format}`);
      toast.success(`${label} file downloaded`, { id });
    } catch (err) {
      toast.error(`Couldn't download the ${label} file`, { id, description: draftErrorMessage(err) });
    }
  };

  const remove = async (d: DraftSummary) => {
    const ok = await confirm({
      title: `Delete “${d.title}”?`,
      description: d.status === "finalized" ? "This draft is final. Deleting removes it and its history from the case. This can't be undone." : "The draft and its history are removed from the case. This can't be undone.",
      confirmLabel: "Delete draft",
      tone: "danger",
    });
    if (!ok) return;
    try {
      await deleteDraft(caseId, d.id);
      toast.success("Draft deleted", { description: d.title });
      if (draftParam === d.id) closeDraft();
      refreshList();
    } catch (err) {
      toast.error("Couldn't delete the draft", { description: draftErrorMessage(err) });
    }
  };

  const all = list.data ?? [];
  const shown = all.filter((d) => {
    if (status !== "all" && d.status !== status) return false;
    const q = query.trim().toLowerCase();
    return !q || d.title.toLowerCase().includes(q) || d.doc_type_label.toLowerCase().includes(q);
  });
  const hasDrafts = all.length > 0;
  const canDelete = (d: DraftSummary) => !readOnly && (isAdvocate || d.created_by === user?.id);

  return (
    <div className="space-y-5">
      <SectionActions>
        <Button asChild variant="secondary">
          <Link href="/templates" aria-label="Court formats">
            <LayoutTemplate />
            <span className="hidden sm:inline">Court formats</span>
          </Link>
        </Button>
        {!readOnly && (
          <Button variant="primary" onClick={() => setNewOpen(true)}>
            <Plus />
            New draft
          </Button>
        )}
      </SectionActions>

      {readOnly && (
        <Notice tone="neutral" icon={<Lock />}>
          {isTrashed ? "This case is in the trash. Restore it to write or change drafts." : "This case is closed. You can still read and export drafts. Reopen the case to change them."}
        </Notice>
      )}

      {!readOnly && !hasRecord && data && (
        <Notice
          tone="warning"
          title="Drafts are written from checked information"
          action={
            <div className="flex gap-2">
              <Button size="sm" variant="secondary" onClick={() => setSection("consultations")}>
                Open consultations
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setSection("facts")}>
                Open facts
              </Button>
            </div>
          }
        >
          Confirm a summary or verify a fact first.
        </Notice>
      )}

      {list.error && !list.data ? (
        <Notice
          tone="danger"
          title="Couldn't load the drafts"
          action={
            <Button size="sm" variant="secondary" onClick={() => void list.mutate()}>
              Try again
            </Button>
          }
        >
          {draftErrorMessage(list.error)}
        </Notice>
      ) : list.isLoading && !list.data ? (
        <div className="space-y-2" aria-busy>
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-14 w-full rounded-xl" />
          ))}
        </div>
      ) : !hasDrafts ? (
        <EmptyState
          icon={<FilePen />}
          title="No drafts yet"
          description="Affidavits, notices, plaints and petitions from the verified record, in your court's format."
          action={
            !readOnly ? (
              <Button variant="primary" onClick={() => setNewOpen(true)} disabled={!hasRecord && !!data}>
                <Plus />
                New draft
              </Button>
            ) : undefined
          }
        />
      ) : (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="w-full sm:w-72">
              <Input inputSize="sm" leading={<Search />} value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search drafts" aria-label="Search drafts" />
            </div>
            <div className="flex items-center gap-3">
              <AiLabel className="hidden md:inline-flex" />
              <Segmented
                value={status}
                onValueChange={setStatus}
                aria-label="Show"
                options={[
                  { value: "all", label: "All", count: all.length },
                  { value: "draft", label: "Drafts", count: all.filter((d) => d.status === "draft").length },
                  { value: "finalized", label: "Final", count: all.filter((d) => d.status === "finalized").length },
                ]}
              />
            </div>
          </div>
          {shown.length === 0 ? (
            <EmptyState
              compact
              icon={<Search />}
              title="No drafts match"
              description="Try a different word, or show all drafts."
              action={
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() => {
                    setQuery("");
                    setStatus("all");
                  }}
                >
                  Clear filters
                </Button>
              }
            />
          ) : (
            <DraftTable drafts={shown} activeId={draftParam} creatorName={creatorName} canDelete={canDelete} onOpen={(d) => openDraft(d.id)} onExport={exportFrom} onDelete={remove} />
          )}
          <p className="text-xs text-fg-subtle">{pluralize(all.length, "draft")} in this case.</p>
        </div>
      )}

      <NewDraftDialog
        open={newOpen}
        onOpenChange={setNewOpen}
        caseId={caseId}
        caseLanguage={data?.language}
        court={data?.court}
        clientName={data?.client?.name}
        hasRecord={hasRecord || !data}
        onCreated={(d) => {
          refreshList();
          openDraft(d.id);
        }}
        onGoToRecord={(s) => {
          setNewOpen(false);
          setSection(s);
        }}
      />

      {draftParam && (
        <DraftEditor
          caseId={caseId}
          draftId={draftParam}
          caseReadOnly={readOnly}
          creatorName={creatorName}
          onClose={closeDraft}
          onOpenDraft={openDraft}
          onChanged={refreshList}
          onOpenDocument={(doc) => setSection("documents", { doc, draft: null })}
        />
      )}
    </div>
  );
}
