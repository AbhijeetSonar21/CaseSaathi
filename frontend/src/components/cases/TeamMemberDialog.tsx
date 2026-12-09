"use client";

import * as React from "react";
import { CheckCircle2, Copy, Eye, EyeOff, KeyRound, Phone, UserPlus } from "lucide-react";
import { apiFetch, copyText, errorMessage } from "@/lib/api";
import { invalidate } from "@/lib/data";
import { FALLBACK_LANGUAGES, useLanguages } from "@/lib/languages";
import { roleLabel } from "@/lib/recent";
import type { UserRole } from "@/lib/types";
import {
  Button,
  Dialog,
  DialogBody,
  DialogContent,
  DialogFooter,
  DialogHeader,
  Field,
  Input,
  Notice,
  Segmented,
  Select,
  Tooltip,
  toast,
} from "@/components/ui";
import { cleanDictation, isValidEmail, phoneDigits } from "./caseUtils";
import { VoiceField } from "./VoiceField";

interface CaseOption {
  id: string;
  case_number: string;
  title: string;
}

export interface TeamMemberDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Cases the new person could be added to straight away (not in the Trash). */
  cases?: CaseOption[];
  defaultCaseId?: string;
  onCreated?: () => void;
}

const NO_CASE = "none";

function tempPassword() {
  const chars = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789";
  const bytes = new Uint32Array(10);
  crypto.getRandomValues(bytes);
  return Array.from(bytes, (b) => chars[b % chars.length]).join("");
}

interface Form {
  full_name: string;
  email: string;
  phone: string;
  password: string;
  role: UserRole;
  language: string;
  case_id: string;
}

const blank = (caseId?: string): Form => ({
  full_name: "",
  email: "",
  phone: "",
  password: "",
  role: "junior_advocate",
  language: "en",
  case_id: caseId || NO_CASE,
});

