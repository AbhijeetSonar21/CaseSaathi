"use client";

import * as React from "react";
import { ClipboardCheck, Loader2, RefreshCw } from "lucide-react";
import { apiFetch, errorMessage } from "@/lib/api";
import { invalidate } from "@/lib/data";
import type { BriefInfo } from "@/lib/types";
import { useCase } from "@/components/case/CaseContext";
import { Button, Card, CardHeader, Field, Input, Notice, toast, useConfirm } from "@/components/ui";
import { DictateButton } from "@/components/voice";
import { SmartEditor } from "@/components/editor";
import { AiLabel } from "@/components/common/AiLabel";
import { HistoryButton } from "@/components/history/VersionHistory";
import { ReadInSwitch, TranslatedNote, useEntityTranslation } from "@/components/translate/ReadIn";
import { languageTag } from "@/lib/languages";
import { shortDate, useCanChange, useEditSource } from "@/components/case/facts/common";
import { useConsultationIndex } from "@/components/case/facts/SourceChip";

interface ConfirmResult {
  facts_count?: number;
  new_facts_count?: number;
  suggested_tasks_count?: number;
}

/**
 * A draft consultation summary waiting for an advocate. The advocate edits it (typed, spoken or with
 * quick rewrites), can ask for it to be rewritten with guidance, and confirms it. Confirming prepares
 * the case brief and the facts to verify.
 */
