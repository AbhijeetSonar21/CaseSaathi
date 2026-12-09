"use client";

import * as React from "react";
import { BookOpenCheck, ChevronDown, FileText, FolderOpen, UserRoundCheck, X } from "lucide-react";
import { useApi } from "@/lib/data";
import type { DocumentItem } from "@/lib/types";
import { cn } from "@/lib/utils";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  Tooltip,
} from "@/components/ui";
import { useCase } from "../CaseContext";
import { CASE_SCOPE, scopeKey, scopeLabel, type AssistantScope } from "./scope";

const MAX_DOCS = 40;

/**
 * What the next question is about: the whole case, one document, or the handover notes.
 * Sits in the question box so it is always visible, and can be cleared with one click.
 */
export function ScopeChip({ scope, onChange, disabled }: { scope: AssistantScope; onChange: (s: AssistantScope) => void; disabled?: boolean }) {
  const { api } = useCase();
  const { data: docs } = useApi<DocumentItem[]>(api.documents);
  const { data: handovers } = useApi<unknown[]>(api.handovers);
  const documents = (docs ?? []).slice(0, MAX_DOCS);
  const hasHandover = (handovers ?? []).length > 0 || scope.kind === "handover";
  const key = scopeKey(scope);
  const Icon = scope.kind === "document" ? FileText : scope.kind === "handover" ? UserRoundCheck : BookOpenCheck;
  const narrowed = scope.kind !== "case";

  const pick = (value: string) => {
    if (value === "case") return onChange(CASE_SCOPE);
    if (value === "handover") return onChange({ kind: "handover" });
    const id = value.replace(/^doc:/, "");
    const d = documents.find((x) => x.id === id);
    if (d) onChange({ kind: "document", id: d.id, name: d.filename });
    else if (scope.kind === "document" && scope.id === id) onChange(scope);
  };

  return (
    <div className="inline-flex min-w-0 items-center">
      <DropdownMenu>
        <Tooltip content="Choose what to ask about: the whole case, one document or the handover notes">
          <DropdownMenuTrigger asChild>
            <button
              type="button"
              disabled={disabled}
              aria-label={`Asking about: ${scopeLabel(scope)}. Change.`}
              className={cn(
                "inline-flex h-7 min-w-0 max-w-[15rem] items-center gap-1.5 rounded-full border px-2.5 text-xs font-medium transition-colors",
                "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50",
                narrowed
                  ? "border-primary-border bg-primary-soft text-primary hover:bg-primary-soft/70 data-[state=open]:bg-primary-soft/70"
                  : "border-border bg-surface text-fg-muted hover:bg-surface-sunken data-[state=open]:bg-surface-sunken",
                narrowed && "rounded-r-none border-r-0 pr-2",
              )}
            >
              <Icon className="size-3.5 shrink-0" aria-hidden />
              <span className="truncate">{scopeLabel(scope)}</span>
              {!narrowed && <ChevronDown className="size-3 shrink-0 text-fg-faint" aria-hidden />}
            </button>
          </DropdownMenuTrigger>
        </Tooltip>
        <DropdownMenuContent align="start" side="top" className="max-h-[22rem] w-72 overflow-y-auto">
          <DropdownMenuLabel>Ask about</DropdownMenuLabel>
          <DropdownMenuRadioGroup value={key} onValueChange={pick}>
            <DropdownMenuRadioItem value="case">
              <BookOpenCheck className="!text-fg-subtle" /> Whole case
            </DropdownMenuRadioItem>
            {hasHandover && (
              <DropdownMenuRadioItem value="handover">
                <UserRoundCheck className="!text-fg-subtle" /> Handover notes
              </DropdownMenuRadioItem>
            )}
            <DropdownMenuSeparator />
            <DropdownMenuLabel>One document</DropdownMenuLabel>
            {documents.length === 0 && scope.kind !== "document" ? (
              <p className="flex items-center gap-2 px-2 pb-2 pt-1 text-xs text-fg-subtle">
                <FolderOpen className="size-3.5" aria-hidden /> No documents on this case yet.
              </p>
            ) : (
              <>
                {scope.kind === "document" && !documents.some((d) => d.id === scope.id) && (
                  <DropdownMenuRadioItem value={key}>
                    <FileText className="!text-fg-subtle" /> <span className="truncate">{scope.name}</span>
                  </DropdownMenuRadioItem>
                )}
                {documents.map((d) => (
                  <DropdownMenuRadioItem key={d.id} value={`doc:${d.id}`}>
                    <FileText className="!text-fg-subtle" /> <span className="truncate">{d.filename}</span>
                  </DropdownMenuRadioItem>
                ))}
              </>
            )}
          </DropdownMenuRadioGroup>
        </DropdownMenuContent>
      </DropdownMenu>
      {narrowed && (
        <Tooltip content="Ask about the whole case again">
          <button
            type="button"
            onClick={() => onChange(CASE_SCOPE)}
            disabled={disabled}
            aria-label="Back to the whole case"
            className="inline-flex h-7 items-center rounded-r-full border border-primary-border bg-primary-soft px-1.5 text-primary transition-colors hover:bg-primary-soft/70 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
          >
            <X className="size-3" aria-hidden />
          </button>
        </Tooltip>
      )}
    </div>
  );
}
