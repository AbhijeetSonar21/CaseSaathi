"use client";

import * as React from "react";
import { AlertTriangle, Phone } from "lucide-react";
import { DictateButton } from "@/components/voice";
import { Field, Input, Select, toast } from "@/components/ui";
import { useLanguages } from "@/lib/languages";
import {
  CASE_TYPE_SUGGESTIONS,
  COURT_SUGGESTIONS,
  cleanDictation,
  parseSpokenDate,
  phoneDigits,
  type CaseDraft,
  type CaseDraftKey,
  type CaseErrors,
} from "./caseUtils";
import { VoiceField } from "./VoiceField";

export interface CaseFormProps {
  value: CaseDraft;
  /** Merge these values into the draft. */
  onChange: (patch: Partial<CaseDraft>) => void;
  errors?: CaseErrors;
  /** Fields filled from a spoken description that should be double-checked. */
  check?: ReadonlySet<CaseDraftKey>;
  disabled?: boolean;
  courtSuggestions?: string[];
  /** Any field filled by voice. */
  onDictated?: () => void;
  idPrefix?: string;
}

// Suggestions still appear as you type; the browser's own arrow would sit on top of the microphone.
const NO_LIST_ARROW = "[&_input::-webkit-calendar-picker-indicator]:hidden";

function CheckHint() {
  return (
    <span className="inline-flex items-center gap-1 text-warning">
      <AlertTriangle className="size-3" aria-hidden /> Heard from your description. Please check.
    </span>
  );
}

/**
 * The case details form, shared by "New case" and "Edit case details".
 * Every text field can be spoken. Names, courts and titles are entered in English as they appear on court records.
 */
export function CaseForm({ value, onChange, errors = {}, check, disabled, courtSuggestions = [], onDictated, idPrefix = "case" }: CaseFormProps) {
  const languages = useLanguages();
  const id = (k: string) => `${idPrefix}-${k}`;
  const langOptions = React.useMemo(
    () => languages.map((l) => ({ value: l.code, label: l.code === "en" ? "English" : `${l.native} · ${l.name}` })),
    [languages],
  );
  const hint = (k: CaseDraftKey) => (check?.has(k) && !errors[k] ? <CheckHint /> : undefined);
  const courts = React.useMemo(() => Array.from(new Set([...courtSuggestions, ...COURT_SUGGESTIONS])), [courtSuggestions]);
  const [dateHeard, setDateHeard] = React.useState<string | null>(null);

  const text = (key: CaseDraftKey) => ({
    id: id(key),
    value: value[key],
    disabled,
    onValueChange: (v: string) => onChange({ [key]: v } as Partial<CaseDraft>),
    onDictated,
    transform: cleanDictation,
    "aria-invalid": errors[key] ? true : undefined,
  });

  return (
    <div className="grid gap-4 sm:grid-cols-2">
      <Field label="Case number" htmlFor={id("case_number")} required error={errors.case_number} hint={hint("case_number")}>
        <VoiceField {...text("case_number")} placeholder="RCS/2026/510" autoComplete="off" transform={(t) => cleanDictation(t).replace(/\s*\/\s*/g, "/").replace(/\s/g, "")} />
      </Field>
      <Field label="Court" htmlFor={id("court")} required error={errors.court} hint={hint("court")}>
        <VoiceField {...text("court")} placeholder="Pune District Court" list={id("courts")} autoComplete="off" className={NO_LIST_ARROW} />
        <datalist id={id("courts")}>
          {courts.map((c) => (
            <option key={c} value={c} />
          ))}
        </datalist>
      </Field>

      <Field className="sm:col-span-2" label="Matter title" htmlFor={id("title")} required error={errors.title} hint={hint("title")}>
        <VoiceField {...text("title")} placeholder="Patil vs. Deshmukh — Land encroachment" autoComplete="off" />
      </Field>

      <Field label="Case type" htmlFor={id("case_type")} required error={errors.case_type} hint={hint("case_type")}>
        <VoiceField {...text("case_type")} placeholder="Civil suit" list={id("types")} autoComplete="off" className={NO_LIST_ARROW} />
        <datalist id={id("types")}>
          {CASE_TYPE_SUGGESTIONS.map((c) => (
            <option key={c} value={c} />
          ))}
        </datalist>
      </Field>
      <Field label="Judge" htmlFor={id("judge")} optional hint={hint("judge")}>
        <VoiceField {...text("judge")} placeholder="Hon'ble Judge S. Rao" autoComplete="off" />
      </Field>

      <Field label="Language of the case" htmlFor={id("language")} hint={hint("language") ?? "Used for transcripts and client updates."}>
        <Select
          id={id("language")}
          value={value.language}
          disabled={disabled}
          onValueChange={(v) => onChange({ language: v })}
          options={langOptions}
          aria-label="Language of the case"
        />
      </Field>
      <Field label="Next hearing" htmlFor={id("next_hearing_date")} optional hint={hint("next_hearing_date") ?? dateHeard ?? undefined}>
        <div className="flex items-center gap-1.5">
          <Input
            id={id("next_hearing_date")}
            type="date"
            value={value.next_hearing_date}
            disabled={disabled}
            onChange={(e) => onChange({ next_hearing_date: e.target.value })}
          />
          <DictateButton
            size="sm"
            contextHint="hearing"
            output="english"
            tooltip="Say the date, e.g. “15 January”"
            disabled={disabled}
            onText={(t) => {
              const iso = parseSpokenDate(t);
              if (iso) {
                onChange({ next_hearing_date: iso });
                setDateHeard(`Heard “${cleanDictation(t)}”`);
                onDictated?.();
              } else toast.message("Couldn't read a date", { description: `Heard “${cleanDictation(t)}”. Pick the date instead.` });
            }}
          />
        </div>
      </Field>

      <div className="border-t border-border pt-4 sm:col-span-2">
        <p className="text-sm font-semibold text-fg">Client</p>
      </div>
      <Field label="Client name" htmlFor={id("client_name")} required error={errors.client_name} hint={hint("client_name")}>
        <VoiceField {...text("client_name")} placeholder="Sunil Kulkarni" autoComplete="off" />
      </Field>
      <Field label="Mobile number" htmlFor={id("client_phone")} optional error={errors.client_phone} hint={hint("client_phone")}>
        <VoiceField
          {...text("client_phone")}
          leading={<Phone />}
          inputMode="numeric"
          placeholder="10-digit mobile number"
          autoComplete="off"
          transform={phoneDigits}
          onValueChange={(v) => onChange({ client_phone: phoneDigits(v) })}
        />
      </Field>
      <Field label="Email" htmlFor={id("client_email")} optional error={errors.client_email} hint={hint("client_email")}>
        <VoiceField
          {...text("client_email")}
          type="email"
          placeholder="client@example.com"
          autoComplete="off"
          transform={(t) => cleanDictation(t).replace(/\s*at\s*the\s*rate\s*/gi, "@").replace(/\s+at\s+/gi, "@").replace(/\s+dot\s+/gi, ".").replace(/\s/g, "").toLowerCase()}
        />
      </Field>
      <Field label="Client's language" htmlFor={id("client_language")} hint="Client updates are written in this language.">
        <Select
          id={id("client_language")}
          value={value.client_language || value.language}
          disabled={disabled}
          onValueChange={(v) => onChange({ client_language: v })}
          options={langOptions}
          aria-label="Client's language"
        />
      </Field>
    </div>
  );
}
