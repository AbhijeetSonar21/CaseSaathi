"use client";

import * as React from "react";
import { ChevronDown, ClipboardCheck, Loader2, Lock, Pencil, RotateCw, Save, ShieldCheck } from "lucide-react";
import { apiFetch, errorMessage } from "@/lib/api";
import { languageTag } from "@/lib/languages";
import { cn, formatDateTime } from "@/lib/utils";
import {
  Button,
  Notice,
  Popover,
  PopoverClose,
  PopoverContent,
  PopoverTrigger,
  Skeleton,
  toast,
  useConfirm,
} from "@/components/ui";
import { SmartEditor, type EditSource } from "@/components/editor";
import { VoiceTextarea } from "@/components/voice";
import { AiLabel } from "@/components/common/AiLabel";
import { HistoryButton } from "@/components/history/VersionHistory";
import { ReadInSwitch, TranslatedNote, useEntityTranslation } from "@/components/translate/ReadIn";
import { useCase } from "../CaseContext";
import type { BriefDetail, DraftSummary } from "./meta";
import { translatedSummary } from "./transcript";

const KEY_POINTS: { key: string; label: string; list?: boolean }[] = [
  { key: "background", label: "Background" },
  { key: "nature_of_dispute", label: "Nature of the dispute" },
  { key: "parties_overview", label: "Parties", list: true },
  { key: "sequence_of_events", label: "What happened, in order", list: true },
  { key: "key_allegations_and_claims", label: "Claims and allegations", list: true },
  { key: "arguments_and_defenses", label: "Arguments and defences", list: true },
  { key: "evidence_mentioned", label: "Evidence mentioned", list: true },
  { key: "current_stage", label: "Where things stand" },
];

function KeyPoints({ sections }: { sections: Record<string, unknown> | null | undefined }) {
  const [open, setOpen] = React.useState(false);
  const rows = KEY_POINTS.map((k) => {
    const v = sections?.[k.key];
    const items = Array.isArray(v) ? v.filter((x) => typeof x === "string" && x.trim()) : typeof v === "string" && v.trim() ? [v] : [];
    return { ...k, items: items as string[] };
  }).filter((r) => r.items.length);
  if (!rows.length) return null;
  return (
    <div className="rounded-lg border border-border bg-surface">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        className="flex w-full items-center justify-between gap-2 rounded-lg px-4 py-2.5 text-left text-sm font-medium text-fg hover:bg-surface-muted"
      >
        <span className="flex items-center gap-2">
          <ClipboardCheck className="size-4 text-fg-subtle" aria-hidden />
          Key points at a glance
        </span>
        <ChevronDown className={cn("size-4 text-fg-subtle transition-transform", open && "rotate-180")} aria-hidden />
      </button>
      {open && (
        <dl className="space-y-4 border-t border-border px-4 py-4">
          {rows.map((r) => (
            <div key={r.key}>
              <dt className="text-2xs font-semibold uppercase tracking-wide text-fg-subtle">{r.label}</dt>
              <dd className="mt-1 text-sm leading-relaxed text-fg">
                {r.list && r.items.length > 1 ? (
                  <ul className="list-disc space-y-1 pl-5 marker:text-fg-faint">
                    {r.items.map((it, i) => (
                      <li key={i}>{it}</li>
                    ))}
                  </ul>
                ) : (
                  r.items.join(" ")
                )}
              </dd>
            </div>
          ))}
        </dl>
      )}
    </div>
  );
}

