"use client";

import * as React from "react";
import { Landmark } from "lucide-react";
import { apiFetch, errorMessage } from "@/lib/api";
import { invalidate } from "@/lib/data";
import { HistoryButton } from "@/components/history/VersionHistory";
import { invalidateCaseIndex } from "@/components/shell/CommandPalette";
import { Button, Field, Notice, Sheet, SheetBody, SheetContent, SheetFooter, SheetHeader, toast, useConfirm } from "@/components/ui";
import { useCase } from "./CaseContext";
import { CaseForm } from "@/components/cases/CaseForm";
import { VoiceField } from "@/components/cases/VoiceField";
import {
  cleanDictation,
  phoneDigits,
  phoneForEdit,
  validateCaseDraft,
  type CaseDraft,
  type CaseDraftKey,
  type CaseErrors,
} from "@/components/cases/caseUtils";

function draftFromCase(data: NonNullable<ReturnType<typeof useCase>["data"]>): CaseDraft {
  return {
    case_number: data.case_number ?? "",
    title: data.title ?? "",
    court: data.court ?? "",
    case_type: data.case_type ?? "",
    judge: data.judge ?? "",
    language: data.language ?? "hi",
    next_hearing_date: data.next_hearing_date ?? "",
    client_name: data.client?.name ?? "",
    client_phone: phoneForEdit(data.client?.phone),
    client_email: data.client?.email ?? "",
    client_language: data.client?.language ?? data.language ?? "",
  };
}

const NULLABLE: CaseDraftKey[] = ["judge", "next_hearing_date", "client_phone", "client_email"];

/** Only the fields that changed, shaped for PATCH /api/cases/{id} (cleared optional fields are sent as null). */
function changedFields(initial: CaseDraft, draft: CaseDraft): Record<string, string | null> {
  const out: Record<string, string | null> = {};
  (Object.keys(draft) as CaseDraftKey[]).forEach((k) => {
    const a = k === "client_phone" ? phoneDigits(initial[k]) : initial[k].trim();
    const b = k === "client_phone" ? phoneDigits(draft[k]) : draft[k].trim();
    if (a === b) return;
    out[k] = b === "" && NULLABLE.includes(k) ? null : b;
  });
  return out;
}

