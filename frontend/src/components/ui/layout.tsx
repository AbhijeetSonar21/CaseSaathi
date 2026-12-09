import * as React from "react";
import Link from "next/link";
import { ChevronRight } from "lucide-react";
import { cn } from "@/lib/utils";

/** Page title block: breadcrumbs, title, description, meta row, actions. */
export function PageHeader({
  eyebrow,
  title,
  description,
  breadcrumbs,
  actions,
  meta,
  className,
}: {
  /** Small line above the title (a date, a category). */
  eyebrow?: React.ReactNode;
  title: React.ReactNode;
  description?: React.ReactNode;
  breadcrumbs?: { label: React.ReactNode; href?: string }[];
  actions?: React.ReactNode;
  meta?: React.ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("flex flex-col gap-3", className)}>
      {breadcrumbs && breadcrumbs.length > 0 && (
        <nav aria-label="Breadcrumb" className="flex items-center gap-1 text-sm text-fg-subtle">
          {breadcrumbs.map((b, i) => (
            <React.Fragment key={i}>
              {i > 0 && <ChevronRight className="size-3.5 text-fg-faint" aria-hidden />}
              {b.href ? (
                <Link href={b.href} className="rounded px-0.5 transition-colors hover:text-fg">
                  {b.label}
                </Link>
              ) : (
                <span className="truncate text-fg-muted">{b.label}</span>
              )}
            </React.Fragment>
          ))}
        </nav>
      )}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          {eyebrow && <p className="mb-1 text-xs font-medium text-fg-subtle">{eyebrow}</p>}
          <h1 className="text-[22px] font-semibold leading-8 tracking-tight text-fg">{title}</h1>
          {description && <div className="mt-1 max-w-3xl text-sm text-fg-subtle">{description}</div>}
          {meta && <div className="mt-2.5 flex flex-wrap items-center gap-x-4 gap-y-2 text-sm text-fg-muted">{meta}</div>}
        </div>
        {actions && <div className="flex max-w-full flex-wrap items-center gap-2">{actions}</div>}
      </div>
    </div>
  );
}

/** Section title inside a page or panel. */
export function SectionHeader({
  title,
  description,
  actions,
  className,
  as: Tag = "h2",
}: {
  title: React.ReactNode;
  description?: React.ReactNode;
  actions?: React.ReactNode;
  className?: string;
  as?: "h2" | "h3" | "h4";
}) {
  return (
    <div className={cn("flex flex-wrap items-end justify-between gap-3", className)}>
      <div className="min-w-0">
        <Tag className="text-md font-semibold text-fg">{title}</Tag>
        {description && <p className="mt-0.5 text-sm text-fg-subtle">{description}</p>}
      </div>
      {actions && <div className="flex shrink-0 flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

/** Label/value pair for detail panels. */
export function DetailItem({
  label,
  children,
  className,
  icon,
}: {
  label: React.ReactNode;
  children: React.ReactNode;
  className?: string;
  icon?: React.ReactNode;
}) {
  return (
    <div className={cn("min-w-0", className)}>
      <dt className="flex items-center gap-1.5 text-xs text-fg-subtle [&_svg]:size-3.5">
        {icon}
        {label}
      </dt>
      <dd className="mt-0.5 truncate text-sm font-medium text-fg">{children}</dd>
    </div>
  );
}

/** Toolbar row above tables/lists: search, filters, actions. */
export function Toolbar({ className, children }: { className?: string; children: React.ReactNode }) {
  return <div className={cn("flex flex-wrap items-center gap-2", className)}>{children}</div>;
}
