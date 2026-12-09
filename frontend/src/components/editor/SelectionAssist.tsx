"use client";

import * as React from "react";
import { createPortal } from "react-dom";
import type { Editor } from "@tiptap/react";
import { TextSelection } from "@tiptap/pm/state";
import { autoUpdate, computePosition, flip, offset, shift, type VirtualElement } from "@floating-ui/dom";
import {
  ArrowUp,
  Check,
  ChevronDown,
  Languages,
  Loader2,
  Mic,
  MoreHorizontal,
  RotateCcw,
  Sparkles,
  Square,
  X,
} from "lucide-react";
import { errorMessage } from "@/lib/api";
import { languageLabel, useLanguages } from "@/lib/languages";
import { cn } from "@/lib/utils";
import {
  Button,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
  Kbd,
  Notice,
  Segmented,
  Tooltip,
} from "@/components/ui";
import { DictateButton, LevelMeter, useDictation } from "@/components/voice";
import { DiffText, changedWordCount } from "./DiffText";
import { selectionLockKey } from "./SelectionLock";
import {
  MAX_REWRITE_CHARS,
  QUICK_ACTIONS,
  requestRewrite,
  requestRewriteInParts,
  type EditorSurface,
  type RewriteAction,
  type SuggestionFetcher,
} from "./rewrite";

export interface AcceptedEdit {
  action: RewriteAction;
  instruction?: string;
  target_language?: string;
  original: string;
  replacement: string;
  /** The whole text was changed, not a selection. */
  whole?: boolean;
}

/** What the editor around it can ask of the assistant. */
export interface SelectionAssistHandle {
  /**
   * "Change this…": opens the instruction box for the selected text, or for the whole text when nothing is selected.
   * Same box, same comparison (Accept, Retry, Discard) either way.
   */
  change: () => void;
}

interface Props {
  editor: Editor | null;
  caseId?: string;
  surface?: EditorSurface;
  languageHint?: string;
  fetchSuggestion?: SuggestionFetcher;
  onAccepted?: (edit: AcceptedEdit) => void;
  /** Extra context for document editors (e.g. block id); passed through to the fetcher via instruction metadata. */
  disabled?: boolean;
}

type Phase = "idle" | "toolbar" | "instruct" | "loading" | "suggestion" | "error";

interface Pending {
  action: RewriteAction;
  instruction?: string;
  target_language?: string;
  label: string;
}

function actionLabel(p: Pending) {
  if (p.action === "custom") return p.instruction ? `“${p.instruction}”` : "Your change";
  if (p.action === "translate") return `Translate to ${languageLabel(p.target_language)}`;
  if (p.action === "spoken") return "Dictated replacement";
  return p.label;
}

function toDoc(text: string) {
  const lines = text.replace(/\r\n/g, "\n").split("\n");
  return { type: "doc", content: lines.map((l) => ({ type: "paragraph", content: l ? [{ type: "text", text: l }] : [] })) };
}

function toInsertContent(text: string) {
  const lines = text.replace(/\r\n/g, "\n").split("\n");
  if (lines.length === 1) return [{ type: "text", text: lines[0] }];
  return lines.map((l) => ({ type: "paragraph", content: l ? [{ type: "text", text: l }] : [] }));
}

