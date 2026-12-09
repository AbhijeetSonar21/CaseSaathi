"use client";

import * as React from "react";
import { useRouter } from "next/navigation";
import * as DialogPrimitive from "@radix-ui/react-dialog";
import { Briefcase, CornerDownLeft, FileText, History, ListChecks, Loader2, Mic, Plus, ScrollText, Sparkles, CalendarCheck } from "lucide-react";
import { apiFetch } from "@/lib/api";
import type { CaseSummary } from "@/lib/types";
import { useRecentCases } from "@/lib/recent";
import { cn } from "@/lib/utils";
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
  CommandSeparator,
  Kbd,
  Notice,
} from "@/components/ui";
import { DictateButton } from "@/components/voice";
import { useShell } from "./ShellContext";
import { CaseCommandGroup } from "@/components/case/CaseCommands";

const EXAMPLES = [
  "Remind me to collect the 7/12 extract for the Patil case by Friday",
  "Next hearing in the Deshmukh matter is on 15 January for arguments",
  "Open the Rao case",
  "Start a new case for Sunita Joshi, divorce petition at Pune Family Court",
];

let casesCache: { at: number; data: CaseSummary[] } | null = null;

/** Word-based matching (no scattered-letter fuzziness): every typed word must appear. */
function paletteFilter(value: string, search: string): number {
  if (value.startsWith("__run__")) return 1;
  const v = value.toLowerCase();
  const words = search.toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return 1;
  if (v.includes(search.toLowerCase().trim())) return 1;
  return words.every((w) => v.includes(w)) ? 0.7 : 0;
}

function useCaseIndex(enabled: boolean) {
  const [cases, setCases] = React.useState<CaseSummary[]>(casesCache?.data ?? []);
  const [loading, setLoading] = React.useState(false);
  React.useEffect(() => {
    if (!enabled) return;
    if (casesCache && Date.now() - casesCache.at < 60_000) {
      setCases(casesCache.data);
      return;
    }
    let alive = true;
    setLoading(true);
    apiFetch<CaseSummary[]>("/api/cases", { timeoutMs: 20_000 })
      .then((data) => {
        const list = Array.isArray(data) ? data : [];
        casesCache = { at: Date.now(), data: list };
        if (alive) setCases(list);
      })
      .catch(() => undefined)
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
  }, [enabled]);
  return { cases, loading };
}

/** Invalidate the palette's case list (after creating / closing / trashing a case). */
export function invalidateCaseIndex() {
  casesCache = null;
}

