"use client";

import * as React from "react";
import { ExternalLink, Languages } from "lucide-react";
import Link from "next/link";
import { useApi } from "@/lib/data";
import { languageName } from "@/lib/languages";
import { formatDateTime, humanize } from "@/lib/utils";
import { Badge, Button, Field, Input, Notice, Select } from "@/components/ui";
import { VoiceInput } from "@/components/voice";
import { FIELD_LABELS, isPlaceholderValue, plainNotes } from "@/components/documents/draft-notes";
import type { DocLanguageOption, DraftFull } from "@/components/documents/draft-types";
import type { TemplateSummary } from "@/components/documents/template-types";

const NONE = "__standard";

/**
 * The details the court heading, parties, deponent lines and signature are written from.
 * Changing one rewrites the parts of the document nobody has edited by hand.
 */
function DetailsForm({
  fields,
  language,
  onApply,
}: {
  fields: Record<string, string>;
  language: string;
  onApply: (changes: Record<string, string>) => Promise<boolean>;
}) {
  // Details still to fill in come first.
  const present = FIELD_LABELS.filter((f) => f.key in fields);
  const rows = [...present.filter((f) => isPlaceholderValue(fields[f.key])), ...present.filter((f) => !isPlaceholderValue(fields[f.key]))];
  const [vals, setVals] = React.useState<Record<string, string>>({});
  const [busy, setBusy] = React.useState(false);
  React.useEffect(() => setVals({}), [fields]);
  if (!rows.length) return null;

  const current = (k: string) => (isPlaceholderValue(fields[k]) ? "" : (fields[k] ?? ""));
  const shown = (k: string) => vals[k] ?? current(k);
  const changes: Record<string, string> = {};
  for (const r of rows) {
    const v = vals[r.key]?.trim();
    if (v && v !== current(r.key)) changes[r.key] = v;
  }
  const count = Object.keys(changes).length;
  const toFill = rows.filter((r) => isPlaceholderValue(fields[r.key])).length;

  return (
    <section aria-labelledby="draft-details-h" className="space-y-3">
      <div>
        <h3 id="draft-details-h" className="text-sm font-semibold text-fg">
          Details in this document
        </h3>
        <p className="mt-0.5 text-xs text-fg-subtle">
          {toFill > 0
            ? `${toFill} ${toFill === 1 ? "detail is" : "details are"} still to fill in. `
            : ""}
          Parts you haven&apos;t edited by hand are rewritten to match.
        </p>
      </div>
      <div className="space-y-2.5">
        {rows.map((r) => {
          const open = isPlaceholderValue(fields[r.key]);
          return (
            <Field key={r.key} label={r.label} htmlFor={`df-${r.key}`}>
              <VoiceInput
                id={`df-${r.key}`}
                value={shown(r.key)}
                onValueChange={(v) => setVals((m) => ({ ...m, [r.key]: v }))}
                placeholder={open ? fields[r.key].replace(/^\s*\[|\]\s*$/g, "") : r.hint}
                contextHint="draft"
                languageHint={language}
                output="spoken"
                dictationMode="replace"
                maxLength={400}
                className={open && !vals[r.key] ? "border-warning/60" : undefined}
              />
            </Field>
          );
        })}
      </div>
      {count > 0 && (
        <div className="flex items-center justify-end gap-2">
          <Button variant="ghost" size="sm" onClick={() => setVals({})} disabled={busy}>
            Undo
          </Button>
          <Button
            variant="secondary"
            size="sm"
            loading={busy}
            onClick={async () => {
              setBusy(true);
              try {
                await onApply(changes);
              } finally {
                setBusy(false);
              }
            }}
          >
            Update the document
          </Button>
        </div>
      )}
    </section>
  );
}

