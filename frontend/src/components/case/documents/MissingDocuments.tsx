"use client";

import * as React from "react";
import { Check, ChevronDown, CircleCheck, CircleSlash, FileText, FileUp, Link2, MinusCircle, RotateCcw, Square } from "lucide-react";
import { apiFetch, errorMessage } from "@/lib/api";
import type { CollectedDocument, DocumentItem } from "@/lib/types";
import { cn, formatDate, pluralize } from "@/lib/utils";
import {
  Button,
  Dialog,
  DialogBody,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  Select,
  toast,
  useConfirm,
} from "@/components/ui";

export type Resolution = "received" | "not_needed";

export function resolveMissingDocument(caseId: string, item: string, resolution: Resolution, documentId?: string | null) {
  return apiFetch(`/api/cases/${caseId}/missing-documents/resolve`, {
    method: "POST",
    body: JSON.stringify({ item, resolution, document_id: documentId ?? null }),
  });
}

export function reopenMissingDocument(caseId: string, item: string) {
  return apiFetch(`/api/cases/${caseId}/missing-documents/reopen`, { method: "POST", body: JSON.stringify({ item }) });
}

/**
 * What the case file still needs, as a checklist. The list comes from the consultations. Each document can be
 * ticked off as received (uploaded now, linked to a file already in the case, or received on paper) or as not
 * needed; ticked-off documents stay visible under "Collected" and can be put back. Every change is kept in the
 * case history.
 */
