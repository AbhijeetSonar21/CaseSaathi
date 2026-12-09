"use client";

import * as React from "react";
import { Wand2 } from "lucide-react";
import { cn } from "@/lib/utils";
import { Button, Checkbox, Notice, Segmented } from "@/components/ui";
import { AiLabel } from "@/components/common/AiLabel";
import { DiffText } from "@/components/editor/DiffText";
import { VoiceTextarea } from "@/components/voice";
import { DocApiError, draftErrorMessage, reviseDraft } from "@/components/documents/draft-api";
import { plainNotes } from "@/components/documents/draft-notes";
import { blockLabel, revisableContainers } from "@/components/documents/ir-utils";
import type { DocIR, ReviseChange } from "@/components/documents/draft-types";

const CHUNK = 12;

/** Something to run as soon as the panel opens (for example "translate the English paragraphs"). */
export interface ReviseJob {
  nonce: number;
  action: "translate";
  target_language: string;
  /** Paragraph or prayer-item ids. */
  ids: string[];
  /** Shown in History, e.g. "Translated into Hindi". */
  label: string;
}

interface Run {
  ids: string[];
  action: "custom" | "translate";
  instruction?: string;
  target_language?: string;
  label: string;
}

const QUICK = [
  "Make the tone more formal",
  "Make it shorter",
  "Use simpler words",
  "Fix grammar and spelling",
];

/**
 * "Revise the document": one instruction (typed or spoken) applied to every paragraph, or to the ones
 * you pick. The suggestions are shown against the original; nothing changes until you accept.
 */
