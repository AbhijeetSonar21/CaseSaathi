"use client";

import * as React from "react";
import { apiFetch, errorMessage } from "@/lib/api";
import type { VoiceCommandPreview } from "@/lib/types";
import { toast } from "@/components/ui";

interface ShellContextValue {
  paletteOpen: boolean;
  setPaletteOpen: (open: boolean) => void;
  /** Interpret a typed or spoken command and open the confirmation dialog. */
  runCommand: (text: string, opts?: { originalText?: string }) => Promise<boolean>;
  commandBusy: boolean;
  commandError: string | null;
  clearCommandError: () => void;
  preview: VoiceCommandPreview | null;
  closePreview: () => void;
}

const ShellContext = React.createContext<ShellContextValue | null>(null);

export function ShellProvider({ children }: { children: React.ReactNode }) {
  const [paletteOpen, setPaletteOpen] = React.useState(false);
  const [commandBusy, setCommandBusy] = React.useState(false);
  const [commandError, setCommandError] = React.useState<string | null>(null);
  const [preview, setPreview] = React.useState<VoiceCommandPreview | null>(null);

  const runCommand = React.useCallback(async (text: string, opts?: { originalText?: string }) => {
    const command = text.trim();
    if (!command) return false;
    setCommandBusy(true);
    setCommandError(null);
    try {
      const res = await apiFetch<VoiceCommandPreview>("/api/cases/voice-command", {
        method: "POST",
        body: JSON.stringify({ command_text: command }),
        timeoutMs: 45_000,
      });
      setPreview({ ...res, original_text: res.original_text || opts?.originalText || command });
      setPaletteOpen(false);
      return true;
    } catch (err) {
      const msg = errorMessage(err, "Couldn't understand that command. Please try again.");
      setCommandError(msg);
      toast.error("Command not run", { description: msg });
      return false;
    } finally {
      setCommandBusy(false);
    }
  }, []);

  const value = React.useMemo<ShellContextValue>(
    () => ({
      paletteOpen,
      setPaletteOpen,
      runCommand,
      commandBusy,
      commandError,
      clearCommandError: () => setCommandError(null),
      preview,
      closePreview: () => setPreview(null),
    }),
    [paletteOpen, runCommand, commandBusy, commandError, preview],
  );

  return <ShellContext.Provider value={value}>{children}</ShellContext.Provider>;
}

export function useShell() {
  const ctx = React.useContext(ShellContext);
  if (!ctx) throw new Error("useShell must be used inside AppShell");
  return ctx;
}

/** Same as useShell but returns null outside the shell (for components used on /login too). */
export function useOptionalShell() {
  return React.useContext(ShellContext);
}
