import * as React from "react";
import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";
import { Loader2 } from "lucide-react";
import { cn } from "@/lib/utils";

/**
 * Button hierarchy:
 *  - primary:   the one main action on a surface (royal blue, the 10%)
 *  - secondary: standard actions (bordered, neutral)
 *  - ghost:     low-emphasis actions, toolbar buttons
 *  - soft:      tinted secondary emphasis (e.g. "Dictate")
 *  - danger:    destructive confirmation only
 *  - danger-ghost: destructive menu/toolbar action
 *  - link:      inline text action
 */
export const buttonVariants = cva(
  [
    "relative inline-flex shrink-0 select-none items-center justify-center gap-2 whitespace-nowrap rounded-md font-medium",
    "transition-[background-color,border-color,color,box-shadow,opacity] duration-150 ease-standard",
    "disabled:pointer-events-none disabled:opacity-50",
    "[&_svg]:pointer-events-none [&_svg]:shrink-0",
  ].join(" "),
  {
    variants: {
      variant: {
        primary:
          "bg-primary text-primary-fg shadow-xs hover:bg-primary-hover active:bg-primary-active",
        secondary:
          "border border-border-strong/80 bg-surface text-fg shadow-xs hover:border-border-strong hover:bg-surface-muted active:bg-surface-sunken",
        ghost: "text-fg-muted hover:bg-surface-sunken hover:text-fg active:bg-border/60",
        soft: "bg-primary-soft text-primary hover:bg-primary/10 active:bg-primary/15",
        danger: "bg-danger text-white shadow-xs hover:bg-danger-hover",
        "danger-ghost": "text-danger hover:bg-danger-soft",
        "on-dark": "text-navy-800 bg-white/95 hover:bg-white",
        "ghost-on-dark": "text-slate-300 hover:bg-white/10 hover:text-white",
        link: "h-auto px-0 text-primary underline-offset-4 hover:underline",
      },
      size: {
        xs: "h-7 px-2 text-xs [&_svg]:size-3.5",
        sm: "h-8 px-3 text-sm [&_svg]:size-4",
        md: "h-9 px-3.5 text-base [&_svg]:size-4",
        lg: "h-10 px-4 text-base [&_svg]:size-[18px]",
        "icon-xs": "size-7 [&_svg]:size-3.5",
        "icon-sm": "size-8 [&_svg]:size-4",
        icon: "size-9 [&_svg]:size-[18px]",
      },
    },
    defaultVariants: { variant: "secondary", size: "md" },
  },
);

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {
  asChild?: boolean;
  loading?: boolean;
}

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, asChild = false, loading = false, disabled, children, ...props }, ref) => {
    const Comp = asChild ? Slot : "button";
    if (asChild) {
      return (
        <Comp ref={ref} className={cn(buttonVariants({ variant, size }), className)} {...props}>
          {children}
        </Comp>
      );
    }
    return (
      <button
        ref={ref}
        type={props.type ?? "button"}
        className={cn(buttonVariants({ variant, size }), className)}
        disabled={disabled || loading}
        aria-busy={loading || undefined}
        {...props}
      >
        {loading && <Loader2 className="animate-spin" aria-hidden />}
        {children}
      </button>
    );
  },
);
Button.displayName = "Button";
