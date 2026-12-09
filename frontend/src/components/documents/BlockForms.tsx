"use client";

import * as React from "react";
import { Plus, Trash2 } from "lucide-react";
import { languageTag } from "@/lib/languages";
import {
  Button,
  Field,
  Input,
  Segmented,
  Sheet,
  SheetBody,
  SheetContent,
  SheetFooter,
  SheetHeader,
  SwitchRow,
  Textarea,
} from "@/components/ui";
import { VoiceInput } from "@/components/voice";
import type {
  AnnexureListBlock,
  CauseTitleBlock,
  CourtHeaderBlock,
  DocBlock,
  DocParty,
  DocSignatory,
  HeadingBlock,
  ParaBlock,
  PrayerListBlock,
  SignatureBlock,
  VerificationBlock,
} from "./draft-types";

const TITLES: Partial<Record<DocBlock["type"], string>> = {
  court_header: "Court heading",
  cause_title: "Parties and case number",
  verification: "Verification",
  signature: "Signature block",
  prayer_list: "Prayer",
  annexure_list: "Annexures",
  heading: "Heading",
  para: "Paragraph style",
};

/** Which blocks have a details form (everything else is edited as text on the page). */
export function hasDetailsForm(b: DocBlock): boolean {
  return b.type in TITLES;
}

function PartyList({ label, parties, onChange, language }: { label: string; parties: DocParty[]; onChange: (p: DocParty[]) => void; language: string }) {
  const set = (i: number, patch: Partial<DocParty>) => onChange(parties.map((p, j) => (j === i ? { ...p, ...patch } : p)));
  return (
    <fieldset className="space-y-3">
      <legend className="text-sm font-medium text-fg">{label}</legend>
      {parties.map((p, i) => (
        <div key={i} className="space-y-2 rounded-lg border border-border bg-surface-muted/50 p-3">
          <div className="flex gap-2">
            <VoiceInput value={p.name} onValueChange={(v) => set(i, { name: v })} languageHint={language} output="spoken" dictationMode="replace" placeholder="Name" aria-label={`${label} ${i + 1} name`} inputSize="sm" className="flex-1" />
            <Input value={p.role} onChange={(e) => set(i, { role: e.target.value })} placeholder="Role (Plaintiff…)" aria-label={`${label} ${i + 1} role`} inputSize="sm" className="w-36" />
            <Button variant="ghost" size="icon-sm" aria-label={`Remove ${label} ${i + 1}`} onClick={() => onChange(parties.filter((_, j) => j !== i))} disabled={parties.length <= 1}>
              <Trash2 />
            </Button>
          </div>
          <Input value={p.detail} onChange={(e) => set(i, { detail: e.target.value })} placeholder="Age, occupation, address" aria-label={`${label} ${i + 1} details`} inputSize="sm" lang={languageTag(language)} />
        </div>
      ))}
      <Button variant="secondary" size="sm" onClick={() => onChange([...parties, { name: "", role: parties[0]?.role ?? "", detail: "" }])}>
        <Plus /> Add a party
      </Button>
    </fieldset>
  );
}

function SignatoryList({ items, onChange }: { items: DocSignatory[]; onChange: (s: DocSignatory[]) => void }) {
  const set = (i: number, patch: Partial<DocSignatory>) => onChange(items.map((p, j) => (j === i ? { ...p, ...patch } : p)));
  return (
    <fieldset className="space-y-3">
      <legend className="text-sm font-medium text-fg">Who signs</legend>
      {items.map((s, i) => (
        <div key={i} className="space-y-2 rounded-lg border border-border bg-surface-muted/50 p-3">
          <div className="flex gap-2">
            <Input value={s.label} onChange={(e) => set(i, { label: e.target.value })} placeholder="Heading (DEPONENT)" aria-label={`Signatory ${i + 1} heading`} inputSize="sm" className="w-40" />
            <Input value={s.name} onChange={(e) => set(i, { name: e.target.value })} placeholder="Name" aria-label={`Signatory ${i + 1} name`} inputSize="sm" className="flex-1" />
            <Button variant="ghost" size="icon-sm" aria-label={`Remove signatory ${i + 1}`} onClick={() => onChange(items.filter((_, j) => j !== i))} disabled={items.length <= 1}>
              <Trash2 />
            </Button>
          </div>
          <Input value={s.detail} onChange={(e) => set(i, { detail: e.target.value })} placeholder="Description under the name" aria-label={`Signatory ${i + 1} description`} inputSize="sm" />
        </div>
      ))}
      <Button variant="secondary" size="sm" onClick={() => onChange([...items, { label: "", name: "", detail: "" }])}>
        <Plus /> Add a signatory
      </Button>
    </fieldset>
  );
}

