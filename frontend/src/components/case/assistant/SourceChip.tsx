"use client";

import * as React from "react";
import { ArrowUpRight } from "lucide-react";
import { HoverCard, HoverCardContent, HoverCardTrigger, Popover, PopoverContent, PopoverTrigger } from "@/components/ui";
import { languageTag } from "@/lib/languages";
import { cn } from "@/lib/utils";
import { useCase } from "../CaseContext";
import { useOptionalAssistant } from "./AssistantContext";
import { guessLanguage } from "./lang";
import { chipLabel, kindMeta, targetFor, whereText } from "./sources";
import type { Citation } from "./types";

/* -------------------------------------------------------------------------- */
/* Opening a source: deep link into the right section, then close the panel    */
/* on small screens so the source is actually visible.                         */
/* -------------------------------------------------------------------------- */

export function useOpenSource() {
  const { setSection, closeAssistant } = useCase();
  const assistant = useOptionalAssistant();
  const mode = assistant?.mode;
  const setMode = assistant?.setMode;

  const open = React.useCallback(
    (c: Citation) => {
      const t = targetFor(c);
      setSection(t.section, t.params);
      if (typeof window !== "undefined" && window.matchMedia("(max-width: 1023px)").matches) closeAssistant();
      // A full-screen conversation would hide the source it just opened: step back to the side panel.
      else if (mode === "focus") setMode?.("dock");
    },
    [setSection, closeAssistant, mode, setMode],
  );
  return { open };
}

function useMedia(query: string) {
  const [matches, setMatches] = React.useState(false);
  React.useEffect(() => {
    const mq = window.matchMedia(query);
    const update = () => setMatches(mq.matches);
    update();
    mq.addEventListener("change", update);
    return () => mq.removeEventListener("change", update);
  }, [query]);
  return matches;
}

/** Touch screens can't hover, so they get a tap-to-open popover instead of a hover card. */
function useTouchOnly() {
  return useMedia("(hover: none)");
}

/* -------------------------------------------------------------------------- */
/* The quoted passage                                                          */
/* -------------------------------------------------------------------------- */

export function SourcePreview({ citation, onOpen }: { citation: Citation; onOpen: () => void }) {
  const meta = kindMeta(citation);
  const Icon = meta.icon;
  const where = whereText(citation);
  const quoteLang = languageTag(guessLanguage(citation.quote));
  return (
    <div className="space-y-2.5">
      <div className="flex items-start gap-2.5">
        <span className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-md border border-border bg-surface-muted text-fg-muted [&_svg]:size-3.5">
          <Icon />
        </span>
        <div className="min-w-0">
          <p className="truncate text-sm font-medium text-fg">{chipLabel(citation)}</p>
          {where && <p className="text-2xs text-fg-subtle">{where}</p>}
        </div>
      </div>
      {citation.quote ? (
        <blockquote
          lang={quoteLang}
          className="max-h-44 overflow-y-auto border-l-2 border-border-strong pl-3 text-sm leading-relaxed text-fg"
        >
          {citation.quote}
        </blockquote>
      ) : null}
      {citation.quote_english && citation.quote_english !== citation.quote ? (
        <p className="text-xs leading-relaxed text-fg-muted">
          <span className="font-medium text-fg-subtle">In English: </span>
          {citation.quote_english}
        </p>
      ) : null}
      <button
        type="button"
        onClick={onOpen}
        className="inline-flex items-center gap-1 rounded text-xs font-medium text-primary hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
      >
        <ArrowUpRight className="size-3" />
        {meta.open}
      </button>
    </div>
  );
}

