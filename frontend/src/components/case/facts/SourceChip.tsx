"use client";

import * as React from "react";
import { FileText, Mic, Gavel } from "lucide-react";
import { useCase } from "@/components/case/CaseContext";
import { useApi } from "@/lib/data";
import { languageName, languageTag } from "@/lib/languages";
import type { ConsultationItem } from "@/lib/types";
import { cn, formatTimestamp } from "@/lib/utils";
import { HoverCard, HoverCardContent, HoverCardTrigger } from "@/components/ui";
import { shortDate } from "./common";
import type { FactSourceQuote } from "./types";

/** "HI-EN" -> "Hindi + English". */
export function speechLanguage(code?: string | null): string {
  if (!code) return "";
  return code
    .split(/[-_/]/)
    .filter(Boolean)
    .map((c) => languageName(c))
    .join(" + ");
}

/** Consultations of this case keyed by id (cached; shared by every chip on the page). */
export function useConsultationIndex() {
  const { api } = useCase();
  const { data } = useApi<ConsultationItem[]>(api.consultations);
  return React.useMemo(() => {
    const map = new Map<string, { id: string; date: string | null; number: number }>();
    const sorted = [...(data ?? [])].sort((a, b) => String(a.started_at ?? "").localeCompare(String(b.started_at ?? "")));
    sorted.forEach((c, i) => map.set(c.id, { id: c.id, date: c.started_at ?? null, number: i + 1 }));
    return map;
  }, [data]);
}

interface PassageSegment {
  source_segment_id?: string;
  speaker?: string;
  language?: string;
  original_text?: string;
  translated_text?: string | null;
  edited_text?: string | null;
  display_text?: string;
  start_time?: number;
}

/** The quoted passage shown in hover cards and the source panel. */
export function SourcePassage({ quote, compact }: { quote: PassageSegment; compact?: boolean }) {
  const original = quote.edited_text || quote.original_text || "";
  const english = quote.translated_text && quote.translated_text !== original ? quote.translated_text : null;
  return (
    <div className="space-y-2">
      <p className="text-2xs text-fg-subtle">
        {quote.speaker || "Speaker"}
        {quote.language ? ` · ${speechLanguage(quote.language)}` : ""}
        {typeof quote.start_time === "number" ? ` · ${formatTimestamp(quote.start_time)}` : ""}
      </p>
      <p lang={languageTag(quote.language)} className={cn("leading-relaxed text-fg", compact ? "text-sm" : "text-base")}>
        “{original}”
      </p>
      {english && <p className={cn("leading-relaxed text-fg-muted", compact ? "text-xs" : "text-sm")}>{english}</p>}
    </div>
  );
}

interface SourceChipProps {
  consultationId?: string | null;
  segmentId?: string | null;
  startTime?: number | null;
  /** Provide the passage when it is already loaded; otherwise it is fetched when the chip is hovered. */
  quote?: FactSourceQuote | null;
  kind?: "consultation" | "hearing" | "document";
  label?: string;
  className?: string;
  /** Makes the chip clickable for sources that are not a consultation line (e.g. a hearing). */
  onOpen?: () => void;
}

/**
 * Small chip that says where something came from ("Consultation · 24 Nov · 00:15"), shows the quoted
 * passage on hover and opens the transcript at that line on click.
 */
export function SourceChip({ consultationId, segmentId, startTime, quote, kind = "consultation", label, className, onOpen }: SourceChipProps) {
  const { setSection } = useCase();
  const index = useConsultationIndex();
  const info = consultationId ? index.get(consultationId) : undefined;
  const [open, setOpen] = React.useState(false);

  const needsFetch = open && !quote && !!consultationId && !!segmentId;
  const { data } = useApi<ConsultationItem>(needsFetch ? `/api/consultations/${consultationId}` : null);
  const fetched = needsFetch ? data?.segments?.find((s) => s.source_segment_id === segmentId) : undefined;
  const passage: PassageSegment | null = quote ?? fetched ?? null;

  const Icon = kind === "hearing" ? Gavel : kind === "document" ? FileText : Mic;
  const text =
    label ??
    [
      kind === "hearing" ? "Hearing" : kind === "document" ? "Document" : "Consultation",
      info?.date ? shortDate(info.date) : null,
      typeof startTime === "number" ? formatTimestamp(startTime) : null,
    ]
      .filter(Boolean)
      .join(" · ");

  const clickable = kind === "consultation" && !!consultationId;
  const actionable = clickable || !!onOpen;
  const chip = (
    <button
      type="button"
      disabled={!actionable}
      onClick={() => {
        if (onOpen) onOpen();
        else if (clickable) setSection("consultations", { session: consultationId!, ...(segmentId ? { seg: segmentId } : {}) });
      }}
      className={cn(
        "inline-flex h-5 max-w-full items-center gap-1 rounded-full border border-border bg-surface-muted px-2 text-2xs font-medium text-fg-muted transition-colors",
        actionable ? "hover:border-primary-border hover:bg-primary-soft hover:text-primary" : "cursor-default",
        className,
      )}
    >
      <Icon className="size-3 shrink-0" aria-hidden />
      <span className="truncate">{text}</span>
    </button>
  );

  if (!clickable) return chip;
  return (
    <HoverCard openDelay={250} closeDelay={80} open={open} onOpenChange={setOpen}>
      <HoverCardTrigger asChild>{chip}</HoverCardTrigger>
      <HoverCardContent className="w-[340px]">
        {passage ? (
          <SourcePassage quote={passage} compact />
        ) : segmentId ? (
          <p className="text-xs text-fg-subtle">Loading the passage…</p>
        ) : (
          <p className="text-xs text-fg-subtle">Open the transcript of this consultation.</p>
        )}
        <p className="mt-2 border-t border-border pt-2 text-2xs text-primary">Click to open in the transcript</p>
      </HoverCardContent>
    </HoverCard>
  );
}
