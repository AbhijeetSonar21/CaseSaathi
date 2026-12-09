"use client";

import * as React from "react";
import { DocApiError, draftErrorMessage, saveDraft } from "@/components/documents/draft-api";
import type { DocIR, DraftFull, EditSourceKind } from "@/components/documents/draft-types";

export type SaveState = "saved" | "saving" | "unsaved" | "error" | "conflict";

const AUTOSAVE_MS = 1400;

/**
 * Working copy of one draft: edits are kept on the page at once and saved a moment after you stop.
 * The server keeps every save in the version history; a stale base version means someone else saved first.
 */
export function useDraftEditor(caseId: string, initial: DraftFull) {
  const [draft, setDraft] = React.useState<DraftFull>(initial);
  const [ir, setIrState] = React.useState<DocIR>(initial.ir);
  const [title, setTitleState] = React.useState(initial.title);
  const [saveState, setSaveState] = React.useState<SaveState>("saved");
  const [savedAt, setSavedAt] = React.useState<string | null>(initial.updated_at ?? null);
  const [error, setError] = React.useState<string | null>(null);

  const irRef = React.useRef(ir);
  const titleRef = React.useRef(title);
  const draftRef = React.useRef(draft);
  draftRef.current = draft;
  const version = React.useRef(initial.version);
  const dirty = React.useRef(false);
  const seq = React.useRef(0);
  const titleDirty = React.useRef(false);
  const source = React.useRef<{ kind: EditSourceKind; note?: string }>({ kind: "manual" });
  const timer = React.useRef<ReturnType<typeof setTimeout> | null>(null);
  const inflight = React.useRef<Promise<boolean> | null>(null);
  const alive = React.useRef(true);
  React.useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      if (timer.current) clearTimeout(timer.current);
    };
  }, []);

  const set = <T,>(fn: (v: T) => void, v: T) => {
    if (alive.current) fn(v);
  };

  const save = React.useCallback(async (): Promise<boolean> => {
    if (timer.current) {
      clearTimeout(timer.current);
      timer.current = null;
    }
    if (inflight.current) {
      const ok = await inflight.current;
      if (!ok) return false;
    }
    if (!dirty.current && !titleDirty.current) return true;
    const mySeq = seq.current;
    const src = source.current;
    const body = {
      base_version: version.current,
      source: src.kind,
      note: src.note,
      ir: irRef.current,
      ...(titleDirty.current ? { title: titleRef.current } : {}),
    };
    set(setSaveState, "saving");
    const run = (async () => {
      try {
        const res = await saveDraft(caseId, draftRef.current.id, body);
        version.current = res.version;
        if (alive.current) {
          setDraft((d) => ({ ...d, version: res.version, lint: res.lint, sources: res.sources, plain_text: res.plain_text, updated_at: res.updated_at, updated_by: res.updated_by, updated_by_name: res.updated_by_name, title: res.title, missing_placeholders: res.missing_placeholders, page: res.page }));
          setSavedAt(res.updated_at ?? new Date().toISOString());
          setError(null);
        }
        if (seq.current === mySeq) {
          dirty.current = false;
          titleDirty.current = false;
          source.current = { kind: "manual" };
          set(setSaveState, "saved");
        } else {
          // More was typed while this was saving: keep going.
          source.current = { kind: "manual" };
          set(setSaveState, "unsaved");
          timer.current = setTimeout(() => void save(), AUTOSAVE_MS);
        }
        return true;
      } catch (err) {
        if (err instanceof DocApiError && (err.isStale || err.code === "finalized")) {
          set(setSaveState, "conflict");
          set(setError, err.isStale ? "Someone else changed this draft while you were editing." : err.message);
        } else {
          set(setSaveState, "error");
          set(setError, draftErrorMessage(err, "Couldn't save your changes."));
        }
        return false;
      } finally {
        inflight.current = null;
      }
    })();
    inflight.current = run;
    return run;
  }, [caseId]);

  const schedule = React.useCallback(() => {
    if (timer.current) clearTimeout(timer.current);
    seq.current += 1;
    dirty.current = true;
    setSaveState((s) => (s === "conflict" ? s : "unsaved"));
    timer.current = setTimeout(() => void save(), AUTOSAVE_MS);
  }, [save]);

  /** Change the document (from typing, a structure edit or an accepted suggestion). */
  const update = React.useCallback(
    (fn: (ir: DocIR) => DocIR) => {
      const next = fn(irRef.current);
      if (next === irRef.current) return;
      irRef.current = next;
      setIrState(next);
      schedule();
    },
    [schedule],
  );

  /** Replace the whole working copy (undo of a structure edit). */
  const replaceIr = React.useCallback(
    (next: DocIR) => {
      irRef.current = next;
      setIrState(next);
      schedule();
    },
    [schedule],
  );

  const setTitle = React.useCallback(
    (t: string) => {
      titleRef.current = t;
      setTitleState(t);
      titleDirty.current = true;
      schedule();
    },
    [schedule],
  );

  /** How the next save should be recorded in history (typed, dictated, edited with a suggestion). */
  const markSource = React.useCallback((kind: EditSourceKind, note?: string) => {
    const cur = source.current;
    // A suggestion that was accepted stays the reason for this save even if typing follows.
    if (cur.kind === "selection_edit" && kind !== "selection_edit") return;
    source.current = { kind, note: note ?? cur.note };
  }, []);

  /** Adopt a server copy (after finalise, reopen, restore, translate, reload). */
  const adopt = React.useCallback((full: DraftFull) => {
    if (timer.current) clearTimeout(timer.current);
    version.current = full.version;
    irRef.current = full.ir;
    titleRef.current = full.title;
    dirty.current = false;
    titleDirty.current = false;
    source.current = { kind: "manual" };
    seq.current += 1;
    setDraft(full);
    setIrState(full.ir);
    setTitleState(full.title);
    setSavedAt(full.updated_at ?? null);
    setError(null);
    setSaveState("saved");
  }, []);

  /** The server says this copy is out of date (a suggestion or another action was refused for that reason). */
  const markConflict = React.useCallback(() => {
    setSaveState("conflict");
    setError("Someone else changed this draft while you were editing.");
  }, []);

  /** After a conflict: keep what is on the page and save over the newer version. */
  const keepMine = React.useCallback(async (latestVersion: number) => {
    version.current = latestVersion;
    dirty.current = true;
    return save();
  }, [save]);

  // Leaving the page with unsaved changes
  React.useEffect(() => {
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      if (dirty.current || titleDirty.current) {
        e.preventDefault();
        e.returnValue = "";
      }
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => window.removeEventListener("beforeunload", onBeforeUnload);
  }, []);

  return {
    draft,
    ir,
    irRef,
    title,
    saveState,
    savedAt,
    error,
    version: () => version.current,
    isDirty: () => dirty.current || titleDirty.current,
    update,
    replaceIr,
    setTitle,
    markSource,
    save,
    flush: save,
    adopt,
    keepMine,
    markConflict,
  };
}

export type DraftEditorApi = ReturnType<typeof useDraftEditor>;
