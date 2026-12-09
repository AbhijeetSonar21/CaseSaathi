"use client";

import * as React from "react";
import { CheckCircle2, Circle, Download, Trash2 } from "lucide-react";
import { useAuth } from "@/context/AuthContext";
import { apiFetch, downloadFile, errorMessage } from "@/lib/api";
import { invalidate, useApi } from "@/lib/data";
import { languageName } from "@/lib/languages";
import { formatBytes, formatDate } from "@/lib/utils";
import {
  Badge,
  Button,
  Field,
  Input,
  Notice,
  Segmented,
  Select,
  Sheet,
  SheetBody,
  SheetContent,
  SheetFooter,
  SheetHeader,
  SkeletonText,
  SwitchRow,
  Textarea,
  toast,
} from "@/components/ui";
import { useDocTypes } from "@/components/documents/draft-api";
import { NoPreview, PageControls, PdfFrame, ViewerError, ViewerSkeleton, useFileBlob } from "@/components/documents/FileViewer";
import { setFormatDefault } from "@/components/documents/format-defaults";
import type { TemplateFull, TemplatePlaceholder } from "@/components/documents/template-types";

const UNMATCHED = "__none";
const ANY = "__any";

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-4 py-2 text-sm">
      <dt className="shrink-0 text-fg-subtle">{label}</dt>
      <dd className="min-w-0 text-right text-fg">{children}</dd>
    </div>
  );
}

const mm = (v?: number) => (typeof v === "number" ? `${Math.round(v * 10) / 10} mm` : "—");

/**
 * What was found in an uploaded court format, for review: the page, the text style, the sections and the
 * placeholders (each matched to a case detail), next to a preview of the original.
 */
