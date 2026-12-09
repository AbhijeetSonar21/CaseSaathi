"use client";

import * as React from "react";
import { CheckCircle2, Download, Eye, MessageSquareText, MoreHorizontal, ScanLine, Trash2, TriangleAlert } from "lucide-react";
import { useAuth } from "@/context/AuthContext";
import { languageTag } from "@/lib/languages";
import type { DocumentItem } from "@/lib/types";
import { cn, formatBytes, formatDate, formatDateTime, formatRelative } from "@/lib/utils";
import {
  Badge,
  Button,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableHeader,
  TableRow,
  Tooltip,
} from "@/components/ui";
import { KIND_META, fileKindOf, readingStatus } from "@/components/documents/files";
import { useOptionalAssistant } from "@/components/case/assistant/AssistantContext";

/** "Ask about this document": opens the case assistant already narrowed to this one file. */
export function useAskAboutDocument() {
  const assistant = useOptionalAssistant();
  const open = assistant?.open;
  return React.useMemo(
    () => (open ? (d: Pick<DocumentItem, "id" | "filename">) => open({ scope: { kind: "document", id: d.id, name: d.filename } }) : null),
    [open],
  );
}

export type DocSort = { key: "name" | "created_at" | "file_size"; dir: "asc" | "desc" };

export function sortDocuments(docs: DocumentItem[], sort: DocSort): DocumentItem[] {
  const m = sort.dir === "asc" ? 1 : -1;
  return [...docs].sort((a, b) => {
    if (sort.key === "name") return a.filename.localeCompare(b.filename, "en", { numeric: true, sensitivity: "base" }) * m;
    if (sort.key === "file_size") return (a.file_size - b.file_size) * m;
    return ((new Date(a.created_at ?? 0).getTime() || 0) - (new Date(b.created_at ?? 0).getTime() || 0)) * m;
  });
}

export function FileIcon({ doc, className }: { doc: DocumentItem; className?: string }) {
  const meta = KIND_META[fileKindOf(doc.filename, doc.file_type)];
  const Icon = meta.icon;
  return (
    <span className={cn("flex size-9 shrink-0 items-center justify-center rounded-lg", meta.tint, className)} aria-hidden>
      <Icon className="size-[18px]" />
    </span>
  );
}

/** Reading status as one quiet line: only the states that need attention get colour. */
export function ReadingStatus({ doc, className }: { doc: DocumentItem; className?: string }) {
  const s = readingStatus(doc);
  if (!s) return null;
  const Icon = s.tone === "warning" ? TriangleAlert : s.tone === "info" ? ScanLine : s.tone === "success" ? CheckCircle2 : null;
  const cls = { success: "text-fg-subtle", info: "text-info", warning: "text-warning", neutral: "text-fg-subtle" }[s.tone];
  const body = (
    <span className={cn("inline-flex items-center gap-1 whitespace-nowrap text-xs", cls, className)}>
      {Icon && <Icon className={cn("size-3.5", s.tone === "success" && "text-success/80")} aria-hidden />}
      {s.label}
    </span>
  );
  return doc.notice ? <Tooltip content={doc.notice}>{body}</Tooltip> : body;
}

