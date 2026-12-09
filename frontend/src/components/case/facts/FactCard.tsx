"use client";

import * as React from "react";
import { AlertTriangle, Check, ChevronRight, Info, MoreHorizontal, Pencil, RotateCcw, X } from "lucide-react";
import { cn } from "@/lib/utils";
import {
  Badge,
  Button,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  Select,
  Tooltip,
  useConfirm,
} from "@/components/ui";
import { SmartEditor } from "@/components/editor";
import { ChangedByLine, HistoryButton } from "@/components/history/VersionHistory";
import { SupportBadge } from "@/components/common/AiLabel";
import { SourceBasisBadge, useEditSource, type ChangeSourceKind } from "./common";
import { FACT_CATEGORY_OPTIONS } from "./AddFactSheet";
import { SourceChip, SourcePassage } from "./SourceChip";
import { STATUS_LABEL, changeLine } from "./factUtils";
import type { FactRow } from "./types";

export interface FactEditInput {
  text: string;
  category: string;
  verify: boolean;
  source: ChangeSourceKind;
  note?: string;
}

export interface FactCardProps {
  fact: FactRow;
  caseId: string;
  /** What to display: the translation when reading in another language, otherwise the statement itself. */
  shownText: string;
  langTag?: string;
  canVerify: boolean;
  canEdit: boolean;
  canRestore: boolean;
  busy: boolean;
  highlighted: boolean;
  editing: boolean;
  onVerify: (f: FactRow) => void;
  onReject: (f: FactRow) => void;
  onReopen: (f: FactRow) => void;
  onStartEdit: (f: FactRow) => void;
  onCancelEdit: () => void;
  onSave: (f: FactRow, input: FactEditInput) => Promise<boolean>;
  onRestored: () => void;
}

const STATUS_TONE = { unverified: "warning", verified: "success", rejected: "danger" } as const;

