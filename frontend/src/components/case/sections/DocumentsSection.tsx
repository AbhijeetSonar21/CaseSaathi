"use client";

import * as React from "react";
import { useSearchParams } from "next/navigation";
import { FileUp, LayoutGrid, List, Lock, Search, UploadCloud } from "lucide-react";
import { apiFetch, downloadFile, errorMessage } from "@/lib/api";
import { invalidate, useApi } from "@/lib/data";
import { useAuth } from "@/context/AuthContext";
import type { DocumentItem } from "@/lib/types";
import { pluralize } from "@/lib/utils";
import { Button, EmptyState, Input, Notice, Segmented, Skeleton, toast, useConfirm } from "@/components/ui";
import { useCase } from "@/components/case/CaseContext";
import { SectionActions } from "@/components/case/SectionActions";
import { DropZone, UploadQueue, useFilePicker } from "@/components/case/documents/UploadPanel";
import { useUploadQueue } from "@/components/case/documents/useUploads";
import { DocumentGrid, DocumentTable, sortDocuments, type DocSort } from "@/components/case/documents/DocumentList";
import { DocumentViewer } from "@/components/case/documents/DocumentViewer";
import { MissingDocuments, reopenMissingDocument, resolveMissingDocument } from "@/components/case/documents/MissingDocuments";
import { KIND_META, canDeleteDocument, fileKindOf, type FileKind } from "@/components/documents/files";

type View = "list" | "grid";
const VIEW_KEY = "casesaathi_documents_view";

