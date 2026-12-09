"use client";

import * as React from "react";
import Link from "next/link";
import { FilePen, FileText, Gavel, Loader2, Mail, ScrollText } from "lucide-react";
import { useApi } from "@/lib/data";
import { normalizeLanguage } from "@/lib/languages";
import { Button, Dialog, DialogBody, DialogContent, DialogFooter, DialogHeader, Field, Notice, Select, toast } from "@/components/ui";
import { VoiceInput, VoiceTextarea } from "@/components/voice";
import { AiLabel } from "@/components/common/AiLabel";
import { DocApiError, draftErrorMessage, generateDraft, useDocTypes } from "@/components/documents/draft-api";
import type { DocTypeOption, DraftFull } from "@/components/documents/draft-types";
import { defaultLabel, useDefaultFormat } from "@/components/documents/format-defaults";
import type { TemplateSummary } from "@/components/documents/template-types";

const NONE = "__standard";

const FAMILY: Record<string, { label: string; icon: React.ReactNode }> = {
  filing: { label: "For filing in court", icon: <Gavel /> },
  authority: { label: "Authority", icon: <ScrollText /> },
  notice: { label: "Notices", icon: <Mail /> },
  internal: { label: "For your own use", icon: <FileText /> },
};

function Elapsed({ since }: { since: number }) {
  const [n, setN] = React.useState(0);
  React.useEffect(() => {
    const t = setInterval(() => setN(Math.floor((Date.now() - since) / 1000)), 1000);
    return () => clearInterval(t);
  }, [since]);
  return <span className="tnum">{n < 60 ? `${n}s` : `${Math.floor(n / 60)}m ${n % 60}s`}</span>;
}

/**
 * Start a new draft: what, in which language, in whose format, and what to keep in mind.
 * While it is written the dialog says what is happening and for how long, and can be cancelled.
 */
