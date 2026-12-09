"use client";

import * as React from "react";
import * as DialogPrimitive from "@radix-ui/react-dialog";
import {
  AlertTriangle,
  Check,
  ClipboardCopy,
  Download,
  FileText,
  Languages,
  Loader2,
  Lock,
  PanelRightClose,
  PanelRightOpen,
  RotateCcw,
  ShieldCheck,
  X,
} from "lucide-react";
import { copyText, downloadFile } from "@/lib/api";
import { languageName } from "@/lib/languages";
import { formatRelative } from "@/lib/utils";
import {
  Badge,
  Button,
  Dialog,
  DialogContent,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  LoadingBlock,
  Notice,
  Segmented,
  Sheet,
  SheetContent,
  SheetHeader,
  Tooltip,
  toast,
  useConfirm,
} from "@/components/ui";
import { AiLabel } from "@/components/common/AiLabel";
import { HistoryButton } from "@/components/history/VersionHistory";
import type { SuggestionFetcher } from "@/components/editor";
import { DocumentSheet, type AddKind, type SheetHandlers } from "@/components/documents/DocumentSheet";
import { BlockEditSheet } from "@/components/documents/BlockForms";
import type { TextSelectionRange } from "@/components/documents/EditableText";
import {
  DocApiError,
  draftErrorMessage,
  draftPaths,
  fetchDraft,
  finalizeDraft,
  reopenDraft,
  reviseDraft,
  saveDraft,
  translateDraft,
  useDocTypes,
} from "@/components/documents/draft-api";
import type { DocBlock, DocFinding, DocIR, DraftFull, HeadingBlock, ReviseChange } from "@/components/documents/draft-types";
import {
  applyReviseChange,
  containerText,
  deleteBlock,
  insertBlockAfter,
  listContainers,
  moveBlock,
  newAnnexureItem,
  newId,
  newNumberedPara,
  newPara,
  newPrayerItem,
  ownerBlock,
  relabelPrayer,
  replaceBlock,
  revisableContainers,
  setContainerText,
} from "@/components/documents/ir-utils";
import { authorLine, isPlaceholderValue, looksEnglish, plainNotes } from "@/components/documents/draft-notes";
import { useDraftEditor } from "./useDraftEditor";
import { ChecksPanel, type CheckNote } from "./ChecksPanel";
import { RevisePanel, type ReviseJob } from "./RevisePanel";
import { DetailsPanel } from "./DetailsPanel";
import { PrintPreview } from "./PrintPreview";
import { FinalizeDialog, type FinalizeIssue } from "./FinalizeDialog";

const PX_PER_MM = 96 / 25.4;

