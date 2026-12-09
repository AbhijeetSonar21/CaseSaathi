"use client";

import * as React from "react";
import { Download, FileText, FileType2, LayoutTemplate, MoreHorizontal, Pencil, Search, Star, Trash2, Upload } from "lucide-react";
import { useAuth } from "@/context/AuthContext";
import { apiFetch, downloadFile, errorMessage } from "@/lib/api";
import { invalidate, useApi } from "@/lib/data";
import { languageName } from "@/lib/languages";
import { formatDate } from "@/lib/utils";
import {
  Badge,
  Button,
  Dialog,
  DialogBody,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  EmptyState,
  Field,
  Input,
  Notice,
  PageHeader,
  Skeleton,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableHeader,
  TableRow,
  Tooltip,
  toast,
  useConfirm,
} from "@/components/ui";
import { defaultLabel, dropLocalFormatDefaults, setFormatDefault } from "@/components/documents/format-defaults";
import type { TemplateFull, TemplateSummary } from "@/components/documents/template-types";
import { FormatSheet } from "./FormatSheet";
import { UploadFormatDialog } from "./UploadFormatDialog";

const LIST = "/api/templates";

function KindIcon({ t }: { t: TemplateSummary }) {
  const pdf = t.source_format === "pdf";
  return (
    <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-surface-sunken text-fg-muted" aria-hidden>
      {pdf ? <FileText className="size-[18px]" /> : <FileType2 className="size-[18px]" />}
    </span>
  );
}

