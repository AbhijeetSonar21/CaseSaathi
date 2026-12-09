"use client";

import * as React from "react";
import { Sparkles } from "lucide-react";
import { cn } from "@/lib/utils";
import { Tooltip } from "@/components/ui";

/**
 * The PRD's verification label, styled subtly. Use once per AI-produced block
 * (not on every line): "AI-assisted · Advocate to verify".
 */
export function AiLabel({ className, compact, tone = "muted" }: { className?: string; compact?: boolean; tone?: "muted" | "violet" }) {
  return (
    <Tooltip content="Prepared with CaseSaathi's assistance from the case record. Check it before relying on it or sharing it.">
      <span
        className={cn(
          "inline-flex items-center gap-1 text-2xs font-medium",
          tone === "violet" ? "text-violet" : "text-fg-subtle",
          className,
        )}
      >
        <Sparkles className="size-3" aria-hidden />
        {compact ? "AI-assisted" : "AI-assisted · Advocate to verify"}
      </span>
    </Tooltip>
  );
}

/** Plain-language support level for answers (never raw scores). */
export function SupportBadge({ level, className }: { level?: "high" | "medium" | "low" | string | null; className?: string }) {
  if (!level) return null;
  const map: Record<string, { label: string; cls: string; tip: string }> = {
    high: { label: "Well supported", cls: "bg-success-soft text-success border-success-border", tip: "Several passages in the record say this." },
    medium: { label: "Partly supported", cls: "bg-warning-soft text-warning border-warning-border", tip: "The record supports part of this. Check the sources." },
    low: { label: "Verify with client", cls: "bg-danger-soft text-danger border-danger-border", tip: "The record only hints at this. Confirm with the client." },
  };
  const m = map[String(level).toLowerCase()] ?? map.medium;
  return (
    <Tooltip content={m.tip}>
      <span className={cn("inline-flex h-5 items-center rounded-full border px-2 text-2xs font-medium", m.cls, className)}>{m.label}</span>
    </Tooltip>
  );
}