function useMinWidth(px: number) {
  const [ok, setOk] = React.useState(true);
  React.useEffect(() => {
    const mq = window.matchMedia(`(min-width: ${px}px)`);
    const on = () => setOk(mq.matches);
    on();
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, [px]);
  return ok;
}

function useTick(ms: number) {
  const [, set] = React.useState(0);
  React.useEffect(() => {
    const t = setInterval(() => set((n) => n + 1), ms);
    return () => clearInterval(t);
  }, [ms]);
}

const slug = (s: string) =>
  s
    .normalize("NFKD")
    .replace(/[^\w\s-]/g, "")
    .trim()
    .replace(/\s+/g, "-")
    .toLowerCase()
    .slice(0, 60) || "draft";

/* -------------------------------------------------------------------------- */

export function DraftEditor({
  caseId,
  draftId,
  caseReadOnly,
  creatorName,
  onClose,
  onOpenDraft,
  onChanged,
  onOpenDocument,
  onBack,
}: {
  caseId: string;
  draftId: string;
  /** The case is closed or in the Trash Bin: read and export only. */
  caseReadOnly: boolean;
  creatorName: (userId: string) => string | null;
  onClose: () => void;
  onOpenDraft: (id: string) => void;
  /** The list should refresh (saved, finalised, translated, deleted). */
  onChanged: () => void;
  /** Open an uploaded file (a source of a paragraph) in the Documents section. */
  onOpenDocument?: (documentId: string) => void;
  onBack?: () => void;
}) {
  const [state, setState] = React.useState<{ draft: DraftFull | null; error: string | null; loading: boolean }>({ draft: null, error: null, loading: true });
  const [nonce, setNonce] = React.useState(0);
  React.useEffect(() => {
    let alive = true;
    setState({ draft: null, error: null, loading: true });
    fetchDraft(caseId, draftId)
      .then((d) => alive && setState({ draft: d, error: null, loading: false }))
      .catch((err) => alive && setState({ draft: null, error: draftErrorMessage(err, "Couldn't open this draft."), loading: false }));
    return () => {
      alive = false;
    };
  }, [caseId, draftId, nonce]);

  if (!state.draft) {
    return (
      <Dialog open onOpenChange={(o) => !o && onClose()}>
        <DialogContent hideClose className="h-[min(60vh,420px)] max-w-md" aria-describedby={undefined}>
          <DialogPrimitive.Title className="sr-only">Opening draft</DialogPrimitive.Title>
          {state.loading ? (
            <LoadingBlock label="Opening the draft…" className="flex-1" />
          ) : (
            <div className="flex flex-1 flex-col items-center justify-center gap-4 p-8 text-center">
              <Notice
                tone="danger"
                title="Couldn't open this draft"
                action={
                  <Button size="sm" variant="secondary" onClick={() => setNonce((n) => n + 1)}>
                    Try again
                  </Button>
                }
              >
                {state.error}
              </Notice>
              <Button variant="ghost" onClick={onClose}>
                Back to drafts
              </Button>
            </div>
          )}
        </DialogContent>
      </Dialog>
    );
  }

  return (
    <EditorBody
      key={state.draft.id}
      caseId={caseId}
      initial={state.draft}
      caseReadOnly={caseReadOnly}
      creatorName={creatorName}
      onClose={onClose}
      onOpenDraft={onOpenDraft}
      onChanged={onChanged}
      onOpenDocument={onOpenDocument}
      onReload={() => setNonce((n) => n + 1)}
      onBack={onBack}
    />
  );
}

/* -------------------------------------------------------------------------- */

function EditorBody({
  caseId,
  initial,
  caseReadOnly,
  creatorName,
  onClose,
  onOpenDraft,
  onChanged,
  onOpenDocument,
  onReload,
}: {
  caseId: string;
  initial: DraftFull;
  caseReadOnly: boolean;
  creatorName: (userId: string) => string | null;
  onClose: () => void;
  onOpenDraft: (id: string) => void;
  onChanged: () => void;
  onOpenDocument?: (documentId: string) => void;
  onReload: () => void;
  onBack?: () => void;
}) {
  const confirm = useConfirm();
  const ed = useDraftEditor(caseId, initial);
  const { draft, ir } = ed;
  const draftRef = React.useRef(draft);
  draftRef.current = draft;
  const editable = draft.editable && !caseReadOnly;
  const docTypes = useDocTypes();
  const wide = useMinWidth(1024);
  useTick(30_000);

  const [activeId, setActiveId] = React.useState<string | null>(null);
  const [initialSel, setInitialSel] = React.useState<TextSelectionRange | null>(null);
  const [mode, setMode] = React.useState<"edit" | "print">("edit");
  const [tab, setTab] = React.useState<"checks" | "revise" | "details">("checks");
  const [panelOpen, setPanelOpen] = React.useState(true);
  const [panelSheet, setPanelSheet] = React.useState(false);
  const [detailsId, setDetailsId] = React.useState<string | null>(null);
  const [flashId, setFlashId] = React.useState<string | null>(null);
  const [pages, setPages] = React.useState(1);
  const [issue, setIssue] = React.useState<FinalizeIssue | null>(null);
  const [busy, setBusy] = React.useState<null | "finalize" | "reopen" | "translate" | "export" | "format">(null);
  const [canvasW, setCanvasW] = React.useState(1200);
  const [canvasEl, setCanvasEl] = React.useState<HTMLDivElement | null>(null);

  React.useEffect(() => {
    const el = canvasEl;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => setCanvasW(el.clientWidth));
    setCanvasW(el.clientWidth);
    ro.observe(el);
    return () => ro.disconnect();
  }, [canvasEl]);

  const reflow = canvasW < draft.page.width_mm * PX_PER_MM + 24;
  const [reviseJob, setReviseJob] = React.useState<ReviseJob | null>(null);
  /** Paragraphs still in English in a document written in another language. */
  const englishLeft = React.useMemo(() => (draft.language !== "en" ? revisableContainers(ir).filter((c) => looksEnglish(c.text)) : []), [ir, draft.language]);
  const translateBody = () => {
    setReviseJob({ nonce: Date.now(), action: "translate", target_language: draft.language, ids: englishLeft.map((c) => c.id), label: `Translated into ${languageName(draft.language)}` });
    setTab("revise");
    setPanelOpen(true);
    if (!wide) setPanelSheet(true);
  };
  const checkNotes: CheckNote[] =
    englishLeft.length > 0
      ? [
          {
            id: "english",
            title: "Some paragraphs are still in English",
            message: `Translate them before filing${englishLeft.length > 1 ? ` (${englishLeft.length} found)` : ""}.`,
            action: editable ? { label: "Translate them", onClick: translateBody } : undefined,
          },
        ]
      : [];
  const findings = draft.lint?.findings ?? [];
  const blocking = findings.filter((f) => f.severity === "blocking").length;
  const review = findings.filter((f) => f.severity === "review").length;
  const pendingChecks = ed.saveState !== "saved";

  /* ------------------------------ moving around ------------------------------ */
  const scrollToBlock = (blockId: string) => {
    const go = () => document.getElementById(`blk-${blockId}`)?.scrollIntoView({ block: "center", behavior: "smooth" });
    if (mode !== "edit") {
      setMode("edit");
      setTimeout(go, 120);
    } else go();
    setFlashId(blockId);
    setTimeout(() => setFlashId((f) => (f === blockId ? null : f)), 1900);
  };

  const goTo = (f: DocFinding) => {
    const cid = f.container_id || f.block_id;
    const owner = ownerBlock(ed.irRef.current, cid);
    if (!owner) return;
    setIssue(null);
    setPanelSheet(false);
    scrollToBlock(owner.id);
    if (!editable) return;
    const text = containerText(ed.irRef.current, cid);
    if (text !== null) {
      setActiveId(cid);
      setInitialSel(f.start != null && f.end != null && f.end <= text.length ? { from: f.start, to: f.end } : null);
    } else if (owner.type === "court_header" || owner.type === "cause_title" || owner.type === "signature" || owner.type === "verification") {
      setDetailsId(owner.id);
    }
  };

  /* ------------------------------ text edits ------------------------------ */
  const activate = (id: string, sel?: TextSelectionRange) => {
    if (!editable) return;
    setActiveId(id);
    setInitialSel(sel ?? null);
  };

  const split = (id: string, offset: number) => {
    const cur = ed.irRef.current;
    const text = containerText(cur, id) ?? "";
    const owner = ownerBlock(cur, id);
    if (!owner) return;
    const head = text.slice(0, offset);
    const tail = text.slice(offset);
    let focusId: string | null = null;
    ed.update((ir0) => {
      const withHead = setContainerText(ir0, id, head);
      if (owner.type === "prayer_list") {
        const blocks = withHead.blocks.map((b) => {
          if (b.id !== owner.id || b.type !== "prayer_list") return b;
          const idx = b.items.findIndex((i) => i.id === id);
          const item = { id: newId("i"), label: "", runs: tail ? [{ text: tail, source_ids: [] }] : [] };
          focusId = item.id;
          const items = [...b.items];
          items.splice(idx + 1, 0, item);
          return { ...b, composed: false, items: relabelPrayer(items) };
        });
        return { ...withHead, blocks };
      }
      const nb = owner.type === "numbered_para" ? newNumberedPara(tail) : newPara(tail);
      focusId = nb.id;
      return insertBlockAfter(withHead, owner.id, nb);
    });
    if (focusId) {
      setActiveId(focusId);
      setInitialSel({ from: 0, to: 0 });
    }
  };

  const backspaceEmpty = (id: string) => {
    const cur = ed.irRef.current;
    const owner = ownerBlock(cur, id);
    if (!owner) return;
    const all = listContainers(cur);
    const at = all.findIndex((c) => c.id === id);
    const prev = at > 0 ? all[at - 1] : null;
    if (owner.type === "prayer_list") {
      if (owner.items.length <= 1) return;
      ed.update((ir0) => ({
        ...ir0,
        blocks: ir0.blocks.map((b) => (b.id === owner.id && b.type === "prayer_list" ? { ...b, composed: false, items: relabelPrayer(b.items.filter((i) => i.id !== id)) } : b)),
      }));
    } else if (owner.type === "numbered_para" || owner.type === "para") {
      if (cur.blocks.length <= 1) return;
      ed.update((ir0) => deleteBlock(ir0, owner.id));
    } else return;
    if (prev) {
      setActiveId(prev.id);
      setInitialSel({ from: prev.text.length, to: prev.text.length });
    } else setActiveId(null);
  };

  /* ------------------------------ structure ------------------------------ */
  const withUndo = (label: string, fn: (ir: DocIR) => DocIR) => {
    const before = ed.irRef.current;
    ed.update(fn);
    toast(label, { action: { label: "Undo", onClick: () => ed.replaceIr(before) } });
  };

  const addAfter = (blockId: string, kind: AddKind) => {
    let nb: DocBlock;
    if (kind === "numbered_para") nb = newNumberedPara();
    else if (kind === "para") nb = newPara();
    else if (kind === "heading") nb = { id: newId(), type: "heading", composed: false, level: 2, align: "left", underline: false, runs: [] } satisfies HeadingBlock;
    else nb = { id: newId(), type: "page_break", composed: false };
    ed.update((ir0) => insertBlockAfter(ir0, blockId, nb));
    if (kind !== "page_break") {
      setActiveId(nb.id);
      setInitialSel(null);
      setTimeout(() => scrollToBlock(nb.id), 60);
    }
  };

  const addItem = (blockId: string) => {
    let focus: string | null = null;
    ed.update((ir0) => ({
      ...ir0,
      blocks: ir0.blocks.map((b) => {
        if (b.id !== blockId) return b;
        if (b.type === "prayer_list") {
          const it = newPrayerItem(b.items);
          focus = it.id;
          return { ...b, composed: false, items: [...b.items, it] };
        }
        if (b.type === "annexure_list") {
          const it = newAnnexureItem(b.items);
          focus = it.id;
          return { ...b, composed: false, items: [...b.items, it] };
        }
        return b;
      }),
    }));
    if (focus) {
      setActiveId(focus);
      setInitialSel(null);
    }
  };

  const removeItem = (blockId: string, itemId: string) => {
    withUndo("Relief removed", (ir0) => ({
      ...ir0,
      blocks: ir0.blocks.map((b) => (b.id === blockId && b.type === "prayer_list" ? { ...b, composed: false, items: relabelPrayer(b.items.filter((i) => i.id !== itemId)) } : b)),
    }));
    setActiveId(null);
  };

  /* ------------------------------ selection edits ------------------------------ */
  const makeFetcher = (containerId: string): SuggestionFetcher => async (req, signal) => {
    if (!(await ed.flush())) throw new Error("Your latest changes couldn't be saved yet. Try again in a moment.");
    const text = containerText(ed.irRef.current, containerId) ?? "";
    const sel = req.text;
    if (!sel.trim()) throw new Error("Select some text first.");
    let at = text.indexOf((req.before ?? "") + sel);
    at = at >= 0 ? at + (req.before ?? "").length : text.indexOf(sel);
    if (at < 0) throw new Error("This passage changed. Select it again.");
    const action = req.action === "simpler" ? "rephrase" : req.action === "spoken" ? "custom" : req.action;
    const instruction = req.action === "simpler" ? "Use simpler, plain words without changing the meaning." : req.instruction;
    let res;
    try {
      res = await reviseDraft(
        caseId,
        draft.id,
        {
          base_version: ed.version(),
          selection: { block_id: containerId, start: at, end: at + sel.length, text: sel },
          action: action as "rephrase" | "formal" | "shorter" | "longer" | "fix_grammar" | "translate" | "custom",
          instruction,
          target_language: req.target_language,
        },
        signal,
      );
    } catch (err) {
      if (err instanceof DocApiError && err.isStale) ed.markConflict();
      throw err;
    }
    const ch = res.changes[0];
    if (!ch) throw new Error("No suggestion came back. Try rewording your request.");
    return { replacement: ch.proposed, warnings: [...plainNotes(ch.warnings), ...ch.lint.map((l) => l.message)] };
  };

  const applyRevision = (changes: ReviseChange[], instruction: string) => {
    let skipped = 0;
    let applied = 0;
    ed.markSource("selection_edit", instruction);
    ed.update((ir0) => {
      let cur = ir0;
      for (const c of changes) {
        const next = applyReviseChange(cur, c);
        if (next) {
          cur = next;
          applied += 1;
        } else skipped += 1;
      }
      return cur;
    });
    if (applied) toast.success(`${applied} ${applied === 1 ? "change" : "changes"} applied`, { description: "Check the document, then keep editing or finalise." });
    if (skipped) toast.warning(`${skipped} ${skipped === 1 ? "paragraph was" : "paragraphs were"} changed meanwhile and left as they are.`);
  };

  const handlers: SheetHandlers = {
    onActivate: activate,
    onText: (id, text) => ed.update((ir0) => setContainerText(ir0, id, text)),
    onEditSource: (src, note) => ed.markSource(src, note),
    onSplit: split,
    onBackspaceEmpty: backspaceEmpty,
    onEditDetails: (id) => setDetailsId(id),
    onAddAfter: addAfter,
    onMove: (id, dir) => ed.update((ir0) => moveBlock(ir0, id, dir)),
    onRemove: (id) => {
      withUndo("Removed from the document", (ir0) => deleteBlock(ir0, id));
      setActiveId(null);
    },
    onAddItem: addItem,
    onRemoveItem: removeItem,
    onOpenSource: onOpenDocument
      ? (documentId) => {
          void ed.flush().then((ok) => {
            if (ok) onOpenDocument(documentId);
            else toast.error("Couldn't save your latest changes", { description: ed.error ?? undefined });
          });
        }
      : undefined,
    fetchSuggestion: makeFetcher,
  };

  /* ------------------------------ actions ------------------------------ */
  const requestClose = async () => {
    const ok = await ed.flush();
    if (!ok) {
      const leave = await confirm({
        title: "Close without saving?",
        description: ed.error || "Your latest changes couldn't be saved.",
        confirmLabel: "Close anyway",
        cancelLabel: "Keep editing",
        tone: "danger",
      });
      if (!leave) return;
    }
    onChanged();
    onClose();
  };

  const exportAs = async (format: "docx" | "pdf" | "txt") => {
    setBusy("export");
    const label = format === "docx" ? "Word" : format === "pdf" ? "PDF" : "text";
    const id = toast.loading(`Preparing the ${label} file…`);
    try {
      if (!(await ed.flush())) throw new Error("Your latest changes couldn't be saved yet. Try again in a moment.");
      await downloadFile(draftPaths(caseId).export(draft.id, format), `${slug(ed.title)}.${format}`);
      toast.success(`${label} file downloaded`, { id });
    } catch (err) {
      toast.error(`Couldn't download the ${label} file`, { id, description: draftErrorMessage(err) });
    } finally {
      setBusy(null);
    }
  };

  const copyAll = async () => {
    await ed.flush();
    if (await copyText(draft.plain_text)) toast.success("Text copied");
    else toast.error("Couldn't copy the text");
  };

  const translate = async (code: string) => {
    setBusy("translate");
    const name = languageName(code);
    const id = toast.loading(`Translating into ${name}…`, { description: "This can take a minute for a long document." });
    try {
      if (!(await ed.flush())) throw new Error("Your latest changes couldn't be saved yet. Try again in a moment.");
      const out = await translateDraft(caseId, draft.id, code);
      const notes = plainNotes(out.warnings);
      toast.success(`${name} copy created`, { id, description: notes[0] ?? (out.translated === false ? "It could not be translated fully. Please check it." : "Your original is unchanged.") });
      onChanged();
      onOpenDraft(out.id);
    } catch (err) {
      toast.error(`Couldn't translate into ${name}`, { id, description: draftErrorMessage(err) });
      setBusy(null);
    }
  };

  const changeFormat = async (templateId: string | null) => {
    setBusy("format");
    try {
      if (!(await ed.flush())) throw new Error("Your latest changes couldn't be saved yet.");
      const res = await saveDraft(caseId, draft.id, { base_version: ed.version(), source: "manual", note: "Court format changed", ...(templateId ? { template_id: templateId } : { clear_template: true }) });
      ed.adopt(res);
      toast.success(templateId ? "Court format changed" : "Standard court format restored");
      onChanged();
    } catch (err) {
      toast.error("Couldn't change the court format", { description: draftErrorMessage(err) });
    } finally {
      setBusy(null);
    }
  };

  /** Correct a detail (age, address, place…): the parts nobody has edited by hand are written again from it. */
  const applyFields = async (fields: Record<string, string>): Promise<boolean> => {
    try {
      if (!(await ed.flush())) throw new Error("Your latest changes couldn't be saved yet. Try again in a moment.");
      const res = await saveDraft(caseId, draft.id, { base_version: ed.version(), source: "manual", note: "Details changed", ops: [{ op: "set_fields", fields }] });
      const before = ed.irRef.current.fields ?? {};
      const left = Object.keys(fields)
        .map((k) => before[k])
        .filter((v) => isPlaceholderValue(v) && res.plain_text.includes(v));
      ed.adopt(res);
      if (left.length)
        toast.warning("Updated, with a part left to fill in", { description: `A paragraph you edited by hand still shows ${left[0]}. Change it directly on the page.` });
      else toast.success("Document updated", { description: "Parts you haven't edited by hand now use these details." });
      onChanged();
      return true;
    } catch (err) {
      if (err instanceof DocApiError && err.isStale) ed.markConflict();
      toast.error("Couldn't update the details", { description: draftErrorMessage(err) });
      return false;
    }
  };

  const reload = async () => {
    try {
      ed.adopt(await fetchDraft(caseId, draft.id));
      onChanged();
    } catch (err) {
      toast.error("Couldn't load the latest version", { description: draftErrorMessage(err) });
    }
  };

  const keepMine = async () => {
    try {
      const latest = await fetchDraft(caseId, draft.id, false);
      const ok = await ed.keepMine(latest.version);
      if (ok) toast.success("Your version was saved");
    } catch (err) {
      toast.error("Couldn't save your version", { description: draftErrorMessage(err) });
    }
  };

  const finalize = async (acknowledge?: string[]) => {
    if (!(await ed.flush())) {
      toast.error("Couldn't save your latest changes", { description: ed.error ?? undefined });
      return;
    }
    if (!acknowledge) {
      // The saved checks already say what stands in the way, so say it now instead of asking first.
      const lint = draftRef.current.lint;
      const stop = (lint?.findings ?? []).filter((f) => f.severity === "blocking");
      const look = (lint?.findings ?? []).filter((f) => f.severity === "review");
      if (stop.length) {
        setIssue({ kind: "blocking", message: "Fill in the highlighted places, then finalise.", findings: stop });
        setTab("checks");
        return;
      }
      if (look.length) {
        setIssue({ kind: "review", message: "These were flagged for a second look. Tick each one once you have checked it.", findings: look });
        return;
      }
      const ok = await confirm({
        title: "Finalise this draft?",
        description: `${draftRef.current.disclaimer ? draftRef.current.disclaimer + " " : ""}Finalising confirms you have checked it. It is then locked for editing and recorded in the case history. You can reopen it later if something needs to change.`,
        confirmLabel: "Finalise",
      });
      if (!ok) return;
    }
    setBusy("finalize");
    try {
      const res = await finalizeDraft(caseId, draft.id, { base_version: ed.version(), ...(acknowledge ? { acknowledge } : {}) });
      ed.adopt(res);
      setIssue(null);
      setActiveId(null);
      toast.success("Draft finalised", { description: "It is saved in the case history. Download it as Word or PDF." });
      onChanged();
    } catch (err) {
      if (err instanceof DocApiError && (err.code === "cannot_finalize" || err.code === "needs_acknowledgement")) {
        setIssue({ kind: err.code === "cannot_finalize" ? "blocking" : "review", message: err.message, findings: err.findings });
        setTab("checks");
      } else {
        toast.error("Couldn't finalise the draft", { description: draftErrorMessage(err) });
      }
    } finally {
      setBusy(null);
    }
  };

  const reopen = async () => {
    setBusy("reopen");
    try {
      const res = await reopenDraft(caseId, draft.id, { base_version: ed.version() });
      ed.adopt(res);
      toast.success("Draft reopened for editing");
      onChanged();
    } catch (err) {
      toast.error("Couldn't reopen the draft", { description: draftErrorMessage(err) });
    } finally {
      setBusy(null);
    }
  };

  /* ------------------------------ ⌘S ------------------------------ */
  const onKeyDown = (e: React.KeyboardEvent) => {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "s") {
      e.preventDefault();
      void ed.flush().then((ok) => (ok ? toast.success("Saved") : toast.error("Couldn't save", { description: ed.error ?? undefined })));
    }
  };

  /* ------------------------------ pieces ------------------------------ */
  const saveLabel =
    ed.saveState === "saving" ? (
      <span className="inline-flex items-center gap-1.5 text-fg-subtle">
        <Loader2 className="size-3 animate-spin" /> Saving…
      </span>
    ) : ed.saveState === "unsaved" ? (
      <span className="text-fg-subtle">Unsaved changes</span>
    ) : ed.saveState === "error" ? (
      <span className="inline-flex items-center gap-1.5 text-danger">
        <AlertTriangle className="size-3" /> Not saved
        <button type="button" onClick={() => void ed.flush()} className="font-medium underline">
          Retry
        </button>
      </span>
    ) : ed.saveState === "conflict" ? (
      <span className="inline-flex items-center gap-1.5 text-warning">
        <AlertTriangle className="size-3" /> Out of date
      </span>
    ) : (
      <span className="inline-flex items-center gap-1.5 text-fg-subtle">
        <Check className="size-3 text-success" /> Saved{ed.savedAt ? ` · ${formatRelative(ed.savedAt)}` : ""}
      </span>
    );

  const panelBody = (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="shrink-0 border-b border-border px-3 py-2">
        <Segmented
          value={tab}
          onValueChange={setTab}
          aria-label="Review panel"
          className="w-full [&>*]:flex-1 [&>*]:justify-center"
          options={[
            { value: "checks", label: "Checks", count: blocking + review + checkNotes.length || undefined },
            ...(editable ? [{ value: "revise" as const, label: "Revise" }] : []),
            { value: "details", label: "Details" },
          ]}
        />
      </div>
      <div className="scroll-thin min-h-0 flex-1 overflow-y-auto">
        {tab === "checks" && <ChecksPanel lint={draft.lint} ir={ir} pending={pendingChecks} notes={checkNotes} onGo={goTo} />}
        {tab === "revise" && editable && (
          <RevisePanel
            caseId={caseId}
            draftId={draft.id}
            ir={ir}
            language={draft.language}
            flush={ed.flush}
            getVersion={ed.version}
            onApply={applyRevision}
            onGo={scrollToBlock}
            onStale={ed.markConflict}
            job={reviseJob}
            onJobTaken={() => setReviseJob(null)}
          />
        )}
        {tab === "details" && (
          <DetailsPanel
            draft={draft}
            title={ed.title}
            languages={docTypes.data?.languages}
            canEdit={editable}
            creatorName={creatorName(draft.created_by)}
            onTitle={ed.setTitle}
            fields={ir.fields ?? {}}
            onFormat={(id) => void changeFormat(id)}
            onFields={applyFields}
            onOpen={(id) => {
              void ed.flush().then(() => {
                onChanged();
                onOpenDraft(id);
              });
            }}
          />
        )}
      </div>
    </div>
  );

  const otherLanguages = (docTypes.data?.languages ?? []).filter((l) => l.code !== draft.language);
  const existing = draft.translations.filter((t) => !t.current);
  const detailsBlock = detailsId ? ir.blocks.find((b) => b.id === detailsId) ?? null : null;

  return (
    <Dialog open onOpenChange={(o) => !o && void requestClose()}>
      <DialogContent
        hideClose
        onKeyDown={onKeyDown}
        onOpenAutoFocus={(e) => e.preventDefault()}
        onEscapeKeyDown={(e) => {
          if (activeId) {
            e.preventDefault();
            setActiveId(null);
          }
        }}
        onInteractOutside={(e) => e.preventDefault()}
        aria-describedby={undefined}
        className="h-[min(96vh,1120px)] max-h-none w-[calc(100vw-1rem)] max-w-[1480px] overflow-hidden rounded-2xl max-sm:h-[100dvh] max-sm:w-screen max-sm:rounded-none sm:w-[calc(100vw-2rem)]"
      >
        {/* Header */}
        <header className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-2 border-b border-border px-3 py-2.5 sm:px-4">
          <Tooltip content="Close and go back to the drafts">
            <Button variant="ghost" size="icon-sm" aria-label="Close the editor" onClick={() => void requestClose()}>
              <X />
            </Button>
          </Tooltip>
          <div className="min-w-0 flex-1 basis-48">
            <DialogPrimitive.Title className="truncate text-md font-semibold leading-tight text-fg" lang={undefined}>
              {ed.title}
            </DialogPrimitive.Title>
            <p className="flex flex-wrap items-center gap-x-2 text-xs text-fg-subtle">
              <span>{draft.doc_type_label}</span>
              <span aria-hidden>·</span>
              <span>{languageName(draft.language)}</span>
              <span aria-hidden>·</span>
              {saveLabel}
              {pages > 0 && mode === "edit" && !reflow && (
                <>
                  <span aria-hidden className="hidden sm:inline">
                    ·
                  </span>
                  <span className="hidden sm:inline">About {pages} {pages === 1 ? "page" : "pages"}</span>
                </>
              )}
            </p>
            <p className="hidden truncate text-2xs text-fg-faint md:block">{authorLine(draft)}</p>
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            <Badge tone={draft.status === "finalized" ? "success" : "warning"} size="sm" dot>
              {draft.status === "finalized" ? "Final" : "Draft"}
            </Badge>
            <Segmented
              value={mode}
              onValueChange={setMode}
              aria-label="View"
              options={[
                { value: "edit", label: editable ? "Edit" : "Read" },
                { value: "print", label: "Print preview" },
              ]}
            />
            <HistoryButton caseId={caseId} entityType="legal_doc" entityId={draft.id} title="Draft history" subtitle={ed.title} canRestore={editable} onRestored={() => void reload()} />
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button variant="secondary" size="sm" aria-label="Translate" loading={busy === "translate"} disabled={!!busy && busy !== "translate"}>
                  <Languages />
                  <span className="hidden sm:inline">Translate</span>
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="max-h-[380px] w-60 overflow-y-auto">
                {existing.length > 0 && (
                  <>
                    <DropdownMenuLabel>Open another version</DropdownMenuLabel>
                    {existing.map((t) => (
                      <DropdownMenuItem
                        key={t.id}
                        onSelect={() =>
                          void ed.flush().then(() => {
                            onChanged();
                            onOpenDraft(t.id);
                          })
                        }
                      >
                        {languageName(t.language)}
                        {t.is_original ? " (original)" : ""}
                      </DropdownMenuItem>
                    ))}
                    <DropdownMenuSeparator />
                  </>
                )}
                <DropdownMenuLabel>Make a copy in…</DropdownMenuLabel>
                {otherLanguages.map((l) => (
                  <DropdownMenuItem key={l.code} onSelect={() => void translate(l.code)} disabled={caseReadOnly}>
                    <span className="flex-1" lang={l.code}>
                      {l.native_name}
                    </span>
                    <span className="text-xs text-fg-subtle">{l.name}</span>
                  </DropdownMenuItem>
                ))}
              </DropdownMenuContent>
            </DropdownMenu>
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button variant="secondary" size="sm" aria-label="Export" loading={busy === "export"} disabled={!!busy && busy !== "export"}>
                  <Download />
                  <span className="hidden sm:inline">Export</span>
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="w-52">
                <DropdownMenuItem onSelect={() => void exportAs("docx")}>
                  <FileText />
                  Word (.docx)
                </DropdownMenuItem>
                <DropdownMenuItem onSelect={() => void exportAs("pdf")}>
                  <FileText />
                  PDF
                </DropdownMenuItem>
                <DropdownMenuItem onSelect={() => void exportAs("txt")}>
                  <FileText />
                  Plain text
                </DropdownMenuItem>
                <DropdownMenuSeparator />
                <DropdownMenuItem onSelect={() => void copyAll()}>
                  <ClipboardCopy />
                  Copy the text
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
            {draft.status === "finalized" ? (
              draft.can_finalize && !caseReadOnly ? (
                <Button variant="secondary" size="sm" aria-label="Reopen" onClick={() => void reopen()} loading={busy === "reopen"}>
                  <RotateCcw />
                  <span className="hidden sm:inline">Reopen</span>
                </Button>
              ) : null
            ) : editable && draft.can_finalize ? (
              <Button variant="primary" size="sm" aria-label="Finalise" onClick={() => void finalize()} loading={busy === "finalize"} disabled={ed.saveState === "conflict"}>
                <ShieldCheck />
                <span className="hidden sm:inline">Finalise</span>
              </Button>
            ) : editable ? (
              <Tooltip content="Your role can't do this" side="bottom">
                <span tabIndex={0}>
                  <Button variant="primary" size="sm" aria-label="Finalise (not available to your role)" disabled>
                    <ShieldCheck />
                    <span className="hidden sm:inline">Finalise</span>
                  </Button>
                </span>
              </Tooltip>
            ) : null}
            {wide ? (
              <Tooltip content={panelOpen ? "Hide the side panel" : "Show checks, revise and details"}>
                <Button variant="ghost" size="icon-sm" aria-label={panelOpen ? "Hide the side panel" : "Show the side panel"} onClick={() => setPanelOpen((o) => !o)}>
                  {panelOpen ? <PanelRightClose /> : <PanelRightOpen />}
                </Button>
              </Tooltip>
            ) : (
              <Button variant="ghost" size="sm" onClick={() => setPanelSheet(true)} aria-label="Open checks, revise and details">
                <PanelRightOpen />
                {blocking + review > 0 && (
                  <Badge tone={blocking ? "warning" : "info"} size="sm">
                    {blocking + review}
                  </Badge>
                )}
              </Button>
            )}
          </div>
        </header>

        {/* Notices */}
        {(ed.saveState === "conflict" || !editable) && (
          <div className="shrink-0 space-y-2 border-b border-border bg-surface-muted/60 px-3 py-2 sm:px-4">
            {ed.saveState === "conflict" && (
              <Notice
                tone="warning"
                title="Someone else changed this draft"
                action={
                  <div className="flex gap-2">
                    <Button size="sm" variant="secondary" onClick={() => void reload()}>
                      Load their version
                    </Button>
                    <Button size="sm" variant="soft" onClick={() => void keepMine()}>
                      Keep mine
                    </Button>
                  </div>
                }
              >
                Your edits are still on the page. Load their version (this discards your latest edits), or keep yours and save over it.
              </Notice>
            )}
            {!editable && (
              <Notice tone="neutral" icon={<Lock />}>
                {caseReadOnly
                  ? "This case is closed or in the Trash Bin, so the draft can only be read and exported."
                  : draft.status === "finalized"
                    ? "This draft is final. Reopen it to make changes."
                    : "You can read this draft but not change it."}
              </Notice>
            )}
          </div>
        )}

        {/* Body */}
        <div className="flex min-h-0 flex-1">
          <div className="relative flex min-h-0 min-w-0 flex-1 flex-col bg-surface-sunken">
            {mode === "edit" ? (
              <div
                ref={setCanvasEl}
                className="scroll-thin min-h-0 flex-1 overflow-auto px-3 py-6 sm:px-6"
                onMouseDown={(e) => {
                  // Clicking the grey around the page puts the editor away.
                  if (e.target === e.currentTarget) setActiveId(null);
                }}
              >
                <DocumentSheet
                  ir={ir}
                  page={draft.page}
                  caseId={caseId}
                  readOnly={!editable}
                  activeId={activeId}
                  initialSelection={initialSel}
                  findings={findings}
                  sources={draft.sources}
                  flashId={flashId}
                  reflow={reflow}
                  handlers={handlers}
                  onPagesEstimate={setPages}
                />
                <div className="mx-auto mt-3 flex max-w-[210mm] items-center justify-center gap-2 pb-6 text-center">
                  <AiLabel />
                </div>
              </div>
            ) : (
              <PrintPreview
                key={`${draft.id}-${ed.version()}`}
                caseId={caseId}
                draftId={draft.id}
                flush={ed.flush}
                onDownloadPdf={() => void exportAs("pdf")}
              />
            )}
          </div>
          {wide && panelOpen && <aside className="flex min-h-0 w-[340px] shrink-0 flex-col border-l border-border bg-surface" aria-label="Checks, revise and details">{panelBody}</aside>}
        </div>

        <BlockEditSheet
          block={detailsBlock}
          language={draft.language}
          open={!!detailsBlock}
          onClose={() => setDetailsId(null)}
          onSave={(b) => {
            ed.markSource("manual");
            ed.update((ir0) => replaceBlock(ir0, b));
            setDetailsId(null);
          }}
        />

        <FinalizeDialog issue={issue} ir={ir} disclaimer={draft.disclaimer} busy={busy === "finalize"} onClose={() => setIssue(null)} onGo={goTo} onConfirm={(ids) => void finalize(ids)} />

        {!wide && (
          <Sheet open={panelSheet} onOpenChange={setPanelSheet}>
            <SheetContent size="sm">
              <SheetHeader title="Review" description="Checks, revise with an instruction, and details." />
              {panelBody}
            </SheetContent>
          </Sheet>
        )}
      </DialogContent>
    </Dialog>
  );
}
