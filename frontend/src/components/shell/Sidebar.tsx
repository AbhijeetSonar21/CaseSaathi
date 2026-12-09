"use client";

import * as React from "react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { mutate as swrMutate } from "swr";
import {
  Briefcase,
  CalendarCheck,
  Check,
  ChevronsLeft,
  ChevronsRight,
  Cloud,
  Download,
  FileText,
  FlaskConical,
  Keyboard,
  Languages,
  ListChecks,
  LogOut,
  Monitor,
  ScrollText,
  ShieldCheck,
} from "lucide-react";
import { useAuth } from "@/context/AuthContext";
import { languageLabel, useLanguages } from "@/lib/languages";
import { roleLabel, useRecentCases } from "@/lib/recent";
import { cn } from "@/lib/utils";
import {
  Avatar,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuSub,
  DropdownMenuSubContent,
  DropdownMenuSubTrigger,
  DropdownMenuTrigger,
  Tooltip,
  toast,
  useConfirm,
} from "@/components/ui";
import { apiFetch, errorMessage } from "@/lib/api";
import { useNavCounts } from "@/components/shell/navCounts";

/** Today and Cases share one page: Today is "/", the full case list is "/?view=all". */
const onHome = (p: string, q: URLSearchParams) => p === "/" && q.get("view") !== "all" && !q.get("bucket");
const onCases = (p: string, q: URLSearchParams) => (p === "/" && (q.get("view") === "all" || Boolean(q.get("bucket")))) || p.startsWith("/cases");

export const NAV_ITEMS = [
  { href: "/", label: "Today", icon: CalendarCheck, badge: "today" as const, group: 0, match: onHome },
  { href: "/?view=all", label: "Cases", icon: Briefcase, badge: undefined, group: 0, match: onCases },
  { href: "/tasks", label: "Tasks", icon: ListChecks, badge: "overdue" as const, group: 0, match: (p: string) => p.startsWith("/tasks") },
  { href: "/templates", label: "Court formats", icon: FileText, badge: undefined, group: 1, match: (p: string) => p.startsWith("/templates") },
  { href: "/audit", label: "Audit trail", icon: ScrollText, badge: undefined, group: 1, match: (p: string) => p.startsWith("/audit") },
];

export function BrandMark({ className }: { className?: string }) {
  return (
    <span className={cn("flex size-8 items-center justify-center rounded-lg bg-primary text-white shadow-sm", className)} aria-hidden>
      <svg viewBox="0 0 24 24" className="size-[18px]" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round">
        <path d="M12 3v18" />
        <path d="M5 7h14" />
        <path d="M5 7l-3 6a3 3 0 0 0 6 0L5 7z" />
        <path d="M19 7l-3 6a3 3 0 0 0 6 0l-3-6z" />
        <path d="M8 21h8" />
      </svg>
    </span>
  );
}

type ProcessingMode = "cloud" | "local" | "demo";

interface Processing {
  mode: ProcessingMode;
  can_change: boolean;
  options: {
    cloud: { available: boolean; note: string };
    local: { available: boolean; installed: boolean; can_install: boolean; note: string };
    demo: { available: boolean; note: string };
  };
  local_backup: boolean;
  local_answering: boolean;
  setup: { state: "idle" | "running" | "done" | "failed"; step: string; percent: number; error: string };
}

const PROCESSING_PATH = "/api/workspace/processing";

/** Where the assistant runs. Polls while the one-time set-up of this computer is downloading. */
function useProcessing(enabled: boolean) {
  const [state, setState] = React.useState<Processing | null>(null);
  const load = React.useCallback(async () => {
    try {
      setState(await apiFetch<Processing>(PROCESSING_PATH));
    } catch {
      // older backend or signed out: the status row falls back to the profile flags
    }
  }, []);
  React.useEffect(() => {
    if (enabled) void load();
  }, [enabled, load]);
  const running = state?.setup.state === "running";
  React.useEffect(() => {
    if (!running) return;
    const t = window.setInterval(() => void load(), 2000);
    return () => window.clearInterval(t);
  }, [running, load]);
  return { state, setState, load };
}