function RegenerateButton({ busy, disabled, onRun }: { busy: boolean; disabled?: boolean; onRun: (guidance: string) => void }) {
  const [open, setOpen] = React.useState(false);
  const [guidance, setGuidance] = React.useState("");
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button variant="ghost" size="sm" disabled={disabled || busy}>
          {busy ? <Loader2 className="animate-spin" /> : <RotateCw />}
          Write again
        </Button>
      </PopoverTrigger>
      <PopoverContent align="start" className="w-[340px] max-w-[calc(100vw-2rem)] space-y-3 p-4">
        <div>
          <p className="text-sm font-semibold text-fg">Write the summary again</p>
          <p className="mt-0.5 text-xs text-fg-subtle">Your current wording will be replaced. It stays in the history, so you can bring it back.</p>
        </div>
        <VoiceTextarea
          value={guidance}
          onValueChange={setGuidance}
          rows={3}
          maxLength={2000}
          placeholder="Anything to focus on? For example: lead with the property dispute, keep it under 200 words."
          aria-label="What should the new summary focus on"
          contextHint="summary"
        />
        <div className="flex justify-end gap-2">
          <PopoverClose asChild>
            <Button variant="ghost" size="sm">
              Cancel
            </Button>
          </PopoverClose>
          <Button
            variant="secondary"
            size="sm"
            onClick={() => {
              setOpen(false);
              onRun(guidance.trim());
              setGuidance("");
            }}
          >
            Write again
          </Button>
        </div>
      </PopoverContent>
    </Popover>
  );
}

