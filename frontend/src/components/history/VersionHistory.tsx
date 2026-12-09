"use client";

import * as React from "react";
import { History, Mic, PenLine, RotateCcw, Sparkles, Wand2 } from "lucide-react";
import { apiFetch, errorMessage } from "@/lib/api";
import { caseApi, invalidate, useApi } from "@/lib/data";
import { cn, formatDate, formatDateTime, formatRelative, humanize } from "@/lib/utils";
import {
  Avatar,
  Badge,
  Button,
  EmptyState,
  Notice,
  Sheet,
  SheetBody,
  SheetContent,
  SheetFooter,
  SheetHeader,
  SkeletonText,
  Tooltip,
  toast,
  useConfirm,
} from "@/components/ui";
import { DiffText } from "@/components/editor/DiffText";

export interface VersionItem {
  id: string;
  version: number;
  entity_type: string;
  entity_id: string;
  action: string;
  source: string;
  actor_id?: string | null;
  actor_name?: string | null;
  actor_role?: string | null;
  data: Record<string, unknown>;
  changed_fields: string[];
  note?: string | null;
  created_at: string;
  summary?: string | null;
  /** Optional plain labels / internal fields from the server (newer backends). */
  field_labels?: Record<string, string> | null;
  hidden_fields?: string[] | null;
}

interface HistoryResponse {
  versions?: VersionItem[];
  items?: VersionItem[];
  total?: number;
}

export const SOURCE_META: Record<string, { label: string; icon: React.ReactNode }> = {
  manual: { label: "Typed", icon: <PenLine /> },
  voice: { label: "Dictated", icon: <Mic /> },
  ai: { label: "Suggested by CaseSaathi", icon: <Sparkles /> },
  selection_edit: { label: "Edited with a suggestion", icon: <Wand2 /> },
  restore: { label: "Restored", icon: <RotateCcw /> },
  system: { label: "Automatic", icon: <History /> },
  import: { label: "Imported", icon: <History /> },
};

const ACTION_LABELS: Record<string, string> = {
  created: "Created",
  edited: "Edited",
  verified: "Verified",
  rejected: "Rejected",
  approved: "Approved",
  released: "Released",
  acknowledged: "Acknowledged",
  finalized: "Finalised",
  status_changed: "Status changed",
  regenerated: "Regenerated",
  translated: "Translated",
  restored: "Restored",
  deleted: "Deleted",
};

const ACTION_TONES: Record<string, "neutral" | "success" | "danger" | "info" | "primary" | "warning" | "violet"> = {
  verified: "success",
  approved: "success",
  finalized: "success",
  released: "info",
  acknowledged: "info",
  rejected: "danger",
  deleted: "danger",
  restored: "warning",
  regenerated: "violet",
  translated: "violet",
};

/** The field that holds the main text of each record type (compared word by word). */
const TEXT_FIELDS = ["statement", "content", "senior_instructions", "narrative_summary", "summary", "text", "edited_text", "title"];

const FIELD_LABELS: Record<string, string> = {
  statement: "Statement",
  verification_status: "Status",
  category: "Category",
  confidence: "Confidence",
  content: "Text",
  senior_instructions: "Instructions",
  title: "Title",
  due_date: "Due date",
  priority: "Priority",
  status: "Status",
  assigned_to: "Assigned to",
  language: "Language",
  narrative_summary: "Summary",
  description: "Details",
  case_number: "Case number",
  court: "Court",
  case_type: "Case type",
  judge: "Judge",
  next_hearing_date: "Next date",
  doc_type: "Document type",
  summary: "Summary",
  summary_status: "Summary status",
  speaker: "Speaker",
  original_text: "Words as spoken",
  translated_text: "English rendering",
  edited_text: "Corrected text",
  source_basis: "Basis",
  hearing_date: "Hearing date",
  purpose: "Purpose",
  outcome: "Outcome",
  orders_passed: "Orders passed",
  client_name: "Client",
  client_phone: "Client mobile",
  client_email: "Client email",
  name: "Name",
};