const lines = (s: string) => s.split("\n").map((l) => l.trimEnd());

export function BlockEditSheet({
  block,
  language,
  open,
  onSave,
  onClose,
}: {
  block: DocBlock | null;
  language: string;
  open: boolean;
  onSave: (b: DocBlock) => void;
  onClose: () => void;
}) {
  const [draft, setDraft] = React.useState<DocBlock | null>(block);
  React.useEffect(() => setDraft(block), [block]);
  if (!block || !draft) return null;

  const update = <T extends DocBlock>(patch: Partial<T>) => setDraft((d) => ({ ...(d as T), ...patch }));
  const submit = () => {
    let out = draft;
    if (out.type === "court_header") out = { ...out, lines: out.lines.map((l) => l.trim()).filter(Boolean) };
    if (out.type === "signature") out = { ...out, attestation: out.attestation.map((l) => l.trim()).filter(Boolean) };
    onSave({ ...out, composed: false });
  };

  let body: React.ReactNode = null;
  switch (draft.type) {
    case "court_header": {
      const d = draft as CourtHeaderBlock;
      body = (
        <>
          <Field label="Court heading" hint="One line per row, as it should print.">
            <Textarea value={d.lines.join("\n")} onChange={(e) => update<CourtHeaderBlock>({ lines: lines(e.target.value) })} rows={4} lang={languageTag(language)} aria-label="Court heading lines" />
          </Field>
          <Field label="Line below the heading" optional>
            <Input value={d.subtitle ?? ""} onChange={(e) => update<CourtHeaderBlock>({ subtitle: e.target.value || null })} lang={languageTag(language)} />
          </Field>
        </>
      );
      break;
    }
    case "cause_title": {
      const d = draft as CauseTitleBlock;
      body = (
        <>
          <Field label="Case number line" hint="For example “Regular Civil Suit No. 412 of 2026”.">
            <Input value={d.case_line} onChange={(e) => update<CauseTitleBlock>({ case_line: e.target.value })} lang={languageTag(language)} />
          </Field>
          <PartyList label="First side" parties={d.left} onChange={(left) => update<CauseTitleBlock>({ left })} language={language} />
          <Field label="Between the two sides">
            <Input value={d.versus} onChange={(e) => update<CauseTitleBlock>({ versus: e.target.value })} lang={languageTag(language)} />
          </Field>
          <PartyList label="Other side" parties={d.right} onChange={(right) => update<CauseTitleBlock>({ right })} language={language} />
          <Field label="In the matter of" optional>
            <Textarea value={d.matter_line ?? ""} onChange={(e) => update<CauseTitleBlock>({ matter_line: e.target.value || null })} rows={2} lang={languageTag(language)} />
          </Field>
        </>
      );
      break;
    }
    case "verification": {
      const d = draft as VerificationBlock;
      body = (
        <>
          <Field label="Heading">
            <Input value={d.heading} onChange={(e) => update<VerificationBlock>({ heading: e.target.value })} lang={languageTag(language)} />
          </Field>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Place" hint="Leave empty to sign in ink.">
              <Input value={d.place ?? ""} onChange={(e) => update<VerificationBlock>({ place: e.target.value || null })} lang={languageTag(language)} />
            </Field>
            <Field label="Date" hint="Leave empty to fill by hand.">
              <Input value={d.date ?? ""} onChange={(e) => update<VerificationBlock>({ date: e.target.value || null })} />
            </Field>
          </div>
          <p className="text-xs text-fg-subtle">The verification text itself is edited on the page.</p>
        </>
      );
      break;
    }
    case "signature": {
      const d = draft as SignatureBlock;
      body = (
        <>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Place" hint="Leave empty to fill by hand.">
              <Input value={d.place ?? ""} onChange={(e) => update<SignatureBlock>({ place: e.target.value || null })} lang={languageTag(language)} />
            </Field>
            <Field label="Date" hint="Leave empty to fill by hand.">
              <Input value={d.date ?? ""} onChange={(e) => update<SignatureBlock>({ date: e.target.value || null })} />
            </Field>
          </div>
          <SignatoryList items={d.signatories} onChange={(signatories) => update<SignatureBlock>({ signatories })} />
          <Field label="Lines for the oath commissioner or notary" optional hint="One line per row.">
            <Textarea value={d.attestation.join("\n")} onChange={(e) => update<SignatureBlock>({ attestation: lines(e.target.value) })} rows={3} lang={languageTag(language)} />
          </Field>
        </>
      );
      break;
    }
    case "prayer_list": {
      const d = draft as PrayerListBlock;
      body = (
        <>
          <Field label="Heading" optional>
            <Input value={d.heading ?? ""} onChange={(e) => update<PrayerListBlock>({ heading: e.target.value || null })} lang={languageTag(language)} />
          </Field>
          <Field label="Opening line" optional hint="The sentence before the list of reliefs.">
            <Textarea value={d.intro} onChange={(e) => update<PrayerListBlock>({ intro: e.target.value })} rows={3} lang={languageTag(language)} />
          </Field>
          <p className="text-xs text-fg-subtle">Each relief is edited on the page.</p>
        </>
      );
      break;
    }
    case "annexure_list": {
      const d = draft as AnnexureListBlock;
      body = (
        <>
          <Field label="Heading">
            <Input value={d.heading} onChange={(e) => update<AnnexureListBlock>({ heading: e.target.value })} lang={languageTag(language)} />
          </Field>
          <fieldset className="space-y-2">
            <legend className="text-sm font-medium text-fg">Labels</legend>
            {d.items.map((it, i) => (
              <div key={it.id} className="flex gap-2">
                <Input
                  value={it.label}
                  onChange={(e) => update<AnnexureListBlock>({ items: d.items.map((x, j) => (j === i ? { ...x, label: e.target.value } : x)) })}
                  aria-label={`Label ${i + 1}`}
                  inputSize="sm"
                  className="flex-1"
                />
                <Button variant="ghost" size="icon-sm" aria-label={`Remove ${it.label}`} onClick={() => update<AnnexureListBlock>({ items: d.items.filter((_, j) => j !== i) })}>
                  <Trash2 />
                </Button>
              </div>
            ))}
            <Button
              variant="secondary"
              size="sm"
              onClick={() =>
                update<AnnexureListBlock>({
                  items: [...d.items, { id: `i_${Math.random().toString(16).slice(2, 12)}`, label: `Annexure ${String.fromCharCode(65 + d.items.length)}`, runs: [] }],
                })
              }
            >
              <Plus /> Add an annexure
            </Button>
          </fieldset>
          <p className="text-xs text-fg-subtle">Descriptions are edited on the page.</p>
        </>
      );
      break;
    }
    case "heading": {
      const d = draft as HeadingBlock;
      body = (
        <>
          <Field label="Alignment">
            <Segmented value={d.align} onValueChange={(align) => update<HeadingBlock>({ align })} options={[{ value: "left", label: "Left" }, { value: "center", label: "Centre" }]} aria-label="Alignment" />
          </Field>
          <SwitchRow label="Underline" checked={d.underline} onCheckedChange={(underline) => update<HeadingBlock>({ underline })} />
        </>
      );
      break;
    }
    case "para": {
      const d = draft as ParaBlock;
      body = (
        <>
          <Field label="Style">
            <Segmented
              value={d.style}
              onValueChange={(style) => update<ParaBlock>({ style })}
              options={[
                { value: "normal", label: "Normal" },
                { value: "quote", label: "Quotation" },
                { value: "note", label: "Note" },
              ]}
              aria-label="Paragraph style"
            />
          </Field>
          <Field label="Alignment">
            <Segmented
              value={d.align ?? "default"}
              onValueChange={(a) => update<ParaBlock>({ align: a === "default" ? null : (a as ParaBlock["align"]) })}
              options={[
                { value: "default", label: "Page default" },
                { value: "left", label: "Left" },
                { value: "center", label: "Centre" },
                { value: "right", label: "Right" },
                { value: "justify", label: "Justified" },
              ]}
              aria-label="Alignment"
            />
          </Field>
          <SwitchRow label="Indent the first line" checked={d.indent} onCheckedChange={(indent) => update<ParaBlock>({ indent })} />
        </>
      );
      break;
    }
    default:
      body = null;
  }

  return (
    <Sheet open={open} onOpenChange={(o) => !o && onClose()}>
      <SheetContent size="md" onOpenAutoFocus={(e) => e.preventDefault()}>
        <SheetHeader title={TITLES[draft.type] ?? "Edit"} description="Changes here become part of the document. This part is no longer filled in automatically once you edit it." />
        <SheetBody className="space-y-5">{body}</SheetBody>
        <SheetFooter>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" onClick={submit}>
            Apply
          </Button>
        </SheetFooter>
      </SheetContent>
    </Sheet>
  );
}
