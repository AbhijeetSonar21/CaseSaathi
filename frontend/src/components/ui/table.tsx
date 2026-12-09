import * as React from "react";
import { ArrowDown, ArrowUp, ChevronsUpDown } from "lucide-react";
import { cn } from "@/lib/utils";

/**
 * Data table primitives. Wrap in <TableContainer> for the bordered card look.
 * Rows are hoverable; pass onClick on <TableRow> for navigable rows.
 */
export function TableContainer({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cn("scroll-thin overflow-x-auto rounded-xl border border-border/70 bg-surface", className)}
      {...props}
    />
  );
}

export const Table = React.forwardRef<HTMLTableElement, React.TableHTMLAttributes<HTMLTableElement>>(
  ({ className, ...props }, ref) => (
    <table ref={ref} className={cn("w-full caption-bottom border-collapse text-sm", className)} {...props} />
  ),
);
Table.displayName = "Table";

export function TableHeader({ className, ...props }: React.HTMLAttributes<HTMLTableSectionElement>) {
  return <thead className={cn("bg-surface-muted/70 [&_tr]:border-b [&_tr]:border-border/60", className)} {...props} />;
}

export function TableBody({ className, ...props }: React.HTMLAttributes<HTMLTableSectionElement>) {
  return <tbody className={cn("[&_tr:last-child]:border-0", className)} {...props} />;
}

export const TableRow = React.forwardRef<HTMLTableRowElement, React.HTMLAttributes<HTMLTableRowElement> & { selected?: boolean }>(
  ({ className, selected, onClick, ...props }, ref) => (
    <tr
      ref={ref}
      onClick={onClick}
      data-state={selected ? "selected" : undefined}
      className={cn(
        "group border-b border-border/50 transition-colors",
        onClick && "cursor-pointer hover:bg-surface-muted/80",
        "data-[state=selected]:bg-primary-soft/50",
        className,
      )}
      {...props}
    />
  ),
);
TableRow.displayName = "TableRow";

export function TableHead({
  className,
  sortable,
  sortDirection,
  onSort,
  children,
  ...props
}: React.ThHTMLAttributes<HTMLTableCellElement> & {
  sortable?: boolean;
  sortDirection?: "asc" | "desc" | null;
  onSort?: () => void;
}) {
  const content = sortable ? (
    <button
      type="button"
      onClick={onSort}
      className="-mx-1 inline-flex items-center gap-1 rounded px-1 py-0.5 hover:text-fg"
    >
      {children}
      {sortDirection === "asc" ? (
        <ArrowUp className="size-3" />
      ) : sortDirection === "desc" ? (
        <ArrowDown className="size-3" />
      ) : (
        <ChevronsUpDown className="size-3 opacity-50" />
      )}
    </button>
  ) : (
    children
  );
  return (
    <th
      className={cn(
        "h-9 whitespace-nowrap px-4 text-left align-middle text-xs font-medium text-fg-subtle first:pl-5 last:pr-5",
        className,
      )}
      aria-sort={sortDirection === "asc" ? "ascending" : sortDirection === "desc" ? "descending" : undefined}
      {...props}
    >
      {content}
    </th>
  );
}

export function TableCell({ className, ...props }: React.TdHTMLAttributes<HTMLTableCellElement>) {
  return <td className={cn("px-4 py-3 align-middle text-fg first:pl-5 last:pr-5", className)} {...props} />;
}

/** Full-width row for empty/loading states inside a table. */
export function TableMessageRow({ colSpan, children }: { colSpan: number; children: React.ReactNode }) {
  return (
    <tr>
      <td colSpan={colSpan} className="px-5 py-10 text-center text-sm text-fg-subtle">
        {children}
      </td>
    </tr>
  );
}
