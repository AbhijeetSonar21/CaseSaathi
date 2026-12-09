"use client";

import * as React from "react";
import useSWR from "swr";
import { Check, ChevronDown, Languages, Loader2 } from "lucide-react";
import { useAuth } from "@/context/AuthContext";
import { apiFetch, ApiError } from "@/lib/api";
import { getLanguage, languageLabel, normalizeLanguage, useLanguages } from "@/lib/languages";
import { cn } from "@/lib/utils";
import {
  Button,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  Tooltip,
} from "@/components/ui";

/** "original" means show the content as written. */
export type ReadInValue = "original" | string;

export interface EntityTranslation<F = Record<string, unknown>> {
  entity_type: string;
  entity_id?: string | null;
  target_language: string;
  source_language?: string | null;
  fields: F;
  needs_review?: boolean;
}

/**
 * Translate a case record (summary, handover, client update, transcript, draft…) for reading.
 * Returns null fields while showing the original. Results are cached per (entity, language).
 */
export function useEntityTranslation<F = Record<string, unknown>>(
  caseId: string | undefined,
  entityType: string,
  entityId: string | null | undefined,
  readIn: ReadInValue,
  sourceLanguage?: string | null,
) {
  const target = readIn === "original" ? null : normalizeLanguage(readIn);
  const same = !!target && !!sourceLanguage && normalizeLanguage(sourceLanguage) === target;
  const key = caseId && target && !same ? [`/api/cases/${caseId}/translate`, entityType, entityId ?? "", target] : null;
  const swr = useSWR<EntityTranslation<F>, ApiError>(
    key,
    ([path, et, eid, lang]: [string, string, string, string]) =>
      apiFetch<EntityTranslation<F>>(path, {
        method: "POST",
        body: JSON.stringify({ entity_type: et, entity_id: eid || undefined, target_language: lang }),
        timeoutMs: 90_000,
      }),
    { revalidateOnFocus: false, shouldRetryOnError: false, keepPreviousData: false },
  );
  return {
    translation: key ? swr.data ?? null : null,
    loading: !!key && swr.isLoading,
    error: key ? swr.error ?? null : null,
    isTranslated: !!key && !!swr.data,
    retry: () => swr.mutate(),
  };
}

/**
 * The "Read in" switch shown on any long-form content.
 *  [文A Read in: తెలుగు ▾]
 */
export function ReadInSwitch({
  value,
  onChange,
  sourceLanguage,
  loading,
  className,
  size = "sm",
}: {
  value: ReadInValue;
  onChange: (v: ReadInValue) => void;
  sourceLanguage?: string | null;
  loading?: boolean;
  className?: string;
  size?: "xs" | "sm";
}) {
  const languages = useLanguages();
  const { user } = useAuth();
  const src = sourceLanguage ? normalizeLanguage(sourceLanguage) : null;
  const mine = normalizeLanguage(user?.reading_language || user?.preferred_language || "en");
  const current = value === "original" ? null : getLanguage(value);
  const label = current ? (current.code === "en" ? "English" : current.native) : "Original";

  const options = languages.filter((l) => l.supports_translation && l.code !== src);
  const preferred = options.filter((l) => l.code === mine);
  const rest = options.filter((l) => l.code !== mine);

  return (
    <DropdownMenu>
      <Tooltip content={src ? `Written in ${languageLabel(src)}. Read it in another language.` : "Read in another language"}>
        <DropdownMenuTrigger asChild>
          <Button variant={current ? "soft" : "ghost"} size={size} className={cn("gap-1.5", className)} aria-label="Read in another language">
            {loading ? <Loader2 className="animate-spin" /> : <Languages />}
            <span className="hidden sm:inline">{current ? "Reading in" : "Read in"}</span>
            <span className="font-medium" lang={current?.bcp47}>
              {label}
            </span>
            <ChevronDown className="opacity-60" />
          </Button>
        </DropdownMenuTrigger>
      </Tooltip>
      <DropdownMenuContent align="end" className="max-h-[380px] w-60 overflow-y-auto">
        <DropdownMenuItem onSelect={() => onChange("original")}>
          <span className="flex-1">
            Original
            {src && <span className="ml-1.5 text-xs text-fg-subtle">({languageLabel(src)})</span>}
          </span>
          {value === "original" && <Check className="text-primary" />}
        </DropdownMenuItem>
        <DropdownMenuSeparator />
        {preferred.length > 0 && (
          <>
            <DropdownMenuLabel>Your language</DropdownMenuLabel>
            {preferred.map((l) => (
              <LangItem key={l.code} code={l.code} native={l.native} name={l.name} bcp47={l.bcp47} active={value === l.code} onSelect={onChange} />
            ))}
            <DropdownMenuSeparator />
          </>
        )}
        <DropdownMenuLabel>All languages</DropdownMenuLabel>
        {rest.map((l) => (
          <LangItem key={l.code} code={l.code} native={l.native} name={l.name} bcp47={l.bcp47} active={value === l.code} onSelect={onChange} />
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

function LangItem({
  code,
  native,
  name,
  bcp47,
  active,
  onSelect,
}: {
  code: string;
  native: string;
  name: string;
  bcp47: string;
  active: boolean;
  onSelect: (v: string) => void;
}) {
  return (
    <DropdownMenuItem onSelect={() => onSelect(code)}>
      <span lang={bcp47} className="flex-1">
        {native}
      </span>
      {code !== "en" && <span className="text-xs text-fg-subtle">{name}</span>}
      {active && <Check className="text-primary" />}
    </DropdownMenuItem>
  );
}

/** Small banner under translated content: who wrote it in which language, with a way back. */
export function TranslatedNote({
  sourceLanguage,
  targetLanguage,
  needsReview,
  onShowOriginal,
  className,
}: {
  sourceLanguage?: string | null;
  targetLanguage: string;
  needsReview?: boolean;
  onShowOriginal?: () => void;
  className?: string;
}) {
  return (
    <div className={cn("flex flex-wrap items-center gap-x-2 gap-y-1 text-2xs text-fg-subtle", className)}>
      <Languages className="size-3" aria-hidden />
      <span>
        Translated {sourceLanguage ? `from ${languageLabel(sourceLanguage)} ` : ""}to {languageLabel(targetLanguage)} · AI-assisted · Advocate to verify
      </span>
      {needsReview && <span className="text-warning">Some names or numbers need checking against the original.</span>}
      {onShowOriginal && (
        <button type="button" onClick={onShowOriginal} className="font-medium text-primary hover:underline">
          Show original
        </button>
      )}
    </div>
  );
}