export function FormatSheet({
  id,
  open,
  canDelete,
  deleting,
  onClose,
  onDelete,
}: {
  id: string | null;
  open: boolean;
  canDelete?: boolean;
  deleting?: boolean;
  onClose: () => void;
  onDelete: (t: TemplateFull) => void;
}) {
  const detail = useApi<TemplateFull>(id && open ? `/api/templates/${id}` : null, { revalidateOnFocus: false });
  const types = useDocTypes();
  const t = detail.data;
  const [view, setView] = React.useState<"found" | "preview">("found");
  const [name, setName] = React.useState("");
  const [description, setDescription] = React.useState("");
  const [docType, setDocType] = React.useState(ANY);
  const [language, setLanguage] = React.useState("en");
  const [fields, setFields] = React.useState<Record<string, string>>({});
  const [saving, setSaving] = React.useState(false);
  const [asDefault, setAsDefault] = React.useState(false);
  const [defaultCourt, setDefaultCourt] = React.useState("");
  const [settingDefault, setSettingDefault] = React.useState(false);
  const [page, setPage] = React.useState(1);
  const { user, can } = useAuth();

  React.useEffect(() => {
    if (!t) return;
    setName(t.name);
    setDescription(t.description ?? "");
    setDocType(t.doc_type ?? ANY);
    setLanguage(t.language || "en");
    setFields(Object.fromEntries((t.spec.placeholders ?? []).map((p) => [p.token, p.field ?? UNMATCHED])));
    setAsDefault(!!t.is_default);
    setDefaultCourt(t.default_court ?? "");
    setView("found");
    setPage(1);
  }, [t]);

  const preview = useFileBlob(id && open && view === "preview" ? `/api/templates/${id}/preview.pdf` : null, "pdf", "preview.pdf");
  const editable = !!t && !t.is_sample && t.can_change !== false;
  const placeholders = t?.spec.placeholders ?? [];
  /** Word files with fill-in marks are filled in place; a PDF (or a Word file without marks) only lends its page style. */
  const fillInPlace = (t?.spec.mode ?? "fill") !== "style";
  const specOf = t?.spec;
  const dirty =
    !!t &&
    (name.trim() !== t.name ||
      description.trim() !== (t.description ?? "") ||
      (docType === ANY ? null : docType) !== (t.doc_type ?? null) ||
      language !== (t.language || "en") ||
      placeholders.some((p) => (fields[p.token] ?? UNMATCHED) !== (p.field ?? UNMATCHED)));
  const unmatched = placeholders.filter((p) => (fields[p.token] ?? UNMATCHED) === UNMATCHED).length;

  const save = async (markReady: boolean) => {
    if (!t) return;
    setSaving(true);
    try {
      const body: Record<string, unknown> = {};
      if (name.trim() && name.trim() !== t.name) body.name = name.trim();
      if (description.trim() !== (t.description ?? "")) body.description = description.trim();
      if (docType === ANY && t.doc_type) body.clear_doc_type = true;
      else if (docType !== ANY && docType !== t.doc_type) body.doc_type = docType;
      if (language !== (t.language || "en")) body.language = language;
      if (placeholders.some((p) => (fields[p.token] ?? UNMATCHED) !== (p.field ?? UNMATCHED))) {
        body.spec = {
          placeholders: placeholders.map((p): TemplatePlaceholder => ({ ...p, field: fields[p.token] && fields[p.token] !== UNMATCHED ? fields[p.token] : null })),
        };
      }
      if (markReady) body.status = "ready";
      await apiFetch<TemplateFull>(`/api/templates/${t.id}`, { method: "PATCH", body: JSON.stringify(body) });
      toast.success(markReady ? "Court format is ready to use" : "Changes saved", { description: name.trim() || t.name });
      await Promise.all([detail.mutate(), invalidate("/api/templates")]);
    } catch (err) {
      toast.error("Couldn't save the changes", { description: errorMessage(err) });
    } finally {
      setSaving(false);
    }
  };

  const typeOptions = [{ value: ANY, label: "Any document" }, ...(types.data?.types ?? []).filter((x) => x.supports_template).map((x) => ({ value: x.key, label: x.label }))];

  /** The firm's default is saved straight away: it is a setting, not part of the format's details. */
  const changeDefault = async (on: boolean, court: string) => {
    if (!t) return;
    setSettingDefault(true);
    try {
      await setFormatDefault(t.id, on, court);
      setAsDefault(on);
      toast.success(on ? "Used by default for this kind of document" : "No longer the default", { description: on && court.trim() ? `For cases in ${court.trim()}` : undefined });
      await Promise.all([detail.mutate(), invalidate("/api/templates")]);
    } catch (err) {
      toast.error("Couldn't change the default", { description: errorMessage(err) });
      setAsDefault(!!t.is_default);
    } finally {
      setSettingDefault(false);
    }
  };

  const typeLabel = (typeOptions.find((o) => o.value === docType)?.label ?? "document").toLowerCase();
  /** Needs a kind of document and a format that has been checked. A sample can only be chosen by a senior advocate. */
  const defaultBlocker = !t
    ? null
    : t.status !== "ready"
      ? "Mark it ready first, then it can be the default."
      : (docType === ANY ? null : docType) !== (t.doc_type ?? null) || !t.doc_type
        ? "Save what it is for first."
        : t.is_sample && !can("manage_court_formats")
          ? "A senior advocate can choose a sample as the default."
          : !t.is_sample && !editable
            ? "Only the person who added it or a senior advocate can change this."
            : null;

  const fieldOptions = [{ value: UNMATCHED, label: "Not matched" }, ...(t?.known_fields ?? []).map((f) => ({ value: f.key, label: f.label }))];

  return (
    <Sheet open={open} onOpenChange={(o) => !o && onClose()}>
      <SheetContent size="xl">
        <SheetHeader
          title={t?.name ?? "Court format"}
          description={t ? `${t.source_format === "pdf" ? "From a PDF" : "From a Word file"} · ${t.original_filename} · ${formatBytes(t.file_size)}` : "Reading the format…"}
          meta={
            t ? (
              <>
                <Badge tone={t.status === "ready" ? "success" : "warning"} size="sm" dot>
                  {t.status === "ready" ? "Ready to use" : "Needs a quick check"}
                </Badge>
                {t.is_sample && (
                  <Badge tone="neutral" size="sm">
                    Sample
                  </Badge>
                )}
                {typeof t.used_by_drafts === "number" && t.used_by_drafts > 0 && (
                  <span className="text-xs text-fg-subtle">Used in {t.used_by_drafts} {t.used_by_drafts === 1 ? "draft" : "drafts"}</span>
                )}
              </>
            ) : null
          }
        />
        <div className="shrink-0 border-b border-border px-6 py-2.5">
          <Segmented
            value={view}
            onValueChange={setView}
            aria-label="Show"
            options={[
              { value: "found", label: "What we found" },
              { value: "preview", label: "Preview" },
            ]}
          />
        </div>

        {view === "preview" ? (
          <div className="flex min-h-0 flex-1 flex-col bg-surface-sunken">
            {preview.loading ? (
              <ViewerSkeleton />
            ) : preview.error ? (
              <ViewerError message={preview.error} onRetry={preview.retry} onDownload={t ? () => void downloadFile(`/api/templates/${t.id}/file`, t.original_filename) : undefined} />
            ) : preview.url ? (
              <>
                <div className="flex shrink-0 items-center justify-between border-b border-border bg-surface px-4 py-1.5">
                  <p className="text-xs text-fg-subtle">Your original, as the court would see it.</p>
                  <PageControls page={page} pages={preview.pages} onPage={setPage} />
                </div>
                <div className="min-h-0 flex-1">
                  <PdfFrame url={preview.url} page={page} title="Court format preview" />
                </div>
              </>
            ) : (
              <NoPreview title="No preview" />
            )}
          </div>
        ) : (
          <SheetBody className="space-y-6">
            {detail.error && !t ? (
              <Notice
                tone="danger"
                title="Couldn't open this court format"
                action={
                  <Button size="sm" variant="secondary" onClick={() => void detail.mutate()}>
                    Try again
                  </Button>
                }
              >
                {errorMessage(detail.error)}
              </Notice>
            ) : !t ? (
              <SkeletonText lines={8} />
            ) : (
              <>
                {t.is_sample && <Notice tone="neutral">This is a sample that comes with CaseSaathi. It can&apos;t be changed. Upload your own court format to replace it.</Notice>}
                {t.status !== "ready" && editable && (
                  <Notice tone="info" title="Check what we found">
                    Check the details, fix anything wrong, then mark it ready.
                  </Notice>
                )}
                {(specOf?.warnings ?? []).length > 0 && (
                  <Notice tone="warning" title="Worth knowing">
                    <ul className="mt-1 list-disc space-y-0.5 pl-4">
                      {(specOf?.warnings ?? []).map((w, i) => (
                        <li key={i}>{w}</li>
                      ))}
                    </ul>
                  </Notice>
                )}

                <section className="space-y-4">
                  <h3 className="text-sm font-semibold text-fg">About this format</h3>
                  <Field label="Name" htmlFor="fmt-name">
                    <Input id="fmt-name" value={name} onChange={(e) => setName(e.target.value)} disabled={!editable} maxLength={120} />
                  </Field>
                  <div className="grid gap-4 sm:grid-cols-2">
                    <Field label="What it is for" htmlFor="fmt-type" hint={t.spec.doc_type_guess && docType === ANY ? "We think it is for a different kind of document. Choose one." : undefined}>
                      <Select id="fmt-type" value={docType} onValueChange={setDocType} options={typeOptions} disabled={!editable} />
                    </Field>
                    <Field label="Language" htmlFor="fmt-lang">
                      <Select
                        id="fmt-lang"
                        value={language}
                        onValueChange={setLanguage}
                        disabled={!editable}
                        options={(types.data?.languages ?? [{ code: "en", name: "English", native_name: "English" }]).map((l) => ({ value: l.code, label: l.native_name === l.name ? l.name : `${l.native_name} · ${l.name}` }))}
                      />
                    </Field>
                  </div>
                  <Field label="Notes" htmlFor="fmt-desc" optional>
                    <Textarea id="fmt-desc" value={description} onChange={(e) => setDescription(e.target.value)} rows={2} disabled={!editable} maxLength={2000} />
                  </Field>
                  {docType !== ANY && (
                    <div className="space-y-3">
                      <SwitchRow
                        label="Use it by default"
                        description={defaultBlocker ?? `Every new ${typeLabel} draft in your firm starts in this format.`}
                        checked={asDefault}
                        disabled={!!defaultBlocker || settingDefault}
                        onCheckedChange={(on) => void changeDefault(on, defaultCourt)}
                      />
                      {asDefault && (
                        <Field label="Only for cases in this court" htmlFor="fmt-court" optional hint="Leave empty to use it for every court. For example: Pune Civil Court.">
                          <Input
                            id="fmt-court"
                            value={defaultCourt}
                            onChange={(e) => setDefaultCourt(e.target.value)}
                            onBlur={() => {
                              if (defaultCourt.trim() !== (t.default_court ?? "").trim()) void changeDefault(true, defaultCourt);
                            }}
                            onKeyDown={(e) => {
                              if (e.key === "Enter") (e.target as HTMLInputElement).blur();
                            }}
                            disabled={!!defaultBlocker || settingDefault}
                            maxLength={200}
                          />
                        </Field>
                      )}
                    </div>
                  )}
                </section>

                <section>
                  <h3 className="mb-1 text-sm font-semibold text-fg">Page and text</h3>
                  <dl className="divide-y divide-border rounded-xl border border-border px-4">
                    <Row label="Page size">{specOf?.page?.size ?? "A4"}</Row>
                    <Row label="Margins">
                      Top {mm(specOf?.page?.margins_mm?.top)} · Bottom {mm(specOf?.page?.margins_mm?.bottom)} · Left {mm(specOf?.page?.margins_mm?.left)} · Right {mm(specOf?.page?.margins_mm?.right)}
                    </Row>
                    <Row label="Font">
                      {specOf?.typography?.font_family ?? "—"}
                      {specOf?.typography?.font_size_pt ? `, ${specOf.typography.font_size_pt} pt` : ""}
                    </Row>
                    <Row label="Line spacing">{specOf?.typography?.line_spacing ?? "—"}</Row>
                    {specOf?.header_text ? <Row label="Page header">{specOf.header_text}</Row> : null}
                    {specOf?.footer_text ? <Row label="Page footer">{specOf.footer_text}</Row> : null}
                    <Row label="How it is used">{specOf?.mode === "fill" ? "Your Word file is filled in place" : "The page style is copied and the document is built in it"}</Row>
                  </dl>
                </section>

                {(specOf?.sections ?? []).length > 0 && (
                  <section>
                    <h3 className="mb-2 text-sm font-semibold text-fg">Parts we found</h3>
                    <ul className="grid gap-1.5 sm:grid-cols-2">
                      {(specOf?.sections ?? []).map((s) => (
                        <li key={s.key} className="flex items-center gap-2 text-sm">
                          {s.present ? <CheckCircle2 className="size-4 text-success" aria-hidden /> : <Circle className="size-4 text-fg-faint" aria-hidden />}
                          <span className={s.present ? "text-fg" : "text-fg-subtle"}>{s.label}</span>
                          {!s.present && <span className="text-2xs text-fg-faint">not in the file</span>}
                        </li>
                      ))}
                    </ul>
                  </section>
                )}

                <section>
                  <div className="mb-2 flex items-center justify-between gap-2">
                    <h3 className="text-sm font-semibold text-fg">Places to fill in</h3>
                    {placeholders.length > 0 && fillInPlace && (
                      <span className="text-xs text-fg-subtle">
                        {unmatched === 0 ? "All matched to case details" : `${unmatched} not matched yet`}
                      </span>
                    )}
                  </div>
                  {!fillInPlace || placeholders.length === 0 ? (
                    <p className="rounded-xl border border-border bg-surface-muted/60 px-4 py-3 text-sm text-fg-subtle">
                      {t.source_format === "pdf"
                        ? "A PDF can't be filled in place, so each draft is written in Word with this page style: size, margins, font and spacing."
                        : "No fill-in marks were found, so the draft is written into this page style. To fill a Word file in place, put marks such as {{plaintiff}}, [Place] or ____ where case details go."}
                    </p>
                  ) : (
                    <ul className="divide-y divide-border rounded-xl border border-border">
                      {placeholders.map((p) => (
                        <li key={p.token} className="flex flex-wrap items-center justify-between gap-3 px-4 py-2.5">
                          <div className="min-w-0">
                            <code className="rounded bg-surface-sunken px-1.5 py-0.5 text-xs text-fg">{p.token}</code>
                            {p.count && p.count > 1 ? <span className="ml-2 text-2xs text-fg-subtle">{p.count} times</span> : null}
                          </div>
                          <div className="w-52 max-w-full">
                            <Select
                              size="sm"
                              value={fields[p.token] ?? UNMATCHED}
                              onValueChange={(v) => setFields((f) => ({ ...f, [p.token]: v }))}
                              options={fieldOptions}
                              disabled={!editable}
                              aria-label={`Case detail for ${p.token}`}
                            />
                          </div>
                        </li>
                      ))}
                    </ul>
                  )}
                </section>

                <dl className="grid grid-cols-[110px_1fr] gap-x-3 gap-y-1.5 text-xs text-fg-subtle">
                  <dt>Language</dt>
                  <dd>{languageName(t.language)}</dd>
                  <dt>Added</dt>
                  <dd>
                    {formatDate(t.created_at)}
                    {t.created_by_name ? ` by ${t.created_by_name}` : ""}
                  </dd>
                </dl>
              </>
            )}
          </SheetBody>
        )}

        {t && (
          <SheetFooter className="justify-between">
            <div className="flex items-center gap-1">
              <Button variant="ghost" size="sm" onClick={() => void downloadFile(`/api/templates/${t.id}/file`, t.original_filename).catch((e) => toast.error("Couldn't download the file", { description: errorMessage(e) }))}>
                <Download />
                Original
              </Button>
              {canDelete && !t.is_sample && (
                <Button variant="danger-ghost" size="sm" onClick={() => onDelete(t)} loading={deleting}>
                  <Trash2 />
                  Delete
                </Button>
              )}
            </div>
            <div className="flex items-center gap-2">
              <Button variant="ghost" onClick={onClose}>
                Close
              </Button>
              {editable && (
                <>
                  {dirty && (
                    <Button variant="secondary" onClick={() => void save(false)} loading={saving}>
                      Save changes
                    </Button>
                  )}
                  {t.status !== "ready" && (
                    <Button variant="primary" onClick={() => void save(true)} loading={saving}>
                      Mark as ready
                    </Button>
                  )}
                </>
              )}
            </div>
          </SheetFooter>
        )}
      </SheetContent>
    </Sheet>
  );
}
