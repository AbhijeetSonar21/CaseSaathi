"use client";

import * as React from "react";
import * as AvatarPrimitive from "@radix-ui/react-avatar";
import * as ProgressPrimitive from "@radix-ui/react-progress";
import { AlertCircle, AlertTriangle, CheckCircle2, Info, Loader2, X } from "lucide-react";
import { cn, initials } from "@/lib/utils";

/* -------------------------------- Skeleton -------------------------------- */
export function Skeleton({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cn("relative overflow-hidden rounded-md bg-surface-sunken", className)}
      aria-hidden
      {...props}
    >
      <div className="absolute inset-0 -translate-x-full animate-shimmer bg-gradient-to-r from-transparent via-white/60 to-transparent" />
    </div>
  );
}

/** A few lines of skeleton text. */
export function SkeletonText({ lines = 3, className }: { lines?: number; className?: string }) {
  return (
    <div className={cn("space-y-2", className)}>
      {Array.from({ length: lines }).map((_, i) => (
        <Skeleton key={i} className={cn("h-3.5", i === lines - 1 ? "w-2/3" : "w-full")} />
      ))}
    </div>
  );
}

/* --------------------------------- Spinner -------------------------------- */
export function Spinner({ className, label }: { className?: string; label?: string }) {
  return (
    <span className="inline-flex items-center gap-2 text-sm text-fg-subtle" role="status">
      <Loader2 className={cn("size-4 animate-spin", className)} aria-hidden />
      {label ?? <span className="sr-only">Loading</span>}
    </span>
  );
}

/** Centered loading block for panels. */
export function LoadingBlock({ label = "Loading…", className }: { label?: string; className?: string }) {
  return (
    <div className={cn("flex min-h-[160px] items-center justify-center", className)}>
      <Spinner label={label} />
    </div>
  );
}

/* ------------------------------- Empty state ------------------------------ */
export function EmptyState({
  icon,
  title,
  description,
  action,
  secondaryAction,
  className,
  compact,
}: {
  icon?: React.ReactNode;
  title: React.ReactNode;
  description?: React.ReactNode;
  action?: React.ReactNode;
  secondaryAction?: React.ReactNode;
  className?: string;
  compact?: boolean;
}) {
  return (
    <div
      className={cn(
        "flex flex-col items-center justify-center text-center",
        compact ? "px-4 py-8" : "px-6 py-14",
        className,
      )}
    >
      {icon && (
        <span className="mb-3 flex size-11 items-center justify-center rounded-xl border border-border bg-surface-muted text-fg-subtle shadow-xs [&_svg]:size-5">
          {icon}
        </span>
      )}
      <h3 className="text-md font-semibold text-fg">{title}</h3>
      {description && <p className="mt-1 max-w-sm text-sm leading-relaxed text-fg-subtle">{description}</p>}
      {(action || secondaryAction) && (
        <div className="mt-5 flex flex-wrap items-center justify-center gap-2">
          {action}
          {secondaryAction}
        </div>
      )}
    </div>
  );
}

/* ------------------------------ Inline notice ----------------------------- */
const noticeStyles = {
  info: { box: "border-info-border bg-info-soft", icon: "text-info", Icon: Info },
  success: { box: "border-success-border bg-success-soft", icon: "text-success", Icon: CheckCircle2 },
  warning: { box: "border-warning-border bg-warning-soft", icon: "text-warning", Icon: AlertTriangle },
  danger: { box: "border-danger-border bg-danger-soft", icon: "text-danger", Icon: AlertCircle },
  neutral: { box: "border-border bg-surface-muted", icon: "text-fg-subtle", Icon: Info },
} as const;

export function Notice({
  tone = "info",
  title,
  children,
  action,
  onDismiss,
  icon,
  className,
}: {
  tone?: keyof typeof noticeStyles;
  title?: React.ReactNode;
  children?: React.ReactNode;
  action?: React.ReactNode;
  onDismiss?: () => void;
  icon?: React.ReactNode;
  className?: string;
}) {
  const s = noticeStyles[tone];
  const Icon = s.Icon;
  return (
    <div className={cn("flex items-start gap-3 rounded-lg border px-3.5 py-3", s.box, className)} role={tone === "danger" ? "alert" : "status"}>
      <span className={cn("mt-px shrink-0 [&_svg]:size-4", s.icon)}>{icon ?? <Icon />}</span>
      <div className="min-w-0 flex-1 text-sm">
        {title && <p className="font-medium text-fg">{title}</p>}
        {children && <div className={cn("text-fg-muted", title && "mt-0.5")}>{children}</div>}
      </div>
      {action && <div className="shrink-0">{action}</div>}
      {onDismiss && (
        <button
          onClick={onDismiss}
          className="-m-1 shrink-0 rounded p-1 text-fg-subtle hover:bg-black/5 hover:text-fg"
          aria-label="Dismiss"
        >
          <X className="size-3.5" />
        </button>
      )}
    </div>
  );
}