export function SummaryGate({ brief, onConfirmed, bare }: { brief: BriefInfo; onConfirmed?: (r: ConfirmResult) => void; bare?: boolean }) {
  const { caseId, can, refreshAll, readIn, setReadIn, setSection } = useCase();
  const confirm = useConfirm();
  const canChange = useCanChange();
  const index = useConsultationIndex();
  const edit = useEditSource();
  const consult = brief.consultation_id ? index.get(brief.consultation_id) : undefined;

  const [text, setText] = React.useState(brief.summary);
  const [guidance, setGuidance] = React.useState("");
  const [busy, setBusy] = React.useState<null | "save" | "regenerate" | "confirm">(null);
  const [savedText, setSavedText] = React.useState(brief.summary);

  // Pick up a new draft (another consultation, or a server-side change) unless the user is mid-edit.
  React.useEffect(() => {
    setText((cur) => (cur === savedText ? brief.summary : cur));
    setSavedText(brief.summary);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [brief.id, brief.summary]);

  const dirty = text.trim() !== savedText.trim();
  const reading = readIn !== "original" && readIn !== "en";
  const tr = useEntityTranslation<{ summary?: string }>(caseId, "consultation_summary", brief.id, reading ? readIn : "original", "en");
  const showTranslated = reading && tr.isTranslated;
  const working = busy !== null;

  const afterChange = () => {
    void invalidate(`/api/cases/${caseId}`);
  };

  const save = async (): Promise<boolean> => {
    if (!text.trim()) return false;
    const t = edit.get();
    setBusy("save");
    try {
      await apiFetch(`/api/briefs/${brief.id}/summary`, {
        method: "PATCH",
        body: JSON.stringify({ summary: text.trim(), source: t.source, ...(t.source === "selection_edit" && t.note ? { note: t.note } : {}) }),
      });
      setSavedText(text.trim());
      edit.reset();
      afterChange();
      void refreshAll();
      toast.success("Summary saved");
      return true;
    } catch (err) {
      toast.error("Couldn't save the summary", { description: errorMessage(err) });
      return false;
    } finally {
      setBusy(null);
    }
  };

  const regenerate = async () => {
    if (dirty) {
      const ok = await confirm({
        title: "Write the summary again?",
        description: "Your edits to this summary will be replaced. The earlier wording stays in the history.",
        confirmLabel: "Write it again",
        tone: "danger",
      });
      if (!ok) return;
    }
    setBusy("regenerate");
    try {
      const res = await apiFetch<{ summary: string }>(`/api/briefs/${brief.id}/regenerate-summary`, {
        method: "POST",
        body: JSON.stringify({ guidance_notes: guidance.trim() || undefined }),
        timeoutMs: 120_000,
      });
      setText(res.summary);
      setSavedText(res.summary);
      edit.reset();
      setGuidance("");
      afterChange();
      toast.success("Summary written again", { description: "Read it through before you confirm." });
    } catch (err) {
      toast.error("Couldn't rewrite the summary", { description: errorMessage(err) });
    } finally {
      setBusy(null);
    }
  };

  const confirmSummary = async () => {
    if (!text.trim()) return;
    const t = edit.get();
    setBusy("confirm");
    try {
      const res = await apiFetch<ConfirmResult>(`/api/briefs/${brief.id}/confirm`, {
        method: "POST",
        body: JSON.stringify({
          summary: text.trim(),
          source: t.source,
          ...(t.source === "selection_edit" && t.note ? { note: t.note } : {}),
        }),
        timeoutMs: 180_000,
      });
      edit.reset();
      await refreshAll();
      const facts = res.new_facts_count ?? res.facts_count ?? 0;
      toast.success("Summary confirmed", {
        description: facts ? `The case brief is ready and ${facts} ${facts === 1 ? "fact is" : "facts are"} waiting for you to verify.` : "The case brief is ready.",
        action: facts ? { label: "Review facts", onClick: () => setSection("facts") } : undefined,
      });
      onConfirmed?.(res);
    } catch (err) {
      toast.error("Couldn't confirm the summary", { description: errorMessage(err) });
    } finally {
      setBusy(null);
    }
  };

  const body = (
    <div className="space-y-4">
      {showTranslated ? (
        <div className="space-y-2">
          <p lang={languageTag(readIn)} className="whitespace-pre-line text-base leading-relaxed text-fg">
            {tr.translation?.fields?.summary ?? brief.summary}
          </p>
          <TranslatedNote sourceLanguage="en" targetLanguage={readIn} needsReview={tr.translation?.needs_review} onShowOriginal={() => setReadIn("original")} />
          <p className="text-xs text-fg-subtle">Switch back to the original to edit the summary.</p>
        </div>
      ) : (
        <SmartEditor
          value={text}
          onChange={setText}
          caseId={caseId}
          surface="summary"
          language="en"
          minHeight={170}
          readOnly={!canChange || working}
          placeholder="The summary of the consultation"
          onEditSource={edit.track}
          aria-label="Consultation summary"
        />
      )}

      {canChange && !showTranslated && (
        <Field
          label="Want it written differently?"
          htmlFor="summary-guidance"
          optional
          hint="For example: focus on the title documents, or keep it shorter."
        >
          <div className="flex flex-wrap items-center gap-2">
            <Input
              id="summary-guidance"
              className="min-w-[14rem] flex-1"
              value={guidance}
              onChange={(e) => setGuidance(e.target.value)}
              placeholder="Say what to change, then write it again"
              disabled={working}
              trailing={<DictateButton size="xs" contextHint="note" output="english" tooltip="Say what to change" onText={(t) => setGuidance((g) => (g ? `${g} ${t}` : t))} />}
            />
            <Button variant="secondary" onClick={() => void regenerate()} loading={busy === "regenerate"} disabled={working && busy !== "regenerate"}>
              <RefreshCw /> Write it again
            </Button>
          </div>
        </Field>
      )}

      {busy === "confirm" && (
        <div className="flex items-center gap-2 rounded-lg border border-border bg-surface-muted px-3.5 py-2.5 text-sm text-fg-muted" role="status">
          <Loader2 className="size-4 animate-spin text-primary" aria-hidden />
          Preparing the brief and facts to verify (up to a minute).
        </div>
      )}

      {!can.verify && canChange && (
        <Notice tone="info">An advocate confirms the summary. You can edit it and save it for them to review.</Notice>
      )}

      {canChange && (
        <div className="flex flex-wrap items-center justify-end gap-2 border-t border-border pt-4">
          {dirty && !showTranslated && (
            <Button variant="ghost" onClick={() => setText(savedText)} disabled={working}>
              Undo edits
            </Button>
          )}
          {(dirty || !can.verify) && !showTranslated && (
            <Button variant="secondary" onClick={() => void save()} loading={busy === "save"} disabled={!dirty || (working && busy !== "save")}>
              Save changes
            </Button>
          )}
          {can.verify && (
            <Button variant="primary" onClick={() => void confirmSummary()} loading={busy === "confirm"} disabled={!text.trim() || showTranslated || (working && busy !== "confirm")}>
              <ClipboardCheck /> Confirm summary
            </Button>
          )}
        </div>
      )}
    </div>
  );

  if (bare) return body;

  return (
    <Card className="border-warning-border/80">
      <CardHeader
        icon={<ClipboardCheck className="text-warning" />}
        title="Review and confirm the summary"
        description={
          <>
            {consult?.date ? `From the consultation on ${shortDate(consult.date)}. ` : ""}
            Confirm to build the brief and the facts to verify.
          </>
        }
        actions={
          <>
            <AiLabel className="hidden sm:inline-flex" />
            <ReadInSwitch value={readIn} onChange={setReadIn} sourceLanguage="en" loading={tr.loading} />
            <HistoryButton
              caseId={caseId}
              entityType="consultation_summary"
              entityId={brief.id}
              iconOnly
              title="Summary history"
              canRestore={can.verify}
              onRestored={() => {
                afterChange();
                void refreshAll();
              }}
            />
          </>
        }
      />
      <div className="px-5 py-4">{body}</div>
    </Card>
  );
}