export function NewDraftDialog({
  open,
  onOpenChange,
  caseId,
  caseLanguage,
  court,
  clientName,
  hasRecord,
  onCreated,
  onGoToRecord,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  caseId: string;
  caseLanguage?: string | null;
  /** The court of this case: a format can be the default for one court only. */
  court?: string | null;
  clientName?: string | null;
  /** A confirmed summary or at least one verified fact exists. */
  hasRecord: boolean;
  onCreated: (draft: DraftFull) => void;
  onGoToRecord: (section: "consultations" | "facts") => void;
}) {
  const types = useDocTypes();
  const [docType, setDocType] = React.useState<string>("");
  const [language, setLanguage] = React.useState<string>("en");
  const [format, setFormat] = React.useState<string>(NONE);
  const [deponent, setDeponent] = React.useState("");
  const [instructions, setInstructions] = React.useState("");
  const [busy, setBusy] = React.useState<number | null>(null);
  const [error, setError] = React.useState<{ message: string; code?: string } | null>(null);
  const abort = React.useRef<AbortController | null>(null);

  const typeList = types.data?.types ?? [];
  const current: DocTypeOption | undefined = typeList.find((t) => t.key === docType);
  const formats = useApi<TemplateSummary[]>(open && docType ? `/api/templates?doc_type=${encodeURIComponent(docType)}` : null, { revalidateOnFocus: false });

  // Sensible defaults when the dialog opens.
  React.useEffect(() => {
    if (!open) return;
    setError(null);
    setBusy(null);
  }, [open]);
  React.useEffect(() => {
    if (!docType && typeList.length) setDocType(typeList[0].key);
  }, [typeList, docType]);
  React.useEffect(() => {
    const langs = types.data?.languages;
    if (!langs?.length) return;
    const want = normalizeLanguage(caseLanguage || "en");
    setLanguage((cur) => (langs.some((l) => l.code === cur) && cur !== "en" ? cur : langs.some((l) => l.code === want) ? want : "en"));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [types.data?.languages, caseLanguage, open]);
  // The firm's default court format for this kind of document (and this court) is chosen for them.
  const firmDefault = useDefaultFormat(docType, court, open && !!current?.supports_template);
  const defaultFormat = firmDefault.data?.template ?? null;
  /** The answer (or a failure) has arrived: until then the format is not chosen for them. */
  const defaultSettled = firmDefault.data !== undefined || !!firmDefault.error;
  const appliedFor = React.useRef<string | null>(null);
  React.useEffect(() => {
    if (!open) appliedFor.current = null;
  }, [open]);
  React.useEffect(() => {
    if (docType !== appliedFor.current) setFormat(NONE);
  }, [docType]);
  React.useEffect(() => {
    if (!docType || !current?.supports_template || appliedFor.current === docType) return;
    if (!defaultSettled) return;
    appliedFor.current = docType;
    setFormat(defaultFormat ? defaultFormat.id : NONE);
  }, [docType, current?.supports_template, defaultSettled, defaultFormat]);

  const lang = types.data?.languages.find((l) => l.code === language);
  const formatOptions = React.useMemo(() => {
    const list = formats.data ?? [];
    return defaultFormat && !list.some((f) => f.id === defaultFormat.id) ? [defaultFormat, ...list] : list;
  }, [formats.data, defaultFormat]);
  const formatHint = (() => {
    if (defaultFormat && format === defaultFormat.id) {
      const d = defaultLabel(defaultFormat);
      return `Your firm's default for this kind of document${firmDefault.data?.scope === "court" && d.court ? ` in ${d.court}` : ""}.`;
    }
    if (format === NONE) return defaultFormat ? "The standard layout is used instead of your firm's default." : "The standard court layout is used.";
    return "The layout the document is written into.";
  })();
  const isAffidavit = docType === "affidavit";
  const groups = React.useMemo(() => {
    const out: { family: string; items: DocTypeOption[] }[] = [];
    for (const t of typeList) {
      const fam = t.family in FAMILY ? t.family : "internal";
      let g = out.find((x) => x.family === fam);
      if (!g) out.push((g = { family: fam, items: [] }));
      g.items.push(t);
    }
    const order = ["filing", "authority", "notice", "internal"];
    return out.sort((a, b) => order.indexOf(a.family) - order.indexOf(b.family));
  }, [typeList]);

  const start = async () => {
    if (!docType || busy) return;
    setError(null);
    const ctrl = new AbortController();
    abort.current = ctrl;
    setBusy(Date.now());
    try {
      const draft = await generateDraft(
        caseId,
        {
          doc_type: docType,
          language,
          ...(current?.supports_template ? (format !== NONE ? { template_id: format } : { no_template: true }) : {}),
          ...(instructions.trim() ? { custom_instructions: instructions.trim() } : {}),
          ...(isAffidavit && deponent.trim() ? { deponent_name: deponent.trim() } : {}),
        },
        ctrl.signal,
      );
      toast.success("Your draft is ready", { description: "Read it through, fill in anything highlighted, then finalise." });
      setInstructions("");
      onOpenChange(false);
      onCreated(draft);
    } catch (err) {
      if (ctrl.signal.aborted) return;
      setError({ message: draftErrorMessage(err, "Couldn't write the draft. Please try again."), code: err instanceof DocApiError ? err.code : undefined });
    } finally {
      setBusy(null);
    }
  };

  const cancel = () => {
    abort.current?.abort();
    setBusy(null);
  };

  return (
    <Dialog open={open} onOpenChange={(o) => (busy ? undefined : onOpenChange(o))}>
      <DialogContent size="lg" className="max-w-[760px]" onInteractOutside={(e) => busy && e.preventDefault()} onEscapeKeyDown={(e) => busy && e.preventDefault()}>
        <DialogHeader title="New draft" description="Written from the verified facts, parties, court and hearings in this case." icon={<FilePen />} />

        {busy ? (
          <DialogBody className="flex flex-col items-center justify-center gap-4 py-12 text-center" aria-live="polite">
            <Loader2 className="size-8 animate-spin text-primary" aria-hidden />
            <div>
              <p className="text-md font-semibold text-fg">Writing your {current?.label.toLowerCase() ?? "draft"}…</p>
              <p className="mt-1 max-w-sm text-sm text-fg-subtle">
                This usually takes under a minute. You can keep this window open or cancel and start again. Elapsed: <Elapsed since={busy} />
              </p>
            </div>
            <Button variant="ghost" onClick={cancel}>
              Cancel
            </Button>
          </DialogBody>
        ) : (
          <>
            <DialogBody className="space-y-5">
              {!hasRecord && (
                <Notice
                  tone="warning"
                  title="Confirm the record first"
                  action={
                    <div className="flex gap-2">
                      <Button size="sm" variant="secondary" onClick={() => onGoToRecord("consultations")}>
                        Open consultations
                      </Button>
                      <Button size="sm" variant="ghost" onClick={() => onGoToRecord("facts")}>
                        Open facts
                      </Button>
                    </div>
                  }
                >
                  Drafts are written from checked information. Confirm a consultation summary or verify at least one fact, then come back.
                </Notice>
              )}

              {types.isLoading ? (
                <p className="text-sm text-fg-subtle">Loading the list of documents…</p>
              ) : types.error ? (
                <Notice
                  tone="danger"
                  title="Couldn't load the document types"
                  action={
                    <Button size="sm" variant="secondary" onClick={() => void types.mutate()}>
                      Try again
                    </Button>
                  }
                >
                  {draftErrorMessage(types.error)}
                </Notice>
              ) : (
                groups.map((g) => (
                  <section key={g.family} aria-label={FAMILY[g.family].label}>
                    <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-fg-subtle">{FAMILY[g.family].label}</h3>
                    <div role="radiogroup" aria-label={FAMILY[g.family].label} className="grid gap-2 sm:grid-cols-2">
                      {g.items.map((t) => (
                        <label
                          key={t.key}
                          className="group relative flex min-h-[64px] cursor-pointer flex-col justify-center rounded-lg border border-border bg-surface px-3.5 py-2.5 shadow-xs transition-colors hover:border-border-strong has-[:checked]:border-primary has-[:checked]:bg-primary-soft/40 has-[:checked]:shadow-[0_0_0_1px_rgb(var(--primary))] has-[:focus-visible]:shadow-focus"
                        >
                          <input type="radio" name="doc-type" value={t.key} checked={docType === t.key} onChange={() => setDocType(t.key)} className="peer sr-only" />
                          <span className="text-sm font-semibold text-fg">{t.label}</span>
                          <span className="line-clamp-2 text-xs leading-snug text-fg-subtle">{t.description}</span>
                        </label>
                      ))}
                    </div>
                  </section>
                ))
              )}

              <div className="grid gap-4 sm:grid-cols-2">
                <Field label="Language" htmlFor="nd-lang" hint={lang && !lang.fully_localised ? "Standard wording such as the verification prints in English. Translate it later if you need it." : undefined}>
                  <Select
                    id="nd-lang"
                    value={language}
                    onValueChange={setLanguage}
                    options={(types.data?.languages ?? []).map((l) => ({ value: l.code, label: l.native_name === l.name ? l.name : `${l.native_name} · ${l.name}` }))}
                  />
                </Field>
                {current?.supports_template && (
                  <Field label="Court format" htmlFor="nd-format" hint={formatHint}>
                    <Select
                      id="nd-format"
                      value={format}
                      onValueChange={setFormat}
                      disabled={!defaultSettled}
                      options={[
                        { value: NONE, label: "Use no court format" },
                        ...formatOptions.map((f) => ({
                          value: f.id,
                          label: f.name,
                          description: f.id === defaultFormat?.id ? "Your firm's default" : f.is_sample ? "Sample" : f.source_format === "pdf" ? "From a PDF" : "From a Word file",
                        })),
                      ]}
                    />
                  </Field>
                )}
              </div>
              {current?.supports_template && (
                <p className="-mt-3 text-xs text-fg-subtle">
                  Have your own court&apos;s format?{" "}
                  <Link href="/templates" className="font-medium text-primary hover:underline">
                    Upload it under Court formats
                  </Link>
                  .
                </p>
              )}

              {isAffidavit && (
                <Field label="Who is making the affidavit?" htmlFor="nd-deponent" optional hint={clientName ? `Leave empty to use ${clientName}.` : "Leave empty to use the client's name."}>
                  <VoiceInput id="nd-deponent" value={deponent} onValueChange={setDeponent} contextHint="draft" languageHint={language} output="spoken" dictationMode="replace" placeholder="Full name of the person swearing" />
                </Field>
              )}

              <Field label="Anything to keep in mind?" htmlFor="nd-ins" optional hint="Say or type it: reliefs to ask for, dates to mention, tone, what to leave out.">
                <VoiceTextarea
                  id="nd-ins"
                  value={instructions}
                  onValueChange={setInstructions}
                  contextHint="draft"
                  languageHint={language}
                  output="spoken"
                  rows={3}
                  maxLength={3000}
                  placeholder="For example: ask for removal within 15 days and compensation of Rs. 1,00,000."
                />
              </Field>

              {error && (
                <Notice
                  tone="danger"
                  title="Couldn't write the draft"
                  action={
                    error.code === "summary_not_confirmed" || error.code === "no_record" ? (
                      <Button size="sm" variant="secondary" onClick={() => onGoToRecord("consultations")}>
                        Open consultations
                      </Button>
                    ) : (
                      <Button size="sm" variant="secondary" onClick={() => void start()}>
                        Try again
                      </Button>
                    )
                  }
                >
                  {error.message}
                </Notice>
              )}
            </DialogBody>
            <DialogFooter className="justify-between">
              <AiLabel />
              <div className="flex items-center gap-2">
                <Button variant="ghost" onClick={() => onOpenChange(false)}>
                  Cancel
                </Button>
                <Button variant="primary" onClick={() => void start()} disabled={!docType || !hasRecord}>
                  Write the draft
                </Button>
              </div>
            </DialogFooter>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}