/** Facts about the draft: name, language, court format, who made it and what was missing. */
export function DetailsPanel({
  draft,
  title,
  languages,
  canEdit,
  creatorName,
  fields,
  onTitle,
  onFormat,
  onFields,
  onOpen,
}: {
  draft: DraftFull;
  title: string;
  /** Current details of the working copy. */
  fields: Record<string, string>;
  languages: DocLanguageOption[] | undefined;
  canEdit: boolean;
  creatorName: string | null;
  onTitle: (t: string) => void;
  onFormat: (templateId: string | null) => void;
  onFields: (changes: Record<string, string>) => Promise<boolean>;
  onOpen: (draftId: string) => void;
}) {
  const [name, setName] = React.useState(title);
  React.useEffect(() => setName(title), [title]);
  const formats = useApi<TemplateSummary[]>(`/api/templates?doc_type=${encodeURIComponent(draft.doc_type)}`, { revalidateOnFocus: false });
  const lang = languages?.find((l) => l.code === draft.language);
  const gen = draft.generation || {};
  const missing = (gen.missing_details ?? []).filter(Boolean);
  const warnings = plainNotes((gen.warnings ?? []).filter((w) => w !== "body_in_english")).filter((w) => !(lang && !lang.fully_localised && w.startsWith("The standard wording")));

  return (
    <div className="space-y-5 px-4 py-4">
      <Field label="Name of this draft" htmlFor="draft-title">
        <Input
          id="draft-title"
          value={name}
          disabled={!canEdit}
          onChange={(e) => setName(e.target.value)}
          onBlur={() => {
            const t = name.trim();
            if (t && t !== title) onTitle(t);
            else setName(title);
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter") (e.target as HTMLInputElement).blur();
          }}
          maxLength={300}
        />
      </Field>

      <dl className="grid grid-cols-[110px_1fr] gap-x-3 gap-y-2.5 text-sm">
        <dt className="text-fg-subtle">Document</dt>
        <dd className="text-fg">{draft.doc_type_label}</dd>
        <dt className="text-fg-subtle">Written in</dt>
        <dd className="text-fg">{languageName(draft.language)}</dd>
        <dt className="text-fg-subtle">Status</dt>
        <dd>
          <Badge tone={draft.status === "finalized" ? "success" : "warning"} size="sm">
            {draft.status === "finalized" ? "Final" : "Draft"}
          </Badge>
        </dd>
        <dt className="text-fg-subtle">Drafted by</dt>
        <dd className="text-fg">{draft.created_by_name ?? creatorName ?? "A team member"}</dd>
        <dt className="text-fg-subtle">Started</dt>
        <dd className="text-fg">{formatDateTime(draft.created_at)}</dd>
        <dt className="text-fg-subtle">Last edited</dt>
        <dd className="text-fg">
          {draft.updated_by_name ? `${draft.updated_by_name} · ` : ""}
          {formatDateTime(draft.updated_at)}
        </dd>
        {draft.finalized_at && (
          <>
            <dt className="text-fg-subtle">Finalised</dt>
            <dd className="text-fg">
              {draft.finalized_by_name ? `${draft.finalized_by_name} · ` : ""}
              {formatDateTime(draft.finalized_at)}
            </dd>
          </>
        )}
      </dl>

      {lang && !lang.fully_localised && (
        <Notice tone="neutral">The standard wording in this document (verification, signature lines) is in English. Use Translate to convert it.</Notice>
      )}

      {canEdit && <DetailsForm fields={fields} language={draft.language} onApply={onFields} />}

      <div className="space-y-1.5">
        <Field label="Court format" hint="The page layout used for the preview and the exports.">
          <Select
            value={draft.template_id ?? NONE}
            onValueChange={(v) => onFormat(v === NONE ? null : v)}
            disabled={!canEdit}
            size="sm"
            aria-label="Court format"
            options={[
              { value: NONE, label: "Use no court format" },
              ...(formats.data ?? []).map((f) => ({
                value: f.id,
                label: f.name,
                description: f.is_sample ? "Sample" : f.source_format === "pdf" ? "From a PDF" : "From a Word file",
              })),
              ...(draft.template_id && !(formats.data ?? []).some((f) => f.id === draft.template_id)
                ? [{ value: draft.template_id, label: draft.template_name ?? "Court format" }]
                : []),
            ]}
          />
        </Field>
        {gen.template_source === "default" && draft.template_id && <p className="text-xs text-fg-subtle">This draft started in your firm&apos;s default format. Choose another above, or use no court format.</p>}
        <Link href="/templates" className="inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline">
          Manage court formats <ExternalLink className="size-3" />
        </Link>
      </div>

      {draft.translations.length > 1 && (
        <div>
          <p className="mb-1.5 flex items-center gap-1.5 text-sm font-medium text-fg">
            <Languages className="size-4 text-fg-subtle" /> Same document in other languages
          </p>
          <ul className="space-y-1">
            {draft.translations.map((t) => (
              <li key={t.id}>
                <button
                  type="button"
                  disabled={t.current}
                  onClick={() => onOpen(t.id)}
                  className="flex w-full items-center justify-between gap-2 rounded-lg border border-border px-2.5 py-1.5 text-left text-sm transition-colors enabled:hover:bg-surface-sunken disabled:bg-surface-muted"
                >
                  <span className="truncate">
                    {languageName(t.language)}
                    {t.is_original ? " (original)" : ""}
                  </span>
                  <span className="shrink-0 text-2xs text-fg-subtle">{t.current ? "Open now" : humanize(t.status === "finalized" ? "final" : "draft")}</span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}

      {(missing.length > 0 || warnings.length > 0) && (
        <div className="space-y-2">
          {missing.length > 0 && (
            <Notice tone="warning" title="Details the record didn't have">
              <ul className="mt-1 list-disc space-y-0.5 pl-4">
                {missing.map((m, i) => (
                  <li key={i}>{m}</li>
                ))}
              </ul>
            </Notice>
          )}
          {warnings.length > 0 && (
            <Notice tone="neutral" title="Worth knowing">
              <ul className="mt-1 list-disc space-y-0.5 pl-4">
                {warnings.map((m, i) => (
                  <li key={i}>{m}</li>
                ))}
              </ul>
            </Notice>
          )}
        </div>
      )}

      {gen.instructions ? (
        <div>
          <p className="mb-1 text-sm font-medium text-fg">Your instructions when it was drafted</p>
          <p className="whitespace-pre-wrap rounded-lg bg-surface-muted px-3 py-2 text-sm text-fg-muted">{gen.instructions}</p>
        </div>
      ) : null}
    </div>
  );
}
