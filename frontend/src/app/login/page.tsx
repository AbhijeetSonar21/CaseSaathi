"use client";

import * as React from "react";
import { Suspense } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { ArrowRight, Briefcase, ClipboardList, Eye, EyeOff, FileText, Languages, Mic, Quote, Scale } from "lucide-react";
import { useAuth } from "@/context/AuthContext";
import { ApiError, apiFetch, errorMessage } from "@/lib/api";
import { FALLBACK_LANGUAGES, useLanguages } from "@/lib/languages";
import type { UserRole } from "@/lib/types";
import { cn } from "@/lib/utils";
import { BrandMark } from "@/components/shell/Sidebar";
import { Button, Field, Input, LoadingBlock, Notice, RadioCards, Segmented, Select, Spinner, Tooltip } from "@/components/ui";

/* -------------------------------------------------------------------------- */
/* Demo accounts                                                               */
/* -------------------------------------------------------------------------- */

const DEMO_ACCOUNTS: { email: string; role: string; name: string; blurb: string; icon: React.ReactNode }[] = [
  {
    email: "adv.sharma@casesaathi.in",
    role: "Senior advocate",
    name: "Adv. Priya Sharma",
    blurb: "Reviews, approves and manages the team",
    icon: <Scale />,
  },
  {
    email: "jr.verma@casesaathi.in",
    role: "Junior advocate",
    name: "Adv. Rahul Verma",
    blurb: "Prepares matters from the handover",
    icon: <Briefcase />,
  },
  {
    email: "clerk.nair@casesaathi.in",
    role: "Paralegal",
    name: "Anjali Nair",
    blurb: "Tracks dates, documents and tasks",
    icon: <ClipboardList />,
  },
];

const FEATURES = [
  { icon: <Mic />, title: "Speak instead of typing", text: "Dictate case details, hearing updates and tasks in your own language." },
  { icon: <Languages />, title: "Read and share in 11 languages", text: "Turn any record into the language your junior or client reads best." },
  { icon: <Quote />, title: "Every answer points to the record", text: "Facts and answers link back to the consultation or document they came from." },
  { icon: <FileText />, title: "Court-ready documents", text: "Draft in your court's format and export to Word or PDF." },
];

/** Only follow in-app paths after signing in. */
function safeNext(raw: string | null): string {
  if (!raw || !raw.startsWith("/") || raw.startsWith("//") || raw.startsWith("/login")) return "/";
  return raw;
}

type Mode = "signin" | "signup";
type DemoState = "checking" | "on" | "off";

/* -------------------------------------------------------------------------- */
/* Brand panel                                                                 */
/* -------------------------------------------------------------------------- */

function BrandPanel() {
  return (
    <aside className="relative hidden overflow-hidden bg-gradient-to-br from-navy via-navy to-navy-slate text-white lg:flex lg:flex-col lg:justify-between lg:p-12 xl:p-16">
      <div
        className="pointer-events-none absolute inset-0 opacity-60"
        style={{ backgroundImage: "radial-gradient(rgb(255 255 255 / 0.07) 1px, transparent 1px)", backgroundSize: "26px 26px" }}
        aria-hidden
      />
      <div className="relative flex items-center gap-3">
        <BrandMark className="size-9" />
        <span className="text-lg font-semibold tracking-tight">CaseSaathi</span>
      </div>

      <div className="relative max-w-lg">
        <h2 className="text-3xl font-semibold leading-tight tracking-tight text-white xl:text-[34px] xl:leading-[1.2]">Your case file, in every language.</h2>
        <p className="mt-4 text-md leading-relaxed text-slate-300">
          Speak a consultation in any Indian language. Get a searchable case file where every fact links to its source.
        </p>
        <ul className="mt-9 space-y-5">
          {FEATURES.map((f) => (
            <li key={f.title} className="flex items-start gap-3.5">
              <span className="mt-0.5 flex size-9 shrink-0 items-center justify-center rounded-lg border border-white/10 bg-white/[0.06] text-slate-200 [&_svg]:size-[18px]">{f.icon}</span>
              <span>
                <span className="block text-sm font-semibold text-white">{f.title}</span>
                <span className="mt-0.5 block text-sm leading-relaxed text-slate-400">{f.text}</span>
              </span>
            </li>
          ))}
        </ul>
      </div>

      <div className="relative">
        <p className="text-sm text-slate-400">Built for senior advocates, juniors and paralegals working on the same matters.</p>
        <p className="mt-3 flex flex-wrap gap-x-3 gap-y-1 text-sm text-slate-500" aria-hidden>
          <span lang="hi-IN">हिन्दी</span>
          <span lang="mr-IN">मराठी</span>
          <span lang="te-IN">తెలుగు</span>
          <span lang="ta-IN">தமிழ்</span>
          <span lang="kn-IN">ಕನ್ನಡ</span>
          <span lang="gu-IN">ગુજરાતી</span>
          <span lang="bn-IN">বাংলা</span>
          <span>English</span>
        </p>
      </div>
    </aside>
  );
}

