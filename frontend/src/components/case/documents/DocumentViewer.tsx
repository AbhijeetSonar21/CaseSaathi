"use client";

import * as React from "react";
import * as DialogPrimitive from "@radix-ui/react-dialog";
import { Check, Copy, Download, MessageSquareText, Search, Trash2, X } from "lucide-react";
import { copyText, downloadFile, errorMessage } from "@/lib/api";
import { languageName, languageTag } from "@/lib/languages";
import type { DocumentItem } from "@/lib/types";
import { cn, formatBytes, formatDate, formatDateTime } from "@/lib/utils";
import { Badge, Button, Dialog, DialogContent, Input, Notice, Segmented, SkeletonText, Tooltip, toast } from "@/components/ui";
import { ReadInSwitch, TranslatedNote } from "@/components/translate/ReadIn";
import { KIND_META, fileKindOf, readingStatus, reflowText, viewKindOf } from "@/components/documents/files";
import { documentViewPath, useDocumentPages, usePageTranslation } from "@/components/documents/doc-api";
import { useAskAboutDocument } from "./DocumentList";
import {
  ImageViewer,
  NoPreview,
  OpenInNewTab,
  PageControls,
  PdfFrame,
  TextSheet,
  ViewerError,
  ViewerSkeleton,
  useFileBlob,
} from "@/components/documents/FileViewer";

const escapeRe = (s: string) => s.replace(/[.*+?^${}()[\]\\]/g, "\\$&");

/** Text with every match of `needle` marked. */
function Highlighted({ text, needle }: { text: string; needle: string }) {
  if (!needle.trim()) return <>{text}</>;
  const parts = text.split(new RegExp(`(${escapeRe(needle.trim())})`, "gi"));
  return (
    <>
      {parts.map((p, i) =>
        i % 2 === 1 ? (
          <mark key={i} className="rounded-sm bg-warning-soft px-0.5 text-fg">
            {p}
          </mark>
        ) : (
          <React.Fragment key={i}>{p}</React.Fragment>
        ),
      )}
    </>
  );
}