export function RevisePanel({
  caseId,
  draftId,
  ir,
  language,
  disabled,
  flush,
  getVersion,
  onApply,
  onGo,
  onStale,
  job,
  onJobTaken,
}: {
  caseId: string;
  draftId: string;
  ir: DocIR;
  language: string;
  disabled?: boolean;
  flush: () => Promise<boolean>;
  getVersion: () => number;
  onApply: (changes: ReviseChange[], instruction: string) => void;
  onGo: (blockId: string) => void;
  /** The draft was changed elsewhere since it was opened. */
  onStale?: () => void;
  job?: ReviseJob | null;
  /** The job has started: the editor can forget it. */
  onJobTaken?: () => void;
}) {
  const [instruction, setInstruction] = React.useState("");
  const [scope, setScope] = React.useState<"all" | "pick">("all");
  const [picked, setPicked] = React.useState<Set<string>>(new Set());
  const [busy, setBusy] = React.useState<string | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [result, setResult] = React.useState<{ changes: ReviseChange[]; instruction: string; skipped: number } | null>(null);
  const [chosen, setChosen] = React.useState<Set<string>>(new Set());
  const abort = React.useRef<AbortController | null>(null);
  React.useEffect(() => () => abort.current?.abort(), []);

  const containers = React.useMemo(() => revisableContainers(ir), [ir]);
  const targets = scope === "all" ? containers : containers.filter((c) => picked.has(c.id));

  const lastRun = React.useRef<Run | null>(null);

  const execute = async (r: Run) => {
    if (!r.ids.length) return;
    lastRun.current = r;
    setError(null);
    setResult(null);
    setBusy("Getting ready…");
    abort.current?.abort();
    const ctrl = new AbortController();
    abort.current = ctrl;
    const verb = r.action === "translate" ? "Translating" : "Reviewing";
    try {
      if (!(await flush())) throw new Error("Your latest changes couldn't be saved yet. Try again in a moment.");
      const all: ReviseChange[] = [];
      for (let i = 0; i < r.ids.length; i += CHUNK) {
        const part = r.ids.slice(i, i + CHUNK);
        setBusy(r.ids.length > CHUNK ? `${verb} paragraphs ${i + 1}–${i + part.length} of ${r.ids.length}…` : `${verb} the document…`);
        const res = await reviseDraft(
          caseId,
          draftId,
          { base_version: getVersion(), block_ids: part, action: r.action, ...(r.instruction ? { instruction: r.instruction } : {}), ...(r.target_language ? { target_language: r.target_language } : {}) },
          ctrl.signal,
        );
        all.push(...res.changes);
      }
      if (ctrl.signal.aborted) return;
      const changed = all.filter((c) => !c.unchanged && c.proposed.trim() !== c.original.trim());
      setResult({ changes: changed, instruction: r.label, skipped: all.length - changed.length });
      setChosen(new Set(changed.map((c) => c.container_id)));
    } catch (err) {
      if (ctrl.signal.aborted) return;
      if (err instanceof DocApiError && err.isStale) onStale?.();
      setError(draftErrorMessage(err, "Couldn't revise the document. Please try again."));
    } finally {
      setBusy(null);
    }
  };

  const run = () => {
    const ins = instruction.trim();
    if (!ins || !targets.length) return;
    void execute({ ids: targets.map((t) => t.id), action: "custom", instruction: ins, label: ins });
  };

  // A job handed over by another part of the editor starts once.
  const handled = React.useRef<number | null>(null);
  React.useEffect(() => {
    if (!job || handled.current === job.nonce) return;
    handled.current = job.nonce;
    onJobTaken?.();
    void execute({ ids: job.ids, action: job.action, target_language: job.target_language, label: job.label });
    // A remount (React's development double run) must be able to start it again.
    return () => {
      handled.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [job]);

  const apply = () => {
    if (!result) return;
    const picks = result.changes.filter((c) => chosen.has(c.container_id));
    if (!picks.length) return;
    onApply(picks, result.instruction);
    setResult(null);
    setInstruction("");
  };

  return (
    <div className="space-y-4 px-4 py-4">
      <div>
        <p className="text-sm font-semibold text-fg">Revise with an instruction</p>
        <p className="mt-0.5 text-xs text-fg-subtle">Say or type what should change. You will see every change against the original before anything is applied.</p>
      </div>

      <VoiceTextarea
        value={instruction}
        onValueChange={setInstruction}
        contextHint="edit"
        languageHint={language}
        output="spoken"
        placeholder="For example: make paragraphs 3 to 5 more formal, or add that the notice was never received."
        rows={4}
        disabled={disabled || !!busy}
        aria-label="What should change"
        maxLength={1500}
      />

      <div className="flex flex-wrap gap-1.5">
        {QUICK.map((q) => (
          <button
            key={q}
            type="button"
            disabled={disabled || !!busy}
            onClick={() => setInstruction(q)}
            className="rounded-full border border-border bg-surface px-2.5 py-1 text-xs text-fg-muted transition-colors hover:border-border-strong hover:bg-surface-muted hover:text-fg disabled:opacity-50"
          >
            {q}
          </button>
        ))}
      </div>

      <div className="space-y-2">
        <Segmented
          value={scope}
          onValueChange={setScope}
          options={[
            { value: "all", label: `Whole document (${containers.length})` },
            { value: "pick", label: "Choose paragraphs" },
          ]}
          aria-label="What to revise"
        />
        {scope === "pick" && (
          <ul className="scroll-thin max-h-56 space-y-0.5 overflow-y-auto rounded-lg border border-border p-1">
            {containers.map((c) => (
              <li key={c.id}>
                <label className="flex cursor-pointer items-start gap-2 rounded-md px-2 py-1.5 hover:bg-surface-sunken">
                  <Checkbox
                    checked={picked.has(c.id)}
                    onCheckedChange={(v) =>
                      setPicked((s) => {
                        const n = new Set(s);
                        if (v) n.add(c.id);
                        else n.delete(c.id);
                        return n;
                      })
                    }
                    className="mt-0.5"
                    aria-label={blockLabel(ir, c.id)}
                  />
                  <span className="min-w-0 text-xs">
                    <span className="font-medium text-fg">{blockLabel(ir, c.id)}</span>
                    <span className="block truncate text-fg-subtle" lang={language}>
                      {c.text}
                    </span>
                  </span>
                </label>
              </li>
            ))}
          </ul>
        )}
      </div>

      <Button variant="secondary" onClick={() => void run()} disabled={disabled || !instruction.trim() || !targets.length} loading={!!busy} className="w-full">
        <Wand2 />
        {busy ?? "Suggest changes"}
      </Button>

      {error && (
        <Notice
          tone="danger"
          title="Couldn't revise the document"
          action={
            <Button size="sm" variant="secondary" onClick={() => (lastRun.current ? void execute(lastRun.current) : run())}>
              Try again
            </Button>
          }
        >
          {error}
        </Notice>
      )}

      {result && (
        <div className="space-y-3 border-t border-border pt-4">
          {result.changes.length === 0 ? (
            <Notice tone="neutral" title="Nothing needed to change">
              The instruction didn&apos;t change any paragraph. Try saying it a different way.
            </Notice>
          ) : (
            <>
              <div className="flex items-center justify-between gap-2">
                <p className="text-sm font-semibold text-fg">
                  {result.changes.length} {result.changes.length === 1 ? "change" : "changes"} suggested
                </p>
                <AiLabel compact />
              </div>
              <ul className="space-y-2">
                {result.changes.map((c) => {
                  const on = chosen.has(c.container_id);
                  return (
                    <li key={c.container_id} className={cn("rounded-lg border bg-surface p-2.5 transition-colors", on ? "border-primary/40" : "border-border opacity-70")}>
                      <div className="mb-1.5 flex items-center gap-2">
                        <Checkbox
                          checked={on}
                          onCheckedChange={(v) =>
                            setChosen((s) => {
                              const n = new Set(s);
                              if (v) n.add(c.container_id);
                              else n.delete(c.container_id);
                              return n;
                            })
                          }
                          aria-label={`Apply the change to ${blockLabel(ir, c.container_id)}`}
                        />
                        <button type="button" onClick={() => onGo(c.block_id)} className="text-xs font-semibold text-fg hover:text-primary">
                          {blockLabel(ir, c.container_id)}
                        </button>
                      </div>
                      <DiffText before={c.original} after={c.proposed} lang={language} className="text-xs leading-5" />
                      {[...plainNotes(c.warnings), ...c.lint.map((l) => l.message)].slice(0, 3).map((w, i) => (
                        <p key={i} className="mt-1 text-2xs text-warning">
                          {w}
                        </p>
                      ))}
                    </li>
                  );
                })}
              </ul>
              <div className="flex items-center justify-end gap-2">
                <Button variant="ghost" size="sm" onClick={() => setResult(null)}>
                  Discard
                </Button>
                <Button variant="soft" size="sm" onClick={apply} disabled={!chosen.size}>
                  Apply {chosen.size === result.changes.length ? "all" : chosen.size}
                </Button>
              </div>
            </>
          )}
        </div>
      )}
    </div>
  );
}