/** A senior advocate creates a login for a junior advocate, paralegal or another senior advocate. */
export function TeamMemberDialog({ open, onOpenChange, cases = [], defaultCaseId, onCreated }: TeamMemberDialogProps) {
  const languages = useLanguages();
  const [form, setForm] = React.useState<Form>(blank(defaultCaseId));
  const [errors, setErrors] = React.useState<Partial<Record<keyof Form, string>>>({});
  const [formError, setFormError] = React.useState<string | null>(null);
  const [showPw, setShowPw] = React.useState(false);
  const [submitting, setSubmitting] = React.useState(false);
  const [created, setCreated] = React.useState<{ name: string; email: string; password: string; role: UserRole } | null>(null);
  const [copied, setCopied] = React.useState(false);

  React.useEffect(() => {
    if (open) {
      setForm(blank(defaultCaseId));
      setErrors({});
      setFormError(null);
      setCreated(null);
      setShowPw(false);
      setCopied(false);
    }
  }, [open, defaultCaseId]);

  const set = <K extends keyof Form>(k: K, v: Form[K]) => {
    setForm((f) => ({ ...f, [k]: v }));
    setErrors((e) => (e[k] ? { ...e, [k]: undefined } : e));
  };

  const langOptions = (languages.length ? languages : FALLBACK_LANGUAGES).map((l) => ({
    value: l.code,
    label: l.code === "en" ? "English" : `${l.native} · ${l.name}`,
  }));

  const submit = async () => {
    const e: typeof errors = {};
    if (form.full_name.trim().length < 2) e.full_name = "Enter their full name";
    if (!isValidEmail(form.email)) e.email = "Enter a valid email address";
    if (phoneDigits(form.phone).length !== 10) e.phone = "Enter a 10-digit mobile number";
    if (form.password.length < 6) e.password = "Use at least 6 characters";
    setErrors(e);
    setFormError(null);
    if (Object.keys(e).length) return;

    setSubmitting(true);
    try {
      await apiFetch("/api/auth/users", {
        method: "POST",
        body: JSON.stringify({
          full_name: form.full_name.trim(),
          email: form.email.trim().toLowerCase(),
          phone: phoneDigits(form.phone),
          password: form.password,
          role: form.role,
          preferred_language: form.language,
          assign_case_id: form.case_id === NO_CASE ? null : form.case_id,
        }),
      });
      await Promise.all([invalidate("/api/auth/users"), invalidate("/api/cases")]);
      setCreated({ name: form.full_name.trim(), email: form.email.trim().toLowerCase(), password: form.password, role: form.role });
      toast.success(`${form.full_name.trim()} added to the team`);
      onCreated?.();
    } catch (err) {
      const msg = errorMessage(err, "Couldn't add the team member. Please try again.");
      if (/email/i.test(msg)) setErrors({ email: msg });
      else if (/phone|mobile/i.test(msg)) setErrors({ phone: msg });
      setFormError(msg);
    } finally {
      setSubmitting(false);
    }
  };

  const copyDetails = async () => {
    if (!created) return;
    const ok = await copyText(`CaseSaathi sign-in\nName: ${created.name}\nEmail: ${created.email}\nTemporary password: ${created.password}`);
    setCopied(ok);
    if (ok) toast.success("Sign-in details copied");
    else toast.error("Couldn't copy", { description: "Select the details and copy them by hand." });
  };

  return (
    <Dialog open={open} onOpenChange={(o) => (!submitting ? onOpenChange(o) : undefined)}>
      <DialogContent size="md">
        {created ? (
          <>
            <DialogHeader icon={<CheckCircle2 className="text-success" />} title={`${created.name} can now sign in`} description={`${roleLabel(created.role)} account created.`} />
            <DialogBody className="space-y-4">
              <dl className="divide-y divide-border rounded-lg border border-border bg-surface-muted text-sm">
                <div className="flex items-center justify-between gap-4 px-3.5 py-2.5">
                  <dt className="text-fg-subtle">Email</dt>
                  <dd className="min-w-0 truncate font-medium text-fg">{created.email}</dd>
                </div>
                <div className="flex items-center justify-between gap-4 px-3.5 py-2.5">
                  <dt className="text-fg-subtle">Temporary password</dt>
                  <dd className="font-mono font-medium text-fg">{created.password}</dd>
                </div>
              </dl>
              <p className="text-xs text-fg-subtle">Share these details with them privately. This is the only time the password is shown.</p>
            </DialogBody>
            <DialogFooter>
              <Button variant="secondary" onClick={() => void copyDetails()}>
                {copied ? <CheckCircle2 className="text-success" /> : <Copy />} {copied ? "Copied" : "Copy sign-in details"}
              </Button>
              <Button
                variant="secondary"
                onClick={() => {
                  setForm(blank(defaultCaseId));
                  setCreated(null);
                }}
              >
                Add another
              </Button>
              <Button variant="primary" onClick={() => onOpenChange(false)}>
                Done
              </Button>
            </DialogFooter>
          </>
        ) : (
          <form
            className="flex min-h-0 flex-1 flex-col"
            noValidate
            onSubmit={(ev) => {
              ev.preventDefault();
              void submit();
            }}
            onKeyDown={(ev) => {
              if (ev.key === "Enter" && (ev.metaKey || ev.ctrlKey)) {
                ev.preventDefault();
                void submit();
              }
            }}
          >
            <DialogHeader icon={<UserPlus />} title="Add a team member" description="Create a sign-in for someone in your team. They get access only to the cases you add them to." />
            <DialogBody className="space-y-4">
              {formError && <Notice tone="danger">{formError}</Notice>}
              <Field label="Role">
                <Segmented
                  aria-label="Role"
                  value={form.role}
                  onValueChange={(v) => set("role", v)}
                  options={[
                    { value: "junior_advocate", label: "Junior advocate" },
                    { value: "paralegal", label: "Paralegal" },
                    { value: "senior_advocate", label: "Senior advocate" },
                  ]}
                  className="w-full [&>button]:flex-1 [&>button]:justify-center"
                />
              </Field>
              <Field label="Full name" htmlFor="tm-name" required error={errors.full_name}>
                <VoiceField
                  id="tm-name"
                  value={form.full_name}
                  onValueChange={(v) => set("full_name", v)}
                  transform={cleanDictation}
                  placeholder="Adv. Meera Kulkarni"
                  autoComplete="off"
                  aria-invalid={errors.full_name ? true : undefined}
                />
              </Field>
              <div className="grid gap-4 sm:grid-cols-2">
                <Field label="Sign-in email" htmlFor="tm-email" required error={errors.email}>
                  <Input id="tm-email" type="email" value={form.email} onChange={(e) => set("email", e.target.value)} placeholder="meera@firm.in" autoComplete="off" aria-invalid={errors.email ? true : undefined} />
                </Field>
                <Field label="Mobile number" htmlFor="tm-phone" required error={errors.phone}>
                  <Input
                    id="tm-phone"
                    value={form.phone}
                    onChange={(e) => set("phone", phoneDigits(e.target.value))}
                    inputMode="numeric"
                    leading={<Phone />}
                    placeholder="10-digit mobile number"
                    autoComplete="off"
                    aria-invalid={errors.phone ? true : undefined}
                  />
                </Field>
              </div>
              <Field
                label="Temporary password"
                htmlFor="tm-password"
                required
                error={errors.password}
                hint="At least 6 characters."
                action={
                  <Button variant="link" size="xs" onClick={() => { set("password", tempPassword()); setShowPw(true); }}>
                    <KeyRound className="size-3.5" /> Generate one
                  </Button>
                }
              >
                <Input
                  id="tm-password"
                  type={showPw ? "text" : "password"}
                  value={form.password}
                  onChange={(e) => set("password", e.target.value)}
                  autoComplete="new-password"
                  aria-invalid={errors.password ? true : undefined}
                  trailing={
                    <Tooltip content={showPw ? "Hide password" : "Show password"}>
                      <Button variant="ghost" size="icon-xs" onClick={() => setShowPw((s) => !s)} aria-label={showPw ? "Hide password" : "Show password"}>
                        {showPw ? <EyeOff /> : <Eye />}
                      </Button>
                    </Tooltip>
                  }
                />
              </Field>
              <div className="grid gap-4 sm:grid-cols-2">
                <Field label="Language" htmlFor="tm-lang">
                  <Select id="tm-lang" value={form.language} onValueChange={(v) => set("language", v)} options={langOptions} aria-label="Language" />
                </Field>
                <Field label="Add to a case now" htmlFor="tm-case" optional>
                  <Select
                    id="tm-case"
                    value={form.case_id}
                    onValueChange={(v) => set("case_id", v)}
                    aria-label="Add to a case now"
                    options={[{ value: NO_CASE, label: "Not yet" }, ...cases.map((c) => ({ value: c.id, label: `${c.case_number} · ${c.title}` }))]}
                  />
                </Field>
              </div>
            </DialogBody>
            <DialogFooter>
              <Button variant="ghost" onClick={() => onOpenChange(false)} disabled={submitting}>
                Cancel
              </Button>
              <Button type="submit" variant="primary" loading={submitting}>
                Add to team
              </Button>
            </DialogFooter>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
}
