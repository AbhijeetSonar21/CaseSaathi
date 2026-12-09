"use client";

import * as React from "react";
import { errorMessage } from "@/lib/api";
import type { DocumentItem } from "@/lib/types";
import { uploadWithProgress } from "@/components/documents/upload";
import { validateUpload } from "@/components/documents/files";

export type UploadStatus = "queued" | "uploading" | "reading" | "done" | "error";

export interface UploadItem {
  id: string;
  name: string;
  size: number;
  status: UploadStatus;
  /** 0–100 while the bytes are sent. */
  progress: number;
  error?: string;
  /** Something the user should know even though the upload worked (e.g. text couldn't be read). */
  notice?: string | null;
  doc?: DocumentItem;
  /** The file is still held, so a failed upload can be retried. */
  retryable?: boolean;
}

const CONCURRENCY = 2;

/**
 * Upload queue for the case file: validates in plain words, sends two files at a time with progress,
 * keeps failed files so they can be retried, and reports when a batch has finished.
 */
export function useUploadQueue(caseId: string, onBatchDone: (done: DocumentItem[], failed: number) => void) {
  const [items, setItems] = React.useState<UploadItem[]>([]);
  const files = React.useRef(new Map<string, File>());
  const queue = React.useRef<string[]>([]);
  const running = React.useRef(0);
  const batch = React.useRef<{ done: DocumentItem[]; failed: number; total: number; finished: number }>({ done: [], failed: 0, total: 0, finished: 0 });
  const doneRef = React.useRef(onBatchDone);
  doneRef.current = onBatchDone;

  const patch = React.useCallback((id: string, p: Partial<UploadItem>) => {
    setItems((list) => list.map((i) => (i.id === id ? { ...i, ...p } : i)));
  }, []);

  const finishOne = React.useCallback((ok: DocumentItem | null) => {
    const b = batch.current;
    b.finished += 1;
    if (ok) b.done.push(ok);
    else b.failed += 1;
    if (b.finished >= b.total) {
      const { done, failed } = b;
      batch.current = { done: [], failed: 0, total: 0, finished: 0 };
      doneRef.current(done, failed);
    }
  }, []);

  const pump = React.useCallback(() => {
    while (running.current < CONCURRENCY && queue.current.length) {
      const id = queue.current.shift() as string;
      const file = files.current.get(id);
      if (!file) continue;
      running.current += 1;
      patch(id, { status: "uploading", progress: 0, error: undefined });
      uploadWithProgress<DocumentItem>(`/api/cases/${caseId}/documents`, file, {
        onProgress: (p) => patch(id, p >= 100 ? { progress: 100, status: "reading" } : { progress: p }),
      })
        .then((doc) => {
          files.current.delete(id);
          patch(id, { status: "done", progress: 100, doc, notice: doc?.notice ?? null });
          finishOne(doc);
        })
        .catch((err) => {
          patch(id, { status: "error", error: errorMessage(err, "The upload didn't go through. Please try again.") });
          finishOne(null);
        })
        .finally(() => {
          running.current -= 1;
          pump();
        });
    }
  }, [caseId, patch, finishOne]);

  const add = React.useCallback(
    (picked: File[]) => {
      if (!picked.length) return;
      const next: UploadItem[] = [];
      let toSend = 0;
      for (const file of picked) {
        const id = `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
        const problem = validateUpload(file);
        if (problem) {
          next.push({ id, name: file.name, size: file.size, status: "error", progress: 0, error: problem });
          continue;
        }
        files.current.set(id, file);
        queue.current.push(id);
        toSend += 1;
        next.push({ id, name: file.name, size: file.size, status: "queued", progress: 0, retryable: true });
      }
      if (toSend) batch.current.total += toSend;
      setItems((list) => [...next, ...list]);
      pump();
    },
    [pump],
  );

  const retry = React.useCallback(
    (id: string) => {
      if (!files.current.has(id)) return;
      batch.current.total += 1;
      queue.current.push(id);
      patch(id, { status: "queued", progress: 0, error: undefined });
      pump();
    },
    [patch, pump],
  );

  const dismiss = React.useCallback((id: string) => {
    files.current.delete(id);
    queue.current = queue.current.filter((q) => q !== id);
    setItems((list) => list.filter((i) => i.id !== id));
  }, []);

  const clearFinished = React.useCallback(() => {
    setItems((list) => list.filter((i) => i.status === "queued" || i.status === "uploading" || i.status === "reading" || (i.status === "error" && files.current.has(i.id))));
  }, []);

  const busy = items.some((i) => i.status === "queued" || i.status === "uploading" || i.status === "reading");
  return { items, add, retry, dismiss, clearFinished, busy };
}