/* -------------------------------------------------------------------------- */
/* Form                                                                        */
/* -------------------------------------------------------------------------- */

function PasswordInput({ id, value, onChange, autoComplete, invalid, placeholder }: { id: string; value: string; onChange: (v: string) => void; autoComplete: string; invalid?: boolean; placeholder?: string }) {
  const [show, setShow] = React.useState(false);
  return (
    <Input
      id={id}
      type={show ? "text" : "password"}
      value={value}
      onChange={(e) => onChange(e.target.value)}
      autoComplete={autoComplete}
      placeholder={placeholder}
      aria-invalid={invalid || undefined}
      inputSize="lg"
      trailing={
        <Tooltip content={show ? "Hide password" : "Show password"}>
          <Button variant="ghost" size="icon-sm" onClick={() => setShow((s) => !s)} aria-label={show ? "Hide password" : "Show password"}>
            {show ? <EyeOff /> : <Eye />}
          </Button>
        </Tooltip>
      }
    />
  );
}

function LoginView() {
  const router = useRouter();
  const params = useSearchParams();
  const { user, loading, sessionEnded, login, register, demoLogin } = useAuth();
  const languages = useLanguages();
  const next = safeNext(params.get("next"));
  const expired = params.get("reason") === "expired" || sessionEnded;

  const [mode, setMode] = React.useState<Mode>("signin");
  const [identifier, setIdentifier] = React.useState("");
  const [password, setPassword] = React.useState("");
  const [fullName, setFullName] = React.useState("");
  const [email, setEmail] = React.useState("");
  const [phone, setPhone] = React.useState("");
  const [role, setRole] = React.useState<Extract<UserRole, "junior_advocate" | "paralegal">>("junior_advocate");
  const [language, setLanguage] = React.useState("en");
  const [errors, setErrors] = React.useState<Record<string, string>>({});
  const [formError, setFormError] = React.useState<{ text: string; throttled?: boolean } | null>(null);
  const [submitting, setSubmitting] = React.useState(false);
  const [demo, setDemo] = React.useState<DemoState>("checking");
  const [demoBusy, setDemoBusy] = React.useState<string | null>(null);
  const [unreachable, setUnreachable] = React.useState(false);

  // Already signed in (or just signed in): go where they were headed.
  React.useEffect(() => {
    if (!loading && user) router.replace(next);
  }, [loading, user, next, router]);

  // One-click demo sign-in is switched off on some servers; the public health check says which.
  React.useEffect(() => {
    let alive = true;
    apiFetch<{ demo_login?: boolean }>("/api/health", { skipAuthRedirect: true, timeoutMs: 8000 })
      .then((h) => {
        if (!alive) return;
        setDemo(h?.demo_login === false ? "off" : "on");
      })
      .catch((err) => {
        if (!alive) return;
        setDemo("on");
        if (err instanceof ApiError && err.status === 0) setUnreachable(true);
      });
    return () => {
      alive = false;
    };
  }, []);

  const langOptions = (languages.length ? languages : FALLBACK_LANGUAGES).map((l) => ({
    value: l.code,
    label: l.code === "en" ? "English" : `${l.native} · ${l.name}`,
  }));

  const switchMode = (m: Mode) => {
    setMode(m);
    setErrors({});
    setFormError(null);
  };

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setFormError(null);
    const found: Record<string, string> = {};
    if (mode === "signin") {
      if (!identifier.trim()) found.identifier = "Enter your email or mobile number";
      if (!password) found.password = "Enter your password";
    } else {
      if (fullName.trim().length < 2) found.fullName = "Enter your full name";
      if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email.trim())) found.email = "Enter a valid email address";
      if (phone.replace(/\D/g, "").length !== 10) found.phone = "Enter a 10-digit mobile number";
      if (password.length < 6) found.password = "Use at least 6 characters";
    }
    setErrors(found);
    if (Object.keys(found).length) return;

    setSubmitting(true);
    try {
      if (mode === "signin") await login(identifier.trim(), password);
      else
        await register({
          full_name: fullName.trim(),
          email: email.trim().toLowerCase(),
          phone: phone.replace(/\D/g, ""),
          password,
          role,
          preferred_language: language,
        });
      router.replace(next);
    } catch (err) {
      const throttled = err instanceof ApiError && err.status === 429;
      setFormError({ text: errorMessage(err, mode === "signin" ? "Couldn't sign you in. Please try again." : "Couldn't create your account. Please try again."), throttled });
      setSubmitting(false);
    }
  };

  const startDemo = async (accountEmail: string) => {
    setDemoBusy(accountEmail);
    setFormError(null);
    try {
      await demoLogin(accountEmail);
      router.replace(next);
    } catch (err) {
      if (err instanceof ApiError && err.status === 403) setDemo("off");
      setFormError({ text: errorMessage(err, "Couldn't open the demo workspace."), throttled: false });
      setDemoBusy(null);
    }
  };

  if (loading || user) return <LoadingBlock label="Signing you in…" className="min-h-screen" />;

  const busy = submitting || demoBusy !== null;

  return (
    <div className="grid min-h-screen lg:grid-cols-[minmax(0,5fr)_minmax(0,6fr)]">
      <BrandPanel />

      <main className="flex min-h-screen flex-col items-center justify-center bg-canvas px-5 py-10 sm:px-8">
        <div className="w-full max-w-[440px]">
          {/* Brand (small screens, where the navy panel is hidden) */}
          <div className="mb-8 flex items-center gap-3 lg:hidden">
            <BrandMark className="size-9" />
            <div>
              <p className="text-lg font-semibold leading-tight tracking-tight text-fg">CaseSaathi</p>
              <p className="text-xs text-fg-subtle">Multilingual, voice-first workspace for advocates</p>
            </div>
          </div>

          <h1 className="text-2xl font-semibold tracking-tight text-fg">{mode === "signin" ? "Sign in" : "Create your account"}</h1>
          <p className="mt-1 text-base text-fg-subtle">
            {mode === "signin" ? "Welcome back. Pick up your cases where you left them." : "For junior advocates and paralegals joining a team."}
          </p>

          {expired && (
            <Notice tone="info" className="mt-5" title="Your session ended">
              For your security you were signed out. Sign in again to continue.
            </Notice>
          )}
          {unreachable && (
            <Notice tone="warning" className="mt-5" title="Can't reach CaseSaathi">
              Check your connection, or try again in a moment.
            </Notice>
          )}

          <div className="mt-6 rounded-2xl border border-border bg-surface p-6 shadow-sm sm:p-7">
            <Segmented
              aria-label="Sign in or create an account"
              value={mode}
              onValueChange={switchMode}
              className="mb-5 w-full [&>button]:flex-1 [&>button]:justify-center"
              options={[
                { value: "signin", label: "Sign in" },
                { value: "signup", label: "Create account" },
              ]}
            />

            <form onSubmit={submit} noValidate className="space-y-4">
              {mode === "signup" && (
                <Field label="Full name" htmlFor="lg-name" required error={errors.fullName}>
                  <Input id="lg-name" value={fullName} onChange={(e) => setFullName(e.target.value)} placeholder="Adv. Meera Kulkarni" autoComplete="name" aria-invalid={errors.fullName ? true : undefined} inputSize="lg" />
                </Field>
              )}

              {mode === "signin" ? (
                <Field label="Email or mobile number" htmlFor="lg-id" error={errors.identifier}>
                  <Input
                    id="lg-id"
                    value={identifier}
                    onChange={(e) => setIdentifier(e.target.value)}
                    autoComplete="username"
                    autoFocus
                    placeholder="you@firm.in or 10-digit mobile"
                    aria-invalid={errors.identifier ? true : undefined}
                    inputSize="lg"
                  />
                </Field>
              ) : (
                <div className="grid gap-4 sm:grid-cols-2">
                  <Field label="Email" htmlFor="lg-email" required error={errors.email}>
                    <Input id="lg-email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" placeholder="you@firm.in" aria-invalid={errors.email ? true : undefined} inputSize="lg" />
                  </Field>
                  <Field label="Mobile number" htmlFor="lg-phone" required error={errors.phone}>
                    <Input
                      id="lg-phone"
                      value={phone}
                      onChange={(e) => setPhone(e.target.value.replace(/\D/g, "").slice(0, 10))}
                      inputMode="numeric"
                      autoComplete="tel-national"
                      placeholder="10 digits"
                      aria-invalid={errors.phone ? true : undefined}
                      inputSize="lg"
                    />
                  </Field>
                </div>
              )}

              <Field label="Password" htmlFor="lg-pw" required={mode === "signup"} error={errors.password} hint={mode === "signup" ? "At least 6 characters." : undefined}>
                <PasswordInput id="lg-pw" value={password} onChange={setPassword} autoComplete={mode === "signin" ? "current-password" : "new-password"} invalid={!!errors.password} />
              </Field>

              {mode === "signup" && (
                <>
                  <Field label="I am a">
                    <RadioCards
                      columns={2}
                      value={role}
                      onValueChange={(v) => setRole(v as typeof role)}
                      options={[
                        { value: "junior_advocate", title: "Junior advocate", description: "Prepare matters and run hearings", icon: <Briefcase /> },
                        { value: "paralegal", title: "Paralegal", description: "Track dates, documents and tasks", icon: <ClipboardList /> },
                      ]}
                    />
                  </Field>
                  <Field label="Preferred language" htmlFor="lg-lang">
                    <Select id="lg-lang" value={language} onValueChange={setLanguage} options={langOptions} aria-label="Preferred language" />
                  </Field>
                </>
              )}

              {formError && (
                <Notice tone={formError.throttled ? "warning" : "danger"} title={formError.throttled ? "Please wait a moment" : undefined}>
                  {formError.text}
                </Notice>
              )}

              <Button type="submit" variant="primary" size="lg" className="w-full" loading={submitting} disabled={demoBusy !== null}>
                {mode === "signin" ? "Sign in" : "Create account"}
              </Button>
            </form>

            <p className="mt-4 text-center text-xs leading-relaxed text-fg-subtle">
              {mode === "signin"
                ? "Senior advocates are added by a senior advocate in their team."
                : "Senior advocate accounts are created by an existing senior advocate. New accounts start with no cases until you create one or are added to a case team."}
            </p>
          </div>

          {/* Demo accounts */}
          {demo !== "off" && (
            <section className="mt-6" aria-labelledby="demo-title">
              <div className="mb-3 flex items-center gap-3">
                <span className="h-px flex-1 bg-border" />
                <h2 id="demo-title" className="text-xs font-medium text-fg-subtle">
                  Or explore a demo workspace
                </h2>
                <span className="h-px flex-1 bg-border" />
              </div>
              <ul className="space-y-2">
                {DEMO_ACCOUNTS.map((a) => {
                  const loadingThis = demoBusy === a.email;
                  return (
                    <li key={a.email}>
                      <button
                        type="button"
                        onClick={() => void startDemo(a.email)}
                        disabled={busy || demo === "checking"}
                        className={cn(
                          "group flex w-full items-center gap-3.5 rounded-xl border border-border bg-surface px-4 py-3 text-left shadow-xs transition-colors",
                          "hover:border-border-strong hover:bg-surface-muted focus-visible:outline-none focus-visible:shadow-focus",
                          "disabled:cursor-not-allowed disabled:opacity-60",
                        )}
                      >
                        <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-navy-slate/10 text-navy-slate [&_svg]:size-[18px]">{a.icon}</span>
                        <span className="min-w-0 flex-1">
                          <span className="block text-sm font-semibold text-fg">
                            {a.role} <span className="font-normal text-fg-subtle">· {a.name}</span>
                          </span>
                          <span className="block truncate text-xs text-fg-subtle">{a.blurb}</span>
                        </span>
                        {loadingThis ? <Spinner /> : <ArrowRight className="size-4 shrink-0 text-fg-faint transition-transform group-hover:translate-x-0.5 group-hover:text-fg-muted" aria-hidden />}
                      </button>
                    </li>
                  );
                })}
              </ul>
              <p className="mt-3 text-center text-xs text-fg-subtle">Sample matters in Hindi, Marathi and Telugu. No sign-up needed.</p>
            </section>
          )}
        </div>
      </main>
    </div>
  );
}

export default function LoginPage() {
  return (
    <Suspense fallback={<LoadingBlock label="Loading…" className="min-h-screen" />}>
      <LoginView />
    </Suspense>
  );
}