export function CommandPalette() {
  const router = useRouter();
  const { paletteOpen, setPaletteOpen, runCommand, commandBusy, commandError, clearCommandError } = useShell();
  const [query, setQuery] = React.useState("");
  const { cases, loading } = useCaseIndex(paletteOpen);
  const recent = useRecentCases();

  React.useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen(!paletteOpen);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [paletteOpen, setPaletteOpen]);

  React.useEffect(() => {
    if (!paletteOpen) {
      setQuery("");
      clearCommandError();
    }
  }, [paletteOpen, clearCommandError]);

  const go = (path: string) => {
    setPaletteOpen(false);
    router.push(path);
  };

  const trimmed = query.trim();
  const looksLikeCommand = trimmed.split(/\s+/).length >= 3;
  const activeCases = cases.filter((c) => !c.deleted_at);

  const commandGroup = (
                <CommandGroup heading="Command" forceMount>
                  <CommandItem
                    value={`__run__ ${trimmed}`}
                    forceMount
                    onSelect={() => void runCommand(trimmed)}
                    className={cn(!looksLikeCommand && "opacity-80")}
                  >
                    <Sparkles />
                    <span className="min-w-0 flex-1 truncate">
                      Do this: <span className="font-medium">“{trimmed}”</span>
                    </span>
                    <span className="flex items-center gap-1 text-2xs text-fg-subtle">
                      <Kbd>⌘</Kbd>
                      <CornerDownLeft className="size-3" />
                    </span>
                  </CommandItem>
                </CommandGroup>
  );

  return (
    <DialogPrimitive.Root open={paletteOpen} onOpenChange={setPaletteOpen}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-navy-950/45 data-[state=open]:animate-in data-[state=open]:fade-in-0 data-[state=closed]:animate-out data-[state=closed]:fade-out-0" />
        <DialogPrimitive.Content
          className={cn(
            "fixed left-1/2 top-[12vh] z-50 w-[calc(100vw-2rem)] max-w-[640px] -translate-x-1/2 overflow-hidden rounded-2xl border border-border/60 bg-surface shadow-xl outline-none",
            "data-[state=open]:animate-in data-[state=open]:fade-in-0 data-[state=open]:zoom-in-[0.98]",
          )}
          aria-describedby={undefined}
        >
          <DialogPrimitive.Title className="sr-only">Search and commands</DialogPrimitive.Title>
          <Command loop shouldFilter filter={paletteFilter}>
            <CommandInput
              value={query}
              onValueChange={(v) => {
                setQuery(v);
                if (commandError) clearCommandError();
              }}
              placeholder="Search cases, or type what you want to do…"
              onKeyDown={(e) => {
                // ⌘/Ctrl+Enter always runs the text as a command
                if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && trimmed) {
                  e.preventDefault();
                  void runCommand(trimmed);
                }
              }}
              trailing={
                commandBusy ? (
                  <span className="flex items-center gap-1.5 text-xs text-fg-subtle">
                    <Loader2 className="size-3.5 animate-spin" /> Understanding…
                  </span>
                ) : (
                  <DictateButton
                    size="sm"
                    contextHint="command"
                    tooltip="Speak a command"
                    onText={(t) => {
                      setQuery(t);
                      void runCommand(t);
                    }}
                  />
                )
              }
            />
            {commandError && (
              <div className="border-b border-border p-2">
                <Notice tone="danger">{commandError}</Notice>
              </div>
            )}
            <CommandList>
              <CommandEmpty>{loading ? "Loading cases…" : trimmed ? "No matching cases." : "Nothing here yet."}</CommandEmpty>

              <CaseCommandGroup query={trimmed} onDone={() => setPaletteOpen(false)} />

              {trimmed && looksLikeCommand && commandGroup}

              {!trimmed && recent.length > 0 && (
                <CommandGroup heading="Recent">
                  {recent.map((c) => (
                    <CommandItem key={`recent-${c.id}`} value={`recent ${c.case_number} ${c.title}`} onSelect={() => go(`/cases/${c.id}`)}>
                      <History />
                      <span className="min-w-0 flex-1 truncate">{c.title}</span>
                      <span className="shrink-0 text-xs text-fg-subtle">{c.case_number}</span>
                    </CommandItem>
                  ))}
                </CommandGroup>
              )}

              {activeCases.length > 0 && (
                <CommandGroup heading="Cases">
                  {activeCases.slice(0, trimmed ? 50 : 6).map((c) => (
                    <CommandItem
                      key={c.id}
                      value={`${c.case_number} ${c.title} ${c.client?.name ?? ""} ${c.court}`}
                      onSelect={() => go(`/cases/${c.id}`)}
                    >
                      <Briefcase />
                      <span className="min-w-0 flex-1">
                        <span className="block truncate">{c.title}</span>
                        <span className="block truncate text-xs text-fg-subtle">
                          {c.case_number}
                          {c.client?.name ? ` · ${c.client.name}` : ""}
                          {c.status === "closed" ? " · Closed" : ""}
                        </span>
                      </span>
                    </CommandItem>
                  ))}
                </CommandGroup>
              )}

              {trimmed && !looksLikeCommand && commandGroup}

              <CommandSeparator />
              <CommandGroup heading="Actions">
                <CommandItem value="today home what is waiting hearings this week" onSelect={() => go("/")}>
                  <CalendarCheck /> Today
                </CommandItem>
                <CommandItem value="all matters cases list" onSelect={() => go("/?view=all")}>
                  <Briefcase /> All matters
                </CommandItem>
                <CommandItem value="new case create matter" onSelect={() => go("/?new=1")}>
                  <Plus /> New case
                </CommandItem>
                <CommandItem value="new case by voice speak dictate" onSelect={() => go("/?new=voice")}>
                  <Mic /> New case by voice
                </CommandItem>
                <CommandItem value="tasks my tasks due overdue" onSelect={() => go("/tasks")}>
                  <ListChecks /> My tasks
                </CommandItem>
                <CommandItem value="court formats templates affidavit format" onSelect={() => go("/templates")}>
                  <FileText /> Court formats
                </CommandItem>
                <CommandItem value="audit trail activity log history" onSelect={() => go("/audit")}>
                  <ScrollText /> Audit trail
                </CommandItem>
              </CommandGroup>

              {!trimmed && (
                <CommandGroup heading="Try saying">
                  {EXAMPLES.map((ex) => (
                    <CommandItem
                      key={ex}
                      value={`example ${ex}`}
                      onSelect={() => {
                        setQuery(ex);
                        void runCommand(ex);
                      }}
                    >
                      <Mic />
                      <span className="truncate text-fg-muted">{ex}</span>
                    </CommandItem>
                  ))}
                </CommandGroup>
              )}
            </CommandList>
            <div className="flex items-center justify-between gap-3 border-t border-border bg-surface-muted/70 px-4 py-2 text-2xs text-fg-subtle">
              <span className="flex items-center gap-3">
                <span className="flex items-center gap-1">
                  <Kbd>↑</Kbd>
                  <Kbd>↓</Kbd> to move
                </span>
                <span className="flex items-center gap-1">
                  <Kbd>↵</Kbd> to open
                </span>
                <span className="hidden items-center gap-1 sm:flex">
                  <Kbd>⌘</Kbd>
                  <Kbd>↵</Kbd> to run as a command
                </span>
              </span>
              <span>Speak in any Indian language</span>
            </div>
          </Command>
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}
