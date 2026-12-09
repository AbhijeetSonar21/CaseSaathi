"use client";

import * as React from "react";
import { Plus } from "lucide-react";
import { apiFetch, errorMessage } from "@/lib/api";
import { useCase } from "@/components/case/CaseContext";
import {
  Button,
  Checkbox,
  Field,
  Select,
  Sheet,
  SheetBody,
  SheetContent,
  SheetFooter,
  SheetHeader,
  toast,
  useConfirm,
} from "@/components/ui";
import { DictateButton } from "@/components/voice";
import { SmartEditor } from "@/components/editor";
import { FACT_CATEGORY_ORDER, FACT_CATEGORY_SINGULAR, useEditSource } from "./common";
import type { FactRow } from "./types";

const CATEGORY_HELP: Record<string, string> = {
  party: "A person or organisation in the matter",
  fact: "Something that happened or is true",
  claim: "What our side asks for",
  opposing_claim: "What the other side says or wants",
  evidence: "A document, record or proof",
};

export const FACT_CATEGORY_OPTIONS = FACT_CATEGORY_ORDER.map((c) => ({
  value: c,
  label: FACT_CATEGORY_SINGULAR[c],
  description: CATEGORY_HELP[c],
}));

/** Add a fact by typing or by voice. It joins the list as "to verify" unless an advocate verifies it straight away. */
export function AddFactSheet({
  open,
  onOpenChange,
  onCreated,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onCreated: (fact: FactRow) => void;
}) {
  const { caseId, can } = useCase();
  const confirm = useConfirm();
  const edit = useEditSource();

  const [text, setText] = React.useState("");
  const [category, setCategory] = React.useState<string>("fact");
  const [verifyNow, setVerifyNow] = React.useState(true);
  const [spoken, setSpoken] = React.useState(false);
  const [saving, setSaving] = React.useState(false);

  React.useEffect(() => {
    if (!open) return;
    setText("");
    setCategory("fact");
    setVerifyNow(true);
    setSpoken(false);
    edit.reset();
  }, [open, edit]);

  const dirty = text.trim().length > 0;

  const requestClose = async () => {
    if (saving) return;
    if (dirty) {
      const ok = await confirm({
        title: "Discard this fact?",
        description: "What you entered has not been saved.",
        confirmLabel: "Discard",
        tone: "danger",
      });
      if (!ok) return;
    }
    onOpenChange(false);
  };

  const save = async () => {
    const statement = text.trim();
    if (!statement) return;
    const tracked = edit.get();
    const source = spoken ? "voice" : tracked.source;
    setSaving(true);
    try {
      let fact = await apiFetch<FactRow>(`/api/cases/${caseId}/facts`, {
        method: "POST",
        body: JSON.stringify({
          statement,
          category,
          source,
          ...(source === "selection_edit" && tracked.note ? { note: tracked.note } : {}),
        }),
      });
      let verified = false;
      if (can.verify && verifyNow) {
        try {
          fact = await apiFetch<FactRow>(`/api/facts/${fact.id}/verify`, {
            method: "POST",
            body: JSON.stringify({ action: "approve", source: "manual" }),
          });
          verified = true;
        } catch (err) {
          toast.warning("Added, but not verified yet", { description: errorMessage(err) });
        }
      }
      onCreated(fact);
      toast.success(verified ? "Fact added and verified" : "Fact added", {
        description: verified ? undefined : can.verify ? "It is waiting for you to verify it." : "An advocate will verify it before it is used.",
      });
      onOpenChange(false);
    } catch (err) {
      toast.error("Couldn't add the fact", { description: errorMessage(err) });
    } finally {
      setSaving(false);
    }
  };

  return (
    <Sheet open={open} onOpenChange={(o) => (o ? onOpenChange(true) : void requestClose())}>
      <SheetContent size="md">
        <SheetHeader title="Add a fact" description="Write it, or say it in any language and it is written in English." icon={<Plus />} />
        <SheetBody>
          <form
            className="space-y-5"
            onSubmit={(e) => {
              e.preventDefault();
              void save();
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
                e.preventDefault();
                void save();
              }
            }}
          >
            <Field
              label="What happened, or what is claimed"
              required
              action={
                <DictateButton
                  variant="label"
                  size="xs"
                  contextHint="fact"
                  output="english"
                  label="Say it"
                  tooltip="Say the fact"
                  onText={(t) => {
                    setText((cur) => (cur.trim() ? `${cur.trim()} ${t}` : t));
                    setSpoken(true);
                  }}
                />
              }
            >
              <SmartEditor
                value={text}
                onChange={setText}
                caseId={caseId}
                surface="fact"
                language="en"
                minHeight={120}
                footer={false}
                placeholder="For example: The tenant stopped paying rent from March 2024."
                onEditSource={edit.track}
                aria-label="Fact"
              />
            </Field>

            <Field label="Type" htmlFor="fact-category">
              <Select id="fact-category" value={category} onValueChange={setCategory} options={FACT_CATEGORY_OPTIONS} />
            </Field>

            {can.verify ? (
              <label className="flex cursor-pointer items-start gap-2.5 rounded-lg border border-border bg-surface-muted/60 px-3.5 py-3">
                <Checkbox checked={verifyNow} onCheckedChange={(v) => setVerifyNow(v === true)} className="mt-0.5" />
                <span className="text-sm">
                  <span className="block font-medium text-fg">Verify it now</span>
                  <span className="block text-xs text-fg-subtle">Verified facts appear in the timeline and can be used in client updates.</span>
                </span>
              </label>
            ) : (
              <p className="rounded-lg border border-border bg-surface-muted/60 px-3.5 py-3 text-xs text-fg-subtle">
                A fact you add stays marked "to verify" until an advocate checks it.
              </p>
            )}
          </form>
        </SheetBody>
        <SheetFooter>
          <Button type="button" variant="ghost" onClick={() => void requestClose()}>
            Cancel
          </Button>
          <Button type="button" variant="primary" onClick={() => void save()} loading={saving} disabled={!dirty}>
            Add fact
          </Button>
        </SheetFooter>
      </SheetContent>
    </Sheet>
  );
}
