"use client";

import * as React from "react";
import { useRouter } from "next/navigation";
import { Briefcase } from "lucide-react";
import { useAuth } from "@/context/AuthContext";
import { apiFetch, errorMessage } from "@/lib/api";
import { invalidate, useApi } from "@/lib/data";
import { FALLBACK_LANGUAGES } from "@/lib/languages";
import { roleLabel } from "@/lib/recent";
import type { CaseSummary } from "@/lib/types";
import { invalidateCaseIndex } from "@/components/shell/CommandPalette";
import {
  Avatar,
  Button,
  Checkbox,
  Notice,
  Sheet,
  SheetBody,
  SheetContent,
  SheetFooter,
  SheetHeader,
  toast,
  useConfirm,
} from "@/components/ui";
import { CaseForm } from "./CaseForm";
import { DescribeCase } from "./DescribeCase";
import { EMPTY_CASE_DRAFT, phoneDigits, validateCaseDraft, type CaseDraft, type CaseDraftKey, type CaseErrors } from "./caseUtils";
import type { FillResult } from "./voiceFill";

interface FirmUser {
  id: string;
  full_name: string;
  role: string;
}

export interface NewCasePrefill {
  fill: FillResult | null;
  transcript: string;
}

export interface NewCaseSheetProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Start recording as soon as the sheet opens. */
  autoRecord?: boolean;
  /** Details handed over from a spoken command. */
  prefill?: NewCasePrefill | null;
  courtSuggestions?: string[];
}

function defaultLanguage(preferred?: string) {
  return preferred && preferred !== "en" && FALLBACK_LANGUAGES.some((l) => l.code === preferred) ? preferred : "hi";
}