/** Edit the case's details and the client's contact details. Every change goes into the case's version history. */
export default function CaseDetailsSheet({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const { data, caseId, can, isTrashed, refreshAll } = useCase();
  const confirm = useConfirm();
  const initial = React.useMemo(() => (data ? draftFromCase(data) : null), [data]);
  const [draft, setDraft] = React.useState<CaseDraft | null>(initial);
  const [errors, setErrors] = React.useState<CaseErrors>({});
  const [formError, setFormError] = React.useState<string | null>(null);
  const [note, setNote] = React.useState("");
  const [dictated, setDictated] = React.useState(false);
  const [saving, setSaving] = React.useState(false);
  const formRef = React.useRef<HTMLFormElement>(null);

  const patch = React.useMemo(() => (initial && draft ? changedFields(initial, draft) : {}), [initial, draft]);
  const dirty = Object.keys(patch).length > 0 || !!note.trim();
  const readOnly = !can.editDetails || isTrashed;

  // Start from the saved case each time the sheet opens, and follow reloads while nothing is being edited.
  React.useEffect(() => {
    if (open && initial) {
      setDraft(initial);
      setErrors({});
      setFormError(null);
      setNote("");
      setDictated(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);
  React.useEffect(() => {
    if (initial && !dirty) setDraft(initial);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initial]);

  const requestClose = async (next: boolean) => {
    if (next || saving) return onOpenChange(next);
    if (dirty) {
      const ok = await confirm({ title: "Discard your changes?", description: "The case details stay as they were.", confirmLabel: "Discard", tone: "danger" });
      if (!ok) return;
    }
    onOpenChange(false);
  };

  const save = async () => {
    if (!draft || !initial) return;
    const found = validateCaseDraft(draft);
    setErrors(found);
    setFormError(null);
    if (Object.keys(found).length) {
      setFormError("Please complete the highlighted details.");
      requestAnimationFrame(() => formRef.current?.querySelector<HTMLElement>("[aria-invalid=true]")?.focus());
      return;
    }
    if (Object.keys(patch).length === 0) {
      toast.message("Nothing to save", { description: "No details were changed." });
      onOpenChange(false);
      return;
    }
    setSaving(true);
    try {
      await apiFetch(`/api/cases/${caseId}`, {
        method: "PATCH",
        body: JSON.stringify({ ...patch, source: dictated ? "voice" : "manual", note: note.trim() || undefined }),
      });
      invalidateCaseIndex();
      await Promise.all([refreshAll(), invalidate("/api/cases")]);
      toast.success("Case details saved");
      onOpenChange(false);
    } catch (err) {
      const msg = errorMessage(err, "Couldn't save the changes. Please try again.");
      if (/case number/i.test(msg)) setErrors({ case_number: msg });
      else if (/mobile|phone/i.test(msg)) setErrors({ client_phone: msg });
      else if (/email/i.test(msg)) setErrors({ client_email: msg });
      setFormError(msg);
      toast.error("Couldn't save the changes", { description: msg });
    } finally {
      setSaving(false);
    }
  };

  const onChange = React.useCallback((p: Partial<CaseDraft>) => {
    setDraft((d) => (d ? { ...d, ...p } : d));
    setErrors((e) => {
      const keys = Object.keys(p) as CaseDraftKey[];
      if (!keys.some((k) => e[k])) return e;
      const next = { ...e };
      keys.forEach((k) => delete next[k]);
      return next;
    });
  }, []);

  return (
    <Sheet open={open} onOpenChange={(o) => void requestClose(o)}>
      <SheetContent
        size="lg"
        onOpenAutoFocus={(e) => {
          // Land on the first field, not the history button in the header.
          e.preventDefault();
          document.getElementById("edit-case-case_number")?.focus();
        }}
      >
        <SheetHeader
          icon={<Landmark />}
          title="Case details"
          description={data ? `${data.case_number} · ${data.client?.name ?? "No client"}` : undefined}
          meta={
            <HistoryButton
              caseId={caseId}
              entityType="case"
              entityId={caseId}
              label="Version history"
              title="Case details history"
              canRestore={can.editDetails && !isTrashed}
              onRestored={() => {
                invalidateCaseIndex();
                void refreshAll();
                void invalidate("/api/cases");
              }}
            />
          }
        />
        <form
          ref={formRef}
          className="flex min-h-0 flex-1 flex-col"
          noValidate
          onSubmit={(e) => {
            e.preventDefault();
            void save();
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && !readOnly) {
              e.preventDefault();
              void save();
            }
          }}
        >
          <SheetBody className="space-y-5">
            {readOnly && (
              <Notice tone="neutral">
                {isTrashed ? "This case is in the trash. Restore it to change its details." : "Paralegals can't change case details. Ask an advocate on the case team."}
              </Notice>
            )}
            {formError && <Notice tone="danger">{formError}</Notice>}
            {draft && (
              <CaseForm value={draft} onChange={onChange} errors={errors} disabled={readOnly || saving} onDictated={() => setDictated(true)} idPrefix="edit-case" />
            )}
            {!readOnly && (
              <Field label="Reason for the change" htmlFor="edit-case-note" optional hint="Shown in the version history next to this change.">
                <VoiceField
                  id="edit-case-note"
                  value={note}
                  onValueChange={setNote}
                  onDictated={() => setDictated(true)}
                  transform={cleanDictation}
                  contextHint="note"
                  output="spoken"
                  maxLength={500}
                  placeholder="e.g. Court shifted the matter to another bench"
                  disabled={saving}
                />
              </Field>
            )}
          </SheetBody>
          <SheetFooter>
            <Button variant="ghost" onClick={() => void requestClose(false)} disabled={saving}>
              {readOnly ? "Close" : "Cancel"}
            </Button>
            {!readOnly && (
              <Button type="submit" variant="primary" loading={saving} disabled={!dirty}>
                Save changes
              </Button>
            )}
          </SheetFooter>
        </form>
      </SheetContent>
    </Sheet>
  );
}
