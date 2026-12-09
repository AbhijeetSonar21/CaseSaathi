"use client";

import * as React from "react";
import { ExternalLink, Globe, Loader2, Search } from "lucide-react";
import { Badge, Button, Notice } from "@/components/ui";
import { VoiceInput } from "@/components/voice";
import { cn, formatDateTime } from "@/lib/utils";
import { useResearch } from "./useInsights";
import type { ResearchResult } from "./types";

function hostOf(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return "";
  }
}

function Result({ result }: { result: ResearchResult }) {
  if (!result.available) {
    return (
      <Notice tone="info" icon={<Globe />} title="Web research isn't available right now">
        {result.message || "Web research needs the cloud to be on."}
      </Notice>
    );
  }
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 text-xs text-fg-subtle">
        <span>{result.label || "From the web · verify before relying"}</span>
        {result.sample && (
          <Badge tone="warning" size="sm">
            Sample results (Demo Mode)
          </Badge>
        )}
        {result.generated_at && <span className="tnum">{formatDateTime(result.generated_at)}</span>}
      </div>
      {result.query && (
        <p className="text-sm text-fg-subtle">
          Looked for: <span className="text-fg-muted">{result.query}</span>
        </p>
      )}
      {result.summary && <p className="max-w-[72ch] whitespace-pre-line text-sm leading-relaxed text-fg">{result.summary}</p>}
      {result.sources.length > 0 ? (
        <ul className="divide-y divide-border">
          {result.sources.map((s, i) => (
            <li key={`${s.url}-${i}`}>
              <a
                href={s.url}
                target="_blank"
                rel="noopener noreferrer"
                className="group -mx-2 flex items-start gap-2.5 rounded-lg px-2 py-2.5 transition-colors hover:bg-surface-sunken/70 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              >
                <ExternalLink className="mt-0.5 size-3.5 shrink-0 text-fg-subtle group-hover:text-primary" aria-hidden />
                <span className="min-w-0">
                  <span className="block truncate text-sm font-medium text-primary group-hover:underline">{s.title || hostOf(s.url) || s.url}</span>
                  <span className="block truncate text-xs text-fg-subtle">{hostOf(s.url) || s.url}</span>
                </span>
                <span className="sr-only">(opens in a new tab)</span>
              </a>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-fg-subtle">No public sources came back for this search.</p>
      )}
    </div>
  );
}

/** "Research on the web": only runs when asked. Reported judgments and public sources, labelled as outside material. */
export function ResearchPanel({ caseId }: { caseId: string }) {
  const { earlier, shown, setCurrent, running, error, run } = useResearch(caseId, true);
  const [query, setQuery] = React.useState("");

  const submit = (e?: React.FormEvent) => {
    e?.preventDefault();
    if (!running) void run(query);
  };

  const others = earlier.filter((r) => r.id !== shown?.id && r.available).slice(0, 4);

  return (
    <div className="space-y-4">
      <form onSubmit={submit} className="flex flex-col gap-2 sm:flex-row sm:items-center">
        <VoiceInput
          value={query}
          onValueChange={setQuery}
          contextHint="qa"
          placeholder="What should we look for? Leave empty to use this matter's main issues"
          aria-label="What to research on the web"
          className="min-w-0 flex-1"
          disabled={running}
        />
        <Button type="submit" variant="secondary" disabled={running} className="sm:shrink-0">
          {running ? <Loader2 className="animate-spin" /> : <Search />}
          {running ? "Searching…" : "Research on the web"}
        </Button>
      </form>

      {running && (
        <p className="flex items-center gap-2 text-sm text-fg-subtle" role="status">
          <Loader2 className="size-4 animate-spin" aria-hidden /> Looking through reported judgments and public sources…
        </p>
      )}
      {error && !running && (
        <Notice tone="danger" title="Couldn't search just now" action={<Button size="sm" variant="secondary" onClick={() => submit()}>Try again</Button>}>
          {error}
        </Notice>
      )}

      {shown && !running && <Result result={shown} />}

      {others.length > 0 && !running && (
        <div className="flex flex-wrap items-center gap-1.5 text-xs">
          <span className="text-fg-subtle">Earlier searches:</span>
          {others.map((r) => (
            <button
              key={r.id}
              type="button"
              onClick={() => setCurrent(r)}
              className={cn(
                "max-w-[220px] truncate rounded-md bg-surface-sunken px-2 py-1 text-fg-muted transition-colors",
                "hover:bg-border hover:text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
              )}
              title={r.query}
            >
              {r.query || "Main issues"}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
