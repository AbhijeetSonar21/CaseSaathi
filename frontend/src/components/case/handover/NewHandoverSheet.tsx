"use client";

import * as React from "react";
import { UserRoundCheck } from "lucide-react";
import { useAuth } from "@/context/AuthContext";
import { useApi } from "@/lib/data";
import { languageLabel, normalizeLanguage, useLanguages } from "@/lib/languages";
import type { UserProfile } from "@/lib/types";
import { humanize } from "@/lib/utils";
import { Button, Field, Notice, Select, Sheet, SheetBody, SheetContent, SheetFooter, SheetHeader, SkeletonText } from "@/components/ui";
import { SmartEditor } from "@/components/editor";
import { useCase } from "../CaseContext";

export interface NewHandoverInput {
  junior_id: string | null;
  senior_instructions: string | null;
  language: string;
}

/** Hand the case to a colleague: pick who, say what matters (typed or spoken, in any language), and generate the briefing. */
export function NewHandoverSheet({
  open,
  onOpenChange,
  onSubmit,
  busy,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSubmit: (input: NewHandoverInput) => void;
  busy?: boolean;
}) {
  const { caseId, data } = useCase();
  const { user } = useAuth();
  const languages = useLanguages();
  const users = useApi<UserProfile[]>(open ? "/api/auth/users" : null);
  const onCase = React.useMemo(() => new Set((data?.participants ?? []).map((p) => p.user_id)), [data?.participants]);

  const recipients = React.useMemo(
    () => (users.data ?? []).filter((u) => u.role !== "senior_advocate" && u.id !== user?.id),
    [users.data, user?.id],
  );

  const [recipient, setRecipient] = React.useState<string>("");
  const [instructions, setInstructions] = React.useState("");
  const [language, setLanguage] = React.useState(() => normalizeLanguage(user?.preferred_language || "en"));

  // Default to the first junior advocate who is already on the case, then any junior, then anyone.
  React.useEffect(() => {
    if (!open || recipient || !recipients.length) return;
    const pick =
      recipients.find((u) => u.role === "junior_advocate" && onCase.has(u.id)) ??
      recipients.find((u) => u.role === "junior_advocate") ??
      recipients[0];
    setRecipient(pick.id);
  }, [open, recipient, recipients, onCase]);

  React.useEffect(() => {
    if (open) {
      setInstructions("");
      setLanguage(normalizeLanguage(user?.preferred_language || "en"));
    }
  }, [open, user?.preferred_language]);

  const chosen = recipients.find((u) => u.id === recipient);
  const noRecipients = !users.isLoading && !users.error && recipients.length === 0;

  const submit = () => {
    onSubmit({ junior_id: recipient || null, senior_instructions: instructions.trim() || null, language });
  };

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent size="md" onKeyDown={(e) => e.key === "Enter" && (e.metaKey || e.ctrlKey) && !busy && recipient && submit()}>
        <SheetHeader
          icon={<UserRoundCheck />}
          title="Hand over this case"
          description="Built from verified facts, hearings and open tasks. You review it first."
        />
        <SheetBody className="space-y-5">
          {users.isLoading ? (
            <SkeletonText lines={3} />
          ) : users.error ? (
            <Notice
              tone="danger"
              title="Couldn't load your team"
              action={
                <Button size="xs" variant="secondary" onClick={() => void users.mutate()}>
                  Retry
                </Button>
              }
            >
              {users.error.message}
            </Notice>
          ) : noRecipients ? (
            <Notice tone="warning" title="There is nobody to hand over to">
              Add a junior advocate or paralegal to your firm first, then come back here.
            </Notice>
          ) : (
            <Field
              label="Hand over to"
              htmlFor="handover-recipient"
              hint={chosen && !onCase.has(chosen.id) ? "They are added to this case's team when you release the handover." : undefined}
            >
              <Select
                id="handover-recipient"
                value={recipient}
                onValueChange={setRecipient}
                placeholder="Choose a colleague"
                options={recipients.map((u) => ({
                  value: u.id,
                  label: u.full_name,
                  description: `${humanize(u.role)}${onCase.has(u.id) ? " · on this case" : ""}`,
                }))}
              />
            </Field>
          )}

          <Field
            label="Your instructions"
            optional
            htmlFor="handover-instructions"
            hint="What to do first and what to watch for. Any language; they read it in theirs."
            action={
              <label className="flex items-center gap-2 text-xs text-fg-subtle">
                Written in
                <Select
                  aria-label="Language of your instructions"
                  size="sm"
                  className="h-7 w-[150px] text-xs"
                  value={language}
                  onValueChange={setLanguage}
                  options={languages.map((l) => ({ value: l.code, label: languageLabel(l.code) }))}
                />
              </label>
            }
          >
            <SmartEditor
              value={instructions}
              onChange={setInstructions}
              caseId={caseId}
              surface="handover"
              language={language}
              minHeight={170}
              maxHeight={320}
              aria-label="Your instructions"
              placeholder="For example: press for continuation of the status quo order; collect the certified 7/12 extract before filing the reply."
            />
          </Field>
        </SheetBody>
        <SheetFooter>
          {busy && <p className="mr-auto text-xs text-fg-subtle">Drafting takes a short while. You can keep working.</p>}
          <Button variant="ghost" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button variant="primary" onClick={submit} loading={busy} disabled={!recipient || noRecipients}>
            Generate handover
          </Button>
        </SheetFooter>
      </SheetContent>
    </Sheet>
  );
}