export function SummaryReview({
  caseId,
  brief,
  language,
  canConfirm,
  readOnly,
  onChanged,
  onDirtyChange,
}: {
  caseId: string;
  brief: BriefDetail;
  /** Language the summary is written in (the case language). */
  language: string;
  canConfirm: boolean;
  /** The case is closed or in the Trash Bin. */
  readOnly: boolean;
  onChanged: () => Promise<unknown> | void;
  onDirtyChange?: (dirty: boolean) => void;
}) {
  const { readIn, setReadIn, setSection, can, refreshAll } = useCase();
  const confirmDialog = useConfirm();

  const confirmed = brief.summary_status === "confirmed";
  const [text, setText] = React.useState(brief.summary || "");
  const [editing, setEditing] = React.useState(false);
  const [saving, setSaving] = React.useState(false);
  const [confirming, setConfirming] = React.useState(false);
  const [regenerating, setRegenerating] = React.useState(false);
  const [justConfirmed, setJustConfirmed] = React.useState(false);
  const source = React.useRef<{ source: EditSource; note?: string }>({ source: "manual" });

  const serverText = brief.summary || "";
  const dirty = text !== serverText;

  // Take the server's wording whenever it changes and there is nothing unsaved.
  const lastServer = React.useRef(serverText);
  React.useEffect(() => {
    if (serverText === lastServer.current) return;
    lastServer.current = serverText;
    setText(serverText);
    source.current = { source: "manual" };
  }, [serverText]);

  React.useEffect(() => {
    onDirtyChange?.(dirty);
    return () => onDirtyChange?.(false);
  }, [dirty, onDirtyChange]);

  React.useEffect(() => {
    if (!dirty) return;
    const guard = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", guard);
    return () => window.removeEventListener("beforeunload", guard);
  }, [dirty]);

  const { translation, loading: translating, error: translateError, retry } = useEntityTranslation<Record<string, unknown>>(
    caseId,
    "consultation_summary",
    brief.id,
    readIn,
    language,
  );
  const translatedText = translation ? translatedSummary(translation.fields) : null;
  const reading = readIn !== "original" && (translating || !!translatedText || !!translateError);
  const showTranslated = readIn !== "original" && !!translatedText;

  const editable = !readOnly && !showTranslated && (!confirmed || (canConfirm && editing));
  const sections = (brief.structured_snapshot?.summary_sections as unknown as Record<string, unknown> | undefined) ?? null;

  const save = React.useCallback(async (): Promise<boolean> => {
    const cleaned = text.trim();
    if (!cleaned) {
      toast.error("The summary can't be empty");
      return false;
    }
    setSaving(true);
    try {
      await apiFetch(`/api/briefs/${brief.id}/summary`, {
        method: "PATCH",
        body: JSON.stringify({ summary: cleaned, source: source.current.source, note: source.current.note }),
      });
      lastServer.current = cleaned;
      source.current = { source: "manual" };
      toast.success("Summary saved");
      await onChanged();
      return true;
    } catch (err) {
      toast.error("Couldn't save the summary", {
        description: errorMessage(err),
        action: { label: "Try again", onClick: () => void save() },
      });
      return false;
    } finally {
      setSaving(false);
    }
  }, [text, brief.id, onChanged]);

  // Cmd/Ctrl+S saves.
  React.useEffect(() => {
    if (!editable || !dirty) return;
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "s") {
        e.preventDefault();
        if (!saving) void save();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [editable, dirty, saving, save]);

  const confirmSummary = async () => {
    const cleaned = text.trim();
    if (!cleaned) {
      toast.error("The summary can't be empty");
      return;
    }
    const ok = await confirmDialog({
      title: "Confirm this summary?",
      description: dirty
        ? "Your changes will be saved and the summary will be added to the case file. The key facts in it are then ready for you to verify."
        : "The summary will be added to the case file. The key facts in it are then ready for you to verify.",
      confirmLabel: "Confirm summary",
    });
    if (!ok) return;
    setConfirming(true);
    try {
      await apiFetch(`/api/briefs/${brief.id}/confirm`, {
        method: "POST",
        body: JSON.stringify(dirty ? { summary: cleaned, source: source.current.source, note: source.current.note } : {}),
        timeoutMs: 150_000,
      });
      lastServer.current = cleaned;
      source.current = { source: "manual" };
      setJustConfirmed(true);
      setEditing(false);
      toast.success("Summary confirmed", { description: "The key facts are ready for you to verify." });
      await onChanged();
      void refreshAll();
    } catch (err) {
      toast.error("Couldn't confirm the summary", {
        description: errorMessage(err),
        action: { label: "Try again", onClick: () => void confirmSummary() },
      });
    } finally {
      setConfirming(false);
    }
  };

  const regenerate = async (guidance: string) => {
    if (dirty) {
      const ok = await confirmDialog({
        title: "Replace your changes?",
        description: "You have edits that are not saved. Writing the summary again will replace them.",
        confirmLabel: "Write again",
        tone: "danger",
      });
      if (!ok) return;
    }
    setRegenerating(true);
    try {
      const res = await apiFetch<DraftSummary>(`/api/briefs/${brief.id}/regenerate-summary`, {
        method: "POST",
        body: JSON.stringify(guidance ? { guidance_notes: guidance } : {}),
        timeoutMs: 150_000,
      });
      if (res?.summary) {
        lastServer.current = res.summary;
        setText(res.summary);
      }
      source.current = { source: "manual" };
      toast.success("New summary written", { description: "The previous wording is in the history." });
      await onChanged();
    } catch (err) {
      toast.error("Couldn't write the summary again", {
        description: errorMessage(err),
        action: { label: "Try again", onClick: () => void regenerate(guidance) },
      });
    } finally {
      setRegenerating(false);
    }
  };

  const discard = async () => {
    const ok = await confirmDialog({
      title: "Discard your changes?",
      description: "The summary goes back to the last saved version.",
      confirmLabel: "Discard changes",
      tone: "danger",
    });
    if (ok) {
      setText(serverText);
      source.current = { source: "manual" };
    }
  };

  const confirmedLine = brief.confirmed_at ? `Confirmed ${formatDateTime(brief.confirmed_at)}` : "Confirmed";

  return (
    <section aria-label="Consultation summary" className="space-y-4">
      {/* ---- status ---- */}
      {confirmed ? (
        justConfirmed ? (
          <Notice
            tone="success"
            title="Summary confirmed and added to the case file"
            action={
              can.verify && (
                <Button variant="primary" size="sm" onClick={() => setSection("facts", { session: null, seg: null, view: null })}>
                  <ShieldCheck />
                  Verify facts
                </Button>
              )
            }
          >
            Key facts from this consultation are ready to check.
          </Notice>
        ) : (
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-fg-muted">
            <span className="inline-flex items-center gap-1.5 font-medium text-success">
              <ShieldCheck className="size-4" aria-hidden />
              {confirmedLine}
            </span>
            <span className="text-fg-subtle">This is the version in the case file.</span>
            {can.verify && (
              <Button variant="link" size="xs" onClick={() => setSection("facts", { session: null, seg: null, view: null })}>
                Go to facts
              </Button>
            )}
          </div>
        )
      ) : (
        <Notice tone="warning" title="Draft for your review">
          {canConfirm
            ? "Read it through, correct anything that is off, then confirm. Only a confirmed summary goes into the case file."
            : "An advocate needs to review and confirm this summary before it goes into the case file. You can edit the draft."}
        </Notice>
      )}

      {/* ---- the summary ---- */}
      <div className="space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <h3 className="text-md font-semibold text-fg">Summary</h3>
            <AiLabel />
          </div>
          <div className="flex items-center gap-1">
            <ReadInSwitch value={readIn} onChange={setReadIn} sourceLanguage={language} loading={translating} />
            <HistoryButton
              caseId={caseId}
              entityType="consultation_summary"
              entityId={brief.id}
              title="Summary history"
              canRestore={can.verify && !readOnly}
              lang={language}
              onRestored={() => void onChanged()}
            />
          </div>
        </div>

        {reading && translating && !translatedText ? (
          <div className="space-y-2 rounded-md border border-border bg-surface p-4">
            <Skeleton className="h-4 w-11/12" />
            <Skeleton className="h-4 w-full" />
            <Skeleton className="h-4 w-4/5" />
            <Skeleton className="h-4 w-9/12" />
          </div>
        ) : showTranslated && translation ? (
          <div className="space-y-2">
            <div
              className="cs-prose whitespace-pre-wrap rounded-md border border-border bg-surface px-4 py-3.5 text-md leading-7 text-fg"
              lang={languageTag(readIn)}
            >
              {translatedText}
            </div>
            <TranslatedNote
              sourceLanguage={translation.source_language || language}
              targetLanguage={translation.target_language}
              needsReview={translation.needs_review}
              onShowOriginal={() => setReadIn("original")}
            />
          </div>
        ) : (
          <>
            {readIn !== "original" && translateError && (
              <Notice
                tone="warning"
                title="Couldn't translate this right now"
                action={
                  <Button variant="secondary" size="xs" onClick={() => retry()}>
                    Try again
                  </Button>
                }
              >
                Showing the summary as written.
              </Notice>
            )}
            <SmartEditor
              value={text}
              onChange={setText}
              readOnly={!editable}
              caseId={caseId}
              surface="summary"
              language={language}
              minHeight={editable ? 260 : 96}
              maxHeight={560}
              variant={editable ? "field" : "plain"}
              className={cn(!editable && "rounded-md border border-border bg-surface px-4 py-3.5")}
              placeholder="The summary will appear here."
              aria-label="Consultation summary"
              onEditSource={(src, note) => {
                source.current = { source: src, note };
              }}
            />
          </>
        )}
      </div>

      {/* ---- actions ---- */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border pt-4">
        <div className="flex flex-wrap items-center gap-1">
          {!readOnly && !confirmed && (
            <RegenerateButton busy={regenerating} disabled={saving || confirming || showTranslated} onRun={(g) => void regenerate(g)} />
          )}
          {!readOnly && confirmed && canConfirm && !editing && !showTranslated && (
            <Button variant="ghost" size="sm" onClick={() => setEditing(true)}>
              <Pencil />
              Edit summary
            </Button>
          )}
          {!readOnly && confirmed && canConfirm && editing && !dirty && (
            <Button variant="ghost" size="sm" onClick={() => setEditing(false)}>
              Done editing
            </Button>
          )}
          {dirty && editable && (
            <Button variant="ghost" size="sm" onClick={() => void discard()} disabled={saving || confirming}>
              Discard changes
            </Button>
          )}
        </div>

        <div className="flex flex-wrap items-center justify-end gap-2">
          {showTranslated && !readOnly && (
            <span className="text-xs text-fg-subtle">Switch back to the original to edit{confirmed ? "" : " or confirm"}.</span>
          )}
          {readOnly && (
            <span className="inline-flex items-center gap-1.5 text-xs text-fg-subtle">
              <Lock className="size-3.5" aria-hidden />
              This case is read-only
            </span>
          )}
          {dirty && editable && (
            <Button variant="secondary" size="md" onClick={() => void save()} loading={saving} disabled={confirming}>
              {!saving && <Save />}
              Save changes
            </Button>
          )}
          {!confirmed && !readOnly && !showTranslated && canConfirm && (
            <Button variant="primary" size="md" onClick={() => void confirmSummary()} loading={confirming} disabled={saving || regenerating || !text.trim()}>
              {!confirming && <ShieldCheck />}
              {dirty ? "Save and confirm" : "Confirm summary"}
            </Button>
          )}
        </div>
      </div>

      <KeyPoints sections={sections} />
    </section>
  );
}