/** Structural or internal fields that mean nothing to an advocate. Never listed as changes. */
const HIDDEN_FIELDS = new Set([
  "ir",
  "template_id",
  "open_placeholders",
  "missing_placeholders",
  "source_segment_id",
  "needs_verification",
  "ai_confirmed",
  "source",
  "start_time",
  "end_time",
  "rendered_path",
  "file_path",
  "storage_path",
  "embedding",
  "id",
  "version",
  "created_at",
  "updated_at",
]);

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function isHiddenField(f: string, v?: VersionItem | null) {
  if (HIDDEN_FIELDS.has(f) || f.endsWith("_id") || f.endsWith("_ids")) return true;
  return Boolean(v?.hidden_fields?.includes(f));
}

function fieldLabel(f: string, v?: VersionItem | null) {
  return v?.field_labels?.[f] ?? FIELD_LABELS[f] ?? humanize(f);
}

function mainTextField(data: Record<string, unknown>) {
  return TEXT_FIELDS.find((f) => typeof data?.[f] === "string");
}

function displayValue(v: unknown): string {
  if (v === null || v === undefined || v === "") return "—";
  if (typeof v === "boolean") return v ? "Yes" : "No";
  if (typeof v === "number") return String(v);
  if (typeof v === "string") {
    if (UUID_RE.test(v)) return "Changed";
    if (/^\d{4}-\d{2}-\d{2}(T[\d:.]+(Z|[+-]\d{2}:?\d{2})?)?$/.test(v)) return v.length > 10 ? formatDateTime(v) : formatDate(v);
    return /^[a-z_]+$/.test(v) ? humanize(v) : v;
  }
  if (Array.isArray(v)) return v.length ? v.map(displayValue).join(", ") : "—";
  return "Updated";
}

/** "edited the text, ir and open placeholders" -> "edited the text and open placeholders" (internal parts mean nothing to a reader). */
function withoutInternalParts(sentence: string): string {
  const m = sentence.match(/^(.*?\bedited )(.+)$/i);
  if (!m) return sentence;
  const hidden = new Set(["ir", "ir json", "ir_json", "blocks", "meta", "metadata", "payload", "schema"]);
  const parts = m[2].split(/,\s*|\s+and\s+/).map((p) => p.trim()).filter(Boolean);
  const kept = parts.filter((p) => !hidden.has(p.toLowerCase()));
  if (kept.length === parts.length) return sentence;
  const list = kept.length <= 1 ? (kept[0] ?? "this") : `${kept.slice(0, -1).join(", ")} and ${kept[kept.length - 1]}`;
  return `${m[1]}${list}`;
}

export function versionSummary(v: VersionItem) {
  if (v.summary) return withoutInternalParts(v.summary);
  const who = v.actor_name || "CaseSaathi";
  const action = (ACTION_LABELS[v.action] || humanize(v.action)).toLowerCase();
  return `${who} ${action === "created" ? "created this" : action}`;
}

/* -------------------------------------------------------------------------- */