/** Create a case: speak it once ("Describe the case") or fill the fields, with a mic on every one. */
export function NewCaseSheet({ open, onOpenChange, autoRecord, prefill, courtSuggestions }: NewCaseSheetProps) {
  const router = useRouter();
  const confirm = useConfirm();
  const { user, can } = useAuth();
  const isSenior = can("manage_case_team") || can("manage_team_accounts"); // sees everyone in the practice
  const initialDraft = React.useMemo<CaseDraft>(
    () => ({ ...EMPTY_CASE_DRAFT, language: defaultLanguage(user?.preferred_language), ...(prefill?.fill?.values ?? {}) }),
    [user?.preferred_language, prefill],
  );

  const [draft, setDraft] = React.useState<CaseDraft>(initialDraft);
  const [check, setCheck] = React.useState<Set<CaseDraftKey>>(new Set(prefill?.fill?.check ?? []));
  const [errors, setErrors] = React.useState<CaseErrors>({});
  const [formError, setFormError] = React.useState<string | null>(null);
  const [submitting, setSubmitting] = React.useState(false);
  const [team, setTeam] = React.useState<string[]>([]);
  const [dictated, setDictated] = React.useState(false);
  const [dirty, setDirty] = React.useState(false);
  const formRef = React.useRef<HTMLFormElement>(null);

  const { data: firm } = useApi<FirmUser[]>(open && isSenior ? "/api/auth/users" : null);
  const teammates = (firm ?? []).filter((u) => u.id !== user?.id);

  // Start fresh each time the sheet opens (or new spoken details arrive).
  React.useEffect(() => {
    if (!open) return;
    setDraft(initialDraft);
    setCheck(new Set(prefill?.fill?.check ?? []));
    setErrors({});
    setFormError(null);
    setTeam([]);
    setDictated(!!prefill?.fill);
    setDirty(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, prefill]);

  const patch = React.useCallback((p: Partial<CaseDraft>) => {
    setDraft((d) => ({ ...d, ...p }));
    setDirty(true);
    const keys = Object.keys(p) as CaseDraftKey[];
    setCheck((c) => {
      if (!keys.some((k) => c.has(k))) return c;
      const next = new Set(c);
      keys.forEach((k) => next.delete(k));
      return next;
    });
    setErrors((e) => {
      if (!keys.some((k) => e[k])) return e;
      const next = { ...e };
      keys.forEach((k) => delete next[k]);
      return next;
    });
  }, []);

  const onFilled = React.useCallback((result: FillResult) => {
    setDraft((d) => {
      const next = { ...d, ...result.values };
      if (result.values.language && !result.values.client_language) next.client_language = "";
      return next;
    });
    setCheck(new Set(result.check));
    setErrors({});
    setDictated(true);
    setDirty(true);
  }, []);

  const requestClose = async (next: boolean) => {
    if (next || submitting) return onOpenChange(next);
    if (dirty) {
      const ok = await confirm({
        title: "Discard this new case?",
        description: "What you've entered so far won't be saved.",
        confirmLabel: "Discard",
        tone: "danger",
      });
      if (!ok) return;
    }
    onOpenChange(false);
  };

  const submit = async () => {
    const found = validateCaseDraft(draft);
    setErrors(found);
    setFormError(null);
    if (Object.keys(found).length) {
      setFormError("Please complete the highlighted details.");
      requestAnimationFrame(() => formRef.current?.querySelector<HTMLElement>("[aria-invalid=true]")?.focus());
      return;
    }
    setSubmitting(true);
    try {
      const created = await apiFetch<CaseSummary>("/api/cases", {
        method: "POST",
        body: JSON.stringify({
          case_number: draft.case_number.trim(),
          title: draft.title.trim(),
          court: draft.court.trim(),
          case_type: draft.case_type.trim(),
          judge: draft.judge.trim() || null,
          language: draft.language,
          next_hearing_date: draft.next_hearing_date || null,
          client_name: draft.client_name.trim(),
          client_phone: draft.client_phone ? phoneDigits(draft.client_phone) : null,
          client_email: draft.client_email.trim() || null,
          client_language: draft.client_language || draft.language,
          participant_ids: team,
        }),
      });
      invalidateCaseIndex();
      await invalidate("/api/cases");
      toast.success("Case created", { description: `${created.case_number} · ${created.title}` });
      setDirty(false);
      onOpenChange(false);
      router.push(`/cases/${created.id}`);
    } catch (err) {
      const msg = errorMessage(err, "Couldn't create the case. Please try again.");
      if (/case number/i.test(msg) && /exists/i.test(msg)) setErrors({ case_number: msg });
      else if (/mobile|phone/i.test(msg)) setErrors({ client_phone: msg });
      else if (/email/i.test(msg)) setErrors({ client_email: msg });
      setFormError(msg);
      toast.error("Couldn't create the case", { description: msg });
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Sheet open={open} onOpenChange={(o) => void requestClose(o)}>
      <SheetContent size="lg">
        <SheetHeader
          icon={<Briefcase />}
          title="New case"
          description="Add the matter and its client. You can change any detail later."
        />
        <form
          ref={formRef}
          className="flex min-h-0 flex-1 flex-col"
          onSubmit={(e) => {
            e.preventDefault();
            void submit();
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
              e.preventDefault();
              void submit();
            }
          }}
          noValidate
        >
          <SheetBody className="space-y-5">
            <DescribeCase
              autoRecord={autoRecord}
              initialText={prefill?.transcript}
              initialFilled={prefill?.fill ? Object.keys(prefill.fill.values).length : 0}
              disabled={submitting}
              onFilled={onFilled}
            />

            {formError && <Notice tone="danger">{formError}</Notice>}

            <CaseForm
              value={draft}
              onChange={patch}
              errors={errors}
              check={check}
              disabled={submitting}
              courtSuggestions={courtSuggestions}
              onDictated={() => setDictated(true)}
              idPrefix="new-case"
            />

            {isSenior && teammates.length > 0 && (
              <div role="group" aria-labelledby="new-case-team" className="space-y-2 border-t border-border pt-4">
                <p id="new-case-team" className="text-sm font-semibold text-fg">
                  Case team
                </p>
                <p className="text-xs text-fg-subtle">You&apos;re added automatically. Add others now or later from the case.</p>
                <ul className="scroll-thin max-h-44 divide-y divide-border overflow-y-auto rounded-lg border border-border bg-surface">
                  {teammates.map((u) => {
                    const checked = team.includes(u.id);
                    return (
                      <li key={u.id}>
                        <label className="flex cursor-pointer items-center gap-3 px-3 py-2 hover:bg-surface-muted">
                          <Checkbox
                            checked={checked}
                            disabled={submitting}
                            onCheckedChange={(v) => {
                              setTeam((t) => (v ? [...t, u.id] : t.filter((x) => x !== u.id)));
                              setDirty(true);
                            }}
                            aria-label={`Add ${u.full_name}`}
                          />
                          <Avatar name={u.full_name} size="sm" />
                          <span className="min-w-0 flex-1">
                            <span className="block truncate text-sm font-medium text-fg">{u.full_name}</span>
                            <span className="block text-xs text-fg-subtle">{roleLabel(u.role)}</span>
                          </span>
                        </label>
                      </li>
                    );
                  })}
                </ul>
              </div>
            )}
          </SheetBody>
          <SheetFooter>
            <span className="mr-auto hidden text-xs text-fg-subtle sm:inline">
              {dictated ? "Partly or fully spoken. Please review before creating." : "⌘ Enter or Ctrl Enter creates the case."}
            </span>
            <Button variant="ghost" onClick={() => void requestClose(false)} disabled={submitting}>
              Cancel
            </Button>
            <Button type="submit" variant="primary" loading={submitting}>
              Create case
            </Button>
          </SheetFooter>
        </form>
      </SheetContent>
    </Sheet>
  );
}
