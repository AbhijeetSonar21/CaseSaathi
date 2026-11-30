"use client";

import React, { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import {
  Briefcase,
  ClipboardList,
  Lock,
  Scale,
  ShieldAlert,
  UserCheck,
  UserPlus,
} from "lucide-react";
import { useAuth } from "@/context/AuthContext";
import { UserRole } from "@/lib/types";

const DEMO_CARDS = [
  {
    title: "Senior Advocate",
    name: "Adv. Priya Sharma",
    email: "adv.sharma@casesaathi.in",
    phone: "+91 98200 00001",
    badge: "All Cases Ready • Full Access",
    icon: Scale,
  },
  {
    title: "Junior Advocate",
    name: "Adv. Rahul Verma",
    email: "jr.verma@casesaathi.in",
    phone: "+91 98200 00002",
    badge: "All Cases Ready • Handover Q&A",
    icon: Briefcase,
  },
  {
    title: "Paralegal",
    name: "Anjali Nair",
    email: "clerk.nair@casesaathi.in",
    phone: "+91 98200 00003",
    badge: "Clerk • Docs & Tasks",
    icon: ClipboardList,
  },
];

export default function LoginPage() {
  const { user, systemStatus, login, register, demoLogin } = useAuth();
  const router = useRouter();

  const [mode, setMode] = useState<"signin" | "signup">("signin");
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("adv.sharma@casesaathi.in");
  const [phone, setPhone] = useState("");
  const [password, setPassword] = useState("demo123");
  const [role, setRole] = useState<UserRole>("junior_advocate");
  const [preferredLanguage, setPreferredLanguage] = useState("en");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (user) {
      router.replace("/");
    }
  }, [user, router]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      if (mode === "signin") {
        await login(email, password);
      } else {
        const digits = phone.replace(/\D/g, "");
        if (digits.length !== 10) {
          setError("Mobile number must be exactly 10 digits.");
          setSubmitting(false);
          return;
        }
        if (email.trim().toLowerCase() === phone.trim().toLowerCase()) {
          setError("Email and mobile number cannot be the same.");
          setSubmitting(false);
          return;
        }
        await register({
          full_name: fullName,
          email,
          phone,
          password,
          role,
          preferred_language: preferredLanguage,
        });
      }
      router.push("/");
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : mode === "signin"
          ? "Login failed"
          : "Registration failed"
      );
    } finally {
      setSubmitting(false);
    }
  };

  const handleDemoCard = async (demoEmail: string) => {
    setSubmitting(true);
    setError(null);
    try {
      await demoLogin(demoEmail);
      router.push("/");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Demo login failed");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-navy-900 px-4 py-10 text-white">
      <div className="w-full max-w-4xl space-y-6">
        {/* Header */}
        <div className="text-center">
          <div className="mx-auto mb-3 flex h-14 w-14 items-center justify-center rounded-2xl bg-amber-500 text-navy-950 shadow-lg">
            <Scale className="h-8 w-8" />
          </div>
          <h1 className="text-3xl font-extrabold tracking-tight">CaseSaathi</h1>
          <p className="mt-1 text-sm text-slate-300">
            Multilingual Voice-First Legal Workspace — Hindi, Telugu &amp; English
          </p>

          {systemStatus?.demo_mode && (
            <div className="mx-auto mt-3 max-w-2xl rounded-2xl border border-amber-400/50 bg-amber-500/15 px-4 py-2.5 text-xs text-amber-100">
              <div className="inline-flex items-center gap-2 font-bold text-amber-200">
                <ShieldAlert className="h-4 w-4 text-amber-300" />
                Demo Mode — Live API keys not set
              </div>
              <p className="mt-1 text-[11px] leading-relaxed text-amber-100/90">
                All database &amp; workspace workflows run for real, while voice and AI
                use built-in mock providers. Without{" "}
                <code className="font-semibold text-white">SARVAM_API_KEY</code> or{" "}
                <code className="font-semibold text-white">GEMINI_API_KEY</code> in{" "}
                <code className="font-semibold text-white">.env</code>, real mic
                capture returns sample legal transcripts instead of live speech-to-text.
              </p>
            </div>
          )}
        </div>

        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
          {/* Quick Demo Login Cards */}
          <div className="space-y-3 rounded-2xl border border-slate-700 bg-navy-800 p-6 lg:col-span-7">
            <div className="mb-2 flex items-center gap-2">
              <UserCheck className="h-5 w-5 text-amber-400" />
              <h2 className="text-lg font-bold">One-Click Demo Access</h2>
            </div>
            <p className="text-xs text-slate-300">
              Explore role-based scoping, audio permissions, fact verification, and
              senior-to-junior case handovers instantly.
            </p>

            <div className="space-y-3 pt-2">
              {DEMO_CARDS.map((card) => {
                const Icon = card.icon;
                return (
                  <button
                    key={card.email}
                    type="button"
                    disabled={submitting}
                    onClick={() => handleDemoCard(card.email)}
                    className="flex w-full items-center justify-between rounded-xl border border-slate-600 bg-navy-900 p-4 text-left transition hover:border-amber-400 hover:bg-slate-900 disabled:opacity-50"
                  >
                    <div className="flex items-center gap-3.5">
                      <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-amber-500/15 text-amber-400">
                        <Icon className="h-5 w-5" />
                      </div>
                      <div>
                        <div className="text-sm font-bold text-white">
                          {card.title} — {card.name}
                        </div>
                        <div className="text-xs text-slate-400">
                          {card.email} • {card.phone}
                        </div>
                      </div>
                    </div>
                    <span className="hidden rounded-lg bg-amber-500 px-3 py-1.5 text-xs font-bold text-navy-950 sm:inline-block">
                      Enter →
                    </span>
                  </button>
                );
              })}
            </div>
          </div>

          {/* Standard JWT Login / Create Account Form */}
          <div className="rounded-2xl border border-slate-200 bg-white p-6 text-slate-900 shadow-xl lg:col-span-5">
            <div className="mb-4 grid grid-cols-2 gap-1.5 rounded-xl bg-slate-100 p-1">
              <button
                type="button"
                onClick={() => {
                  setMode("signin");
                  setError(null);
                }}
                className={`flex min-h-[38px] items-center justify-center gap-1.5 rounded-lg text-xs font-bold transition ${
                  mode === "signin"
                    ? "bg-navy-900 text-white shadow"
                    : "text-slate-600 hover:text-slate-900"
                }`}
              >
                <Lock className="h-3.5 w-3.5" />
                Sign In
              </button>
              <button
                type="button"
                onClick={() => {
                  setMode("signup");
                  setEmail("");
                  setPhone("");
                  setPassword("");
                  setError(null);
                }}
                className={`flex min-h-[38px] items-center justify-center gap-1.5 rounded-lg text-xs font-bold transition ${
                  mode === "signup"
                    ? "bg-navy-900 text-white shadow"
                    : "text-slate-600 hover:text-slate-900"
                }`}
              >
                <UserPlus className="h-3.5 w-3.5" />
                Create Account
              </button>
            </div>

            {error && (
              <div className="mb-4 rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs font-medium text-red-700">
                {error}
              </div>
            )}

            <form onSubmit={handleSubmit} className="space-y-3.5">
              {mode === "signup" && (
                <div>
                  <label className="mb-1 block text-xs font-semibold uppercase tracking-wide text-slate-600">
                    Full Name
                  </label>
                  <input
                    type="text"
                    value={fullName}
                    onChange={(e) => setFullName(e.target.value)}
                    placeholder="Adv. Meera Kulkarni"
                    className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm"
                    required
                  />
                </div>
              )}

              <div>
                <label className="mb-1 block text-xs font-semibold uppercase tracking-wide text-slate-600">
                  {mode === "signin" ? "Email Address or Phone" : "Email Address"}
                </label>
                <input
                  type={mode === "signin" ? "text" : "email"}
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder={
                    mode === "signin" ? "email@chambers.in or +9198..." : "name@chambers.in"
                  }
                  className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm"
                  required
                />
              </div>

              {mode === "signup" && (
                <div>
                  <label className="mb-1 block text-xs font-semibold uppercase tracking-wide text-slate-600">
                    Mobile Number (10 digits, Unique)
                  </label>
                  <input
                    type="tel"
                    inputMode="numeric"
                    maxLength={10}
                    pattern="\d{10}"
                    value={phone}
                    onChange={(e) =>
                      setPhone(e.target.value.replace(/\D/g, "").slice(0, 10))
                    }
                    placeholder="9876543210"
                    className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm"
                    required
                  />
                </div>
              )}

              <div>
                <label className="mb-1 block text-xs font-semibold uppercase tracking-wide text-slate-600">
                  Password {mode === "signup" ? "(min 6 chars)" : ""}
                </label>
                <input
                  type="password"
                  minLength={mode === "signup" ? 6 : undefined}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm"
                  required
                />
              </div>

              {mode === "signup" && (
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="mb-1 block text-xs font-semibold uppercase tracking-wide text-slate-600">
                      Role
                    </label>
                    <select
                      value={role}
                      onChange={(e) => setRole(e.target.value as UserRole)}
                      className="w-full rounded-xl border border-slate-300 px-3 py-2.5 text-sm"
                    >
                      <option value="senior_advocate">Senior Advocate</option>
                      <option value="junior_advocate">Junior Advocate</option>
                      <option value="paralegal">Paralegal</option>
                    </select>
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-semibold uppercase tracking-wide text-slate-600">
                      Language
                    </label>
                    <select
                      value={preferredLanguage}
                      onChange={(e) => setPreferredLanguage(e.target.value)}
                      className="w-full rounded-xl border border-slate-300 px-3 py-2.5 text-sm"
                    >
                      <option value="en">English</option>
                      <option value="hi">Hindi</option>
                      <option value="mr">Marathi</option>
                      <option value="te">Telugu</option>
                      <option value="ta">Tamil</option>
                    </select>
                  </div>
                </div>
              )}

              <button
                type="submit"
                disabled={submitting}
                className="min-h-[46px] w-full rounded-xl bg-navy-900 py-2.5 text-sm font-bold text-white hover:bg-navy-800 disabled:opacity-50"
              >
                {submitting
                  ? mode === "signin"
                    ? "Signing in..."
                    : "Creating account..."
                  : mode === "signin"
                  ? "Sign In with JWT"
                  : "Create Account & Enter"}
              </button>
            </form>

            <div className="mt-4 rounded-xl bg-slate-100 p-3 text-xs text-slate-600">
              {mode === "signin" ? (
                <>
                  Default demo password for seeded accounts:{" "}
                  <code className="font-bold text-slate-900">demo123</code>
                </>
              ) : (
                "New accounts start with zero cases until you create a case or a Senior Advocate adds you to a case team."
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