export function FactCard(props: FactCardProps) {
  const { fact, caseId, shownText, langTag, canVerify, canEdit, canRestore, busy, highlighted, editing } = props;
  const status = fact.verification_status;
  const quote = fact.source_quote;
  const [sourceOpen, setSourceOpen] = React.useState(status === "unverified");
  const line = changeLine(fact);

  return (
    <li
      id={`fact-${fact.id}`}
      aria-busy={busy || undefined}
      className={cn(
        "scroll-mt-24 px-5 py-4 transition-colors duration-500",
        highlighted && "bg-primary-soft ring-2 ring-inset ring-primary/40",
        busy && "opacity-70",
      )}
    >
      <div className="flex flex-col-reverse items-start gap-2 sm:flex-row sm:justify-between sm:gap-3">
        <div className="min-w-0 w-full flex-1">
          {editing ? (
            <FactEditor fact={fact} caseId={caseId} canVerify={canVerify} onCancel={props.onCancelEdit} onSave={props.onSave} />
          ) : (
            <>
              <p
                lang={langTag}
                className={cn(
                  "text-base leading-relaxed",
                  status === "rejected" ? "text-fg-subtle" : "text-fg",
                  status === "rejected" && "decoration-fg-faint/60",
                )}
              >
                {shownText}
              </p>
              <div className="mt-2 flex flex-wrap items-center gap-1.5">
                {status === "unverified" && <SourceBasisBadge basis={fact.source_basis} />}
                {status === "unverified" && fact.needs_verification && (
                  <Tooltip content="A name, date or amount was mentioned. Compare it with the source before you verify.">
                    <span className="inline-flex">
                      <Badge tone="warning" size="sm">
                        <AlertTriangle /> Check names, dates and amounts
                      </Badge>
                    </span>
                  </Tooltip>
                )}
                {fact.is_edited && (
                  <Tooltip content={fact.original_statement ? `Originally: ${fact.original_statement}` : "The wording was changed after it was extracted."}>
                    <span className="inline-flex">
                      <Badge tone="neutral" size="sm">
                        <Pencil /> Edited
                      </Badge>
                    </span>
                  </Tooltip>
                )}
                {status === "unverified" && fact.source_basis !== "missing_needs_confirmation" && <SupportBadge level={fact.confidence} />}
              </div>
              {status === "rejected" && fact.rejection_reason && (
                <p className="mt-2 text-sm text-fg-muted">
                  <span className="font-medium text-danger">Reason:</span> {fact.rejection_reason}
                </p>
              )}
            </>
          )}
        </div>
        <Badge tone={STATUS_TONE[status] ?? "neutral"} size="sm" dot className="shrink-0 sm:mt-1">
          {STATUS_LABEL[status] ?? status}
        </Badge>
      </div>

      {/* Source */}
      <div className="mt-3">
        {quote ? (
          <>
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1.5">
              <button
                type="button"
                onClick={() => setSourceOpen((v) => !v)}
                aria-expanded={sourceOpen}
                className="inline-flex h-6 items-center gap-1 rounded-md pr-1.5 text-xs font-medium text-fg-muted transition-colors hover:text-fg"
              >
                <ChevronRight className={cn("size-3.5 transition-transform", sourceOpen && "rotate-90")} aria-hidden />
                {sourceOpen ? "Hide source" : "Show source"}
              </button>
              <SourceChip consultationId={fact.consultation_id ?? quote.consultation_id} segmentId={fact.source_segment_id} startTime={quote.start_time} quote={quote} />
            </div>
            {sourceOpen && (
              <div className="mt-2 rounded-lg border border-border border-l-2 border-l-border-strong bg-surface-muted/70 px-3.5 py-3">
                <SourcePassage quote={quote} compact />
              </div>
            )}
          </>
        ) : (
          <p className="flex items-center gap-1.5 text-xs text-fg-subtle">
            <Info className="size-3.5 shrink-0" aria-hidden />
            {fact.source_basis === "missing_needs_confirmation" || fact.provenance === "missing"
              ? "No transcript line is linked to this fact. Confirm it with the client before relying on it."
              : "No source passage available."}
          </p>
        )}
      </div>

      {/* Footer: provenance + actions */}
      {!editing && (
        <div className="mt-3 flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
          <ChangedByLine name={line.name} at={line.at} source={line.source} verb={line.verb} />
          <div className="ml-auto flex flex-wrap items-center justify-end gap-1.5">
            <HistoryButton
              caseId={caseId}
              entityType="fact"
              entityId={fact.id}
              count={fact.version_count}
              iconOnly
              size="xs"
              title="Fact history"
              subtitle={fact.statement}
              canRestore={canRestore}
              onRestored={props.onRestored}
            />
            <FactActions {...props} status={status} canVerify={canVerify} canEdit={canEdit} />
          </div>
        </div>
      )}
    </li>
  );
}

/* -------------------------------------------------------------------------- */

function FactActions({
  fact,
  status,
  canVerify,
  canEdit,
  busy,
  onVerify,
  onReject,
  onReopen,
  onStartEdit,
}: FactCardProps & { status: FactRow["verification_status"] }) {
  const showEdit = canEdit && status !== "rejected";

  return (
    <>
      {canVerify && status === "rejected" && (
        <Button size="xs" variant="secondary" disabled={busy} onClick={() => onReopen(fact)}>
          <RotateCcw /> Reopen
        </Button>
      )}
      {canVerify && status === "unverified" && (
        <>
          <Button size="xs" variant="ghost" disabled={busy} onClick={() => onReject(fact)} aria-label="Reject this fact">
            <X /> Reject
          </Button>
          {showEdit && (
            <Button size="xs" variant="secondary" disabled={busy} onClick={() => onStartEdit(fact)} aria-label="Edit this fact">
              <Pencil /> Edit
            </Button>
          )}
          <Button size="xs" variant="soft" disabled={busy} onClick={() => onVerify(fact)} aria-label="Verify this fact">
            <Check /> Verify
          </Button>
        </>
      )}
      {!canVerify && showEdit && (
        <Button size="xs" variant="secondary" disabled={busy} onClick={() => onStartEdit(fact)} aria-label="Edit this fact">
          <Pencil /> Edit
        </Button>
      )}
      {canVerify && status === "verified" && (
        <>
          <Button size="xs" variant="secondary" disabled={busy} onClick={() => onStartEdit(fact)} aria-label="Edit this fact">
            <Pencil /> Edit
          </Button>
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button size="icon-xs" variant="ghost" aria-label="More actions" disabled={busy}>
                <MoreHorizontal />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-52">
              <DropdownMenuItem onSelect={() => onReopen(fact)}>
                <RotateCcw /> Send back for checking
              </DropdownMenuItem>
              <DropdownMenuSeparator />
              <DropdownMenuItem tone="danger" onSelect={() => onReject(fact)}>
                <X /> Reject
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </>
      )}
    </>
  );
}

