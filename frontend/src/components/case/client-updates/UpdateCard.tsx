"use client";

import * as React from "react";
import { Check, CheckCircle2, Copy, Languages, Lock, MessageCircle } from "lucide-react";
import { AiLabel } from "@/components/common/AiLabel";
import { Badge, Button, Card, Notice, Skeleton, Tooltip, toast, useConfirm } from "@/components/ui";
import { SmartEditor, type EditSource } from "@/components/editor";
import { HistoryButton } from "@/components/history/VersionHistory";
import { ReadInSwitch, TranslatedNote, useEntityTranslation } from "@/components/translate/ReadIn";
import { apiFetch, copyText, errorMessage } from "@/lib/api";
import { invalidate } from "@/lib/data";
import { languageName, languageTag, normalizeLanguage } from "@/lib/languages";
import { cn, formatDate, formatDateTime } from "@/lib/utils";
import { useCase } from "../CaseContext";
import { usePeople } from "../handover/model";
import { NewLanguageDraft } from "./NewLanguageDraft";
import { sharedLine, UPDATE_STATUS, whatsappUrl, type ClientUpdateRecord, type ShareChannel } from "./model";

/** One client update: read it, (senior) edit and approve it, then copy it or share it on WhatsApp. */
export function UpdateCard({
  update: u,
  highlighted,
  onChanged,
  onCreated,
}: {
  update: ClientUpdateRecord;
  highlighted?: boolean;
  onChanged: () => Promise<unknown>;
  /** A new draft was written from this update (another language). */
  onCreated?: (created: ClientUpdateRecord) => void;
}) {
  const { caseId, data, can, isClosed, isTrashed, readIn, setReadIn } = useCase();
  const people = usePeople();
  const confirm = useConfirm();
  const status = UPDATE_STATUS[u.status] ?? UPDATE_STATUS.draft;
  const approved = u.status === "approved" || u.status === "sent";
  const locked = isTrashed;

  const clientName = data?.client?.name ?? "the client";
  const phone = data?.client?.phone ?? null;
  const approver = (u.approved_by ? people.get(u.approved_by)?.name : null) ?? u.approved_by_name ?? null;
  const author = (u.created_by ? people.get(u.created_by)?.name : null) ?? u.created_by_name ?? null;
  const sharedAt = u.shared_at ?? u.sent_at ?? null;
  const sharedBy = u.shared_by_name ?? u.sent_by_name ?? null;
  const sharedVia = u.shared_via ?? u.sent_via ?? null;

  /* ---- editing: a senior advocate edits a draft before approving it ---- */
  const canEdit = can.approve && !approved && !isClosed && !locked;
  const canWriteAnother = can.verify && !locked && !isClosed;
  const [text, setText] = React.useState(u.content);
  const baseline = React.useRef(u.content);
  const sourceRef = React.useRef<{ source: EditSource; note?: string }>({ source: "manual" });
  const [busy, setBusy] = React.useState<"approve" | "save" | null>(null);
  const [copied, setCopied] = React.useState(false);
  const dirty = canEdit && text !== u.content;

  React.useEffect(() => {
    // The record changed on the server (approved, restored from history, edited elsewhere): show it.
    if (u.content !== baseline.current) {
      baseline.current = u.content;
      setText(u.content);
    }
  }, [u.content]);

  React.useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  /* ---- reading in another language ---- */
  const tr = useEntityTranslation<{ content?: string | null }>(caseId, "client_update", u.id, readIn, u.language);
  const target = readIn === "original" ? null : normalizeLanguage(readIn);
  const showTranslated = tr.isTranslated && !!tr.translation?.fields?.content;
  const translatedText = tr.translation?.fields?.content ?? null;

  const saveDraft = async (quiet = false): Promise<boolean> => {
    setBusy("save");
    try {
      await apiFetch(`/api/client-updates/${u.id}`, {
        method: "PATCH",
        body: JSON.stringify({ content: text, source: sourceRef.current.source, note: sourceRef.current.note }),
      });
      if (!quiet) toast.success("Draft saved");
      invalidate(`/api/cases/${caseId}/history`, `/api/cases/${caseId}/translate`);
      await onChanged();
      return true;
    } catch (err) {
      toast.error("Couldn't save the draft", { description: errorMessage(err) });
      return false;
    } finally {
      setBusy(null);
    }
  };

  const approve = async () => {
    const ok = await confirm({
      title: "Approve this update?",
      description: `Once approved it can be copied or sent to ${clientName} on WhatsApp in ${languageName(u.language)}. Check names, dates and amounts against the case first.`,
      confirmLabel: "Approve update",
    });
    if (!ok) return;
    // Edits are saved first, with how they were made. Approving without edits signs the update in the approver's name.
    if (dirty && !(await saveDraft(true))) return;
    setBusy("approve");
    try {
      await apiFetch(`/api/client-updates/${u.id}/approve`, {
        method: "POST",
        body: JSON.stringify(dirty ? { content: text } : {}),
      });
      toast.success("Update approved", { description: "You can now copy it or share it on WhatsApp." });
      invalidate(`/api/cases/${caseId}`, `/api/cases/${caseId}/history`);
      await onChanged();
    } catch (err) {
      toast.error("Couldn't approve the update", { description: errorMessage(err) });
    } finally {
      setBusy(null);
    }
  };

  /* ---- sharing: copy or WhatsApp, then record who shared it, when and how ---- */
  const canRecordShare = can.verify && !locked;
  const recordShared = async (channel: ShareChannel) => {
    if (!canRecordShare) return;
    try {
      await apiFetch(`/api/client-updates/${u.id}/mark-sent`, { method: "POST", body: JSON.stringify({ channel }) });
      invalidate(`/api/cases/${caseId}/history`);
      await onChanged();
    } catch {
      // The text was already copied or opened in WhatsApp; the record of it can wait for the next time.
    }
  };

  const copy = async () => {
    const ok = await copyText(u.content);
    if (ok) {
      setCopied(true);
      toast.success("Copied", { description: "The approved text is on your clipboard." });
      window.setTimeout(() => setCopied(false), 2000);
      void recordShared("copy");
    } else {
      toast.error("Couldn't copy", { description: "Select the text and copy it manually." });
    }
  };

  const share = () => {
    const url = u.whatsapp_url || whatsappUrl(phone, u.content);
    window.open(url, "_blank", "noopener,noreferrer");
    toast.message(phone ? `Opening WhatsApp for ${clientName}` : "Opening WhatsApp", {
      description: phone ? "Check the message, then press send." : "No number is saved for this client. Choose who to send it to.",
    });
    void recordShared("whatsapp");
  };

  return (
    <Card
      id={`update-${u.id}`}
      className={cn("scroll-mt-28 transition-shadow", highlighted && "ring-2 ring-primary/40 ring-offset-2 ring-offset-canvas")}
    >
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-3 border-b border-border px-5 py-4">
        <div className="flex min-w-0 items-start gap-3">
          <span className="mt-0.5 flex size-9 shrink-0 items-center justify-center rounded-lg border border-border bg-surface-muted text-fg-muted">
            <Languages className="size-[18px]" />
          </span>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-md font-semibold text-fg">Update in {languageName(u.language)}</h3>
              <Badge tone={status.tone} dot>
                {status.label}
              </Badge>
            </div>
            <p className="mt-0.5 flex flex-wrap items-center gap-x-2 text-xs text-fg-subtle">
              <span>
                For {clientName}
                {approved && phone ? ` · ${phone}` : ""}
              </span>
              <span aria-hidden>·</span>
              <span>
                {author ? `Drafted by ${author}, ` : "Drafted "}
                {formatDate(u.created_at)}
              </span>
              <AiLabel className="ml-1" />
            </p>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-1.5 sm:ml-auto">
          <ReadInSwitch value={readIn} onChange={setReadIn} sourceLanguage={u.language} loading={tr.loading} />
          <HistoryButton
            caseId={caseId}
            entityType="client_update"
            entityId={u.id}
            title="Client update history"
            subtitle="Every edit and approval."
            lang={languageTag(u.language)}
            canRestore={canEdit}
          />
        </div>
      </div>

      <div className="px-5 py-5">
        {tr.error && target ? (
          <Notice
            tone="danger"
            className="mb-4"
            title="Couldn't translate this update"
            action={
              <div className="flex gap-2">
                <Button size="xs" variant="secondary" onClick={() => tr.retry()}>
                  Retry
                </Button>
                <Button size="xs" variant="ghost" onClick={() => setReadIn("original")}>
                  Show original
                </Button>
              </div>
            }
          >
            {tr.error.status === 404 || tr.error.status === 405 ? "Translation isn't available right now." : tr.error.message} Showing the
            original for now.
          </Notice>
        ) : null}

        {tr.loading && target ? (
          <div className="space-y-3" aria-busy>
            <p className="text-sm text-fg-subtle">Translating the update…</p>
            <Skeleton className="h-4 w-3/4" />
            <Skeleton className="h-4 w-full" />
            <Skeleton className="h-4 w-2/3" />
          </div>
        ) : showTranslated && translatedText ? (
          <div className="space-y-3">
            <p lang={languageTag(target)} className="whitespace-pre-line text-md leading-7 text-fg">
              {translatedText}
            </p>
            <TranslatedNote
              sourceLanguage={u.language}
              targetLanguage={target ?? "en"}
              needsReview={tr.translation?.needs_review}
              onShowOriginal={() => setReadIn("original")}
            />
            {canEdit && (
              <p className="text-xs text-fg-subtle">
                This is a reading copy. Show the original to edit or approve the wording the client will receive.
              </p>
            )}
          </div>
        ) : canEdit ? (
          <SmartEditor
            value={text}
            onChange={setText}
            caseId={caseId}
            surface="client_update"
            language={u.language}
            minHeight={200}
            maxHeight={420}
            aria-label={`Client update in ${languageName(u.language)}`}
            onEditSource={(source, note) => (sourceRef.current = { source, note })}
          />
        ) : (
          <p lang={languageTag(u.language)} className="whitespace-pre-line text-md leading-7 text-fg">
            {u.content}
          </p>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2 rounded-b-xl border-t border-border bg-surface-muted/60 px-5 py-3">
        {!approved ? (
          can.approve ? (
            !locked && !isClosed ? (
              <>
                {dirty && <span className="mr-auto text-xs text-warning">Unsaved changes</span>}
                {!dirty && <span className="mr-auto text-xs text-fg-subtle">Read it through, edit anything, then approve.</span>}
                {dirty && (
                  <Button variant="secondary" size="sm" onClick={() => void saveDraft()} loading={busy === "save"}>
                    Save draft
                  </Button>
                )}
                {canWriteAnother && !dirty && <NewLanguageDraft update={u} caseId={caseId} onCreated={(c) => onCreated?.(c)} />}
                <Button
                  variant="primary"
                  size="sm"
                  onClick={() => void approve()}
                  loading={busy === "approve"}
                  disabled={!text.trim() || (!!target && showTranslated)}
                >
                  <CheckCircle2 />
                  Approve update
                </Button>
              </>
            ) : (
              <span className="text-xs text-fg-subtle">
                This case is {isTrashed ? "in the trash" : "closed"}, so the update can't be approved.
              </span>
            )
          ) : (
            <>
              <p className="mr-auto flex items-center gap-2 text-sm text-fg-muted">
                <Lock className="size-4 text-fg-subtle" aria-hidden />
                Waiting for a senior advocate to approve. You can share it once it is approved.
              </p>
              <Tooltip content="Your role can't do this">
                <span tabIndex={0}>
                  <Button variant="primary" size="sm" disabled aria-label="Approve update (not available to your role)">
                    <CheckCircle2 />
                    Approve update
                  </Button>
                </span>
              </Tooltip>
              {canWriteAnother && <NewLanguageDraft update={u} caseId={caseId} onCreated={(c) => onCreated?.(c)} />}
            </>
          )
        ) : (
          <>
            <p className="mr-auto flex items-center gap-1.5 text-xs text-fg-subtle">
              <CheckCircle2 className="size-3.5 text-success" aria-hidden />
              {approver ? `Approved by ${approver}` : "Approved"}
              {u.approved_at ? ` · ${formatDateTime(u.approved_at)}` : ""}
            </p>
            {!locked && (
              <>
                <Button variant="secondary" size="sm" onClick={() => void copy()}>
                  {copied ? <Check className="text-success" /> : <Copy />}
                  {copied ? "Copied" : "Copy text"}
                </Button>
                <Button variant="secondary" size="sm" onClick={share}>
                  <MessageCircle />
                  Share on WhatsApp
                </Button>
              </>
            )}
            {canWriteAnother && <NewLanguageDraft update={u} caseId={caseId} onCreated={(c) => onCreated?.(c)} />}
          </>
        )}
        {u.status === "sent" && sharedAt && (
          <p className="basis-full text-xs text-fg-subtle">
            {sharedLine(sharedVia, sharedBy)} · {formatDateTime(sharedAt)}
          </p>
        )}
      </div>
    </Card>
  );
}