export function MissingDocuments({
  caseId,
  items,
  collected,
  documents,
  readOnly,
  onUploadFor,
  onOpenDocument,
  onChanged,
}: {
  caseId: string;
  items: string[];
  collected: CollectedDocument[];
  documents: DocumentItem[];
  readOnly?: boolean;
  /** Pick a file for this item; the caller uploads it and then calls `markReceived` with the new file. */
  onUploadFor: (item: string) => void;
  onOpenDocument: (documentId: string) => void;
  onChanged: () => void | Promise<unknown>;
}) {
  const confirm = useConfirm();
  const [expanded, setExpanded] = React.useState(false);
  const [showCollected, setShowCollected] = React.useState(false);
  const [busy, setBusy] = React.useState<string | null>(null);
  const [linking, setLinking] = React.useState<string | null>(null);
  const limit = 3;
  const shown = expanded ? items : items.slice(0, limit);
  const docIds = React.useMemo(() => new Set(documents.map((d) => d.id)), [documents]);
  React.useEffect(() => {
    if (!collected.length) setShowCollected(false);
  }, [collected.length]);

  const reopen = React.useCallback(
    async (item: string, quiet = false) => {
      setBusy(item);
      try {
        await reopenMissingDocument(caseId, item);
        await onChanged();
        if (!quiet) toast.success("Back on the list to collect", { description: item });
      } catch (err) {
        toast.error("Couldn't put it back on the list", { description: errorMessage(err) });
      } finally {
        setBusy(null);
      }
    },
    [caseId, onChanged],
  );

  const resolve = React.useCallback(
    async (item: string, resolution: Resolution, documentId?: string | null, documentName?: string | null) => {
      setBusy(item);
      try {
        await resolveMissingDocument(caseId, item, resolution, documentId);
        await onChanged();
        toast.success(resolution === "received" ? "Marked as received" : "Marked as not needed", {
          description: documentName ? `${item} · ${documentName}` : item,
          action: { label: "Undo", onClick: () => void reopen(item, true) },
        });
      } catch (err) {
        toast.error("Couldn't update the list", { description: errorMessage(err) });
      } finally {
        setBusy(null);
      }
    },
    [caseId, onChanged, reopen],
  );

  const notNeeded = async (item: string) => {
    const ok = await confirm({
      title: "Mark as not needed?",
      description: `“${item}” comes off the list to collect. You can put it back later; the change is kept in the case history.`,
      confirmLabel: "Not needed",
    });
    if (ok) await resolve(item, "not_needed");
  };

  if (!items.length && !collected.length) return null;
  const allDone = items.length === 0;

  return (
    <section
      aria-labelledby="missing-docs"
      className={cn("rounded-xl border px-4 py-3.5", allDone ? "border-border bg-surface" : "border-warning-border bg-warning-soft/60")}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <h3 id="missing-docs" className="flex items-center gap-1.5 text-sm font-semibold text-fg">
            {allDone ? (
              <>
                <CircleCheck className="size-4 text-success" aria-hidden />
                Every document raised so far is collected
              </>
            ) : (
              <>Still to collect · {pluralize(items.length, "document")}</>
            )}
          </h3>
          <p className="text-xs text-fg-muted">
            {allDone
              ? "Raised in consultations and ticked off by the team."
              : readOnly
                ? "Raised in consultations."
                : "Raised in consultations. Tick each one off as it arrives."}
          </p>
        </div>
      </div>

      {items.length > 0 && (
        <ul className="mt-3 divide-y divide-warning-border/60">
          {shown.map((m) => (
            <li key={m} className="flex flex-wrap items-center gap-x-3 gap-y-1.5 py-2 first:pt-0 last:pb-0">
              <span className="flex min-w-0 flex-1 items-start gap-2 text-sm text-fg">
                <Square className="mt-1 size-3.5 shrink-0 text-warning/70" aria-hidden />
                <span className="min-w-0 break-words">{m}</span>
              </span>
              {!readOnly && (
                <DropdownMenu>
                  <DropdownMenuTrigger asChild>
                    <Button variant="secondary" size="xs" loading={busy === m} disabled={!!busy} aria-label={`Update “${m}”`}>
                      <Check />
                      Mark
                      <ChevronDown />
                    </Button>
                  </DropdownMenuTrigger>
                  <DropdownMenuContent className="w-60">
                    <DropdownMenuItem onSelect={() => onUploadFor(m)}>
                      <FileUp />
                      Upload it now…
                    </DropdownMenuItem>
                    <DropdownMenuItem disabled={!documents.length} onSelect={() => setLinking(m)}>
                      <Link2 />
                      It&apos;s already uploaded…
                    </DropdownMenuItem>
                    <DropdownMenuItem onSelect={() => void resolve(m, "received")}>
                      <Check />
                      Received on paper
                    </DropdownMenuItem>
                    <DropdownMenuSeparator />
                    <DropdownMenuItem onSelect={() => void notNeeded(m)}>
                      <MinusCircle />
                      Not needed
                    </DropdownMenuItem>
                  </DropdownMenuContent>
                </DropdownMenu>
              )}
            </li>
          ))}
        </ul>
      )}

      <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1">
        {items.length > limit && (
          <button
            type="button"
            onClick={() => setExpanded((v) => !v)}
            className="inline-flex items-center gap-1 rounded text-xs font-medium text-fg-muted hover:text-fg focus-visible:shadow-focus focus-visible:outline-none"
            aria-expanded={expanded}
          >
            {expanded ? "Show fewer" : `Show all ${items.length}`}
            <ChevronDown className={cn("size-3.5 transition-transform", expanded && "rotate-180")} />
          </button>
        )}
        {collected.length > 0 && (
          <button
            type="button"
            onClick={() => setShowCollected((v) => !v)}
            className="inline-flex items-center gap-1 rounded text-xs font-medium text-fg-muted hover:text-fg focus-visible:shadow-focus focus-visible:outline-none"
            aria-expanded={showCollected}
          >
            Collected · {collected.length}
            <ChevronDown className={cn("size-3.5 transition-transform", showCollected && "rotate-180")} />
          </button>
        )}
      </div>

      {showCollected && collected.length > 0 && (
        <ul className="mt-2 space-y-1.5 border-t border-border/70 pt-2.5">
          {[...collected].reverse().map((c, i) => {
            const received = c.status === "received";
            const fileOk = !!c.document_id && docIds.has(c.document_id);
            return (
              <li key={`${c.item}-${i}`} className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
                <span className="flex min-w-0 flex-1 items-start gap-2">
                  {received ? (
                    <CircleCheck className="mt-0.5 size-4 shrink-0 text-success" aria-hidden />
                  ) : (
                    <CircleSlash className="mt-0.5 size-4 shrink-0 text-fg-faint" aria-hidden />
                  )}
                  <span className="min-w-0">
                    <span className="break-words text-fg-muted">{c.item}</span>
                    <span className="block text-xs text-fg-subtle">
                      {received ? (c.document_id ? "Received" : "Received on paper") : "Not needed"}
                      {c.by_name ? ` · ${c.by_name}` : ""}
                      {c.at ? ` · ${formatDate(c.at)}` : ""}
                    </span>
                  </span>
                </span>
                {fileOk && (
                  <Button
                    variant="ghost"
                    size="xs"
                    onClick={() => onOpenDocument(c.document_id as string)}
                    title={c.document_name ?? undefined}
                  >
                    <FileText />
                    <span className="max-w-[180px] truncate">{c.document_name || "Open file"}</span>
                  </Button>
                )}
                {!readOnly && (
                  <Button variant="ghost" size="xs" loading={busy === c.item} disabled={!!busy} onClick={() => void reopen(c.item)}>
                    <RotateCcw />
                    Put back
                  </Button>
                )}
              </li>
            );
          })}
        </ul>
      )}

      <LinkFileDialog
        item={linking}
        documents={documents}
        onClose={() => setLinking(null)}
        onPick={(doc) => {
          const item = linking;
          setLinking(null);
          if (item) void resolve(item, "received", doc.id, doc.filename);
        }}
      />
    </section>
  );
}

function LinkFileDialog({
  item,
  documents,
  onClose,
  onPick,
}: {
  item: string | null;
  documents: DocumentItem[];
  onClose: () => void;
  onPick: (doc: DocumentItem) => void;
}) {
  const [value, setValue] = React.useState<string>("");
  React.useEffect(() => {
    if (item) setValue("");
  }, [item]);
  const sorted = React.useMemo(
    () => [...documents].sort((a, b) => String(b.created_at ?? "").localeCompare(String(a.created_at ?? ""))),
    [documents],
  );
  const chosen = sorted.find((d) => d.id === value);
  return (
    <Dialog open={!!item} onOpenChange={(o) => !o && onClose()}>
      <DialogContent size="sm">
        <DialogHeader
          icon={<Link2 />}
          title="Which file is it?"
          description={item ? `Mark “${item}” as received and link it to a file in the case.` : undefined}
        />
        <DialogBody>
          <Select
            value={value}
            onValueChange={setValue}
            placeholder="Choose a file"
            aria-label="File"
            options={sorted.map((d) => ({
              value: d.id,
              label: d.filename,
              description: [d.uploaded_by_name, d.created_at ? formatDate(d.created_at) : null].filter(Boolean).join(" · ") || undefined,
            }))}
          />
        </DialogBody>
        <DialogFooter>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" disabled={!chosen} onClick={() => chosen && onPick(chosen)}>
            Mark received
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
