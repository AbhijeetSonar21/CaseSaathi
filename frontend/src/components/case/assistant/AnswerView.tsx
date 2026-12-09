"use client";

import * as React from "react";
import { Check, ChevronDown, Copy, FileText, ListChecks, RotateCcw, Scale, SearchX, UserRoundCheck } from "lucide-react";
import { AiLabel, SupportBadge } from "@/components/common/AiLabel";
import { Button, Notice, toast } from "@/components/ui";
import { copyText } from "@/lib/api";
import { languageTag } from "@/lib/languages";
import { cn } from "@/lib/utils";
import { useCase } from "../CaseContext";
import { AddToCase } from "./AddToCase";
import { guessLanguage } from "./lang";
import { CitationMarker, PassageList, SourceChip } from "./SourceChip";
import { scopeLabel } from "./scope";
import { chipLabel } from "./sources";
import { stripMarkers, type Answer, type Citation, type Turn } from "./types";

// the standard "not found" lines (whole case, one document; English and the Indian languages) are said by the card itself
const STANDARD_NOT_FOUND =
  /^(not found in the records\.?\s*confirm with the client\.?|not found in this document\.?|इस दस्तावेज़ में नहीं मिला।?|या दस्तऐवजात आढळले नाही\.?|ఈ పత్రంలో కనుగొనబడలేదు\.?|இந்த ஆவணத்தில் கிடைக்கவில்லை\.?)$/i;

/* -------------------------------------------------------------------------- */
/* Waiting for an answer                                                       */
/* -------------------------------------------------------------------------- */

const STAGES: [number, string][] = [
  [0, "Reading the case file…"],
  [3, "Finding the passages that matter…"],
  [8, "Checking the answer against the sources…"],
  [16, "Still working. Questions that span several records take a little longer…"],
];