export function DocumentViewer({
  caseId,
  doc,
  docId,
  open,
  initialPage = 1,
  canDelete,
  deleting,
  onDelete,
  onClose,
}: {
  caseId: string;
  doc: DocumentItem | undefined;
  docId: string;
  open: boolean;
  initialPage?: number;
  canDelete: boolean;
  deleting?: boolean;
  onDelete: (doc: DocumentItem) => void;
  onClose: () => void;
}) {
  const askAbout = useAskAboutDocument();
  const kind = doc ? fileKindOf(doc.filename, doc.file_type) : "text";
  const viewKind = doc ? viewKindOf(doc.filename, doc.file_type) : "text";
  const filename = doc?.filename ?? "";
  const [page, setPage] = React.useState(Math.max(1, initialPage));
  const [pane, setPane] = React.useState<"file" | "text">("file");
  const [readIn, setReadIn] = React.useState<string>("original");
  const [find, setFind] = React.useState("");
  const [copied, setCopied] = React.useState(false);
  React.useEffect(() => {
    setPage(Math.max(1, initialPage));
    setFind("");
    setReadIn("original");
  }, [initialPage, docId]);

  // The file itself: PDFs and pictures as they are, Word and TIFF as PDF pages, text as text.
  const file = useFileBlob(doc && open ? documentViewPath(doc.id) : null, viewKind, viewKind === "pdf" ? "view.pdf" : filename);
  // The text of every page, page count, and whether the file can be shown at all.
  const pagesRes = useDocumentPages(doc && open ? doc.id : null);
  const pageList = pagesRes.data?.pages ?? [];
  const pages = pagesRes.data?.page_count ?? (viewKind === "pdf" ? file.pages : null);
  const noPreview = file.status === 415 || pagesRes.data?.viewable === false;

  const tr = usePageTranslation(
    caseId,
    docId,
    pageList.length ? pageList.map((p) => p.text) : null,
    readIn,
    doc?.text_language ?? pagesRes.data?.language,
  );
  const shown = pageList.map((p, i) => ({ page: p.page, text: reflowText(tr.texts?.[i] || p.text) }));
  const allText = shown.map((s) => s.text).join("\n\n").trim();

  const needle = find.trim();
  const matchPages = React.useMemo(() => {
    if (!needle) return [] as number[];
    const low = needle.toLowerCase();
    return shown.filter((s) => s.text.toLowerCase().includes(low)).map((s) => s.page);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [needle, tr.texts, pageList]);
  const matchCount = React.useMemo(() => {
    if (!needle) return 0;
    const re = new RegExp(escapeRe(needle), "gi");
    return shown.reduce((n, s) => n + (s.text.match(re)?.length ?? 0), 0);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [needle, tr.texts, pageList]);

  // Keep the text beside the page being looked at.
  React.useEffect(() => {
    document.getElementById(`doc-text-page-${page}`)?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [page, pageList.length]);

  const jumpToNextMatch = () => {
    if (!matchPages.length) return;
    const next = matchPages.find((p) => p > page) ?? matchPages[0];
    setPage(next);
  };

  const meta = KIND_META[kind];
  const Icon = meta.icon;
  const reading = doc ? readingStatus(doc) : null;
  const textLang = doc?.text_language ? languageTag(doc.text_language) : undefined;

  const download = async () => {
    if (!doc) return;
    try {
      await downloadFile(`/api/documents/${doc.id}/download`, doc.filename);
    } catch (err) {
      toast.error("Couldn't download the file", { description: errorMessage(err) });
    }
  };

  const showPdf = viewKind === "pdf" && !!file.url;

  const filePane = (
    <div className="relative min-h-0 flex-1 overflow-hidden bg-surface-sunken">
      {!doc ? (
        <NoPreview title="This file isn't in the case file any more">It may have been deleted. Go back to the list to see what's there.</NoPreview>
      ) : file.loading ? (
        <ViewerSkeleton />
      ) : noPreview ? (
        <NoPreview title="This file can't be shown here" onDownload={() => void download()}>
          Read its text on the right, or download it to open on your computer.
        </NoPreview>
      ) : file.error ? (
        <ViewerError message={file.error} onRetry={file.retry} onDownload={() => void download()} />
      ) : showPdf && file.url ? (
        <PdfFrame url={file.url} page={page} title={filename} />
      ) : viewKind === "image" && file.url ? (
        <ImageViewer url={file.url} alt={filename} />
      ) : viewKind === "text" && file.text !== null ? (
        <TextSheet text={file.text} lang={textLang} />
      ) : (
        <NoPreview title="No preview" onDownload={() => void download()} />
      )}
    </div>
  );

  const multiPage = shown.length > 1;
  const textPane = (
    <div className="flex min-h-0 flex-1 flex-col bg-surface">
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-2.5">
        <div className="min-w-0">
          <p className="text-sm font-semibold text-fg">Text in this file</p>
          <p className="text-2xs text-fg-subtle">
            {doc?.text_language ? `Written in ${languageName(doc.text_language)}` : "Language not detected"}
            {pagesRes.data?.text_source === "ocr" || pagesRes.data?.text_source === "mixed" ? " · read from a scan" : ""}
          </p>
        </div>
        <div className="flex items-center gap-1">
          <ReadInSwitch value={readIn} onChange={setReadIn} sourceLanguage={doc?.text_language} loading={tr.loading} />
          <Tooltip content={copied ? "Copied" : "Copy text"}>
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label="Copy text"
              disabled={!allText}
              onClick={async () => {
                if (await copyText(allText)) {
                  setCopied(true);
                  setTimeout(() => setCopied(false), 1800);
                } else toast.error("Couldn't copy the text");
              }}
            >
              {copied ? <Check className="text-success" /> : <Copy />}
            </Button>
          </Tooltip>
        </div>
      </div>
      {allText && (
        <form
          className="flex shrink-0 items-center gap-2 border-b border-border px-4 py-2"
          onSubmit={(e) => {
            e.preventDefault();
            jumpToNextMatch();
          }}
        >
          <div className="relative flex-1">
            <Search className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-fg-subtle" aria-hidden />
            <Input value={find} onChange={(e) => setFind(e.target.value)} placeholder="Find in this file" aria-label="Find in this file" inputSize="sm" className="pl-8" />
          </div>
          {needle && (
            <span className="shrink-0 text-2xs text-fg-subtle tnum" aria-live="polite">
              {matchCount === 0 ? "No match" : `${matchCount} ${matchCount === 1 ? "match" : "matches"}`}
            </span>
          )}
        </form>
      )}
      <div className="scroll-thin min-h-0 flex-1 overflow-y-auto px-4 py-3">
        {doc?.notice && (
          <Notice tone="warning" className="mb-3">
            {doc.notice}
          </Notice>
        )}
        {tr.error && (
          <Notice
            tone="warning"
            className="mb-3"
            action={
              <Button size="sm" variant="secondary" onClick={tr.retry}>
                Try again
              </Button>
            }
          >
            Couldn&apos;t translate this text right now.
          </Notice>
        )}
        {pagesRes.error && !pageList.length ? (
          <Notice
            tone="danger"
            title="Couldn't load the text"
            action={
              <Button size="sm" variant="secondary" onClick={() => void pagesRes.mutate()}>
                Try again
              </Button>
            }
          >
            {errorMessage(pagesRes.error)}
          </Notice>
        ) : pagesRes.isLoading || tr.loading ? (
          <SkeletonText lines={8} />
        ) : !allText ? (
          <p className="py-6 text-center text-sm text-fg-subtle">
            {doc?.ocr_status === "placeholder" ? "The text in this file couldn't be read. The original is saved." : "There is no text to show for this file."}
          </p>
        ) : (
          <div className="space-y-4" lang={tr.texts ? undefined : textLang}>
            {tr.texts && readIn !== "original" && (
              <TranslatedNote sourceLanguage={doc?.text_language} targetLanguage={readIn} needsReview={tr.needsReview} onShowOriginal={() => setReadIn("original")} />
            )}
            {tr.cut && <p className="text-2xs text-fg-subtle">This file is long, so some pages are shown in the original language.</p>}
            {shown.map((s) =>
              s.text ? (
                <section key={s.page} id={`doc-text-page-${s.page}`}>
                  {multiPage && (
                    <button
                      type="button"
                      onClick={() => {
                        setPage(s.page);
                        setPane("file");
                      }}
                      className="mb-1 text-2xs font-semibold uppercase tracking-wider text-fg-subtle hover:text-primary"
                    >
                      Page {s.page}
                    </button>
                  )}
                  <p className={cn("whitespace-pre-wrap text-sm leading-7 text-fg", multiPage && s.page === page && "-mx-1.5 rounded-md bg-primary-soft/60 px-1.5")}>
                    <Highlighted text={s.text} needle={needle} />
                  </p>
                </section>
              ) : null,
            )}
          </div>
        )}
      </div>
    </div>
  );

  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent
        hideClose
        className="h-[min(94vh,960px)] max-h-none w-[calc(100vw-1rem)] max-w-[1280px] overflow-hidden rounded-2xl sm:w-[calc(100vw-3rem)]"
        aria-describedby={undefined}
        onOpenAutoFocus={(e) => e.preventDefault()}
      >
        <header className="flex shrink-0 flex-wrap items-center gap-x-4 gap-y-2 border-b border-border px-4 py-3 sm:px-5">
          <div className="flex min-w-0 flex-1 items-center gap-3">
            <span className={cn("flex size-9 shrink-0 items-center justify-center rounded-lg", meta.tint)}>
              <Icon className="size-[18px]" />
            </span>
            <div className="min-w-0">
              <DialogPrimitive.Title className="truncate text-md font-semibold text-fg" lang={doc ? languageTag(doc.text_language ?? "en") : undefined}>
                {doc?.filename ?? "Document"}
              </DialogPrimitive.Title>
              {doc && (
                <p className="truncate text-xs text-fg-subtle">
                  {meta.label} · {formatBytes(doc.file_size)}
                  {doc.uploaded_by_name ? ` · Added by ${doc.uploaded_by_name}` : ""}
                  {doc.created_at ? (
                    <>
                      {" · "}
                      <Tooltip content={formatDateTime(doc.created_at)}>
                        <time dateTime={doc.created_at}>{formatDate(doc.created_at)}</time>
                      </Tooltip>
                    </>
                  ) : null}
                </p>
              )}
            </div>
            {reading && reading.tone !== "success" && reading.tone !== "neutral" && (
              <Badge tone={reading.tone} size="sm" className="hidden sm:inline-flex">
                {reading.label}
              </Badge>
            )}
          </div>
          <div className="flex shrink-0 items-center gap-1.5">
            {showPdf && <PageControls page={page} pages={pages} onPage={setPage} />}
            {file.url && showPdf && <OpenInNewTab url={`${file.url}#page=${page}`} label="New tab" />}
            {askAbout && doc && (
              <Button
                variant="secondary"
                size="sm"
                aria-label="Ask about this document"
                onClick={() => {
                  // The conversation opens beside the page, so the viewer steps aside first.
                  onClose();
                  askAbout(doc);
                }}
              >
                <MessageSquareText />
                <span className="hidden sm:inline">Ask</span>
              </Button>
            )}
            <Button variant="secondary" size="sm" aria-label="Download" onClick={() => void download()} disabled={!doc}>
              <Download />
              <span className="hidden sm:inline">Download</span>
            </Button>
            {canDelete && doc && (
              <Tooltip content="Delete this file">
                <Button variant="danger-ghost" size="icon-sm" onClick={() => onDelete(doc)} loading={deleting} aria-label="Delete this file">
                  <Trash2 />
                </Button>
              </Tooltip>
            )}
            <DialogPrimitive.Close asChild>
              <Button variant="ghost" size="icon-sm" aria-label="Close viewer">
                <X />
              </Button>
            </DialogPrimitive.Close>
          </div>
        </header>

        {/* Narrow screens: one pane at a time */}
        <div className="shrink-0 border-b border-border px-4 py-2 lg:hidden">
          <Segmented
            value={pane}
            onValueChange={setPane}
            options={[
              { value: "file", label: "File" },
              { value: "text", label: "Text" },
            ]}
            aria-label="Show"
          />
        </div>
        <div className="flex min-h-0 flex-1">
          <div className={cn("min-h-0 min-w-0 flex-1 flex-col", pane === "file" ? "flex" : "hidden lg:flex")}>{filePane}</div>
          <div className={cn("min-h-0 w-full flex-col border-l border-border lg:w-[360px] lg:shrink-0", pane === "text" ? "flex" : "hidden lg:flex")}>{textPane}</div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