export default function DocumentsSection() {
  const { caseId, api, data, refresh, isClosed, isTrashed, setSection } = useCase();
  const { user, can: roleCan } = useAuth();
  const confirm = useConfirm();
  const params = useSearchParams();
  const docs = useApi<DocumentItem[]>(api.documents);

  const [view, setView] = React.useState<View>("list");
  const [query, setQuery] = React.useState("");
  const [kindFilter, setKindFilter] = React.useState<"all" | FileKind>("all");
  const [sort, setSort] = React.useState<DocSort>({ key: "created_at", dir: "desc" });
  const [deleting, setDeleting] = React.useState<string | null>(null);
  const [dragDepth, setDragDepth] = React.useState(0);

  React.useEffect(() => {
    const v = localStorage.getItem(VIEW_KEY);
    if (v === "grid" || v === "list") setView(v);
  }, []);
  const changeView = (v: View) => {
    setView(v);
    localStorage.setItem(VIEW_KEY, v);
  };

  const readOnly = isClosed || isTrashed;
  // "Upload it now" on a document still to collect: once that file is in, tick the item off with it.
  const uploadFor = React.useRef<string | null>(null);
  const pendingTick = React.useRef<{ item: string; name: string } | null>(null);
  const tickOffUploaded = React.useCallback(
    async (done: DocumentItem[]): Promise<boolean> => {
      const p = pendingTick.current;
      pendingTick.current = null;
      if (!p) return false;
      const doc = done.find((d) => d.filename === p.name) ?? (done.length === 1 ? done[0] : undefined);
      if (!doc) return false;
      try {
        await resolveMissingDocument(caseId, p.item, "received", doc.id);
        await refresh();
        toast.success("Uploaded and marked as received", {
          description: `${p.item} · ${doc.filename}`,
          action: {
            label: "Undo",
            onClick: () =>
              void reopenMissingDocument(caseId, p.item)
                .then(() => refresh())
                .catch((err) => toast.error("Couldn't put it back on the list", { description: errorMessage(err) })),
          },
        });
        return true;
      } catch (err) {
        toast.error("The file is uploaded, but the list wasn't updated", { description: errorMessage(err) });
        return false;
      }
    },
    [caseId, refresh],
  );
  const afterUpload = React.useCallback(
    async (done: DocumentItem[], failed: number) => {
      void invalidate(api.documents);
      void refresh();
      if (pendingTick.current && done.length === 1 && failed === 0 && (await tickOffUploaded(done))) return;
      if (pendingTick.current) pendingTick.current = null;
      if (done.length) {
        const unreadable = done.filter((d) => d.notice).length;
        toast.success(done.length === 1 ? "Document added" : `${done.length} documents added`, {
          description:
            unreadable > 0
              ? `${pluralize(unreadable, "file")} couldn't be read, so ${unreadable === 1 ? "its text" : "their text"} won't be searchable. ${unreadable === 1 ? "The original is" : "The originals are"} saved.`
              : failed > 0
                ? `${pluralize(failed, "file")} didn't upload. See the list above.`
                : done.length === 1
                  ? done[0].filename
                  : undefined,
        });
      }
    },
    [api.documents, refresh, tickOffUploaded],
  );
  const uploads = useUploadQueue(caseId, (done, failed) => void afterUpload(done, failed));
  const addFiles = (files: File[]) => {
    if (readOnly) return;
    uploads.add(files);
  };
  const picker = useFilePicker(addFiles);
  const itemPicker = useFilePicker((files) => {
    const file = files[0];
    const item = uploadFor.current;
    uploadFor.current = null;
    if (!file || !item || readOnly) return;
    pendingTick.current = { item, name: file.name };
    uploads.add([file]);
  });

  const user_ = user ? { id: user.id, role: user.role } : null;
  const deleteAny = roleCan("delete_documents");
  const canDelete = React.useCallback((d: DocumentItem) => !readOnly && canDeleteDocument(d, user_, deleteAny), [readOnly, user_?.id, user_?.role, deleteAny]); // eslint-disable-line react-hooks/exhaustive-deps

  /* ------------------------------ viewer deep link ----------------------------- */
  const docParam = params.get("doc");
  const pageParam = parseInt(params.get("page") || "1", 10);
  const openDoc = (d: DocumentItem) => setSection("documents", { doc: d.id, page: null });
  const closeViewer = () => setSection("documents", { doc: null, page: null });
  const viewing = docParam ? docs.data?.find((d) => d.id === docParam) : undefined;

  const download = async (d: DocumentItem) => {
    try {
      await downloadFile(`/api/documents/${d.id}/download`, d.filename);
    } catch (err) {
      toast.error("Couldn't download the file", { description: errorMessage(err) });
    }
  };

  const remove = async (d: DocumentItem) => {
    const ok = await confirm({
      title: `Delete “${d.filename}”?`,
      description: "It is removed from the case file and from search. Anything already quoted from it elsewhere stays as written. This can't be undone.",
      confirmLabel: "Delete file",
      tone: "danger",
    });
    if (!ok) return;
    setDeleting(d.id);
    try {
      await apiFetch(`/api/documents/${d.id}`, { method: "DELETE" });
      toast.success("File deleted", { description: d.filename });
      if (docParam === d.id) closeViewer();
      await Promise.all([invalidate(api.documents), refresh()]);
    } catch (err) {
      toast.error("Couldn't delete the file", { description: errorMessage(err) });
    } finally {
      setDeleting(null);
    }
  };

  /* --------------------------------- filtering --------------------------------- */
  const all = docs.data ?? [];
  const counts = React.useMemo(() => {
    const c: Record<FileKind, number> = { pdf: 0, word: 0, image: 0, text: 0 };
    for (const d of all) c[fileKindOf(d.filename, d.file_type)] += 1;
    return c;
  }, [all]);
  const shown = React.useMemo(() => {
    const q = query.trim().toLowerCase();
    const list = all.filter((d) => {
      if (kindFilter !== "all" && fileKindOf(d.filename, d.file_type) !== kindFilter) return false;
      if (!q) return true;
      return d.filename.toLowerCase().includes(q) || (d.uploaded_by_name ?? "").toLowerCase().includes(q);
    });
    return sortDocuments(list, sort);
  }, [all, query, kindFilter, sort]);
  const toggleSort = (key: DocSort["key"]) =>
    setSort((s) => (s.key === key ? { key, dir: s.dir === "asc" ? "desc" : "asc" } : { key, dir: key === "name" ? "asc" : "desc" }));

  const kindOptions = [
    { value: "all" as const, label: "All", count: all.length },
    ...(["pdf", "word", "image", "text"] as FileKind[]).filter((k) => counts[k] > 0).map((k) => ({ value: k, label: KIND_META[k].plural, count: counts[k] })),
  ];

  /* ----------------------------------- render ---------------------------------- */
  const dragging = dragDepth > 0 && !readOnly;
  const hasFiles = all.length > 0;

  return (
    <div
      className="relative space-y-5"
      onDragEnter={(e) => {
        if (readOnly || !e.dataTransfer.types.includes("Files")) return;
        e.preventDefault();
        setDragDepth((n) => n + 1);
      }}
      onDragOver={(e) => {
        if (readOnly || !e.dataTransfer.types.includes("Files")) return;
        e.preventDefault();
      }}
      onDragLeave={(e) => {
        if (readOnly || !e.dataTransfer.types.includes("Files")) return;
        setDragDepth((n) => Math.max(0, n - 1));
      }}
      onDrop={(e) => {
        if (readOnly || !e.dataTransfer.types.includes("Files")) return;
        e.preventDefault();
        setDragDepth(0);
        const dropped = Array.from(e.dataTransfer.files ?? []);
        if (dropped.length) addFiles(dropped);
      }}
    >
      {picker.input}
      {itemPicker.input}

      <SectionActions>
        {hasFiles && (
          <Segmented
            value={view}
            onValueChange={changeView}
            aria-label="Layout"
            options={[
              { value: "list", label: <span className="sr-only sm:not-sr-only">List</span>, icon: <List /> },
              { value: "grid", label: <span className="sr-only sm:not-sr-only">Grid</span>, icon: <LayoutGrid /> },
            ]}
          />
        )}
        {!readOnly && (
          <Button variant="primary" onClick={picker.open}>
            <FileUp />
            Upload documents
          </Button>
        )}
      </SectionActions>

      {readOnly && (
        <Notice tone="neutral" icon={<Lock />}>
          {isTrashed ? "This case is in the trash. Restore it to add or remove files." : "This case is closed. Reopen it to add or remove files."}
        </Notice>
      )}

      <MissingDocuments
        caseId={caseId}
        items={data?.missing_documents ?? []}
        collected={data?.documents_collected ?? []}
        documents={all}
        readOnly={readOnly}
        onUploadFor={(item) => {
          uploadFor.current = item;
          itemPicker.open();
        }}
        onOpenDocument={(id) => setSection("documents", { doc: id, page: null })}
        onChanged={refresh}
      />

      <UploadQueue items={uploads.items} onRetry={uploads.retry} onDismiss={uploads.dismiss} onClear={uploads.clearFinished} />

      {!readOnly && (!hasFiles && !docs.isLoading ? <DropZone onFiles={addFiles} onBrowse={picker.open} dragging={dragging} /> : hasFiles ? <DropZone compact onFiles={addFiles} onBrowse={picker.open} dragging={dragging} /> : null)}

      {docs.error && !docs.data ? (
        <Notice
          tone="danger"
          title="Couldn't load the documents"
          action={
            <Button size="sm" variant="secondary" onClick={() => void docs.mutate()}>
              Try again
            </Button>
          }
        >
          {docs.error.message}
        </Notice>
      ) : docs.isLoading && !docs.data ? (
        <div className="space-y-2" aria-busy>
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-14 w-full rounded-xl" />
          ))}
        </div>
      ) : hasFiles ? (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="w-full sm:w-72">
              <Input
                inputSize="sm"
                leading={<Search />}
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Search by file name or who added it"
                aria-label="Search documents"
              />
            </div>
            {kindOptions.length > 2 && (
              <div className="scroll-thin max-w-full overflow-x-auto">
                <Segmented value={kindFilter} onValueChange={setKindFilter} options={kindOptions} aria-label="File type" />
              </div>
            )}
          </div>
          {shown.length === 0 ? (
            <EmptyState
              compact
              icon={<Search />}
              title="No files match"
              description="Try a different name, or clear the filter."
              action={
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() => {
                    setQuery("");
                    setKindFilter("all");
                  }}
                >
                  Clear filters
                </Button>
              }
            />
          ) : view === "list" ? (
            <DocumentTable docs={shown} sort={sort} onSort={toggleSort} canDelete={canDelete} onOpen={openDoc} onDownload={download} onDelete={remove} activeId={docParam} />
          ) : (
            <DocumentGrid docs={shown} canDelete={canDelete} onOpen={openDoc} onDownload={download} onDelete={remove} activeId={docParam} />
          )}
          <p className="text-xs text-fg-subtle">{shown.length === all.length ? pluralize(all.length, "file") : `${shown.length} of ${pluralize(all.length, "file")}`}</p>
        </div>
      ) : readOnly ? (
        <EmptyState icon={<UploadCloud />} title="No files in this case" description="Nothing was added to the case file." />
      ) : null}

      {docParam && !docs.isLoading && (
        <DocumentViewer
          caseId={caseId}
          docId={docParam}
          doc={viewing}
          open
          initialPage={Number.isFinite(pageParam) && pageParam > 0 ? pageParam : 1}
          canDelete={!!viewing && canDelete(viewing)}
          deleting={deleting === docParam}
          onDelete={remove}
          onClose={closeViewer}
        />
      )}

      {dragging && (
        <div className="pointer-events-none absolute inset-0 z-10 rounded-xl border-2 border-dashed border-primary bg-primary-soft/50" aria-hidden />
      )}
    </div>
  );
}