/** Wraps any trigger so hovering (or tapping, on touch screens) shows the quoted passage. */
export function SourceHover({ citation, children }: { citation: Citation; children: React.ReactElement }) {
  const { open } = useOpenSource();
  const touch = useTouchOnly();
  const wide = useMedia("(min-width: 1024px)");
  const [hoverOpen, setHoverOpen] = React.useState(false);
  // After a click the page moves under a still pointer, which would reopen the card straight away.
  const quietUntil = React.useRef(0);
  const dismiss = () => {
    quietUntil.current = Date.now() + 1200;
    setHoverOpen(false);
  };
  const preview = (
    <SourcePreview
      citation={citation}
      onOpen={() => {
        dismiss();
        open(citation);
      }}
    />
  );

  if (touch) {
    return (
      <Popover>
        <PopoverTrigger asChild>{children}</PopoverTrigger>
        <PopoverContent className="w-[min(320px,calc(100vw-2rem))] p-3.5" align="start">
          {preview}
        </PopoverContent>
      </Popover>
    );
  }
  return (
    <HoverCard
      openDelay={120}
      closeDelay={120}
      open={hoverOpen}
      onOpenChange={(next) => {
        if (next && Date.now() < quietUntil.current) return;
        setHoverOpen(next);
      }}
    >
      <HoverCardTrigger asChild onClick={dismiss}>
        {children}
      </HoverCardTrigger>
      <HoverCardContent
        className="z-[60] w-[min(340px,calc(100vw-1.5rem))]"
        side={wide ? "left" : "bottom"}
        align="start"
        sideOffset={wide ? 12 : 6}
        collisionPadding={12}
      >
        {preview}
      </HoverCardContent>
    </HoverCard>
  );
}

/* -------------------------------------------------------------------------- */
/* Inline marker and evidence chip                                             */
/* -------------------------------------------------------------------------- */

export function CitationMarker({ citation }: { citation: Citation }) {
  const { open } = useOpenSource();
  const touch = useTouchOnly();
  return (
    <SourceHover citation={citation}>
      <button
        type="button"
        onClick={touch ? undefined : () => open(citation)}
        aria-label={`Source ${citation.marker}: ${chipLabel(citation)}`}
        className={cn(
          "mx-0.5 inline-flex h-[18px] min-w-[18px] -translate-y-px items-center justify-center rounded-full px-1 align-baseline",
          "bg-primary-soft text-2xs font-semibold tabular-nums text-primary transition-colors",
          "hover:bg-primary hover:text-primary-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
        )}
      >
        {citation.marker}
      </button>
    </SourceHover>
  );
}

export function SourceChip({ citation }: { citation: Citation }) {
  const { open } = useOpenSource();
  const touch = useTouchOnly();
  const meta = kindMeta(citation);
  const Icon = meta.icon;
  return (
    <SourceHover citation={citation}>
      <button
        type="button"
        onClick={touch ? undefined : () => open(citation)}
        aria-label={`Source ${citation.marker}: ${chipLabel(citation)}`}
        className={cn(
          "inline-flex max-w-full items-center gap-1.5 rounded-md border border-border bg-surface-muted px-2 py-1 text-xs text-fg-muted transition-colors",
          "hover:border-primary-border hover:bg-primary-soft hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
        )}
      >
        <span className="tnum font-semibold text-primary">{citation.marker}</span>
        <Icon className="size-3.5 shrink-0" aria-hidden />
        <span className="truncate">{chipLabel(citation)}</span>
      </button>
    </SourceHover>
  );
}

/** Every cited passage in full, for reading without hovering. */
export function PassageList({ citations }: { citations: Citation[] }) {
  const { open } = useOpenSource();
  return (
    <ol className="space-y-3">
      {citations.map((c) => {
        const meta = kindMeta(c);
        const where = whereText(c);
        const key = `${c.marker}:${c.passage_id ?? c.source_id ?? ""}`;
        return (
          <li key={key} className="flex gap-2.5">
            <span className="mt-0.5 inline-flex size-[18px] shrink-0 items-center justify-center rounded-full bg-primary-soft text-2xs font-semibold tabular-nums text-primary">
              {c.marker}
            </span>
            <div className="min-w-0 flex-1">
              <p className="text-xs font-medium text-fg">
                {chipLabel(c)}
                {where && <span className="font-normal text-fg-subtle"> · {where}</span>}
              </p>
              {c.quote && (
                <p
                  lang={languageTag(guessLanguage(c.quote))}
                  className="mt-1 border-l-2 border-border-strong pl-2.5 text-sm leading-relaxed text-fg"
                >
                  {c.quote}
                </p>
              )}
              {c.quote_english && c.quote_english !== c.quote && (
                <p className="mt-1 text-xs leading-relaxed text-fg-muted">
                  <span className="font-medium text-fg-subtle">In English: </span>
                  {c.quote_english}
                </p>
              )}
              <button
                type="button"
                onClick={() => open(c)}
                className="mt-1 inline-flex items-center gap-1 rounded text-xs font-medium text-primary hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              >
                <ArrowUpRight className="size-3" />
                {meta.open}
              </button>
            </div>
          </li>
        );
      })}
    </ol>
  );
}
