"use client";

import * as React from "react";
import { languageTag } from "@/lib/languages";
import { cn } from "@/lib/utils";
import { Tooltip } from "@/components/ui";
import { SmartEditor, type EditSource, type SuggestionFetcher } from "@/components/editor";
import type { DocFinding } from "./draft-types";
import { computeMarks } from "./ir-utils";

export interface TextSelectionRange {
  from: number;
  to: number;
}

/** Character offsets of the current browser selection inside `el` (null when it is somewhere else). */
function selectionOffsets(el: HTMLElement): TextSelectionRange | null {
  const sel = typeof window !== "undefined" ? window.getSelection() : null;
  if (!sel || sel.rangeCount === 0) return null;
  const r = sel.getRangeAt(0);
  if (!el.contains(r.startContainer) || !el.contains(r.endContainer)) return null;
  // A plain click on something to fill in selects all of it, so typing replaces it.
  if (r.collapsed) {
    const node = r.startContainer.nodeType === 3 ? r.startContainer.parentElement : (r.startContainer as HTMLElement);
    const fill = node?.closest?.(".doc-fill");
    if (fill && el.contains(fill)) {
      const before = document.createRange();
      before.selectNodeContents(el);
      before.setEndBefore(fill);
      const start = before.toString().length;
      return { from: start, to: start + (fill.textContent ?? "").length };
    }
  }
  const pre = document.createRange();
  pre.selectNodeContents(el);
  pre.setEnd(r.startContainer, r.startOffset);
  const from = pre.toString().length;
  return { from, to: from + r.toString().length };
}

/**
 * One editable piece of the document (a paragraph, a prayer item, a table cell…).
 *
 * It reads as plain page text, with things to fill in highlighted. Clicking it (or selecting text in it)
 * turns it into an editor at that spot, with the selection toolbar for quick rewrites, "Change this…"
 * and dictation. Only one piece is an editor at a time, so a long draft stays fast.
 */
export function EditableText({
  id,
  text,
  language,
  readOnly,
  active,
  initialSelection,
  findings,
  placeholder = "Type or dictate here…",
  caseId,
  fetchSuggestion,
  onActivate,
  onChange,
  onEditSource,
  onSplit,
  onBackspaceEmpty,
  className,
  ariaLabel,
}: {
  id: string;
  text: string;
  language: string;
  readOnly?: boolean;
  active: boolean;
  initialSelection?: TextSelectionRange | null;
  findings?: DocFinding[];
  placeholder?: string;
  caseId: string;
  fetchSuggestion: SuggestionFetcher;
  onActivate: (id: string, sel?: TextSelectionRange) => void;
  onChange: (text: string) => void;
  onEditSource: (source: EditSource, note?: string) => void;
  /** Enter in the middle of text: the caller adds a block after this one and moves the rest of the text into it. */
  onSplit?: (offset: number) => void;
  onBackspaceEmpty?: () => void;
  className?: string;
  ariaLabel?: string;
}) {
  const staticRef = React.useRef<HTMLDivElement | null>(null);
  const editorRef = React.useRef<{ editor: import("@tiptap/react").Editor | null; focus: () => void } | null>(null);
  const mouseDown = React.useRef(false);
  const applied = React.useRef(false);
  const lang = languageTag(language);

  // When this piece becomes the editor, put the cursor or selection where the user clicked.
  React.useEffect(() => {
    if (!active) {
      applied.current = false;
      return;
    }
    if (applied.current) return;
    let tries = 0;
    const t = setInterval(() => {
      const ed = editorRef.current?.editor;
      if (ed && !ed.isDestroyed) {
        clearInterval(t);
        applied.current = true;
        const len = text.length;
        if (initialSelection) {
          const from = Math.max(0, Math.min(initialSelection.from, len)) + 1;
          const to = Math.max(0, Math.min(initialSelection.to, len)) + 1;
          ed.chain().focus().setTextSelection({ from, to }).run();
        } else {
          ed.commands.focus("end");
        }
      } else if (++tries > 60) clearInterval(t);
    }, 20);
    return () => clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active]);

  if (active && !readOnly) {
    return (
      <div
        className={cn("doc-text-editor", className)}
        lang={lang}
        onKeyDownCapture={(e) => {
          const target = e.target as HTMLElement;
          // Only keys typed in the text itself; the toolbar's own inputs keep Enter.
          if (!target.closest?.(".ProseMirror")) return;
          if (e.key === "Enter" && !e.shiftKey && !e.metaKey && !e.ctrlKey && !e.altKey && onSplit && !e.nativeEvent.isComposing) {
            const ed = editorRef.current?.editor;
            if (!ed) return;
            e.preventDefault();
            e.stopPropagation();
            onSplit(Math.max(0, ed.state.selection.$from.parentOffset));
          } else if (e.key === "Backspace" && onBackspaceEmpty && !text) {
            e.preventDefault();
            e.stopPropagation();
            onBackspaceEmpty();
          }
        }}
      >
        <SmartEditor
          ref={editorRef}
          value={text}
          onChange={onChange}
          caseId={caseId}
          surface="draft"
          language={language}
          variant="plain"
          minHeight={0}
          footer
          fetchSuggestion={fetchSuggestion}
          onEditSource={onEditSource}
          placeholder={placeholder}
          aria-label={ariaLabel || "Edit text"}
        />
      </div>
    );
  }

  const marks = computeMarks(text, findings);
  const pieces: React.ReactNode[] = [];
  let at = 0;
  marks.forEach((m, i) => {
    if (m.start > at) pieces.push(text.slice(at, m.start));
    const body = text.slice(m.start, m.end);
    pieces.push(
      <Tooltip key={i} content={m.message}>
        <span className={m.kind === "fill" ? "doc-fill" : "doc-check"}>{body}</span>
      </Tooltip>,
    );
    at = m.end;
  });
  if (at < text.length) pieces.push(text.slice(at));

  const empty = !text;
  return (
    <div
      ref={staticRef}
      data-container-id={id}
      data-readonly={readOnly ? "true" : undefined}
      lang={lang}
      tabIndex={readOnly ? undefined : 0}
      role={readOnly ? undefined : "textbox"}
      aria-readonly={readOnly || undefined}
      aria-multiline="true"
      aria-label={ariaLabel || "Edit text"}
      className={cn("doc-text", className)}
      onMouseDown={() => {
        mouseDown.current = true;
      }}
      onMouseUp={() => {
        mouseDown.current = false;
        if (readOnly || !staticRef.current) return;
        onActivate(id, selectionOffsets(staticRef.current) ?? undefined);
      }}
      onFocus={() => {
        if (readOnly || mouseDown.current) return;
        onActivate(id);
      }}
    >
      {empty && !readOnly ? <span className="doc-text-empty">{placeholder}</span> : pieces}
    </div>
  );
}