export function VersionHistorySheet({
  open,
  onOpenChange,
  caseId,
  entityType,
  entityId,
  title = "Version history",
  subtitle,
  canRestore = true,
  onRestored,
  lang,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  caseId: string;
  entityType: string;
  entityId: string;
  title?: string;
  subtitle?: React.ReactNode;
  canRestore?: boolean;
  onRestored?: () => void;
  lang?: string;
}) {
  const path = open ? caseApi(caseId).history(entityType, entityId) : null;
  const { data, error, isLoading, mutate } = useApi<HistoryResponse | VersionItem[]>(path);
  const versions: VersionItem[] = React.useMemo(() => {
    const list = Array.isArray(data) ? data : data?.versions ?? data?.items ?? [];
    return [...list].sort((a, b) => b.version - a.version);
  }, [data]);
  const [selected, setSelected] = React.useState<number | null>(null);
  const [restoring, setRestoring] = React.useState(false);
  const confirm = useConfirm();

  React.useEffect(() => {
    if (open) setSelected(null);
  }, [open, entityId]);

  const current = versions[0];
  const sel = versions.find((v) => v.version === selected) ?? current;
  const prev = sel ? versions.find((v) => v.version < sel.version) : undefined;
  const textField = sel ? mainTextField(sel.data) : undefined;

  const restore = async (v: VersionItem) => {
    const ok = await confirm({
      title: `Restore version ${v.version}?`,
      description:
        "The current wording is kept in history, so you can always come back to it. Restored facts need to be verified again.",
      confirmLabel: "Restore",
    });
    if (!ok) return;
    setRestoring(true);
    try {
      await apiFetch(`/api/cases/${caseId}/history/${entityType}/${entityId}/restore`, {
        method: "POST",
        body: JSON.stringify({ version: v.version }),
      });
      toast.success(`Restored version ${v.version}`);
      await mutate();
      invalidate(`/api/cases/${caseId}`);
      setSelected(null);
      onRestored?.();
    } catch (err) {
      toast.error("Couldn't restore", { description: errorMessage(err) });
    } finally {
      setRestoring(false);
    }
  };

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent size="lg">
        <SheetHeader title={title} description={subtitle ?? "Every change, who made it, and how."} icon={<History />} />
        <SheetBody className="p-0">
          {isLoading && !data ? (
            <div className="p-6">
              <SkeletonText lines={6} />
            </div>
          ) : error && error.status !== 404 ? (
            <div className="p-6">
              <Notice tone="danger" title="Couldn't load history">
                {error.message}
              </Notice>
            </div>
          ) : versions.length === 0 ? (
            <EmptyState
              icon={<History />}
              title="No changes yet"
              description="Edits, verifications and restores will appear here with who made them and when."
              className="py-16"
            />
          ) : (
            <div className="grid min-h-full md:grid-cols-[260px_1fr]">
              {/* Timeline */}
              <ol className="border-b border-border md:border-b-0 md:border-r" aria-label="Versions">
                {versions.map((v, i) => {
                  const src = SOURCE_META[v.source] ?? SOURCE_META.system;
                  const active = sel?.version === v.version;
                  return (
                    <li key={v.id}>
                      <button
                        type="button"
                        onClick={() => setSelected(v.version)}
                        className={cn(
                          "relative flex w-full gap-3 px-4 py-3 text-left transition-colors",
                          active ? "bg-primary-soft/70" : "hover:bg-surface-muted",
                        )}
                        aria-current={active ? "true" : undefined}
                      >
                        {active && <span className="absolute inset-y-0 left-0 w-0.5 bg-primary" aria-hidden />}
                        <Avatar name={v.actor_name || "CaseSaathi"} size="sm" className="mt-0.5" />
                        <span className="min-w-0 flex-1">
                          <span className="flex items-center gap-1.5">
                            <span className="text-sm font-medium text-fg">v{v.version}</span>
                            <Badge size="sm" tone={ACTION_TONES[v.action] ?? "neutral"}>
                              {ACTION_LABELS[v.action] ?? humanize(v.action)}
                            </Badge>
                            {i === 0 && (
                              <Badge size="sm" tone="primary">
                                Current
                              </Badge>
                            )}
                          </span>
                          <span className="mt-0.5 block truncate text-xs text-fg-muted">{v.actor_name || "CaseSaathi"}</span>
                          <span className="mt-0.5 flex items-center gap-1 text-2xs text-fg-subtle [&_svg]:size-3">
                            {src.icon}
                            {src.label} ·{" "}
                            <Tooltip content={formatDateTime(v.created_at)}>
                              <time dateTime={v.created_at}>{formatRelative(v.created_at)}</time>
                            </Tooltip>
                          </span>
                        </span>
                      </button>
                    </li>
                  );
                })}
              </ol>

              {/* Detail */}
              {sel && (
                <div className="min-w-0 space-y-5 p-5">
                  <div>
                    <p className="text-sm font-medium text-fg">{versionSummary(sel)}</p>
                    <p className="mt-0.5 text-xs text-fg-subtle">
                      {formatDateTime(sel.created_at)} · {(SOURCE_META[sel.source] ?? SOURCE_META.system).label}
                    </p>
                    {sel.note && (
                      <p className="mt-2 rounded-md border border-border bg-surface-muted px-3 py-2 text-sm text-fg-muted">
                        <span className="text-fg-subtle">{sel.action === "rejected" ? "Reason: " : sel.source === "selection_edit" ? "Instruction: " : "Note: "}</span>
                        {sel.note}
                      </p>
                    )}
                  </div>

                  {textField && (
                    <section>
                      <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-fg-subtle">
                        {prev ? `Changes from v${prev.version}` : fieldLabel(textField, sel)}
                      </h3>
                      {prev && typeof prev.data[textField] === "string" ? (
                        <DiffText before={String(prev.data[textField])} after={String(sel.data[textField] ?? "")} mode="side" lang={lang} />
                      ) : (
                        <p lang={lang} className="whitespace-pre-wrap rounded-lg border border-border bg-surface p-3 text-sm leading-6">
                          {String(sel.data[textField] ?? "")}
                        </p>
                      )}
                    </section>
                  )}

                  {prev && (
                    <section>
                      <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-fg-subtle">Other changes</h3>
                      {(() => {
                        const fields = (sel.changed_fields?.length ? sel.changed_fields : Object.keys(sel.data)).filter(
                          (f) =>
                            f !== textField && !isHiddenField(f, sel) && JSON.stringify(sel.data[f]) !== JSON.stringify(prev.data[f]),
                        );
                        if (!fields.length) return <p className="text-sm text-fg-subtle">No other fields changed.</p>;
                        return (
                          <dl className="divide-y divide-border rounded-lg border border-border">
                            {fields.map((f) => (
                              <div key={f} className="grid grid-cols-[140px_1fr] gap-3 px-3 py-2 text-sm">
                                <dt className="text-fg-subtle">{fieldLabel(f, sel)}</dt>
                                <dd className="min-w-0">
                                  <span className="text-fg-subtle line-through">{displayValue(prev.data[f])}</span>
                                  <span className="mx-1.5 text-fg-faint">→</span>
                                  <span className="font-medium text-fg">{displayValue(sel.data[f])}</span>
                                </dd>
                              </div>
                            ))}
                          </dl>
                        );
                      })()}
                    </section>
                  )}
                </div>
              )}
            </div>
          )}
        </SheetBody>
        {sel && current && sel.version !== current.version && canRestore && (
          <SheetFooter>
            <p className="mr-auto text-xs text-fg-subtle">Viewing v{sel.version}. The current version is v{current.version}.</p>
            <Button variant="ghost" onClick={() => setSelected(null)}>
              Back to current
            </Button>
            <Button variant="primary" onClick={() => void restore(sel)} loading={restoring}>
              <RotateCcw /> Restore v{sel.version}
            </Button>
          </SheetFooter>
        )}
      </SheetContent>
    </Sheet>
  );
}