export const SelectionAssist = React.forwardRef<SelectionAssistHandle, Props>(function SelectionAssist(
  { editor, caseId, surface = "other", languageHint, fetchSuggestion = requestRewrite, onAccepted, disabled },
  handleRef,
) {
  const languages = useLanguages();
  const [phase, setPhase] = React.useState<Phase>("idle");
  const [instruction, setInstruction] = React.useState("");
  const [pending, setPending] = React.useState<Pending | null>(null);
  const [original, setOriginal] = React.useState("");
  const [replacement, setReplacement] = React.useState("");
  const [warnings, setWarnings] = React.useState<string[]>([]);
  const [notes, setNotes] = React.useState<string[]>([]);
  const [error, setError] = React.useState<string | null>(null);
  const [view, setView] = React.useState<"changes" | "result">("changes");
  const [container, setContainer] = React.useState<HTMLElement | null>(null);
  /** The change applies to the whole text, not to a selection. */
  const [whole, setWhole] = React.useState(false);
  const wholeRef = React.useRef(false);
  wholeRef.current = whole;
  const [progress, setProgress] = React.useState<{ part: number; total: number } | null>(null);
  const [parts, setParts] = React.useState(1);

  const floatingRef = React.useRef<HTMLDivElement | null>(null);
  const abortRef = React.useRef<AbortController | null>(null);
  const phaseRef = React.useRef<Phase>("idle");
  phaseRef.current = phase;

  /* ---------------- range helpers ---------------- */
  const getRange = React.useCallback((): { from: number; to: number } | null => {
    if (!editor) return null;
    const locked = selectionLockKey.getState(editor.state);
    if (locked) return locked;
    const { from, to } = editor.state.selection;
    return from < to ? { from, to } : null;
  }, [editor]);

  const lock = React.useCallback(() => {
    if (!editor) return null;
    const r = getRange();
    if (r && !selectionLockKey.getState(editor.state)) editor.commands.lockRange(r.from, r.to);
    return r;
  }, [editor, getRange]);

  const reset = React.useCallback(
    (refocus = true) => {
      abortRef.current?.abort();
      if (editor && !editor.isDestroyed) {
        const r = selectionLockKey.getState(editor.state);
        editor.commands.unlockRange();
        // Never leave the whole text selected: the next keystroke would replace all of it.
        if (refocus && r) {
          if (wholeRef.current) editor.chain().focus().run();
          else editor.chain().focus().setTextSelection(r).run();
        }
      }
      setWhole(false);
      setProgress(null);
      setPhase("idle");
      setInstruction("");
      setPending(null);
      setWarnings([]);
      setError(null);
      setView("changes");
    },
    [editor],
  );

  /* ---------------- show/hide on selection ---------------- */
  React.useEffect(() => {
    if (!editor) return;
    setContainer((editor.view.dom.closest("[role='dialog']") as HTMLElement) || document.body);
    const update = () => {
      if (["instruct", "loading", "suggestion", "error"].includes(phaseRef.current)) return;
      const { from, to, empty } = editor.state.selection;
      const text = empty ? "" : editor.state.doc.textBetween(from, to, " ").trim();
      const show = editor.isEditable && !disabled && editor.isFocused && text.length >= 2;
      setPhase(show ? "toolbar" : "idle");
    };
    const onBlur = ({ event }: { event: FocusEvent }) => {
      const next = event.relatedTarget as Node | null;
      if (next && floatingRef.current?.contains(next)) return;
      if (phaseRef.current === "toolbar") setTimeout(() => phaseRef.current === "toolbar" && !editor.isFocused && setPhase("idle"), 120);
    };
    editor.on("selectionUpdate", update);
    editor.on("focus", update);
    editor.on("blur", onBlur);
    return () => {
      editor.off("selectionUpdate", update);
      editor.off("focus", update);
      editor.off("blur", onBlur);
    };
  }, [editor, disabled]);

  /* ---------------- positioning ---------------- */
  React.useLayoutEffect(() => {
    if (!editor || phase === "idle" || !floatingRef.current) return;
    const el = floatingRef.current;
    const wrapper = whole ? (editor.view.dom.closest(".cs-editor") as HTMLElement | null) : null;
    const virtual: VirtualElement = wrapper
      ? {
          // The whole text: sit just under the editor (or over it when there is no room), not beside the words.
          getBoundingClientRect: () => {
            const r = wrapper.getBoundingClientRect();
            const bottom = Math.min(r.bottom, window.innerHeight);
            return new DOMRect(r.left, Math.max(0, bottom - 2), r.width, 2);
          },
        }
      : {
      getBoundingClientRect: () => {
        const r = getRange();
        if (!r || editor.isDestroyed) return new DOMRect();
        const start = editor.view.coordsAtPos(r.from);
        const end = editor.view.coordsAtPos(r.to);
        const left = Math.min(start.left, end.left);
        const right = Math.max(start.right, end.right);
        return new DOMRect(left, start.top, Math.max(1, right - left), end.bottom - start.top);
      },
    };
    const placement = phase === "toolbar" && !whole ? "top" : "bottom-start";
    const run = () =>
      computePosition(virtual, el, {
        placement,
        strategy: "fixed",
        middleware: [offset(8), flip({ padding: 12 }), shift({ padding: 12 })],
      }).then(({ x, y }) => {
        Object.assign(el.style, { left: `${x}px`, top: `${y}px`, visibility: "visible" });
      });
    const cleanup = autoUpdate(virtual, el, run, { animationFrame: false });
    // The reference is the text selection, which autoUpdate can't observe: follow it explicitly.
    const follow = () => requestAnimationFrame(() => void run());
    editor.on("selectionUpdate", follow);
    editor.on("update", follow);
    return () => {
      cleanup();
      editor.off("selectionUpdate", follow);
      editor.off("update", follow);
    };
  }, [editor, phase, getRange, whole]);

  /* ---------------- keyboard ---------------- */
  React.useEffect(() => {
    if (phase === "idle" || phase === "toolbar") return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        reset();
      }
      if (phase === "suggestion" && e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
        e.preventDefault();
        accept();
      }
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [phase]);

  // Close the suggestion if the user clicks elsewhere in the editor.
  React.useEffect(() => {
    if (!editor || (phase !== "suggestion" && phase !== "error" && phase !== "instruct")) return;
    const onDown = (e: MouseEvent) => {
      const t = e.target as Node;
      if (floatingRef.current?.contains(t)) return;
      if ((t as HTMLElement)?.closest?.("[data-radix-popper-content-wrapper]")) return;
      reset(false);
    };
    document.addEventListener("mousedown", onDown, true);
    return () => document.removeEventListener("mousedown", onDown, true);
  }, [editor, phase, reset]);

  /* ---------------- actions ---------------- */
  const run = async (p: Pending) => {
    if (!editor) return;
    const r = lock();
    if (!r) return;
    const doc = editor.state.doc;
    const text = doc.textBetween(r.from, r.to, "\n");
    const before = whole ? "" : doc.textBetween(Math.max(0, r.from - 800), r.from, "\n");
    const after = whole ? "" : doc.textBetween(r.to, Math.min(doc.content.size, r.to + 800), "\n");
    setPending(p);
    setProgress(null);
    setParts(1);
    setOriginal(text);
    setWarnings([]);
    setNotes([]);
    setError(null);
    setPhase("loading");
    abortRef.current?.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    try {
      const req = { text, before, after, action: p.action, instruction: p.instruction, target_language: p.target_language, case_id: caseId, surface };
      // A very long text is changed part by part and put back together.
      const res =
        text.length > MAX_REWRITE_CHARS
          ? await requestRewriteInParts(fetchSuggestion, req, ctrl.signal, (part, total) => setProgress({ part, total }))
          : await fetchSuggestion(req, ctrl.signal);
      if (ctrl.signal.aborted) return;
      if (!res.replacement) throw new Error("No suggestion came back. Try rewording your request.");
      setParts("parts" in res && typeof res.parts === "number" ? res.parts : 1);
      setProgress(null);
      setReplacement(res.replacement);
      setNotes(res.notes ?? []);
      setWarnings(res.warnings ?? []);
      setView(p.action === "translate" ? "result" : "changes");
      setPhase("suggestion");
    } catch (err) {
      if (ctrl.signal.aborted) return;
      setError(errorMessage(err, "Couldn't get a suggestion. Please try again."));
      setPhase("error");
    }
  };

  const accept = () => {
    if (!editor || !pending) return;
    const r = getRange();
    if (!r) return reset();
    if (whole) {
      editor.chain().focus().unlockRange().setContent(toDoc(replacement), { emitUpdate: true }).run();
    } else {
      editor.chain().focus().insertContentAt(r, toInsertContent(replacement)).unlockRange().run();
    }
    onAccepted?.({
      action: pending.action,
      instruction: pending.instruction,
      target_language: pending.target_language,
      original,
      replacement,
      whole: whole || undefined,
    });
    setPhase("idle");
    setPending(null);
    setInstruction("");
    setWhole(false);
    setProgress(null);
  };

  /* ---------------- "Change this…" from outside: selection, or the whole text ---------------- */
  React.useImperativeHandle(
    handleRef,
    () => ({
      change: () => {
        if (!editor || editor.isDestroyed || disabled || !editor.isEditable) return;
        const { from, to, empty } = editor.state.selection;
        const picked = !empty && editor.state.doc.textBetween(from, to, " ").trim().length >= 2;
        if (picked) {
          editor.commands.lockRange(from, to);
          setWhole(false);
        } else {
          const all = { from: TextSelection.atStart(editor.state.doc).from, to: TextSelection.atEnd(editor.state.doc).to };
          if (all.from >= all.to) return;
          editor.commands.lockRange(all.from, all.to);
          setWhole(true);
        }
        setInstruction("");
        setError(null);
        setPhase("instruct");
      },
    }),
    [editor, disabled],
  );

  const submitInstruction = () => {
    const ins = instruction.trim();
    if (!ins) return;
    void run({ action: "custom", instruction: ins, label: "Your change" });
  };

  /* ---------------- spoken replacement ---------------- */
  const spoken = useDictation({
    contextHint: "edit",
    languageHint,
    output: "spoken",
    onText: (t) => {
      if (!editor) return;
      const r = getRange();
      if (!r) return;
      setOriginal(editor.state.doc.textBetween(r.from, r.to, "\n"));
      setReplacement(t);
      setPending({ action: "spoken", label: "Dictated replacement" });
      setWarnings([]);
      setView("changes");
      setPhase("suggestion");
    },
  });

  if (!editor || phase === "idle" || !container) return null;

  const busy = phase === "loading";
  const quickPrimary = QUICK_ACTIONS.slice(0, 3);
  const quickMore = QUICK_ACTIONS.slice(3);
  const translateTargets = languages.filter((l) => l.supports_translation);

  const node = (
    <div
      ref={floatingRef}
      className="fixed left-0 top-0 z-[60]"
      style={{ visibility: "hidden" }}
      onMouseDown={(e) => {
        // Keep the editor selection when clicking toolbar buttons (but allow inputs to focus).
        const tag = (e.target as HTMLElement).tagName;
        if (phase === "toolbar" && tag !== "INPUT" && tag !== "TEXTAREA") e.preventDefault();
      }}
    >
      {phase === "toolbar" &&
        (spoken.isRecording || spoken.busy ? (
          <div className="flex items-center gap-2 rounded-xl border border-border bg-surface px-2 py-1.5 shadow-lg">
            {spoken.isRecording ? (
              <>
                <button
                  type="button"
                  onClick={() => void spoken.stop()}
                  className="flex h-8 items-center gap-2 rounded-lg bg-danger px-3 text-sm font-medium text-white hover:bg-danger-hover"
                >
                  <span className="size-2 animate-pulse rounded-full bg-white" />
                  Speak the new text
                  <LevelMeter level={spoken.level} />
                  <Square className="size-3 fill-current" />
                </button>
                <Button variant="ghost" size="icon-sm" onClick={() => void spoken.cancel()} aria-label="Cancel">
                  <X />
                </Button>
              </>
            ) : (
              <span className="flex items-center gap-2 px-2 text-sm text-fg-muted">
                <Loader2 className="size-4 animate-spin" /> Transcribing…
              </span>
            )}
          </div>
        ) : (
          <div role="toolbar" aria-label="Edit selected text" className="flex items-center gap-0.5 rounded-xl border border-border bg-surface p-1 shadow-lg">
            <button
              type="button"
              onClick={() => {
                lock();
                setPhase("instruct");
              }}
              className="flex h-8 items-center gap-1.5 rounded-lg px-2.5 text-sm font-medium text-primary transition-colors hover:bg-primary-soft"
            >
              <Sparkles className="size-4" />
              Change this…
            </button>
            <span className="mx-0.5 h-5 w-px bg-border" aria-hidden />
            {quickPrimary.map((a) => (
              <Tooltip key={a.action} content={a.hint}>
                <button
                  type="button"
                  onClick={() => void run({ action: a.action, label: a.label })}
                  className="h-8 rounded-lg px-2.5 text-sm text-fg-muted transition-colors hover:bg-surface-sunken hover:text-fg"
                >
                  {a.label}
                </button>
              </Tooltip>
            ))}
            <DropdownMenu onOpenChange={(o) => o && lock()}>
              <DropdownMenuTrigger asChild>
                <button
                  type="button"
                  aria-label="More rewrites"
                  className="flex h-8 items-center rounded-lg px-2 text-fg-muted transition-colors hover:bg-surface-sunken hover:text-fg"
                >
                  <MoreHorizontal className="size-4" />
                </button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="start" className="w-52">
                {quickMore.map((a) => (
                  <DropdownMenuItem key={a.action} onSelect={() => void run({ action: a.action, label: a.label })}>
                    <span className="flex flex-col">
                      <span>{a.label}</span>
                      <span className="text-2xs text-fg-subtle">{a.hint}</span>
                    </span>
                  </DropdownMenuItem>
                ))}
              </DropdownMenuContent>
            </DropdownMenu>
            <span className="mx-0.5 h-5 w-px bg-border" aria-hidden />
            <DropdownMenu onOpenChange={(o) => o && lock()}>
              <DropdownMenuTrigger asChild>
                <button
                  type="button"
                  className="flex h-8 items-center gap-1 rounded-lg px-2.5 text-sm text-fg-muted transition-colors hover:bg-surface-sunken hover:text-fg"
                >
                  <Languages className="size-4" />
                  Translate
                  <ChevronDown className="size-3.5" />
                </button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="start" className="max-h-80 w-56 overflow-y-auto">
                <DropdownMenuLabel>Translate selection to</DropdownMenuLabel>
                {translateTargets.map((l) => (
                  <DropdownMenuItem
                    key={l.code}
                    onSelect={() => void run({ action: "translate", target_language: l.code, label: `Translate to ${l.name}` })}
                  >
                    <span lang={l.bcp47}>{l.native}</span>
                    {l.code !== "en" && <span className="ml-auto pl-2 text-xs text-fg-subtle">{l.name}</span>}
                  </DropdownMenuItem>
                ))}
              </DropdownMenuContent>
            </DropdownMenu>
            <Tooltip content="Replace by speaking">
              <button
                type="button"
                onClick={() => {
                  lock();
                  void spoken.start();
                }}
                aria-label="Replace selection by speaking"
                className="flex size-8 items-center justify-center rounded-lg text-fg-muted transition-colors hover:bg-surface-sunken hover:text-primary"
              >
                <Mic className="size-4" />
              </button>
            </Tooltip>
          </div>
        ))}

      {phase === "instruct" && (
        <div className="w-[min(480px,calc(100vw-24px))] rounded-xl border border-border bg-surface p-2 shadow-lg">
          {whole && <p className="px-2 pb-1 pt-0.5 text-2xs font-semibold uppercase tracking-wide text-fg-subtle">Change the whole text</p>}
          <form
            onSubmit={(e) => {
              e.preventDefault();
              submitInstruction();
            }}
            className="flex items-center gap-1.5"
          >
            <Sparkles className="ml-1.5 size-4 shrink-0 text-primary" aria-hidden />
            <input
              autoFocus
              value={instruction}
              onChange={(e) => setInstruction(e.target.value)}
              placeholder={
                whole ? "e.g. “make it shorter and more formal”" : "Describe the change, e.g. “make it firmer about the deadline”"
              }
              className="h-9 min-w-0 flex-1 bg-transparent px-1 text-sm outline-none placeholder:text-fg-faint"
              aria-label="Describe the change"
            />
            <DictateButton
              size="sm"
              contextHint="edit"
              languageHint={languageHint}
              output="spoken"
              tooltip="Say the change"
              onText={(t) => {
                setInstruction(t);
                void run({ action: "custom", instruction: t, label: "Your change" });
              }}
            />
            <Button type="submit" variant="primary" size="icon-sm" disabled={!instruction.trim()} aria-label="Get suggestion">
              <ArrowUp />
            </Button>
          </form>
          {whole && (
            <div className="mt-2 flex flex-wrap items-center gap-1.5 border-t border-border px-1 pt-2" role="group" aria-label="Quick changes to the whole text">
              {QUICK_ACTIONS.map((a) => (
                <button
                  key={a.action}
                  type="button"
                  title={a.hint}
                  onClick={() => void run({ action: a.action, label: a.label })}
                  className="h-7 rounded-full border border-border bg-surface px-2.5 text-xs text-fg-muted transition-colors hover:border-primary-border hover:bg-primary-soft hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                >
                  {a.label}
                </button>
              ))}
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <button
                    type="button"
                    className="flex h-7 items-center gap-1 rounded-full border border-border bg-surface px-2.5 text-xs text-fg-muted transition-colors hover:border-primary-border hover:bg-primary-soft hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  >
                    <Languages className="size-3.5" />
                    Translate
                    <ChevronDown className="size-3" />
                  </button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="start" className="max-h-72 w-56 overflow-y-auto">
                  <DropdownMenuLabel>Translate the text to</DropdownMenuLabel>
                  {translateTargets.map((l) => (
                    <DropdownMenuItem
                      key={l.code}
                      onSelect={() => void run({ action: "translate", target_language: l.code, label: `Translate to ${l.name}` })}
                    >
                      <span lang={l.bcp47}>{l.native}</span>
                      {l.code !== "en" && <span className="ml-auto pl-2 text-xs text-fg-subtle">{l.name}</span>}
                    </DropdownMenuItem>
                  ))}
                </DropdownMenuContent>
              </DropdownMenu>
            </div>
          )}
          <p className="mt-1.5 px-2 text-2xs text-fg-subtle">
            {whole ? "Or ask for an addition, e.g. “add that the next hearing is on 22 December”. " : ""}
            Type or speak in any language · <Kbd>Esc</Kbd> to cancel
          </p>
        </div>
      )}

      {(phase === "loading" || phase === "suggestion" || phase === "error") && pending && (
        <div className="w-[min(560px,calc(100vw-24px))] overflow-hidden rounded-xl border border-border bg-surface shadow-xl" role="dialog" aria-label="Suggested change">
          <div className="flex items-center justify-between gap-3 border-b border-border px-3.5 py-2.5">
            <p className="flex min-w-0 items-center gap-2 text-sm font-medium text-fg">
              <Sparkles className="size-4 shrink-0 text-primary" aria-hidden />
              <span className="truncate">{actionLabel(pending)}</span>
            </p>
            {phase === "suggestion" && (
              <Segmented<"changes" | "result">
                size="xs"
                value={view}
                onValueChange={setView}
                options={[
                  { value: "changes", label: "Changes" },
                  { value: "result", label: "Result" },
                ]}
              />
            )}
          </div>
          <div className="scroll-thin max-h-[300px] overflow-y-auto px-3.5 py-3">
            {phase === "loading" && (
              <div className="space-y-2" aria-busy>
                <div className="flex items-center gap-2 text-sm text-fg-subtle">
                  <Loader2 className="size-4 animate-spin" />
                  {progress && progress.total > 1 ? `Working on it… part ${progress.part} of ${progress.total}` : "Working on it…"}
                </div>
                <div className="h-3 w-11/12 animate-pulse rounded bg-surface-sunken" />
                <div className="h-3 w-4/5 animate-pulse rounded bg-surface-sunken" />
              </div>
            )}
            {phase === "suggestion" && (
              <div className="space-y-3">
                {notes.length > 0 && (
                  <Notice tone="neutral">
                    {notes.map((n) => (
                      <span key={n} className="block">
                        {n}
                      </span>
                    ))}
                  </Notice>
                )}
                {parts > 1 && (
                  <Notice tone="neutral">This text is long, so it was changed in {parts} parts. Read it through before you accept.</Notice>
                )}
                {warnings.length > 0 && (
                  <Notice tone="warning" title="Check before accepting">
                    <ul className="list-disc space-y-0.5 pl-4">
                      {warnings.map((w) => (
                        <li key={w}>{w}</li>
                      ))}
                    </ul>
                  </Notice>
                )}
                <DiffText before={original} after={replacement} mode={view === "changes" ? "inline" : "after"} />
              </div>
            )}
            {phase === "error" && <Notice tone="danger">{error}</Notice>}
          </div>
          <div className="flex items-center justify-between gap-2 border-t border-border bg-surface-muted/70 px-3 py-2">
            <span className="text-2xs text-fg-subtle">
              {phase === "suggestion" ? `${changedWordCount(original, replacement)} words changed · AI-assisted · Advocate to verify` : "AI-assisted · Advocate to verify"}
            </span>
            <div className="flex items-center gap-1.5">
              <Button size="sm" variant="ghost" onClick={() => reset()}>
                Discard
              </Button>
              {pending.action !== "spoken" && (
                <Button size="sm" variant="secondary" onClick={() => void run(pending)} disabled={busy}>
                  <RotateCcw /> Retry
                </Button>
              )}
              <Button
                size="sm"
                variant="primary"
                onClick={accept}
                disabled={phase !== "suggestion" || (pending.action !== "spoken" && replacement.trim() === original.trim())}
              >
                <Check /> Accept
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );

  return createPortal(node, container);
});
