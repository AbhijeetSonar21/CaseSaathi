"use client";

import * as React from "react";
import { ChevronDown, ChevronUp, Copy, Download, EyeOff, FileText, Pencil, Search, X } from "lucide-react";
import { apiFetch, copyText, downloadFile, errorMessage } from "@/lib/api";
import { languageTag } from "@/lib/languages";
import { cn } from "@/lib/utils";
import {
  Button,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
  EmptyState,
  Input,
  Notice,
  Skeleton,
  Tooltip,
  toast,
} from "@/components/ui";
import { VoiceTextarea } from "@/components/voice";
import { AiLabel } from "@/components/common/AiLabel";
import { ReadInSwitch, TranslatedNote, useEntityTranslation } from "@/components/translate/ReadIn";
import { useCase } from "../CaseContext";
import { clock, languageFromLabel, type ConsultationDetail, type SegmentItem } from "./meta";
import {
  buildBlocks,
  downloadBlob,
  renderTranscriptText,
  segmentText,
  transcriptFilename,
  translatedSegments,
  type TurnBlock,
} from "./transcript";

/* -------------------------------------------------------------------------- */
/* Search highlighting                                                         */
/* -------------------------------------------------------------------------- */

function escapeRegExp(s: string) {
  return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function Highlighted({ text, pattern }: { text: string; pattern: RegExp | null }) {
  if (!pattern) return <>{text}</>;
  const out: React.ReactNode[] = [];
  let last = 0;
  let m: RegExpExecArray | null;
  pattern.lastIndex = 0;
  while ((m = pattern.exec(text))) {
    if (!m[0]) {
      pattern.lastIndex++;
      continue;
    }
    if (m.index > last) out.push(text.slice(last, m.index));
    out.push(
      <mark key={`${m.index}`} data-hit="" className="rounded-sm bg-warning/25 px-px text-inherit [&.is-current]:bg-warning/70">
        {m[0]}
      </mark>,
    );
    last = m.index + m[0].length;
  }
  if (last < text.length) out.push(text.slice(last));
  return <>{out}</>;
}

/* -------------------------------------------------------------------------- */
/* One paragraph, with an inline way to correct it                             */
/* -------------------------------------------------------------------------- */

function CorrectionEditor({
  block,
  language,
  onCancel,
  onSave,
}: {
  block: TurnBlock;
  language: string;
  onCancel: () => void;
  onSave: (changes: { seg: SegmentItem; text: string }[]) => Promise<void>;
}) {
  const [values, setValues] = React.useState<Record<string, string>>(() =>
    Object.fromEntries(block.segs.map((s) => [s.id, segmentText(s, "display")])),
  );
  const [saving, setSaving] = React.useState(false);

  const changes = block.segs
    .map((seg) => ({ seg, text: (values[seg.id] ?? "").trim() }))
    .filter(({ seg, text }) => text !== segmentText(seg, "display"));

  return (
    <div className="space-y-3 rounded-lg border border-border bg-surface-muted p-3">
      {block.segs.map((seg) => (
        <div key={seg.id}>
          <label htmlFor={`fix-${seg.id}`} className="mb-1 block text-2xs font-medium text-fg-subtle tnum">
            {clock(seg.start_time)}
          </label>
          <VoiceTextarea
            id={`fix-${seg.id}`}
            value={values[seg.id] ?? ""}
            onValueChange={(v) => setValues((p) => ({ ...p, [seg.id]: v }))}
            rows={2}
            autoResize
            maxRows={8}
            lang={languageTag(language)}
            languageHint={language}
            dictationMode="replace"
            contextHint="note"
            aria-label={`Correct the text at ${clock(seg.start_time)}`}
          />
        </div>
      ))}
      <p className="text-xs text-fg-subtle">The recorded words are always kept. Clear a box to go back to what was recorded.</p>
      <div className="flex justify-end gap-2">
        <Button variant="ghost" size="sm" onClick={onCancel} disabled={saving}>
          Cancel
        </Button>
        <Button
          variant="secondary"
          size="sm"
          loading={saving}
          disabled={!changes.length}
          onClick={async () => {
            setSaving(true);
            try {
              await onSave(changes);
            } finally {
              setSaving(false);
            }
          }}
        >
          Save correction
        </Button>
      </div>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* The transcript                                                              */
/* -------------------------------------------------------------------------- */

export function TranscriptDocument({
  caseId,
  caseNumber,
  caseTitle,
  consultation,
  recordedBy,
  canCorrect,
  highlightSeg,
  onSeek,
  onChanged,
}: {
  caseId: string;
  caseNumber?: string;
  caseTitle?: string;
  consultation: ConsultationDetail;
  recordedBy?: string;
  canCorrect: boolean;
  /** A segment id (or its seg_NN id) to scroll to and briefly highlight. */
  highlightSeg?: string | null;
  /** Present only when the viewer may play the audio. */
  onSeek?: (seconds: number) => void;
  onChanged: () => Promise<unknown> | void;
}) {
  const { readIn, setReadIn } = useCase();
  const rootRef = React.useRef<HTMLDivElement>(null);
  const segments = consultation.segments;
  const sourceLanguage = React.useMemo(() => {
    const first = segments.find((s) => s.speaker !== "System" && s.language);
    return languageFromLabel(first?.language || consultation.consent_language || "en");
  }, [segments, consultation.consent_language]);

  /* ---- reading in another language ---- */
  const { translation, loading: translating, error: translateError, retry } = useEntityTranslation<Record<string, unknown>>(
    caseId,
    "transcript",
    consultation.id,
    readIn,
    sourceLanguage,
  );
  const translated = React.useMemo(() => (translation ? translatedSegments(translation.fields) : null), [translation]);
  const readingLanguage = translated && translation ? translation.target_language : null;

  const blocks = React.useMemo(() => buildBlocks(segments, "display"), [segments]);
  const hasText = blocks.some((b) => b.kind === "turn");

  /* ---- search ---- */
  const [query, setQuery] = React.useState("");
  const [hitCount, setHitCount] = React.useState(0);
  const [hitIndex, setHitIndex] = React.useState(0);
  const pattern = React.useMemo(() => {
    const q = query.trim();
    return q.length >= 2 ? new RegExp(escapeRegExp(q), "gi") : null;
  }, [query]);

  React.useEffect(() => {
    const root = rootRef.current;
    if (!root) return;
    const hits = root.querySelectorAll("mark[data-hit]");
    setHitCount(hits.length);
    setHitIndex(0);
  }, [pattern, blocks, translated]);

  React.useEffect(() => {
    const root = rootRef.current;
    if (!root || !pattern) return;
    const hits = Array.from(root.querySelectorAll<HTMLElement>("mark[data-hit]"));
    hits.forEach((el, i) => el.classList.toggle("is-current", i === hitIndex));
    hits[hitIndex]?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [hitIndex, hitCount, pattern]);

  const step = (dir: 1 | -1) => {
    if (!hitCount) return;
    setHitIndex((i) => (i + dir + hitCount) % hitCount);
  };

  /* ---- jump to a passage (?seg=) ---- */
  const [flash, setFlash] = React.useState<string | null>(null);
  const jumpedTo = React.useRef<string | null>(null);
  React.useEffect(() => {
    if (!highlightSeg || !hasText || jumpedTo.current === highlightSeg) return;
    const root = rootRef.current;
    if (!root) return;
    const el = Array.from(root.querySelectorAll<HTMLElement>("[data-seg]")).find((n) =>
      (n.dataset.seg || "").split(" ").includes(highlightSeg),
    );
    if (!el) return;
    jumpedTo.current = highlightSeg;
    el.scrollIntoView({ block: "center", behavior: "smooth" });
    setFlash(highlightSeg);
    setTimeout(() => setFlash(null), 3500);
  }, [highlightSeg, hasText, blocks]);

  /* ---- corrections ---- */
  const [editingKey, setEditingKey] = React.useState<string | null>(null);
  const saveCorrections = async (changes: { seg: SegmentItem; text: string }[]) => {
    try {
      for (const { seg, text } of changes) {
        await apiFetch(`/api/consultations/${consultation.id}/segments/${seg.id}`, {
          method: "PATCH",
          body: JSON.stringify({ edited_text: text, source: "manual" }),
        });
      }
      toast.success(changes.length > 1 ? "Corrections saved" : "Correction saved", { description: "The recorded words are kept in the history." });
      setEditingKey(null);
      await onChanged();
    } catch (err) {
      toast.error("Couldn't save the correction", { description: errorMessage(err) });
      throw err;
    }
  };

  /* ---- copy and download ---- */
  const meta = { caseNumber, caseTitle, recordedBy: recordedBy ?? null };
  const bodyText = () => {
    const lines: string[] = [];
    for (const b of blocks) {
      if (b.kind === "gap") lines.push(`— Off the record (${clock(b.start)}–${clock(b.end)}) —`, "");
      else lines.push(`[${clock(b.start)}] ${b.speaker}`, b.segs.map((s) => segmentText(s, "display", translated)).filter(Boolean).join(" "), "");
    }
    return lines.join("\n").trim();
  };

  const onCopy = async () => {
    if (await copyText(bodyText())) toast.success("Transcript copied");
    else toast.error("Couldn't copy. Select the text and copy it instead.");
  };

  const [downloading, setDownloading] = React.useState<string | null>(null);
  const onDownload = async (format: "docx" | "pdf" | "txt") => {
    setDownloading(format);
    const lang = readingLanguage ? `&lang=${encodeURIComponent(readingLanguage)}` : "";
    const fallbackName = transcriptFilename(caseNumber, consultation.started_at, format);
    try {
      await downloadFile(`/api/cases/${caseId}/consultations/${consultation.id}/transcript/export?format=${format}${lang}`, fallbackName);
      toast.success("Transcript downloaded");
    } catch (err) {
      if (format === "txt") {
        // Plain text can always be produced here.
        const text = renderTranscriptText(consultation, segments, "display", meta, translated);
        downloadBlob(new Blob([text], { type: "text/plain;charset=utf-8" }), fallbackName);
        toast.success("Transcript downloaded");
      } else {
        toast.error(format === "pdf" ? "Couldn't prepare the PDF" : "Couldn't prepare the Word file", {
          description: errorMessage(err),
          action: { label: "Download as text", onClick: () => void onDownload("txt") },
        });
      }
    } finally {
      setDownloading(null);
    }
  };

  /* ---- render ---- */
  if (!hasText) {
    return (
      <EmptyState
        icon={<FileText />}
        title="No transcript yet"
        description={
          consultation.status === "recording"
            ? "Words will appear here once the conversation has been transcribed."
            : "Nothing was transcribed in this session."
        }
      />
    );
  }

  return (
    <div className="space-y-3">
      {/* ---- toolbar ---- */}
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative min-w-[200px] flex-1 sm:max-w-xs">
          <Input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                step(e.shiftKey ? -1 : 1);
              } else if (e.key === "Escape") setQuery("");
            }}
            placeholder="Search this transcript"
            aria-label="Search this transcript"
            leading={<Search />}
            trailing={
              query ? (
                <button type="button" onClick={() => setQuery("")} aria-label="Clear search" className="rounded p-0.5 text-fg-subtle hover:text-fg">
                  <X className="size-3.5" />
                </button>
              ) : undefined
            }
            inputSize="sm"
          />
        </div>
        {pattern && (
          <div className="flex items-center gap-1 text-xs text-fg-subtle" aria-live="polite">
            <span className="tnum min-w-[64px]">{hitCount ? `${hitIndex + 1} of ${hitCount}` : "No matches"}</span>
            <Button variant="ghost" size="icon-xs" onClick={() => step(-1)} disabled={!hitCount} aria-label="Previous match">
              <ChevronUp />
            </Button>
            <Button variant="ghost" size="icon-xs" onClick={() => step(1)} disabled={!hitCount} aria-label="Next match">
              <ChevronDown />
            </Button>
          </div>
        )}
        <div className="ml-auto flex items-center gap-1">
          <ReadInSwitch value={readIn} onChange={setReadIn} sourceLanguage={sourceLanguage} loading={translating} />
          <Tooltip content="Copy the transcript">
            <Button variant="ghost" size="icon-sm" onClick={() => void onCopy()} aria-label="Copy the transcript">
              <Copy />
            </Button>
          </Tooltip>
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="secondary" size="sm" loading={!!downloading}>
                {!downloading && <Download />}
                Download
                {!downloading && <ChevronDown className="opacity-60" />}
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-52">
              <DropdownMenuItem onSelect={() => void onDownload("docx")}>Word document (.docx)</DropdownMenuItem>
              <DropdownMenuItem onSelect={() => void onDownload("pdf")}>PDF</DropdownMenuItem>
              <DropdownMenuItem onSelect={() => void onDownload("txt")}>Plain text (.txt)</DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </div>

      {readIn !== "original" && translateError && (
        <Notice
          tone="warning"
          title="Couldn't translate the transcript right now"
          action={
            <Button variant="secondary" size="xs" onClick={() => retry()}>
              Try again
            </Button>
          }
        >
          Showing it as recorded.
        </Notice>
      )}
      {translated && translation && (
        <TranslatedNote
          sourceLanguage={translation.source_language || sourceLanguage}
          targetLanguage={translation.target_language}
          needsReview={translation.needs_review}
          onShowOriginal={() => setReadIn("original")}
        />
      )}

      {/* ---- the document ---- */}
      <div ref={rootRef} className="relative rounded-xl border border-border bg-surface px-5 py-5 shadow-xs sm:px-8 sm:py-7">
        {translating && !translated && (
          <div className="absolute inset-x-0 top-0 h-0.5 overflow-hidden rounded-t-xl bg-primary-soft" aria-hidden>
            <div className="h-full w-1/3 animate-pulse bg-primary" />
          </div>
        )}
        <article className="max-w-[68ch] space-y-5" aria-label="Transcript">
          {blocks.map((b) => {
            if (b.kind === "gap") {
              return (
                <div key={b.key} className="flex items-center gap-3 py-1 text-xs text-fg-subtle">
                  <span className="h-px flex-1 bg-border" />
                  <span className="inline-flex items-center gap-1.5">
                    <EyeOff className="size-3.5" aria-hidden />
                    Off the record · <span className="tnum">{clock(b.start)}–{clock(b.end)}</span>
                  </span>
                  <span className="h-px flex-1 bg-border" />
                </div>
              );
            }
            const editing = editingKey === b.key;
            const lang = languageTag(languageFromLabel(b.segs[0]?.language || sourceLanguage));
            return (
              <div key={b.key} className="group/turn relative">
                <div className="mb-1 flex items-center gap-2 text-xs">
                  <span className="font-semibold text-fg">{b.speaker}</span>
                  {onSeek ? (
                    <Tooltip content="Play from here">
                      <button
                        type="button"
                        onClick={() => onSeek(b.start)}
                        className="tnum rounded px-1 text-fg-subtle underline-offset-2 hover:bg-primary-soft hover:text-primary hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/40"
                        aria-label={`Play from ${clock(b.start)}`}
                      >
                        {clock(b.start)}
                      </button>
                    </Tooltip>
                  ) : (
                    <span className="tnum text-fg-subtle">{clock(b.start)}</span>
                  )}
                  {canCorrect && !editing && !translated && (
                    <button
                      type="button"
                      onClick={() => setEditingKey(b.key)}
                      className={cn(
                        "ml-auto inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-2xs font-medium text-fg-subtle transition-opacity",
                        "opacity-0 hover:bg-surface-sunken hover:text-fg focus-visible:opacity-100 group-hover/turn:opacity-100 group-focus-within/turn:opacity-100",
                        "[@media(hover:none)]:opacity-100",
                      )}
                    >
                      <Pencil className="size-3" aria-hidden />
                      Correct text
                    </button>
                  )}
                </div>
                {editing ? (
                  <CorrectionEditor
                    block={b}
                    language={languageFromLabel(b.segs[0]?.language || sourceLanguage)}
                    onCancel={() => setEditingKey(null)}
                    onSave={saveCorrections}
                  />
                ) : (
                  <p className="text-md leading-7 text-fg" lang={lang}>
                    {b.segs.map((seg, i) => {
                      const ids = `${seg.source_segment_id} ${seg.id}`;
                      const flashing = !!flash && ids.split(" ").includes(flash);
                      const text = segmentText(seg, "display", translated);
                      return (
                        <React.Fragment key={seg.id}>
                          {i > 0 && " "}
                          <span
                            data-seg={ids}
                            className={cn(
                              "rounded-sm transition-colors duration-700",
                              flashing && "bg-warning/30 shadow-[0_0_0_3px_rgb(var(--warning)/0.3)]",
                              seg.edited && !translated && "decoration-fg-faint/60 underline decoration-dotted underline-offset-4",
                            )}
                            title={seg.edited && !translated ? "Corrected by the advocate" : undefined}
                          >
                            <Highlighted text={text} pattern={pattern} />
                          </span>
                        </React.Fragment>
                      );
                    })}
                  </p>
                )}
              </div>
            );
          })}
        </article>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2">
        <AiLabel />
        {translating && !translated && (
          <span className="flex items-center gap-2 text-xs text-fg-subtle">
            <Skeleton className="h-2 w-16" />
            Translating…
          </span>
        )}
      </div>
    </div>
  );
}
