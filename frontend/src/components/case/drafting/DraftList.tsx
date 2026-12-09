"use client";

import * as React from "react";
import { Download, FilePen, FileText, MoreHorizontal, Pencil, Trash2 } from "lucide-react";
import { languageName } from "@/lib/languages";
import { cn, formatDateTime, formatRelative } from "@/lib/utils";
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
import { authorCells, authorLine } from "@/components/documents/draft-notes";
import type { DraftSummary } from "@/components/documents/draft-types";

function DraftIcon({ internal }: { internal: boolean }) {
  return (
    <span className={cn("flex size-9 shrink-0 items-center justify-center rounded-lg", internal ? "bg-surface-sunken text-fg-muted" : "bg-primary-soft text-primary")} aria-hidden>
      {internal ? <FileText className="size-[18px]" /> : <FilePen className="size-[18px]" />}
    </span>
  );
}

const INTERNAL = new Set(["case_brief", "case_summary", "consultation_notes", "preparation_notes", "chronology_of_events"]);

function RowMenu({
  draft,
  canDelete,
  onOpen,
  onExport,
  onDelete,
}: {
  draft: DraftSummary;
  canDelete: boolean;
  onOpen: (d: DraftSummary) => void;
  onExport: (d: DraftSummary, f: "docx" | "pdf") => void;
  onDelete: (d: DraftSummary) => void;
}) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" size="icon-sm" aria-label={`More actions for ${draft.title}`} onClick={(e) => e.stopPropagation()}>
          <MoreHorizontal />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-52" onClick={(e) => e.stopPropagation()}>
        <DropdownMenuItem onSelect={() => onOpen(draft)}>
          <Pencil /> {draft.status === "finalized" ? "Open" : "Open and edit"}
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={() => onExport(draft, "docx")}>
          <Download /> Download Word
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={() => onExport(draft, "pdf")}>
          <Download /> Download PDF
        </DropdownMenuItem>
        {canDelete && (
          <>
            <DropdownMenuSeparator />
            <DropdownMenuItem tone="danger" onSelect={() => onDelete(draft)}>
              <Trash2 /> Delete
            </DropdownMenuItem>
          </>
        )}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/** Drafts for the case: one row per document. */
export function DraftTable({
  drafts,
  activeId,
  creatorName,
  canDelete,
  onOpen,
  onExport,
  onDelete,
}: {
  drafts: DraftSummary[];
  activeId?: string | null;
  creatorName: (userId: string) => string | null;
  canDelete: (d: DraftSummary) => boolean;
  onOpen: (d: DraftSummary) => void;
  onExport: (d: DraftSummary, f: "docx" | "pdf") => void;
  onDelete: (d: DraftSummary) => void;
}) {
  return (
    <TableContainer>
      <Table>
        <TableHeader>
          <tr>
            <TableHead>Draft</TableHead>
            <TableHead className="hidden sm:table-cell">Status</TableHead>
            <TableHead className="hidden md:table-cell">Language</TableHead>
            <TableHead className="hidden lg:table-cell">Drafted by</TableHead>
            <TableHead className="hidden sm:table-cell">Updated</TableHead>
            <TableHead className="w-[1%]">
              <span className="sr-only">Actions</span>
            </TableHead>
          </tr>
        </TableHeader>
        <TableBody>
          {drafts.map((d) => {
            const todo = d.status === "draft" ? d.missing_placeholders?.length ?? 0 : 0;
            return (
              <TableRow
                key={d.id}
                selected={activeId === d.id}
                tabIndex={0}
                aria-label={`Open ${d.title}`}
                onClick={() => onOpen(d)}
                onKeyDown={(e: React.KeyboardEvent) => {
                  if (e.key === "Enter" && e.target === e.currentTarget) onOpen(d);
                }}
              >
                <TableCell className="max-w-0 min-w-[240px]">
                  <div className="flex items-center gap-3">
                    <DraftIcon internal={INTERNAL.has(d.doc_type)} />
                    <div className="min-w-0">
                      <p className="truncate text-sm font-medium text-fg">{d.title}</p>
                      <p className="truncate text-xs text-fg-subtle">
                        {d.doc_type_label}
                        {d.template_name ? ` · ${d.template_name}` : ""}
                        <span className="md:hidden"> · {languageName(d.language)}</span>
                      </p>
                      <p className="truncate text-2xs text-fg-faint lg:hidden">{authorLine(d)}</p>
                      <p className="mt-0.5 flex items-center gap-2 sm:hidden">
                        <Badge tone={d.status === "finalized" ? "success" : "warning"} size="sm">
                          {d.status === "finalized" ? "Final" : "Draft"}
                        </Badge>
                        <span className="text-2xs text-fg-subtle">{formatRelative(d.updated_at)}</span>
                      </p>
                    </div>
                  </div>
                </TableCell>
                <TableCell className="hidden sm:table-cell">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <Badge tone={d.status === "finalized" ? "success" : "warning"} size="sm" dot>
                      {d.status === "finalized" ? "Final" : "Draft"}
                    </Badge>
                    {todo > 0 && (
                      <Tooltip content={`${todo} ${todo === 1 ? "detail" : "details"} still to fill in before filing`}>
                        <span className="text-2xs font-medium text-warning">{todo} to fill in</span>
                      </Tooltip>
                    )}
                  </div>
                </TableCell>
                <TableCell className="hidden whitespace-nowrap text-sm text-fg-muted md:table-cell">{languageName(d.language)}</TableCell>
                <TableCell className="hidden max-w-[200px] lg:table-cell">
                  {(() => {
                    const a = authorCells(d);
                    return (
                      <>
                        <p className="truncate text-sm text-fg-muted">{a.name ?? creatorName(d.created_by) ?? "—"}</p>
                        {a.note && <p className="truncate text-2xs text-fg-subtle">{a.note}</p>}
                      </>
                    );
                  })()}
                </TableCell>
                <TableCell className="hidden whitespace-nowrap text-sm text-fg-muted sm:table-cell">
                  <Tooltip content={formatDateTime(d.updated_at)}>
                    <span>{formatRelative(d.updated_at)}</span>
                  </Tooltip>
                </TableCell>
                <TableCell>
                  <div className="flex items-center justify-end">
                    <RowMenu draft={d} canDelete={canDelete(d)} onOpen={onOpen} onExport={onExport} onDelete={onDelete} />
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