/* -------------------------------------------------------------------------- */

function FactEditor({
  fact,
  caseId,
  canVerify,
  onCancel,
  onSave,
}: {
  fact: FactRow;
  caseId: string;
  canVerify: boolean;
  onCancel: () => void;
  onSave: (f: FactRow, input: FactEditInput) => Promise<boolean>;
}) {
  const confirm = useConfirm();
  const edit = useEditSource();
  const [text, setText] = React.useState(fact.statement);
  const [category, setCategory] = React.useState<string>(fact.category);
  const [saving, setSaving] = React.useState<"verify" | "save" | null>(null);

  const trimmed = text.trim();
  const dirty = trimmed !== fact.statement.trim() || category !== fact.category;
  const status = fact.verification_status;

  const run = async (verify: boolean) => {
    if (!trimmed) return;
    const tracked = edit.get();
    setSaving(verify ? "verify" : "save");
    const ok = await onSave(fact, {
      text: trimmed,
      category,
      verify,
      source: tracked.source,
      note: tracked.source === "selection_edit" ? tracked.note : undefined,
    });
    if (!ok) setSaving(null);
  };

  const cancel = async () => {
    if (dirty) {
      const ok = await confirm({
        title: "Discard your changes?",
        description: "The wording you edited has not been saved.",
        confirmLabel: "Discard",
        tone: "danger",
      });
      if (!ok) return;
    }
    onCancel();
  };

  return (
    <div
      className="space-y-3"
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          e.stopPropagation();
        }
        if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
          e.preventDefault();
          void run(canVerify && status !== "verified");
        }
      }}
    >
      <SmartEditor
        value={text}
        onChange={setText}
        caseId={caseId}
        surface="fact"
        language="en"
        minHeight={84}
        autoFocus
        onEditSource={edit.track}
        aria-label="Fact wording"
      />
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Select
          size="sm"
          value={category}
          onValueChange={setCategory}
          options={FACT_CATEGORY_OPTIONS}
          aria-label="Type of fact"
          className="w-[170px]"
        />
        <div className="flex flex-wrap items-center gap-1.5">
          <Button size="sm" variant="ghost" onClick={() => void cancel()} disabled={!!saving}>
            Cancel
          </Button>
          {canVerify ? (
            status === "verified" ? (
              <Button size="sm" variant="primary" loading={saving === "verify"} disabled={!dirty || !trimmed || !!saving} onClick={() => void run(true)}>
                Save changes
              </Button>
            ) : (
              <>
                <Button size="sm" variant="secondary" loading={saving === "save"} disabled={!dirty || !trimmed || !!saving} onClick={() => void run(false)}>
                  Save
                </Button>
                <Button size="sm" variant="primary" loading={saving === "verify"} disabled={!trimmed || !!saving} onClick={() => void run(true)}>
                  <Check /> Save and verify
                </Button>
              </>
            )
          ) : (
            <Button size="sm" variant="primary" loading={saving === "save"} disabled={!dirty || !trimmed || !!saving} onClick={() => void run(false)}>
              Save suggestion
            </Button>
          )}
        </div>
      </div>
      {!canVerify && <p className="text-2xs text-fg-subtle">Your change is saved as a suggestion. An advocate verifies it before it is used.</p>}
    </div>
  );
}