/* --------------------------------- Avatar --------------------------------- */
const avatarPalette = [
  "bg-blue-100 text-blue-800",
  "bg-emerald-100 text-emerald-800",
  "bg-amber-100 text-amber-800",
  "bg-violet-100 text-violet-800",
  "bg-rose-100 text-rose-800",
  "bg-cyan-100 text-cyan-800",
  "bg-slate-200 text-slate-800",
];

function hashIndex(s: string, n: number) {
  let h = 0;
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) >>> 0;
  return h % n;
}

export function Avatar({
  name,
  src,
  size = "md",
  className,
}: {
  name?: string | null;
  src?: string | null;
  size?: "xs" | "sm" | "md" | "lg";
  className?: string;
}) {
  const sizes = { xs: "size-5 text-[8px] tracking-tighter", sm: "size-6 text-2xs", md: "size-8 text-xs", lg: "size-10 text-sm" };
  return (
    <AvatarPrimitive.Root
      className={cn(
        "relative inline-flex shrink-0 items-center justify-center overflow-hidden rounded-full font-semibold",
        avatarPalette[hashIndex(name ?? "?", avatarPalette.length)],
        sizes[size],
        className,
      )}
      title={name ?? undefined}
    >
      {src && <AvatarPrimitive.Image src={src} alt={name ?? ""} className="size-full object-cover" />}
      <AvatarPrimitive.Fallback delayMs={src ? 300 : 0}>{initials(name)}</AvatarPrimitive.Fallback>
    </AvatarPrimitive.Root>
  );
}

export function AvatarStack({ names, max = 3, size = "sm" }: { names: string[]; max?: number; size?: "xs" | "sm" | "md" }) {
  const shown = names.slice(0, max);
  const rest = names.length - shown.length;
  return (
    <div className="flex -space-x-1">
      {shown.map((n) => (
        <Avatar key={n} name={n} size={size} className="ring-2 ring-surface" />
      ))}
      {rest > 0 && (
        <span className="inline-flex size-6 items-center justify-center rounded-full bg-surface-sunken text-2xs font-semibold text-fg-muted ring-2 ring-surface">
          +{rest}
        </span>
      )}
    </div>
  );
}

/* -------------------------------- Progress -------------------------------- */
export function Progress({ value, className, tone = "primary" }: { value: number; className?: string; tone?: "primary" | "success" | "warning" | "danger" }) {
  const tones = { primary: "bg-primary", success: "bg-success", warning: "bg-warning", danger: "bg-danger" };
  return (
    <ProgressPrimitive.Root className={cn("relative h-1.5 w-full overflow-hidden rounded-full bg-surface-sunken", className)} value={value}>
      <ProgressPrimitive.Indicator
        className={cn("h-full rounded-full transition-[width] duration-500 ease-standard", tones[tone])}
        style={{ width: `${Math.max(0, Math.min(100, value))}%` }}
      />
    </ProgressPrimitive.Root>
  );
}

/* ---------------------------------- Kbd ----------------------------------- */
export function Kbd({ children, className }: { children: React.ReactNode; className?: string }) {
  return (
    <kbd
      className={cn(
        "inline-flex h-5 min-w-5 items-center justify-center rounded border border-border-strong/80 bg-surface px-1 font-sans text-2xs font-medium text-fg-subtle shadow-[0_1px_0_rgb(var(--border-strong))]",
        className,
      )}
    >
      {children}
    </kbd>
  );
}

/* -------------------------------- Separator ------------------------------- */
export function Separator({ className, vertical }: { className?: string; vertical?: boolean }) {
  return <div role="separator" className={cn("shrink-0 bg-border", vertical ? "h-full w-px" : "h-px w-full", className)} />;
}