export function ThinkingLine({ className }: { className?: string }) {
  const [seconds, setSeconds] = React.useState(0);
  React.useEffect(() => {
    const t = window.setInterval(() => setSeconds((s) => s + 1), 1000);
    return () => window.clearInterval(t);
  }, []);
  const label = [...STAGES].reverse().find(([from]) => seconds >= from)?.[1] ?? STAGES[0][1];
  return (
    <div role="status" aria-live="polite" className={cn("flex items-center gap-2.5 py-1 text-sm text-fg-subtle", className)}>
      <span className="flex gap-1" aria-hidden>
        {[0, 1, 2].map((i) => (
          <span key={i} className="size-1.5 animate-pulse rounded-full bg-fg-faint" style={{ animationDelay: `${i * 180}ms` }} />
        ))}
      </span>
      <span>{label}</span>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* The answer text with its numbered markers                                   */
/* -------------------------------------------------------------------------- */

const MARKER_GROUP = /(\[\d+\](?:[\s,;]*\[\d+\])*)/g;
/** Internal reference tags ("[E1]", "[E1, E2]", "(E3)") that must never reach the reader. */
const RAW_REFS = /\s*[\[(]\s*E\d+(?:\s*[,;]\s*E?\d+)*\s*[\])]/g;

function RichAnswer({ text, citations, lang }: { text: string; citations: Citation[]; lang: string }) {
  const byMarker = React.useMemo(() => new Map(citations.map((c) => [c.marker, c])), [citations]);
  const clean = React.useMemo(() => text.replace(RAW_REFS, "").replace(/\s+([.,;:!?।])/g, "$1"), [text]);
  const nodes = clean.split(MARKER_GROUP).map((part, i) => {
    if (i % 2 === 0) return <React.Fragment key={i}>{part}</React.Fragment>;
    const numbers = Array.from(new Set((part.match(/\d+/g) ?? []).map(Number)));
    return (
      <span key={i} className="whitespace-nowrap">
        {numbers.map((n) => {
          const c = byMarker.get(n);
          return c ? <CitationMarker key={n} citation={c} /> : null;
        })}
      </span>
    );
  });
  return (
    <p lang={languageTag(lang)} className="whitespace-pre-line text-md leading-[1.65rem] text-fg">
      {nodes}
    </p>
  );
}

/* -------------------------------------------------------------------------- */
/* Pieces of an answer                                                         */
/* -------------------------------------------------------------------------- */

function sourcesLine(citations: Citation[]) {
  return citations.map((c) => `[${c.marker}] ${chipLabel(c)}`).join("; ");
}

function AnswerActions({ question, answer, canWrite }: { question: string; answer: Answer; canWrite: boolean }) {
  const [copied, setCopied] = React.useState(false);
  const clean = stripMarkers(answer.text);
  const copy = async () => {
    const body = answer.citations.length ? `${clean}\n\nSources: ${sourcesLine(answer.citations)}` : clean;
    const ok = await copyText(body);
    if (ok) {
      setCopied(true);
      toast.success("Answer copied", { description: answer.citations.length ? "Sources are included." : undefined });
      window.setTimeout(() => setCopied(false), 2000);
    } else {
      toast.error("Couldn't copy", { description: "Select the text and copy it manually." });
    }
  };
  return (
    <div className="flex flex-wrap items-center gap-0.5">
      <Button variant="ghost" size="xs" className="text-fg-muted" onClick={() => void copy()}>
        {copied ? <Check className="text-success" /> : <Copy />}
        {copied ? "Copied" : "Copy"}
      </Button>
      {canWrite && (
        <>
          <AddToCase kind="task" defaultText={`Follow up: ${question}`.slice(0, 200)} note="Added from an answer in Ask about this case" />
          <AddToCase kind="fact" defaultText={clean} note={`Added from an answer to: ${question.slice(0, 160)}`} />
        </>
      )}
    </div>
  );
}

function NotFound({ turn, answer, canWrite }: { turn: Turn; answer: Answer; canWrite: boolean }) {
  const { setSection } = useCase();
  const extra = answer.text && !STANDARD_NOT_FOUND.test(answer.text) ? answer.text : null;
  return (
    <div className="rounded-xl border border-border bg-surface-muted p-4">
      <div className="flex items-start gap-3">
        <span className="mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-lg border border-border bg-surface text-fg-subtle [&_svg]:size-4">
          <SearchX />
        </span>
        <div className="min-w-0 flex-1">
          {turn.scope?.kind === "document" ? (
            <>
              <p className="text-sm font-semibold text-fg">Not found in this document</p>
              <p className="mt-1 text-sm leading-relaxed text-fg-muted">
                {turn.scope.name} doesn&apos;t answer this. Ask the whole case instead, or confirm it with the client.
              </p>
            </>
          ) : (
            <>
              <p className="text-sm font-semibold text-fg">Not found in this case&apos;s records</p>
              <p className="mt-1 text-sm leading-relaxed text-fg-muted">
                The consultations, documents, verified facts and hearings on file don&apos;t answer this. Confirm it with the client rather than
                relying on a guess.
              </p>
            </>
          )}
          {extra && (
            <p lang={languageTag(answer.language)} className="mt-2 whitespace-pre-line text-sm text-fg">
              {extra}
            </p>
          )}
          <p className="mt-3 text-xs font-medium text-fg-subtle">What you can try</p>
          <ul className="mt-1 list-disc space-y-0.5 pl-4 text-xs text-fg-muted">
            <li>Ask again with a name, date, amount or document title.</li>
            <li>Check facts still waiting for verification. Only verified facts are searched.</li>
            <li>Upload the document that would hold the answer.</li>
          </ul>
          <div className="-ml-2.5 mt-2 flex flex-wrap gap-x-1 gap-y-0.5">
            {canWrite && (
              <AddToCase
                kind="task"
                size="sm"
                label="Add a task to confirm"
                defaultText={`Confirm with client: ${turn.question}`.slice(0, 200)}
                note="Added from a question with no answer in the records"
              />
            )}
            <Button variant="ghost" size="sm" className="text-fg-muted" onClick={() => setSection("facts")}>
              <ListChecks />
              Review unverified facts
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}

function FollowUps({ items, onAsk }: { items: string[]; onAsk: (q: string) => void }) {
  if (!items.length) return null;
  return (
    <div>
      <p className="mb-1.5 text-2xs font-semibold uppercase tracking-wider text-fg-faint">Ask next</p>
      <div className="flex flex-wrap gap-1.5">
        {items.map((q) => (
          <button
            key={q}
            type="button"
            onClick={() => onAsk(q)}
            lang={languageTag(guessLanguage(q))}
            className="rounded-full border border-border bg-surface px-3 py-1 text-left text-xs text-fg-muted transition-colors hover:border-primary-border hover:bg-primary-soft hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            {q}
          </button>
        ))}
      </div>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* One question and its answer                                                 */
/* -------------------------------------------------------------------------- */

export function TurnView({
  turn,
  onAsk,
  onRetry,
  showFollowUps = true,
  readOnly,
}: {
  turn: Turn;
  onAsk: (q: string) => void;
  onRetry: () => void;
  showFollowUps?: boolean;
  readOnly?: boolean;
}) {
  const [passages, setPassages] = React.useState(false);
  const a = turn.answer;
  const canWrite = !readOnly;

  return (
    <article className="space-y-3" aria-label={`Question: ${turn.question}`}>
      <div className="flex flex-col items-end gap-1">
        {turn.scope && turn.scope.kind !== "case" && (
          <span className="inline-flex max-w-[88%] items-center gap-1 text-2xs text-fg-subtle">
            {turn.scope.kind === "document" ? <FileText className="size-3 shrink-0" aria-hidden /> : <UserRoundCheck className="size-3 shrink-0" aria-hidden />}
            <span className="truncate">{scopeLabel(turn.scope)}</span>
          </span>
        )}
        <p
          lang={languageTag(guessLanguage(turn.question))}
          className="max-w-[88%] whitespace-pre-wrap rounded-2xl rounded-br-md border border-border bg-surface-sunken px-3.5 py-2 text-sm leading-relaxed text-fg"
        >
          {turn.question}
        </p>
      </div>

      {turn.status === "loading" && <ThinkingLine />}

      {turn.status === "error" && (
        <Notice
          tone="danger"
          title="Couldn't get an answer"
          action={
            <Button size="xs" variant="secondary" onClick={onRetry}>
              <RotateCcw />
              Retry
            </Button>
          }
        >
          {turn.error}
        </Notice>
      )}

      {turn.status === "done" && a && a.outcome === "not_found" && <NotFound turn={turn} answer={a} canWrite={canWrite} />}

      {turn.status === "done" && a && a.outcome === "out_of_scope" && (
        <Notice tone="neutral" icon={<Scale />} title="That is for the advocate to decide">
          <span lang={languageTag(a.language)}>{a.text}</span>
        </Notice>
      )}

      {turn.status === "done" && a && a.outcome === "answered" && (
        <div className="space-y-3 animate-in fade-in-0 slide-in-from-bottom-1 duration-300">
          <RichAnswer text={a.text} citations={a.citations} lang={a.language} />

          {a.citations.length > 0 && (
            <div className="space-y-2">
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="mr-0.5 text-2xs font-semibold uppercase tracking-wider text-fg-faint">Sources</span>
                {a.citations.map((c) => (
                  <SourceChip key={`${c.marker}-${c.passage_id ?? c.source_id}`} citation={c} />
                ))}
              </div>
              <button
                type="button"
                onClick={() => setPassages((v) => !v)}
                aria-expanded={passages}
                className="inline-flex items-center gap-1 rounded text-xs text-fg-subtle hover:text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              >
                <ChevronDown className={cn("size-3.5 transition-transform", passages && "rotate-180")} />
                {passages ? "Hide quoted passages" : "Show quoted passages"}
              </button>
              {passages && (
                <div className="rounded-lg border border-border bg-surface-muted p-3">
                  <PassageList citations={a.citations} />
                </div>
              )}
            </div>
          )}

          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <SupportBadge level={a.support} />
            {a.supportNote && <span className="text-2xs text-fg-subtle">{a.supportNote}</span>}
          </div>

          <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
            <AnswerActions question={turn.question} answer={a} canWrite={canWrite} />
            <AiLabel />
          </div>

          {showFollowUps && <FollowUps items={a.followUps} onAsk={onAsk} />}
        </div>
      )}
    </article>
  );
}