function RowMenu({
  doc,
  canDelete,
  onOpen,
  onDownload,
  onDelete,
  askOnlyHere,
}: {
  doc: DocumentItem;
  /** The table shows the ask button in the row on wider screens; the menu then offers it on small screens only. */
  askOnlyHere?: boolean;
  canDelete: boolean;
  onOpen: (d: DocumentItem) => void;
  onDownload: (d: DocumentItem) => void;
  onDelete: (d: DocumentItem) => void;
}) {
  const ask = useAskAboutDocument();
  const { can } = useAuth();
  const roleBlocked = !canDelete && !can("delete_documents");
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" size="icon-sm" aria-label={`More actions for ${doc.filename}`} onClick={(e) => e.stopPropagation()}>
          <MoreHorizontal />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-48" onClick={(e) => e.stopPropagation()}>
        <DropdownMenuItem onSelect={() => onOpen(doc)}>
          <Eye /> Open
        </DropdownMenuItem>
        {ask && (
          <DropdownMenuItem onSelect={() => ask(doc)} className={askOnlyHere ? "sm:hidden" : undefined}>
            <MessageSquareText /> Ask about this document
          </DropdownMenuItem>
        )}
        <DropdownMenuItem onSelect={() => onDownload(doc)}>
          <Download /> Download
        </DropdownMenuItem>
        {canDelete && (
          <>
            <DropdownMenuSeparator />
            <DropdownMenuItem tone="danger" onSelect={() => onDelete(doc)}>
              <Trash2 /> Delete
            </DropdownMenuItem>
          </>
        )}
        {roleBlocked && (
          <>
            <DropdownMenuSeparator />
            <Tooltip content="Your role can't do this" side="left">
              <span className="block">
                <DropdownMenuItem disabled>
                  <Trash2 /> Delete
                </DropdownMenuItem>
              </span>
            </Tooltip>
          </>
        )}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

interface ListProps {
  docs: DocumentItem[];
  sort: DocSort;
  onSort: (key: DocSort["key"]) => void;
  canDelete: (d: DocumentItem) => boolean;
  onOpen: (d: DocumentItem) => void;
  onDownload: (d: DocumentItem) => void;
  onDelete: (d: DocumentItem) => void;
  activeId?: string | null;
}

export function DocumentTable({ docs, sort, onSort, canDelete, onOpen, onDownload, onDelete, activeId }: ListProps) {
  const ask = useAskAboutDocument();
  const dir = (k: DocSort["key"]) => (sort.key === k ? sort.dir : null);
  return (
    <TableContainer>
      <Table>
        <TableHeader>
          <tr>
            <TableHead sortable sortDirection={dir("name")} onSort={() => onSort("name")}>
              Name
            </TableHead>
            <TableHead className="hidden md:table-cell">Reading</TableHead>
            <TableHead className="hidden lg:table-cell">Added by</TableHead>
            <TableHead sortable sortDirection={dir("created_at")} onSort={() => onSort("created_at")} className="hidden sm:table-cell">
              Added
            </TableHead>
            <TableHead sortable sortDirection={dir("file_size")} onSort={() => onSort("file_size")} className="hidden text-right md:table-cell">
              Size
            </TableHead>
            <TableHead className="w-[1%]">
              <span className="sr-only">Actions</span>
            </TableHead>
          </tr>
        </TableHeader>
        <TableBody>
          {docs.map((d) => {
            const kind = fileKindOf(d.filename, d.file_type);
            return (
              <TableRow
                key={d.id}
                selected={activeId === d.id}
                onClick={() => onOpen(d)}
                tabIndex={0}
                onKeyDown={(e: React.KeyboardEvent) => {
                  if (e.key === "Enter" && e.target === e.currentTarget) onOpen(d);
                }}
                aria-label={`Open ${d.filename}`}
              >
                <TableCell className="max-w-0 min-w-[220px]">
                  <div className="flex items-center gap-3">
                    <FileIcon doc={d} />
                    <div className="min-w-0">
                      <p className="truncate text-sm font-medium text-fg" lang={languageTag(d.text_language ?? "en")}>
                        {d.filename}
                      </p>
                      <p className="truncate text-xs text-fg-subtle">
                        {KIND_META[kind].label}
                        <span className="sm:hidden"> · {formatDate(d.created_at)}</span>
                        <span className="md:hidden"> · {formatBytes(d.file_size)}</span>
                      </p>
                      <ReadingStatus doc={d} className="mt-0.5 md:hidden" />
                    </div>
                  </div>
                </TableCell>
                <TableCell className="hidden md:table-cell">
                  <ReadingStatus doc={d} />
                </TableCell>
                <TableCell className="hidden text-sm text-fg-muted lg:table-cell">{d.uploaded_by_name || "—"}</TableCell>
                <TableCell className="hidden whitespace-nowrap text-sm text-fg-muted sm:table-cell">
                  <Tooltip content={formatDateTime(d.created_at)}>
                    <span>{formatDate(d.created_at)}</span>
                  </Tooltip>
                </TableCell>
                <TableCell className="tnum hidden whitespace-nowrap text-right text-sm text-fg-muted md:table-cell">{formatBytes(d.file_size)}</TableCell>
                <TableCell>
                  <div className="flex items-center justify-end gap-0.5">
                    {ask && (
                      <Tooltip content="Ask about this document">
                        <Button
                          variant="ghost"
                          size="icon-sm"
                          aria-label={`Ask about ${d.filename}`}
                          className="hidden sm:inline-flex"
                          onClick={(e) => {
                            e.stopPropagation();
                            ask(d);
                          }}
                        >
                          <MessageSquareText />
                        </Button>
                      </Tooltip>
                    )}
                    <Tooltip content="Download">
                      <Button
                        variant="ghost"
                        size="icon-sm"
                        aria-label={`Download ${d.filename}`}
                        className="hidden sm:inline-flex"
                        onClick={(e) => {
                          e.stopPropagation();
                          onDownload(d);
                        }}
                      >
                        <Download />
                      </Button>
                    </Tooltip>
                    <RowMenu doc={d} askOnlyHere canDelete={canDelete(d)} onOpen={onOpen} onDownload={onDownload} onDelete={onDelete} />
                  </div>
                </TableCell>
              </TableRow>
            );
          })}
        </TableBody>
      </Table>
    </TableContainer>
  );
}

export function DocumentGrid({ docs, canDelete, onOpen, onDownload, onDelete, activeId }: Omit<ListProps, "sort" | "onSort">) {
  return (
    <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
      {docs.map((d) => {
        const kind = fileKindOf(d.filename, d.file_type);
        return (
          <li key={d.id}>
            <div
              role="button"
              tabIndex={0}
              onClick={() => onOpen(d)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && e.target === e.currentTarget) onOpen(d);
              }}
              aria-label={`Open ${d.filename}`}
              className={cn(
                "group flex h-full cursor-pointer flex-col gap-3 rounded-xl border bg-surface p-4 shadow-xs transition-colors hover:border-border-strong hover:bg-surface-muted/60",
                activeId === d.id ? "border-primary-border bg-primary-soft/40" : "border-border",
              )}
            >
              <div className="flex items-start justify-between gap-2">
                <FileIcon doc={d} className="size-10" />
                <RowMenu doc={d} canDelete={canDelete(d)} onOpen={onOpen} onDownload={onDownload} onDelete={onDelete} />
              </div>
              <div className="min-w-0">
                <p className="line-clamp-2 break-words text-sm font-medium text-fg" lang={languageTag(d.text_language ?? "en")}>
                  {d.filename}
                </p>
                <p className="mt-1 text-xs text-fg-subtle">
                  {KIND_META[kind].label} · {formatBytes(d.file_size)}
                </p>
              </div>
              <div className="mt-auto flex items-center justify-between gap-2 border-t border-border pt-3 text-xs text-fg-subtle">
                <span className="truncate">
                  {d.uploaded_by_name ? `${d.uploaded_by_name} · ` : ""}
                  {formatRelative(d.created_at)}
                </span>
                <ReadingStatus doc={d} />
              </div>
            </div>
          </li>
        );
      })}
    </ul>
  );
}

export function KindCountBadge({ count }: { count: number }) {
  return (
    <Badge tone="neutral" size="sm" className="tnum">
      {count}
    </Badge>
  );
}
