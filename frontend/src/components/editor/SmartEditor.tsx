"use client";

import * as React from "react";
import { EditorContent, useEditor, type Editor } from "@tiptap/react";
import StarterKit from "@tiptap/starter-kit";
import { Placeholder } from "@tiptap/extensions";
import { TextSelection } from "@tiptap/pm/state";
import { Sparkles } from "lucide-react";
import { languageTag } from "@/lib/languages";
import { cn } from "@/lib/utils";
import { Button, Tooltip } from "@/components/ui";
import { DictateButton } from "@/components/voice";
import { SelectionLock } from "./SelectionLock";
import { SelectionAssist, type AcceptedEdit, type SelectionAssistHandle } from "./SelectionAssist";
import type { EditorSurface, SuggestionFetcher } from "./rewrite";

export type EditSource = "manual" | "voice" | "selection_edit";

export interface SmartEditorProps {
  /** Plain text. Lines become paragraphs; blank lines are kept. */
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  readOnly?: boolean;
  caseId?: string;
  surface?: EditorSurface;
  /** Language of the content (for fonts/shaping, dictation and suggestions). */
  language?: string;
  minHeight?: number;
  maxHeight?: number;
  className?: string;
  /** Override where selection suggestions come from (document editor uses its own). */
  fetchSuggestion?: SuggestionFetcher;
  /** Reports how the latest change was made, so saves can record it in version history. */
  onEditSource?: (source: EditSource, note?: string) => void;
  onAccepted?: (edit: AcceptedEdit) => void;
  /** Show the footer with dictation and the selection hint. */
  footer?: boolean;
  /** Extra footer controls (left side). */
  footerStart?: React.ReactNode;
  autoFocus?: boolean;
  "aria-label"?: string;
  /** Visual style: "field" (bordered input) or "plain" (inside a card/page). */
  variant?: "field" | "plain";
  onBlur?: () => void;
}

function textToDoc(text: string) {
  const lines = (text || "").replace(/\r\n/g, "\n").split("\n");
  return {
    type: "doc",
    content: lines.map((l) => ({ type: "paragraph", content: l ? [{ type: "text", text: l }] : [] })),
  };
}

function docToText(editor: Editor) {
  return editor.getText({ blockSeparator: "\n" });
}