const MODE_COPY: Record<ProcessingMode, { title: string; icon: typeof Cloud; note: string }> = {
  cloud: { title: "Cloud", icon: Cloud, note: "Fastest drafting and the best voice recognition." },
  local: { title: "This computer", icon: Monitor, note: "Case records never leave this computer." },
  demo: { title: "Demo", icon: FlaskConical, note: "Sample answers on the sample cases. No service needed." },
};

function WorkspaceStatus({ collapsed }: { collapsed: boolean }) {
  const { systemStatus, user, refreshUser } = useAuth();
  const confirm = useConfirm();
  const { state: processing, setState: setProcessing, load } = useProcessing(Boolean(user));
  const [saving, setSaving] = React.useState(false);
  const setup = processing?.setup;
  const wasRunning = React.useRef(false);

  // Announce the end of the one-time set-up.
  React.useEffect(() => {
    if (!setup) return;
    if (setup.state === "running") wasRunning.current = true;
    else if (wasRunning.current) {
      wasRunning.current = false;
      if (setup.state === "done") {
        toast.success("This computer is ready", { description: "Voice, search, drafting and translation now run here." });
        void refreshUser();
      } else if (setup.state === "failed") {
        toast.error("Set-up stopped", { description: setup.error });
      }
    }
  }, [setup, refreshUser]);

  if (!systemStatus && !user) return null;
  const mode: ProcessingMode = processing?.mode ?? (Boolean(systemStatus?.demo_mode ?? user?.demo_mode) ? "demo" : user?.on_device ? "local" : "cloud");
  const demo = mode === "demo";
  const onDevice = mode === "local";
  // Provider flags come from the signed-in profile; older backends put them on /api/status.
  const speechLive = user?.speech_provider ? user.speech_provider !== "mock" : systemStatus?.has_sarvam !== false;
  const draftingLive = user?.llm_provider ? user.llm_provider !== "mock" : systemStatus?.has_gemini !== false;
  const partial = mode === "cloud" && (!speechLive || !draftingLive);
  const notAnswering = onDevice && processing?.local_answering === false;
  const backup = processing ? processing.local_backup : Boolean(user?.on_device_backup);
  const settingUp = setup?.state === "running";
  const label = settingUp
    ? `Setting up · ${setup.percent}%`
    : demo
      ? "Demo workspace"
      : onDevice
        ? "On this computer"
        : partial
          ? "Limited"
          : "Cloud";
  const tip = settingUp
    ? `${setup.step}. You can keep working; this computer takes over when it is ready.`
    : demo
      ? "Sample cases with simulated voice and drafting. Nothing here is real client data."
      : notAnswering
        ? "This computer's engine isn't answering. Check that Docker Desktop is running."
        : onDevice
          ? "Voice, translation, search and drafting run on this computer. Case records are not sent to any outside service."
          : partial
            ? !speechLive
              ? "Drafting is live; voice transcription is running in a limited mode."
              : "Voice transcription is live; drafting and answers are simulated."
            : backup
              ? "Voice, translation and drafting run on the secure cloud service. If it is busy, this computer takes over."
              : "Voice, translation and drafting run on the secure cloud service.";
  const dot = settingUp ? "bg-primary" : demo || partial || notAnswering ? "bg-warning" : "bg-success";
  const Icon = MODE_COPY[mode].icon;
  const canSwitch = Boolean(processing?.can_change);

  const afterSwitch = async (next: Processing, to: ProcessingMode) => {
    setProcessing(next);
    await refreshUser();
    toast.success(
      to === "local" ? "Now running on this computer" : to === "demo" ? "Demo workspace" : "Now running on the cloud",
      { description: MODE_COPY[to].note },
    );
  };

  const choose = async (to: ProcessingMode) => {
    if (!processing || saving) return;
    if (to === processing.mode && !(to === "local" && !processing.options.local.installed)) return;
    setSaving(true);
    try {
      if (to === "local" && !processing.options.local.installed) {
        const ok = await confirm({
          title: "Set up this computer?",
          description:
            "CaseSaathi downloads its on-device engines once (about 6 GB). You can keep working meanwhile; it switches over when the download is done. After that, voice, search, drafting and translation run here and case records never leave this computer.",
          confirmLabel: "Download and switch",
        });
        if (!ok) return;
        setProcessing(await apiFetch<Processing>(`${PROCESSING_PATH}/setup`, { method: "POST", body: JSON.stringify({ switch: true }) }));
        return;
      }
      const next = await apiFetch<Processing>(PROCESSING_PATH, { method: "PUT", body: JSON.stringify({ mode: to }) });
      await afterSwitch(next, to);
    } catch (err) {
      toast.error("Couldn't switch", { description: errorMessage(err) });
      void load();
    } finally {
      setSaving(false);
    }
  };

  const content = (
    <span className={cn("flex w-full flex-col gap-1 rounded-md px-2 py-1.5 text-xs text-slate-300", collapsed && "items-center px-0")}>
      <span className={cn("flex w-full items-center gap-2", collapsed && "justify-center")}>
        <span className="relative flex size-2">
          {settingUp && <span className="absolute inline-flex size-full animate-ping rounded-full bg-primary opacity-60" />}
          <span className={cn("relative inline-flex size-2 rounded-full", dot)} />
        </span>
        {!collapsed && <span className="flex-1 truncate text-left">{label}</span>}
        {!collapsed && <Icon className="size-3.5 text-slate-400" aria-hidden />}
      </span>
      {settingUp && !collapsed && (
        <span className="block h-1 w-full overflow-hidden rounded-full bg-white/10" aria-hidden>
          <span className="block h-full rounded-full bg-primary transition-[width] duration-500" style={{ width: `${Math.max(3, setup.percent)}%` }} />
        </span>
      )}
    </span>
  );

  if (!canSwitch || !processing) {
    return (
      <Tooltip content={tip} side="right">
        {content}
      </Tooltip>
    );
  }
  return (
    <DropdownMenu onOpenChange={(open) => open && void load()}>
      <Tooltip content={tip} side="right">
        <DropdownMenuTrigger asChild>
          <button
            type="button"
            disabled={saving}
            aria-label={`Where the assistant runs: ${label}. Change`}
            className="w-full rounded-md transition-colors hover:bg-white/[0.06] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white/30 disabled:opacity-60"
          >
            {content}
          </button>
        </DropdownMenuTrigger>
      </Tooltip>
      <DropdownMenuContent side="right" align="end" className="w-80">
        <DropdownMenuLabel className="text-xs font-medium text-fg-subtle">Where the assistant runs</DropdownMenuLabel>
        {(["cloud", "local", "demo"] as const).map((m) => {
          const opt = processing.options[m];
          const copy = MODE_COPY[m];
          const local = m === "local" ? processing.options.local : null;
          const needsSetup = Boolean(local && local.available && !local.installed);
          const disabled = !opt.available || (needsSetup && !local?.can_install) || (m === "local" && settingUp);
          const note =
            m === "local" && settingUp
              ? `${setup?.step ?? "Setting up"} · ${setup?.percent ?? 0}%`
              : opt.available && !needsSetup
                ? m === "cloud" && processing.options.local.installed
                  ? "Fastest. This computer takes over if the cloud is busy."
                  : copy.note
                : opt.note || copy.note;
          return (
            <DropdownMenuItem key={m} disabled={disabled} onSelect={() => void choose(m)} className="h-auto items-start gap-2.5 py-2">
              <copy.icon className="mt-0.5" />
              <span className="min-w-0 flex-1">
                <span className="flex items-center gap-2 text-sm text-fg">
                  {copy.title}
                  {needsSetup && !settingUp && local?.can_install && (
                    <span className="inline-flex items-center gap-1 text-2xs font-medium text-primary">
                      <Download className="size-3" aria-hidden /> Set up
                    </span>
                  )}
                </span>
                <span className="block text-xs text-fg-subtle">{note}</span>
              </span>
              {processing.mode === m && <Check className="mt-0.5 text-primary" aria-label="Selected" />}
            </DropdownMenuItem>
          );
        })}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

function UserMenu({ collapsed }: { collapsed: boolean }) {
  const { user, logout, updateProfile, can } = useAuth();
  const router = useRouter();
  const languages = useLanguages();
  if (!user) return null;
  const reading = user.reading_language || user.preferred_language || "en";

  const setReading = async (code: string) => {
    try {
      await updateProfile({ reading_language: code, preferred_language: code });
      toast.success("Reading language updated", { description: `Case content will open in ${languageLabel(code)} where available.` });
    } catch (err) {
      toast.error("Couldn't update language", { description: errorMessage(err) });
    }
  };

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          className={cn(
            "flex w-full items-center gap-2.5 rounded-lg px-2 py-2 text-left transition-colors hover:bg-white/[0.06] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white/30",
            collapsed && "justify-center px-0",
          )}
          aria-label="Account menu"
        >
          <Avatar name={user.full_name} size="md" className="ring-1 ring-white/15" />
          {!collapsed && (
            <span className="min-w-0 flex-1">
              <span className="block truncate text-sm font-medium text-white">{user.full_name}</span>
              <span className="block truncate text-2xs text-slate-400">{roleLabel(user.role)}</span>
            </span>
          )}
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent side="right" align="end" className="w-64">
        <DropdownMenuLabel>
          <span className="block truncate text-sm font-medium text-fg">{user.full_name}</span>
          <span className="block truncate text-xs font-normal text-fg-subtle">{user.email}</span>
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        <DropdownMenuSub>
          <DropdownMenuSubTrigger>
            <Languages /> Reading language
            <span className="ml-auto pl-2 text-xs text-fg-subtle">{languageLabel(reading).split(" · ")[0]}</span>
          </DropdownMenuSubTrigger>
          <DropdownMenuSubContent className="max-h-[360px] w-56 overflow-y-auto">
            <DropdownMenuRadioGroup value={reading} onValueChange={(v) => void setReading(v)}>
              {languages
                .filter((l) => l.supports_translation)
                .map((l) => (
                  <DropdownMenuRadioItem key={l.code} value={l.code}>
                    <span lang={l.bcp47}>{l.native}</span>
                    {l.code !== "en" && <span className="ml-auto pl-2 text-xs text-fg-subtle">{l.name}</span>}
                  </DropdownMenuRadioItem>
                ))}
            </DropdownMenuRadioGroup>
          </DropdownMenuSubContent>
        </DropdownMenuSub>
        {can("manage_roles") && (
          <DropdownMenuItem onSelect={() => router.push("/settings/roles")}>
            <ShieldCheck /> Team &amp; roles
          </DropdownMenuItem>
        )}
        <DropdownMenuItem onSelect={() => window.dispatchEvent(new CustomEvent("casesaathi:shortcuts"))}>
          <Keyboard /> Keyboard shortcuts
        </DropdownMenuItem>
        <DropdownMenuSeparator />
        <DropdownMenuItem
          onSelect={() => {
            logout();
            // The next person to sign in on this screen must never see this person's lists, even for a moment.
            void swrMutate(() => true, undefined, { revalidate: false });
            router.push("/login");
          }}
        >
          <LogOut /> Sign out
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

export function SidebarContent({ collapsed, onToggle, onNavigate }: { collapsed: boolean; onToggle?: () => void; onNavigate?: () => void }) {
  const pathname = usePathname() || "/";
  const query = useSearchParams();
  const recent = useRecentCases();
  const counts = useNavCounts();

  return (
    <div className="flex h-full flex-col bg-navy text-slate-300">
      {/* Brand */}
      <div className={cn("flex h-topbar shrink-0 items-center gap-2.5 px-4", collapsed && "justify-center px-0")}>
        <Link href="/" onClick={onNavigate} className="flex items-center gap-2.5 rounded-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white/30">
          <BrandMark />
          {!collapsed && (
            <span className="leading-tight">
              <span className="block text-[15px] font-semibold tracking-tight text-white">CaseSaathi</span>
              <span className="block text-2xs text-slate-400">Legal workspace</span>
            </span>
          )}
        </Link>
      </div>

      {/* Primary nav */}
      <nav className="mt-3 flex flex-col px-3" aria-label="Main">
        {NAV_ITEMS.map((item, i) => {
          const active = item.match(pathname, query);
          const Icon = item.icon;
          const count = item.badge === "today" ? counts.today : item.badge === "overdue" ? counts.overdue : 0;
          const link = (
            <Link
              key={item.href}
              href={item.href}
              onClick={onNavigate}
              aria-current={active ? "page" : undefined}
              className={cn(
                "group relative flex h-9 items-center gap-3 rounded-lg px-2.5 text-sm font-medium transition-colors duration-150",
                "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white/30",
                active ? "bg-white/[0.09] text-white" : "text-slate-400 hover:bg-white/[0.05] hover:text-slate-100",
                collapsed && "justify-center px-0",
                i > 0 && item.group !== NAV_ITEMS[i - 1].group && "mt-4",
                i > 0 && item.group === NAV_ITEMS[i - 1].group && "mt-0.5",
              )}
            >
              <Icon className={cn("size-[18px] shrink-0 transition-colors", active ? "text-white" : "text-slate-500 group-hover:text-slate-300")} />
              {!collapsed && <span className="flex-1">{item.label}</span>}
              {!collapsed && count > 0 && (
                <span
                  className={cn(
                    "tnum min-w-5 rounded-full px-1.5 text-center text-2xs font-medium leading-5",
                    item.badge === "overdue" ? "bg-danger/25 text-red-200" : "bg-white/10 text-slate-300",
                  )}
                  aria-label={item.badge === "overdue" ? `${count} overdue` : `${count} waiting`}
                >
                  {count}
                </span>
              )}
              {collapsed && count > 0 && <span className={cn("absolute right-2 top-1.5 size-1.5 rounded-full", item.badge === "overdue" ? "bg-red-400" : "bg-slate-300")} aria-hidden />}
            </Link>
          );
          return collapsed ? (
            <Tooltip key={item.href} content={item.label} side="right">
              {link}
            </Tooltip>
          ) : (
            link
          );
        })}
      </nav>

      {/* Recent cases */}
      {!collapsed && recent.length > 0 && (
        <div className="mt-6 min-h-0 flex-1 overflow-y-auto px-3">
          <p className="px-2.5 pb-1.5 text-2xs font-medium uppercase tracking-wider text-slate-500">Recent</p>
          <div className="flex flex-col gap-0.5">
            {recent.map((c) => {
              const active = pathname === `/cases/${c.id}`;
              return (
                <Link
                  key={c.id}
                  href={`/cases/${c.id}`}
                  onClick={onNavigate}
                  className={cn(
                    "flex flex-col rounded-lg px-2.5 py-1.5 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white/30",
                    active ? "bg-white/[0.09]" : "hover:bg-white/[0.05]",
                  )}
                >
                  <span className={cn("truncate text-[13px]", active ? "text-white" : "text-slate-400")}>{c.title}</span>
                  <span className="tnum truncate text-2xs text-slate-500">{c.case_number}</span>
                </Link>
              );
            })}
          </div>
        </div>
      )}
      {(collapsed || recent.length === 0) && <div className="flex-1" />}

      {/* Footer */}
      <div className="shrink-0 space-y-1 border-t border-white/[0.06] p-3">
        <WorkspaceStatus collapsed={collapsed} />
        <UserMenu collapsed={collapsed} />
        {onToggle && (
          <button
            type="button"
            onClick={onToggle}
            className={cn(
              "flex h-8 w-full items-center gap-2 rounded-lg px-2 text-xs text-slate-500 transition-colors hover:bg-white/[0.05] hover:text-slate-300",
              collapsed && "justify-center px-0",
            )}
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          >
            {collapsed ? <ChevronsRight className="size-4" /> : <ChevronsLeft className="size-4" />}
            {!collapsed && <span>Collapse</span>}
          </button>
        )}
      </div>
    </div>
  );
}
