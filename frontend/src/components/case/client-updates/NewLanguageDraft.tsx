"use client";

import * as React from "react";
import { Languages } from "lucide-react";
import { Button, Field, Popover, PopoverContent, PopoverTrigger, Select, toast } from "@/components/ui";
import { apiFetch, errorMessage } from "@/lib/api";
import { invalidate } from "@/lib/data";
import { languageLabel, languageName, normalizeLanguage, useLanguages } from "@/lib/languages";
import type { ClientUpdateRecord } from "./model";

/**
 * "Write this in another language": a new draft in the chosen language, written from the same update.
 * The original stays as it is, and the new draft needs approval before it is shared. (Reading an update
 * in another language without making a new draft is the "Read in" switch.)
 */
export function NewLanguageDraft({
  update,
  caseId,
  onCreated,
}: {
  update: ClientUpdateRecord;
  caseId: string;
  onCreated: (created: ClientUpdateRecord) => void;
}) {
  const languages = useLanguages();
  const current = normalizeLanguage(update.language);
  const options = React.useMemo(
    () => languages.filter((l) => normalizeLanguage(l.code) !== current).map((l) => ({ value: l.code, label: languageLabel(l.code) })),
    [languages, current],
  );
  const [open, setOpen] = React.useState(false);
  const [language, setLanguage] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  const chosen = language || options[0]?.value || "";

  const submit = async () => {
    if (!chosen) return;
    setBusy(true);
    try {
      const created = await apiFetch<ClientUpdateRecord>(`/api/client-updates/${update.id}/retranslate`, {
        method: "POST",
        body: JSON.stringify({ language: chosen }),
        timeoutMs: 120_000,
      });
      setOpen(false);
      toast.success(`New draft in ${languageName(chosen)}`, {
        description: created?.note || "It needs a senior advocate's approval before it is shared.",
      });
      if (created?.needs_review) {
        toast.message("Read it through before approving", { description: "Check names, dates and amounts against the case." });
      }
      invalidate(`/api/cases/${caseId}/client-updates`);
      if (created) onCreated(created);
    } catch (err) {
      toast.error("Couldn't write it in that language", { description: errorMessage(err) });
    } finally {
      setBusy(false);
    }
  };

  return (
    <Popover open={open} onOpenChange={(o) => !busy && setOpen(o)}>
      <PopoverTrigger asChild>
        <Button variant="ghost" size="sm" className="text-fg-muted">
          <Languages />
          Write in another language
        </Button>
      </PopoverTrigger>
      <PopoverContent align="end" className="w-[300px] space-y-3 p-4">
        <div>
          <p className="text-sm font-medium text-fg">Write a new draft</p>
          <p className="mt-0.5 text-xs text-fg-subtle">
            This update stays as it is. The new draft is written from it and needs approval before it is shared.
          </p>
        </div>
        <Field label="Language" htmlFor={`new-language-${update.id}`}>
          <Select id={`new-language-${update.id}`} value={chosen} onValueChange={setLanguage} options={options} disabled={busy} />
        </Field>
        <div className="flex justify-end gap-2">
          <Button variant="ghost" size="sm" onClick={() => setOpen(false)} disabled={busy}>
            Cancel
          </Button>
          <Button variant="secondary" size="sm" onClick={() => void submit()} loading={busy} disabled={!chosen}>
            Write draft
          </Button>
        </div>
      </PopoverContent>
    </Popover>
  );
}