export const SmartEditor = React.forwardRef<{ editor: Editor | null; focus: () => void }, SmartEditorProps>(function SmartEditor(
  {
    value,
    onChange,
    placeholder = "Start typing, or dictate…",
    readOnly,
    caseId,
    surface = "other",
    language,
    minHeight = 140,
    maxHeight,
    className,
    fetchSuggestion,
    onEditSource,
    onAccepted,
    footer = true,
    footerStart,
    autoFocus,
    "aria-label": ariaLabel,
    variant = "field",
    onBlur,
  },
  ref,
) {
  const lastEmitted = React.useRef<string>(value);
  const sourceRef = React.useRef<EditSource>("manual");
  const onChangeRef = React.useRef(onChange);
  onChangeRef.current = onChange;
  const onEditSourceRef = React.useRef(onEditSource);
  onEditSourceRef.current = onEditSource;
  const assistRef = React.useRef<SelectionAssistHandle>(null);

  const editor = useEditor({
    immediatelyRender: false,
    editable: !readOnly,
    autofocus: autoFocus ? "end" : false,
    extensions: [
      StarterKit.configure({
        blockquote: false,
        bold: false,
        bulletList: false,
        code: false,
        codeBlock: false,
        heading: false,
        horizontalRule: false,
        italic: false,
        link: false,
        listItem: false,
        listKeymap: false,
        orderedList: false,
        strike: false,
        underline: false,
        trailingNode: false,
      }),
      Placeholder.configure({ placeholder }),
      SelectionLock,
    ],
    content: textToDoc(value),
    editorProps: {
      attributes: {
        class: "cs-prose",
        "aria-label": ariaLabel || placeholder,
        role: "textbox",
        "aria-multiline": "true",
        spellcheck: "true",
      },
    },
    onUpdate: ({ editor: ed, transaction }) => {
      if (!transaction.docChanged) return;
      const text = docToText(ed);
      lastEmitted.current = text;
      onChangeRef.current(text);
      onEditSourceRef.current?.(sourceRef.current);
      sourceRef.current = "manual";
    },
    onBlur: () => onBlur?.(),
  });

  // Sync external value changes (reset, restore from history, translation applied, etc.).
  React.useEffect(() => {
    if (!editor || editor.isDestroyed) return;
    if (value === lastEmitted.current) return;
    if (value === docToText(editor)) {
      lastEmitted.current = value;
      return;
    }
    lastEmitted.current = value;
    editor.commands.setContent(textToDoc(value), { emitUpdate: false });
  }, [value, editor]);

  React.useEffect(() => {
    if (editor && !editor.isDestroyed) editor.setEditable(!readOnly);
  }, [editor, readOnly]);

  React.useImperativeHandle(ref, () => ({ editor, focus: () => editor?.commands.focus("end") }), [editor]);

  const insertDictation = (text: string) => {
    if (!editor) return;
    sourceRef.current = "voice";
    const { from, to, empty } = editor.state.selection;
    const doc = editor.state.doc;
    const charBefore = from > 1 ? doc.textBetween(from - 1, from, "\n") : "";
    const needsSpace = empty && charBefore && !/\s/.test(charBefore);
    // If the editor was never focused, append at the end.
    if (!editor.isFocused && empty && from <= 1 && doc.textContent.length > 0) {
      const end = doc.content.size;
      editor.view.dispatch(editor.state.tr.setSelection(TextSelection.atEnd(doc)));
      const tail = doc.textBetween(Math.max(0, end - 2), end, "\n");
      editor.chain().focus().insertContent((tail && !/\s$/.test(tail) ? " " : "") + text).run();
      return;
    }
    editor
      .chain()
      .focus()
      .insertContentAt({ from, to }, (needsSpace ? " " : "") + text)
      .run();
  };

  const contentLang = language ? languageTag(language) : undefined;
  const isEmpty = !value?.trim();

  return (
    <div
      className={cn(
        "cs-editor group/editor relative flex flex-col",
        variant === "field" &&
          "rounded-md border border-border-strong/80 bg-surface shadow-xs transition-[border-color,box-shadow] focus-within:border-primary focus-within:shadow-focus",
        readOnly && variant === "field" && "bg-surface-muted",
        className,
      )}
      lang={contentLang}
    >
      <div
        className={cn("scroll-thin min-h-0 flex-1 overflow-y-auto text-md leading-7 text-fg", variant === "field" ? "px-3.5 py-3" : "")}
        style={{ minHeight, maxHeight }}
        onClick={() => {
          if (editor && !editor.isFocused && !readOnly) editor.commands.focus();
        }}
      >
        <EditorContent editor={editor} />
      </div>

      {footer && !readOnly && (
        <div
          className={cn(
            "flex items-center justify-between gap-2",
            variant === "field" ? "border-t border-border/70 px-2 py-1.5" : "mt-2",
          )}
        >
          <div className="flex min-w-0 items-center gap-2">
            {footerStart}
            {!isEmpty && (
              <>
                <Tooltip content="Change the whole text, or select part of it first to change just that part">
                  <Button type="button" variant="ghost" size="xs" onClick={() => assistRef.current?.change()}>
                    <Sparkles className="text-primary" />
                    Change this…
                  </Button>
                </Tooltip>
                <span className="hidden truncate text-2xs text-fg-subtle md:inline">Select text for quick rewrites</span>
              </>
            )}
          </div>
          <DictateButton
            variant="label"
            size="xs"
            label="Dictate"
            contextHint={surface === "draft" ? "draft" : surface === "handover" ? "handover" : surface === "summary" ? "summary" : "note"}
            languageHint={language}
            output="spoken"
            onText={insertDictation}
          />
        </div>
      )}

      {!readOnly && (
        <SelectionAssist
          ref={assistRef}
          editor={editor}
          caseId={caseId}
          surface={surface}
          languageHint={language}
          fetchSuggestion={fetchSuggestion}
          onAccepted={(edit) => {
            sourceRef.current = "selection_edit";
            onEditSourceRef.current?.(
              "selection_edit",
              edit.action === "custom" ? edit.instruction : edit.action === "translate" ? `translate:${edit.target_language}` : edit.action,
            );
            onAccepted?.(edit);
          }}
        />
      )}
    </div>
  );
});
