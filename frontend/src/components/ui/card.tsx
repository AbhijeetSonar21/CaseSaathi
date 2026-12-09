import * as React from "react";
import { cn } from "@/lib/utils";

export const Card = React.forwardRef<HTMLDivElement, React.HTMLAttributes<HTMLDivElement>>(
  ({ className, ...props }, ref) => (
    <div ref={ref} className={cn("rounded-xl border border-border bg-surface shadow-xs", className)} {...props} />
  ),
);
Card.displayName = "Card";

export function CardHeader({
  className,
  title,
  description,
  icon,
  actions,
  children,
}: {
  className?: string;
  title?: React.ReactNode;
  description?: React.ReactNode;
  icon?: React.ReactNode;
  actions?: React.ReactNode;
  children?: React.ReactNode;
}) {
  return (
    <div className={cn("flex items-start justify-between gap-4 border-b border-border px-5 py-4", className)}>
      <div className="flex min-w-0 items-start gap-3">
        {icon && (
          <span className="mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-lg border border-border bg-surface-muted text-fg-muted [&_svg]:size-4">
            {icon}
          </span>
        )}
        <div className="min-w-0">
          {title && <h3 className="truncate text-md font-semibold text-fg">{title}</h3>}
          {description && <p className="mt-0.5 text-sm text-fg-subtle">{description}</p>}
          {children}
        </div>
      </div>
      {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
    </div>
  );
}

export const CardContent = React.forwardRef<HTMLDivElement, React.HTMLAttributes<HTMLDivElement>>(
  ({ className, ...props }, ref) => <div ref={ref} className={cn("px-5 py-4", className)} {...props} />,
);
CardContent.displayName = "CardContent";

export function CardFooter({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cn(
        "flex items-center justify-end gap-2 rounded-b-xl border-t border-border bg-surface-muted/60 px-5 py-3",
        className,
      )}
      {...props}
    />
  );
}

/** Compact metric tile for overviews. */
export function StatTile({
  label,
  value,
  hint,
  icon,
  tone = "neutral",
  onClick,
  className,
}: {
  label: React.ReactNode;
  value: React.ReactNode;
  hint?: React.ReactNode;
  icon?: React.ReactNode;
  tone?: "neutral" | "primary" | "success" | "warning" | "danger";
  onClick?: () => void;
  className?: string;
}) {
  const toneIcon: Record<string, string> = {
    neutral: "bg-surface-sunken text-fg-muted",
    primary: "bg-primary-soft text-primary",
    success: "bg-success-soft text-success",
    warning: "bg-warning-soft text-warning",
    danger: "bg-danger-soft text-danger",
  };
  const Comp = onClick ? "button" : "div";
  return (
    <Comp
      onClick={onClick}
      className={cn(
        "flex w-full items-start gap-3 rounded-xl border border-border bg-surface p-4 text-left shadow-xs",
        onClick && "transition-colors hover:border-border-strong hover:bg-surface-muted/50",
        className,
      )}
    >
      {icon && (
        <span className={cn("flex size-9 shrink-0 items-center justify-center rounded-lg [&_svg]:size-[18px]", toneIcon[tone])}>
          {icon}
        </span>
      )}
      <span className="min-w-0">
        <span className="block text-sm text-fg-subtle">{label}</span>
        <span className="tnum mt-0.5 block text-xl font-semibold text-fg">{value}</span>
        {hint && <span className="mt-0.5 block truncate text-xs text-fg-subtle">{hint}</span>}
      </span>
    </Comp>
  );
}
