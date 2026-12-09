"use client";

import * as React from "react";
import { ChevronLeft, ChevronRight, Download, ExternalLink, FileWarning, Minus, Plus, ScanLine } from "lucide-react";
import { apiFetchBlob, errorMessage } from "@/lib/api";
import { cn } from "@/lib/utils";
import { Button, Input, Notice, Skeleton, Tooltip } from "@/components/ui";
import { countPdfPages, mimeForKind, type FileKind } from "./files";

/** A stored file fetched with the user's sign-in and exposed as an object URL. */
export function useFileBlob(path: string | null, kind: FileKind, filename: string) {
  const [state, setState] = React.useState<{
    url: string | null;
    text: string | null;
    pages: number | null;
    loading: boolean;
    error: string | null;
    status: number | null;
  }>({ url: null, text: null, pages: null, loading: !!path, error: null, status: null });
  const [nonce, setNonce] = React.useState(0);

  React.useEffect(() => {
    if (!path) {
      setState({ url: null, text: null, pages: null, loading: false, error: null, status: null });
      return;
    }
    let alive = true;
    let objectUrl: string | null = null;
    setState({ url: null, text: null, pages: null, loading: true, error: null, status: null });
    apiFetchBlob(path, { timeoutMs: 90_000 })
      .then(async ({ blob }) => {
        if (!alive) return;
        const typed = new Blob([blob], { type: mimeForKind(filename, kind) });
        let text: string | null = null;
        let pages: number | null = null;
        if (kind === "text") text = await typed.text();
        if (kind === "pdf") pages = countPdfPages(await typed.arrayBuffer());
        if (!alive) return;
        objectUrl = kind === "text" ? null : URL.createObjectURL(typed);
        setState({ url: objectUrl, text, pages, loading: false, error: null, status: null });
      })
      .catch((err) => {
        if (!alive) return;
        setState({ url: null, text: null, pages: null, loading: false, error: errorMessage(err, "Couldn't open this file."), status: (err as { status?: number }).status ?? null });
      });
    return () => {
      alive = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [path, kind, filename, nonce]);

  return { ...state, retry: () => setNonce((n) => n + 1) };
}

/* -------------------------------------------------------------------------- */

/** PDF in the browser's own viewer, with our page controls. */
export function PdfFrame({ url, page, title }: { url: string; page: number; title: string }) {
  // Changing only the #page fragment is ignored by some viewers, so the frame is keyed by page.
  return (
    <iframe
      key={page}
      title={title}
      src={`${url}#page=${page}&view=FitH&toolbar=0&navpanes=0`}
      className="size-full border-0 bg-surface-sunken"
    />
  );
}

export function PageControls({
  page,
  pages,
  onPage,
  className,
}: {
  page: number;
  pages: number | null;
  onPage: (n: number) => void;
  className?: string;
}) {
  const [draft, setDraft] = React.useState(String(page));
  React.useEffect(() => setDraft(String(page)), [page]);
  const go = (n: number) => onPage(Math.max(1, pages ? Math.min(pages, n) : n));
  return (
    <div className={cn("inline-flex items-center gap-1", className)} role="group" aria-label="Page navigation">
      <Tooltip content="Previous page">
        <Button variant="ghost" size="icon-sm" onClick={() => go(page - 1)} disabled={page <= 1} aria-label="Previous page">
          <ChevronLeft />
        </Button>
      </Tooltip>
      <form
        className="flex items-center gap-1.5 text-sm text-fg-muted"
        onSubmit={(e) => {
          e.preventDefault();
          const n = parseInt(draft, 10);
          if (Number.isFinite(n)) go(n);
          else setDraft(String(page));
        }}
      >
        <label className="sr-only" htmlFor="doc-page">
          Page number
        </label>
        <Input
          id="doc-page"
          inputSize="sm"
          inputMode="numeric"
          value={draft}
          onChange={(e) => setDraft(e.target.value.replace(/[^\d]/g, ""))}
          onBlur={() => setDraft(String(page))}
          className="h-8 w-12 px-1 text-center tnum"
        />
        {pages ? <span className="tnum">of {pages}</span> : null}
      </form>
      <Tooltip content="Next page">
        <Button variant="ghost" size="icon-sm" onClick={() => go(page + 1)} disabled={!!pages && page >= pages} aria-label="Next page">
          <ChevronRight />
        </Button>
      </Tooltip>
    </div>
  );
}

/** Image with zoom controls. */
export function ImageViewer({ url, alt }: { url: string; alt: string }) {
  const [zoom, setZoom] = React.useState(1);
  return (
    <div className="relative flex size-full flex-col">
      <div className="scroll-thin min-h-0 flex-1 overflow-auto p-4">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src={url}
          alt={alt}
          className="mx-auto h-auto max-w-none rounded-md bg-surface shadow-sm"
          style={{ width: `${Math.round(zoom * 100)}%`, maxWidth: zoom <= 1 ? "100%" : "none" }}
        />
      </div>
      <div className="absolute bottom-3 left-1/2 flex -translate-x-1/2 items-center gap-0.5 rounded-full border border-border bg-surface px-1 py-0.5 shadow-md">
        <Tooltip content="Zoom out">
          <Button variant="ghost" size="icon-sm" onClick={() => setZoom((z) => Math.max(0.5, +(z - 0.25).toFixed(2)))} aria-label="Zoom out">
            <Minus />
          </Button>
        </Tooltip>
        <button type="button" onClick={() => setZoom(1)} className="tnum min-w-12 rounded px-1 text-xs font-medium text-fg-muted hover:text-fg" aria-label="Reset zoom">
          {Math.round(zoom * 100)}%
        </button>
        <Tooltip content="Zoom in">
          <Button variant="ghost" size="icon-sm" onClick={() => setZoom((z) => Math.min(3, +(z + 0.25).toFixed(2)))} aria-label="Zoom in">
            <Plus />
          </Button>
        </Tooltip>
      </div>
    </div>
  );
}

/** Plain text as a quiet sheet. */
export function TextSheet({ text, lang, className }: { text: string; lang?: string; className?: string }) {
  return (
    <div className={cn("scroll-thin size-full overflow-auto p-4", className)}>
      <article lang={lang} className="mx-auto max-w-[760px] whitespace-pre-wrap rounded-lg border border-border bg-surface px-6 py-5 text-sm leading-7 text-fg shadow-xs">
        {text}
      </article>
    </div>
  );
}

export function ViewerSkeleton() {
  return (
    <div className="flex size-full flex-col items-center gap-3 p-6">
      <Skeleton className="h-full w-full max-w-[640px]" />
    </div>
  );
}

export function ViewerError({ message, onRetry, onDownload }: { message: string; onRetry?: () => void; onDownload?: () => void }) {
  return (
    <div className="flex size-full items-center justify-center p-6">
      <Notice
        tone="danger"
        title="Couldn't open this file"
        className="max-w-md"
        action={
          <div className="flex gap-2">
            {onRetry && (
              <Button size="sm" variant="secondary" onClick={onRetry}>
                Try again
              </Button>
            )}
            {onDownload && (
              <Button size="sm" variant="ghost" onClick={onDownload}>
                <Download />
                Download
              </Button>
            )}
          </div>
        }
      >
        {message}
      </Notice>
    </div>
  );
}

export function NoPreview({ title, children, onDownload }: { title: string; children?: React.ReactNode; onDownload?: () => void }) {
  return (
    <div className="flex size-full flex-col items-center justify-center gap-3 p-8 text-center">
      <span className="flex size-12 items-center justify-center rounded-xl border border-border bg-surface text-fg-subtle shadow-xs">
        <FileWarning className="size-5" />
      </span>
      <p className="text-md font-semibold text-fg">{title}</p>
      {children && <p className="max-w-sm text-sm text-fg-subtle">{children}</p>}
      {onDownload && (
        <Button variant="secondary" onClick={onDownload}>
          <Download />
          Download
        </Button>
      )}
    </div>
  );
}

/** Small "scanned" marker used next to a file name. */
export function ScanBadge() {
  return (
    <span className="inline-flex items-center gap-1 text-2xs font-medium text-info">
      <ScanLine className="size-3" aria-hidden />
      Read from scan
    </span>
  );
}

export function OpenInNewTab({ url, label = "Open in a new tab" }: { url: string; label?: string }) {
  return (
    <Button asChild variant="ghost" size="sm">
      <a href={url} target="_blank" rel="noreferrer">
        <ExternalLink />
        {label}
      </a>
    </Button>
  );
}
