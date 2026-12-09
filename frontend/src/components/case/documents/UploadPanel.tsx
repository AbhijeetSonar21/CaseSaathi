"use client";

import * as React from "react";
import { AlertCircle, CheckCircle2, FileUp, Loader2, RotateCw, UploadCloud, X } from "lucide-react";
import { cn, formatBytes } from "@/lib/utils";
import { Button, Progress, Tooltip } from "@/components/ui";
import { ACCEPT_ATTR, KIND_META, MAX_UPLOAD_MB, fileKindOf } from "@/components/documents/files";
import type { UploadItem } from "./useUploads";

/** The file picker, wired to a hidden input that anything on the page can open. */
export function useFilePicker(onFiles: (files: File[]) => void) {
  const inputRef = React.useRef<HTMLInputElement | null>(null);
  const open = React.useCallback(() => inputRef.current?.click(), []);
  const input = (
    <input
      ref={inputRef}
      type="file"
      multiple
      accept={ACCEPT_ATTR}
      className="sr-only"
      tabIndex={-1}
      aria-hidden
      onChange={(e) => {
        const list = Array.from(e.target.files ?? []);
        e.target.value = "";
        if (list.length) onFiles(list);
      }}
    />
  );
  return { open, input };
}

/**
 * Drop target. Compact when the case already has files, roomy when it has none.
 * The whole Documents section also accepts drops (see DocumentsSection); this is the visible invitation.
 */
export function DropZone({
  onFiles,
  onBrowse,
  compact,
  dragging,
  disabled,
}: {
  onFiles: (files: File[]) => void;
  onBrowse: () => void;
  compact?: boolean;
  dragging?: boolean;
  disabled?: boolean;
}) {
  const [over, setOver] = React.useState(false);
  const active = over || dragging;
  return (
    <div
      onDragOver={(e) => {
        if (disabled) return;
        e.preventDefault();
        setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        setOver(false);
        if (disabled) return;
        const dropped = Array.from(e.dataTransfer.files ?? []);
        if (dropped.length) onFiles(dropped);
      }}
      className={cn(
        "flex flex-col items-center justify-center rounded-xl border border-dashed text-center transition-colors",
        compact ? "gap-1 px-4 py-4 sm:flex-row sm:justify-between sm:gap-4 sm:text-left" : "gap-2 px-6 py-10",
        active ? "border-primary bg-primary-soft/60" : "border-border-strong bg-surface-muted/60",
        disabled && "opacity-60",
      )}
    >
      <div className={cn("flex items-center gap-3", compact ? "flex-col sm:flex-row" : "flex-col")}>
        <span
          className={cn(
            "flex shrink-0 items-center justify-center rounded-xl border border-border bg-surface text-fg-muted shadow-xs",
            compact ? "size-9" : "size-11",
            active && "border-primary-border text-primary",
          )}
        >
          <UploadCloud className={compact ? "size-[18px]" : "size-5"} />
        </span>
        <div>
          <p className="text-sm font-medium text-fg">{active ? "Drop to add to the case file" : "Drag files here to add them to the case file"}</p>
          <p className="mt-0.5 text-xs text-fg-subtle">PDF, Word (.docx), images and text files · up to {MAX_UPLOAD_MB} MB each · several at a time</p>
        </div>
      </div>
      <Button variant="secondary" size={compact ? "sm" : "md"} onClick={onBrowse} disabled={disabled} className={compact ? "" : "mt-1"}>
        <FileUp />
        Choose files
      </Button>
    </div>
  );
}

/** Per-file progress rows. */
export function UploadQueue({
  items,
  onRetry,
  onDismiss,
  onClear,
}: {
  items: UploadItem[];
  onRetry: (id: string) => void;
  onDismiss: (id: string) => void;
  onClear: () => void;
}) {
  if (!items.length) return null;
  const finished = items.filter((i) => i.status === "done" || i.status === "error").length;
  return (
    <div className="rounded-xl border border-border bg-surface shadow-xs" aria-live="polite">
      <div className="flex items-center justify-between gap-3 border-b border-border px-4 py-2.5">
        <p className="text-sm font-medium text-fg">
          {items.some((i) => i.status === "queued" || i.status === "uploading" || i.status === "reading")
            ? `Adding ${items.length} ${items.length === 1 ? "file" : "files"}…`
            : `${items.length} ${items.length === 1 ? "file" : "files"} processed`}
        </p>
        {finished > 0 && (
          <Button variant="ghost" size="xs" onClick={onClear}>
            Clear finished
          </Button>
        )}
      </div>
      <ul className="divide-y divide-border">
        {items.map((i) => {
          const kind = fileKindOf(i.name);
          const Icon = KIND_META[kind].icon;
          return (
            <li key={i.id} className="flex items-start gap-3 px-4 py-3">
              <span className={cn("mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-lg", KIND_META[kind].tint)}>
                <Icon className="size-4" />
              </span>
              <div className="min-w-0 flex-1">
                <div className="flex items-baseline justify-between gap-3">
                  <p className="truncate text-sm font-medium text-fg">{i.name}</p>
                  <span className="tnum shrink-0 text-xs text-fg-subtle">{formatBytes(i.size)}</span>
                </div>
                {(i.status === "uploading" || i.status === "queued") && (
                  <div className="mt-1.5 flex items-center gap-2.5">
                    <Progress value={i.status === "queued" ? 0 : i.progress} className="flex-1" />
                    <span className="tnum w-16 shrink-0 text-right text-xs text-fg-subtle">{i.status === "queued" ? "Waiting" : `${i.progress}%`}</span>
                  </div>
                )}
                {i.status === "reading" && (
                  <p className="mt-1 flex items-center gap-1.5 text-xs text-fg-subtle">
                    <Loader2 className="size-3.5 animate-spin" aria-hidden />
                    Reading the text so it can be searched…
                  </p>
                )}
                {i.status === "done" && (
                  <p className={cn("mt-1 flex items-center gap-1.5 text-xs", i.notice ? "text-warning" : "text-success")}>
                    {i.notice ? <AlertCircle className="size-3.5" aria-hidden /> : <CheckCircle2 className="size-3.5" aria-hidden />}
                    {i.notice || "Added to the case file"}
                  </p>
                )}
                {i.status === "error" && (
                  <p className="mt-1 flex items-start gap-1.5 text-xs text-danger" role="alert">
                    <AlertCircle className="mt-px size-3.5 shrink-0" aria-hidden />
                    <span>{i.error}</span>
                  </p>
                )}
              </div>
              <div className="flex shrink-0 items-center">
                {i.status === "error" && i.retryable && (
                  <Tooltip content="Try again">
                    <Button variant="ghost" size="icon-xs" onClick={() => onRetry(i.id)} aria-label={`Retry ${i.name}`}>
                      <RotateCw />
                    </Button>
                  </Tooltip>
                )}
                {(i.status === "done" || i.status === "error") && (
                  <Tooltip content="Dismiss">
                    <Button variant="ghost" size="icon-xs" onClick={() => onDismiss(i.id)} aria-label={`Dismiss ${i.name}`}>
                      <X />
                    </Button>
                  </Tooltip>
                )}
              </div>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