/** Court formats: upload, review, rename, set as default, delete. */
export function TemplatesView() {
  const { user, can } = useAuth();
  const confirm = useConfirm();
  const list = useApi<TemplateSummary[]>(LIST);
  const [uploadOpen, setUploadOpen] = React.useState(false);
  const [dropped, setDropped] = React.useState<File | null>(null);
  const [openId, setOpenId] = React.useState<string | null>(null);
  const [renaming, setRenaming] = React.useState<TemplateSummary | null>(null);
  const [newName, setNewName] = React.useState("");
  const [busy, setBusy] = React.useState<string | null>(null);
  const [query, setQuery] = React.useState("");
  const [dragDepth, setDragDepth] = React.useState(0);
  const fileInput = React.useRef<HTMLInputElement | null>(null);

  // The default used to be remembered per browser; it is now a firm-wide setting on the server.
  React.useEffect(() => dropLocalFormatDefaults(), []);

  const isSenior = can("manage_court_formats"); // may change anyone's format and choose the firm default
  const canChange = (t: TemplateSummary) => !t.is_sample && (isSenior || t.created_by === user?.id);
  /** A sample can only be made the default by a senior advocate. */
  const canSetDefault = (t: TemplateSummary) => (t.is_sample ? isSenior : canChange(t));

  const all = list.data ?? [];
  const q = query.trim().toLowerCase();
  const matches = (t: TemplateSummary) => !q || t.name.toLowerCase().includes(q) || (t.doc_type_label ?? "").toLowerCase().includes(q) || t.original_filename.toLowerCase().includes(q);
  const mine = all.filter((t) => !t.is_sample && matches(t));
  const samples = all.filter((t) => t.is_sample && matches(t));
  const hasAny = all.length > 0;

  const refresh = () => invalidate(LIST);

  const remove = async (t: TemplateSummary) => {
    const ok = await confirm({
      title: `Delete “${t.name}”?`,
      description: "Drafts already written in this format keep their text and layout. New drafts can no longer use it. This can't be undone.",
      confirmLabel: "Delete court format",
      tone: "danger",
    });
    if (!ok) return;
    setBusy(t.id);
    try {
      const res = await apiFetch<{ deleted?: boolean; drafts_using?: number }>(`${LIST}/${t.id}`, { method: "DELETE" });
      const using = res?.drafts_using ?? 0;
      toast.success("Court format deleted", { description: using > 0 ? `${using} ${using === 1 ? "draft keeps" : "drafts keep"} its text and layout.` : t.name });
      if (openId === t.id) setOpenId(null);
      await refresh();
    } catch (err) {
      toast.error("Couldn't delete the court format", { description: errorMessage(err) });
    } finally {
      setBusy(null);
    }
  };

  const makeDefault = async (t: TemplateSummary) => {
    if (!t.doc_type) {
      setOpenId(t.id);
      toast.info("Choose what this format is for first", { description: "Then switch on “Use it by default”." });
      return;
    }
    if (t.status !== "ready" && !t.is_default) {
      setOpenId(t.id);
      toast.info("Check this format first", { description: "Look through what we found and mark it ready. Then it can be the default." });
      return;
    }
    const on = !t.is_default;
    setBusy(t.id);
    try {
      await setFormatDefault(t.id, on);
      toast.success(on ? `Now the default for ${(t.doc_type_label ?? "this document").toLowerCase()}` : "No longer the default", { description: t.name });
      await invalidate(`${LIST}/${t.id}`);
    } catch (err) {
      toast.error("Couldn't change the default", { description: errorMessage(err) });
    } finally {
      setBusy(null);
    }
  };

  const rename = async () => {
    if (!renaming || !newName.trim()) return;
    setBusy(renaming.id);
    try {
      await apiFetch(`${LIST}/${renaming.id}`, { method: "PATCH", body: JSON.stringify({ name: newName.trim() }) });
      toast.success("Renamed", { description: newName.trim() });
      setRenaming(null);
      await Promise.all([refresh(), invalidate(`${LIST}/${renaming.id}`)]);
    } catch (err) {
      toast.error("Couldn't rename the court format", { description: errorMessage(err) });
    } finally {
      setBusy(null);
    }
  };

  const download = (t: TemplateSummary) =>
    downloadFile(`${LIST}/${t.id}/file`, t.original_filename).catch((err) => toast.error("Couldn't download the file", { description: errorMessage(err) }));

  const onUploaded = (t: TemplateFull) => {
    toast.success("Court format added", { description: t.status === "ready" ? t.name : "Have a look at what we found, then mark it ready." });
    void refresh();
    setOpenId(t.id);
  };

  const openUpload = (file?: File | null) => {
    setDropped(file ?? null);
    setUploadOpen(true);
  };

  const row = (t: TemplateSummary) => {
    const isDefault = !!t.is_default;
    const def = defaultLabel(t);
    const badges = (
      <div className="flex flex-wrap items-center gap-1.5">
        {t.is_sample ? (
          <Badge tone="neutral" size="sm">
            Sample
          </Badge>
        ) : (
          <Badge tone={t.status === "ready" ? "success" : "warning"} size="sm" dot>
            {t.status === "ready" ? "Ready" : "Needs a check"}
          </Badge>
        )}
        {isDefault && (
          <Tooltip content={def.court ? `Used for new ${(t.doc_type_label ?? "document").toLowerCase()} drafts in cases of ${def.court}` : `Used for every new ${(t.doc_type_label ?? "document").toLowerCase()} draft`}>
            <span>
              <Badge tone="primary" size="sm">
                <Star className="size-3" /> {def.title}
              </Badge>
            </span>
          </Tooltip>
        )}
        {isDefault && def.court && <span className="basis-full text-2xs text-fg-subtle">Only for {def.court}</span>}
      </div>
    );
    return (
      <TableRow
        key={t.id}
        selected={openId === t.id}
        tabIndex={0}
        aria-label={`Open ${t.name}`}
        onClick={() => setOpenId(t.id)}
        onKeyDown={(e: React.KeyboardEvent) => {
          if (e.key === "Enter" && e.target === e.currentTarget) setOpenId(t.id);
        }}
      >
        <TableCell className="max-w-0 min-w-[240px]">
          <div className="flex items-center gap-3">
            <KindIcon t={t} />
            <div className="min-w-0">
              <p className="truncate text-sm font-medium text-fg">{t.name}</p>
              <p className="truncate text-xs text-fg-subtle">
                {t.source_format === "pdf" ? "PDF" : "Word"} · {t.original_filename}
              </p>
              <div className="mt-1 sm:hidden">{badges}</div>
            </div>
          </div>
        </TableCell>
        <TableCell className="hidden whitespace-nowrap text-sm text-fg-muted md:table-cell">{t.doc_type_label ?? "Any document"}</TableCell>
        <TableCell className="hidden whitespace-nowrap text-sm text-fg-muted lg:table-cell">{languageName(t.language)}</TableCell>
        <TableCell className="hidden sm:table-cell">{badges}</TableCell>
        <TableCell className="hidden whitespace-nowrap text-sm text-fg-muted lg:table-cell">{t.used_by_drafts ? `${t.used_by_drafts} ${t.used_by_drafts === 1 ? "draft" : "drafts"}` : "—"}</TableCell>
        <TableCell className="hidden whitespace-nowrap text-sm text-fg-muted sm:table-cell">
          <Tooltip content={t.created_by_name ? `Added by ${t.created_by_name}` : "Added with CaseSaathi"}>
            <span>{t.is_sample ? "—" : formatDate(t.created_at)}</span>
          </Tooltip>
        </TableCell>
        <TableCell>
          <div className="flex items-center justify-end">
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button variant="ghost" size="icon-sm" aria-label={`More actions for ${t.name}`} onClick={(e) => e.stopPropagation()} loading={busy === t.id}>
                  <MoreHorizontal />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="w-56" onClick={(e) => e.stopPropagation()}>
                <DropdownMenuItem onSelect={() => setOpenId(t.id)}>
                  <Search /> Review what we found
                </DropdownMenuItem>
                {canSetDefault(t) && (
                  <DropdownMenuItem onSelect={() => void makeDefault(t)}>
                    <Star /> {isDefault ? "Stop using by default" : "Use by default"}
                  </DropdownMenuItem>
                )}
                {canChange(t) && (
                  <DropdownMenuItem
                    onSelect={() => {
                      setRenaming(t);
                      setNewName(t.name);
                    }}
                  >
                    <Pencil /> Rename…
                  </DropdownMenuItem>
                )}
                <DropdownMenuItem onSelect={() => void download(t)}>
                  <Download /> Download the original
                </DropdownMenuItem>
                {canChange(t) && (
                  <>
                    <DropdownMenuSeparator />
                    <DropdownMenuItem tone="danger" onSelect={() => void remove(t)}>
                      <Trash2 /> Delete
                    </DropdownMenuItem>
                  </>
                )}
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        </TableCell>
      </TableRow>
    );
  };

  const table = (items: TemplateSummary[], label: string) =>
    items.length > 0 && (
      <section className="space-y-2" aria-label={label}>
        <h2 className="px-1 text-sm font-semibold text-fg">{label}</h2>
        <TableContainer>
          <Table className="table-fixed">
            <TableHeader>
              <tr>
                <TableHead>Format</TableHead>
                <TableHead className="hidden w-[130px] md:table-cell">For</TableHead>
                <TableHead className="hidden w-[100px] lg:table-cell">Language</TableHead>
                <TableHead className="hidden w-[170px] sm:table-cell">Status</TableHead>
                <TableHead className="hidden w-[90px] lg:table-cell">Used</TableHead>
                <TableHead className="hidden w-[110px] sm:table-cell">Added</TableHead>
                <TableHead className="w-[56px]">
                  <span className="sr-only">Actions</span>
                </TableHead>
              </tr>
            </TableHeader>
            <TableBody>{items.map(row)}</TableBody>
          </Table>
        </TableContainer>
      </section>
    );

  return (
    <div
      className="relative mx-auto w-full max-w-[1200px] space-y-6"
      onDragEnter={(e) => {
        if (!e.dataTransfer.types.includes("Files")) return;
        e.preventDefault();
        setDragDepth((n) => n + 1);
      }}
      onDragOver={(e) => {
        if (e.dataTransfer.types.includes("Files")) e.preventDefault();
      }}
      onDragLeave={(e) => {
        if (e.dataTransfer.types.includes("Files")) setDragDepth((n) => Math.max(0, n - 1));
      }}
      onDrop={(e) => {
        if (!e.dataTransfer.types.includes("Files")) return;
        e.preventDefault();
        setDragDepth(0);
        const f = e.dataTransfer.files?.[0];
        if (f) openUpload(f);
      }}
    >
      <input
        ref={fileInput}
        type="file"
        accept=".docx,.pdf"
        hidden
        tabIndex={-1}
        aria-hidden
        onChange={(e) => {
          const f = e.target.files?.[0];
          e.target.value = "";
          if (f) openUpload(f);
        }}
      />
      <PageHeader
        title="Court formats"
        description="Your court's page layout. Drafts follow it and export to Word and PDF."
        actions={
          <Button variant="primary" onClick={() => openUpload()}>
            <Upload />
            Upload a format
          </Button>
        }
      />

      {dragDepth > 0 && (
        <div className="pointer-events-none absolute inset-0 z-10 flex items-center justify-center rounded-2xl border-2 border-dashed border-primary bg-primary-soft/70 text-sm font-medium text-primary">
          Drop your Word or PDF court format to upload it
        </div>
      )}

      {list.error && !list.data ? (
        <Notice
          tone="danger"
          title="Couldn't load the court formats"
          action={
            <Button size="sm" variant="secondary" onClick={() => void list.mutate()}>
              Try again
            </Button>
          }
        >
          {errorMessage(list.error)}
        </Notice>
      ) : list.isLoading && !list.data ? (
        <div className="space-y-2" aria-busy>
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-14 w-full rounded-xl" />
          ))}
        </div>
      ) : !hasAny ? (
        <EmptyState
          icon={<LayoutTemplate />}
          title="No court formats yet"
          description="Upload a Word or PDF example of your court's layout. Drafts follow it."
          action={
            <Button variant="primary" onClick={() => openUpload()}>
              <Upload />
              Upload a format
            </Button>
          }
        />
      ) : (
        <>
          <div className="w-full sm:w-72">
            <Input inputSize="sm" leading={<Search />} value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search court formats" aria-label="Search court formats" />
          </div>
          {mine.length === 0 && !q && (
            <p className="max-w-2xl text-sm text-fg-subtle">
              <span className="font-medium text-fg-muted">You haven&apos;t added a format yet.</span> The samples below work for any court. Upload your own to match your court&apos;s margins, font and wording.
            </p>
          )}
          {table(mine, "Your formats")}
          {table(samples, "Samples that come with CaseSaathi")}
          {mine.length === 0 && samples.length === 0 && q && <EmptyState compact icon={<Search />} title="No court formats match" description="Try a different name." />}
        </>
      )}

      <UploadFormatDialog open={uploadOpen} onOpenChange={setUploadOpen} initialFile={dropped} onUploaded={onUploaded} />

      <FormatSheet
        id={openId}
        open={!!openId}
        canDelete={!!openId && all.some((t) => t.id === openId && canChange(t))}
        deleting={!!openId && busy === openId}
        onClose={() => setOpenId(null)}
        onDelete={(t) => {
          const s = all.find((x) => x.id === t.id);
          if (s) void remove(s);
        }}
      />

      <Dialog open={!!renaming} onOpenChange={(o) => !o && setRenaming(null)}>
        <DialogContent size="sm">
          <DialogHeader title="Rename court format" />
          <DialogBody>
            <Field label="Name" htmlFor="rename-fmt">
              <Input
                id="rename-fmt"
                value={newName}
                onChange={(e) => setNewName(e.target.value)}
                maxLength={120}
                autoFocus
                onKeyDown={(e) => {
                  if (e.key === "Enter") void rename();
                }}
              />
            </Field>
          </DialogBody>
          <DialogFooter>
            <Button variant="ghost" onClick={() => setRenaming(null)}>
              Cancel
            </Button>
            <Button variant="primary" onClick={() => void rename()} disabled={!newName.trim()} loading={!!renaming && busy === renaming.id}>
              Rename
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