/* -------------------------------------------------------------------------- */

/** "History" button that opens the sheet. Shows the version count when known. */
export function HistoryButton({
  caseId,
  entityType,
  entityId,
  count,
  label = "History",
  size = "sm",
  iconOnly,
  ...sheetProps
}: {
  caseId: string;
  entityType: string;
  entityId: string;
  count?: number | null;
  label?: string;
  size?: "xs" | "sm";
  iconOnly?: boolean;
  title?: string;
  subtitle?: React.ReactNode;
  canRestore?: boolean;
  onRestored?: () => void;
  lang?: string;
}) {
  const [open, setOpen] = React.useState(false);
  const btn = (
    <Button
      variant="ghost"
      size={iconOnly ? (size === "xs" ? "icon-xs" : "icon-sm") : size}
      onClick={() => setOpen(true)}
      aria-label={`${label}${count ? ` (${count} versions)` : ""}`}
    >
      <History />
      {!iconOnly && <span>{label}</span>}
      {!iconOnly && !!count && count > 1 && <span className="tnum rounded bg-surface-sunken px-1 text-2xs text-fg-muted">{count}</span>}
    </Button>
  );
  return (
    <>
      {iconOnly ? <Tooltip content={count && count > 1 ? `${label} · ${count} versions` : label}>{btn}</Tooltip> : btn}
      <VersionHistorySheet open={open} onOpenChange={setOpen} caseId={caseId} entityType={entityType} entityId={entityId} {...sheetProps} />
    </>
  );
}

/** One-line provenance: "Edited by Adv. Rahul Verma · dictated · 2h ago". */
export function ChangedByLine({
  name,
  at,
  source,
  verb = "Edited",
  className,
}: {
  name?: string | null;
  at?: string | null;
  source?: string | null;
  verb?: string;
  className?: string;
}) {
  if (!name && !at) return null;
  const src = source ? SOURCE_META[source]?.label : null;
  return (
    <p className={cn("text-2xs text-fg-subtle", className)}>
      {verb}
      {name ? ` by ${name}` : ""}
      {src && src !== "Typed" ? ` · ${src.toLowerCase()}` : ""}
      {at ? (
        <>
          {" · "}
          <Tooltip content={formatDateTime(at)}>
            <time dateTime={at}>{formatRelative(at)}</time>
          </Tooltip>
        </>
      ) : null}
    </p>
  );
}
