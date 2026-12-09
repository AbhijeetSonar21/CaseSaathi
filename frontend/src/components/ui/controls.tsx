"use client";

import * as React from "react";
import * as TabsPrimitive from "@radix-ui/react-tabs";
import * as SwitchPrimitive from "@radix-ui/react-switch";
import * as CheckboxPrimitive from "@radix-ui/react-checkbox";
import * as RadioGroupPrimitive from "@radix-ui/react-radio-group";
import * as SelectPrimitive from "@radix-ui/react-select";
import * as ToggleGroupPrimitive from "@radix-ui/react-toggle-group";
import { Check, ChevronDown, Minus } from "lucide-react";
import { cn } from "@/lib/utils";

/* ----------------------------------- Tabs ----------------------------------- */
/** Underline tabs: page-level navigation inside a workspace. */
export const Tabs = TabsPrimitive.Root;

export const TabsList = React.forwardRef<
  React.ElementRef<typeof TabsPrimitive.List>,
  React.ComponentPropsWithoutRef<typeof TabsPrimitive.List>
>(({ className, ...props }, ref) => (
  <TabsPrimitive.List
    ref={ref}
    className={cn("scroll-thin flex items-center gap-1 overflow-x-auto border-b border-border", className)}
    {...props}
  />
));
TabsList.displayName = "TabsList";

export const TabsTrigger = React.forwardRef<
  React.ElementRef<typeof TabsPrimitive.Trigger>,
  React.ComponentPropsWithoutRef<typeof TabsPrimitive.Trigger> & { count?: number | string; icon?: React.ReactNode }
>(({ className, children, count, icon, ...props }, ref) => (
  <TabsPrimitive.Trigger
    ref={ref}
    className={cn(
      "group relative -mb-px inline-flex h-10 shrink-0 items-center gap-2 whitespace-nowrap border-b-2 border-transparent px-2.5 text-sm font-medium text-fg-subtle transition-colors",
      "hover:text-fg data-[state=active]:border-primary data-[state=active]:text-fg",
      "[&_svg]:size-4 [&_svg]:text-fg-faint data-[state=active]:[&_svg]:text-primary",
      className,
    )}
    {...props}
  >
    {icon}
    {children}
    {count !== undefined && count !== null && count !== 0 && (
      <span className="tnum rounded-full bg-surface-sunken px-1.5 py-px text-2xs font-semibold text-fg-subtle group-data-[state=active]:bg-primary-soft group-data-[state=active]:text-primary">
        {count}
      </span>
    )}
  </TabsPrimitive.Trigger>
));
TabsTrigger.displayName = "TabsTrigger";

export const TabsContent = React.forwardRef<
  React.ElementRef<typeof TabsPrimitive.Content>,
  React.ComponentPropsWithoutRef<typeof TabsPrimitive.Content>
>(({ className, ...props }, ref) => (
  <TabsPrimitive.Content ref={ref} className={cn("outline-none", className)} {...props} />
));
TabsContent.displayName = "TabsContent";

/* ---------------------------- Segmented control ----------------------------- */
/** Compact single-choice toggle (filters, view modes). */
export function Segmented<T extends string>({
  value,
  onValueChange,
  options,
  size = "sm",
  className,
  "aria-label": ariaLabel,
}: {
  value: T;
  onValueChange: (v: T) => void;
  options: { value: T; label: React.ReactNode; icon?: React.ReactNode; count?: number; disabled?: boolean }[];
  size?: "xs" | "sm";
  className?: string;
  "aria-label"?: string;
}) {
  return (
    <ToggleGroupPrimitive.Root
      type="single"
      value={value}
      onValueChange={(v) => v && onValueChange(v as T)}
      aria-label={ariaLabel}
      className={cn("inline-flex items-center gap-0.5 rounded-lg border border-border bg-surface-sunken p-0.5", className)}
    >
      {options.map((o) => (
        <ToggleGroupPrimitive.Item
          key={o.value}
          value={o.value}
          disabled={o.disabled}
          className={cn(
            "inline-flex items-center gap-1.5 whitespace-nowrap rounded-md px-2.5 font-medium text-fg-subtle transition-all",
            size === "xs" ? "h-6 text-xs" : "h-7 text-sm",
            "hover:text-fg data-[state=on]:bg-surface data-[state=on]:text-fg data-[state=on]:shadow-sm",
            "disabled:pointer-events-none disabled:opacity-50 [&_svg]:size-3.5",
          )}
        >
          {o.icon}
          {o.label}
          {o.count !== undefined && <span className="tnum text-2xs text-fg-faint">{o.count}</span>}
        </ToggleGroupPrimitive.Item>
      ))}
    </ToggleGroupPrimitive.Root>
  );
}

/* ---------------------------------- Switch ---------------------------------- */
export const Switch = React.forwardRef<
  React.ElementRef<typeof SwitchPrimitive.Root>,
  React.ComponentPropsWithoutRef<typeof SwitchPrimitive.Root> & { size?: "sm" | "md" }
>(({ className, size = "md", ...props }, ref) => (
  <SwitchPrimitive.Root
    ref={ref}
    className={cn(
      "peer inline-flex shrink-0 cursor-pointer items-center rounded-full border-2 border-transparent transition-colors",
      "bg-border-strong data-[state=checked]:bg-primary disabled:cursor-not-allowed disabled:opacity-50",
      "focus-visible:shadow-focus",
      size === "sm" ? "h-4 w-7" : "h-5 w-9",
      className,
    )}
    {...props}
  >
    <SwitchPrimitive.Thumb
      className={cn(
        "pointer-events-none block rounded-full bg-white shadow-sm ring-0 transition-transform",
        size === "sm" ? "size-3 data-[state=checked]:translate-x-3" : "size-4 data-[state=checked]:translate-x-4",
      )}
    />
  </SwitchPrimitive.Root>
));
Switch.displayName = "Switch";

/** Switch with label and description, laid out as a settings row. */
export function SwitchRow({
  label,
  description,
  checked,
  onCheckedChange,
  disabled,
  className,
}: {
  label: React.ReactNode;
  description?: React.ReactNode;
  checked: boolean;
  onCheckedChange: (v: boolean) => void;
  disabled?: boolean;
  className?: string;
}) {
  const id = React.useId();
  return (
    <div className={cn("flex items-start justify-between gap-4", className)}>
      <label htmlFor={id} className="min-w-0 cursor-pointer">
        <span className="block text-sm font-medium text-fg">{label}</span>
        {description && <span className="mt-0.5 block text-xs text-fg-subtle">{description}</span>}
      </label>
      <Switch id={id} checked={checked} onCheckedChange={onCheckedChange} disabled={disabled} className="mt-0.5" />
    </div>
  );
}

/* --------------------------------- Checkbox --------------------------------- */
export const Checkbox = React.forwardRef<
  React.ElementRef<typeof CheckboxPrimitive.Root>,
  React.ComponentPropsWithoutRef<typeof CheckboxPrimitive.Root>
>(({ className, ...props }, ref) => (
  <CheckboxPrimitive.Root
    ref={ref}
    className={cn(
      "peer flex size-4 shrink-0 items-center justify-center rounded-[4px] border border-border-strong bg-surface shadow-xs transition-colors",
      "hover:border-fg-faint focus-visible:shadow-focus disabled:cursor-not-allowed disabled:opacity-50",
      "data-[state=checked]:border-primary data-[state=checked]:bg-primary data-[state=checked]:text-white",
      "data-[state=indeterminate]:border-primary data-[state=indeterminate]:bg-primary data-[state=indeterminate]:text-white",
      className,
    )}
    {...props}
  >
    <CheckboxPrimitive.Indicator>
      {props.checked === "indeterminate" ? <Minus className="size-3" strokeWidth={3} /> : <Check className="size-3" strokeWidth={3} />}
    </CheckboxPrimitive.Indicator>
  </CheckboxPrimitive.Root>
));
Checkbox.displayName = "Checkbox";

/* -------------------------------- Radio cards ------------------------------- */
/** Large selectable option cards (e.g. consultation mode). */
export function RadioCards<T extends string>({
  value,
  onValueChange,
  options,
  columns = 3,
  className,
}: {
  value: T;
  onValueChange: (v: T) => void;
  options: { value: T; title: React.ReactNode; description?: React.ReactNode; icon?: React.ReactNode; badge?: React.ReactNode; disabled?: boolean }[];
  columns?: 1 | 2 | 3;
  className?: string;
}) {
  return (
    <RadioGroupPrimitive.Root
      value={value}
      onValueChange={(v) => onValueChange(v as T)}
      className={cn(
        "grid gap-3",
        columns === 3 ? "sm:grid-cols-3" : columns === 2 ? "sm:grid-cols-2" : "grid-cols-1",
        className,
      )}
    >
      {options.map((o) => (
        <RadioGroupPrimitive.Item
          key={o.value}
          value={o.value}
          disabled={o.disabled}
          className={cn(
            "group relative flex flex-col items-start gap-1.5 rounded-xl border border-border bg-surface p-4 text-left shadow-xs transition-all",
            "hover:border-border-strong data-[state=checked]:border-primary data-[state=checked]:bg-primary-soft/40 data-[state=checked]:shadow-[0_0_0_1px_rgb(var(--primary))]",
            "disabled:cursor-not-allowed disabled:opacity-50",
          )}
        >
          <span className="flex w-full items-center justify-between gap-2">
            {o.icon && (
              <span className="flex size-8 items-center justify-center rounded-lg bg-surface-sunken text-fg-muted group-data-[state=checked]:bg-primary group-data-[state=checked]:text-white [&_svg]:size-4">
                {o.icon}
              </span>
            )}
            <span className="ml-auto flex size-4 items-center justify-center rounded-full border border-border-strong group-data-[state=checked]:border-primary">
              <RadioGroupPrimitive.Indicator className="size-2 rounded-full bg-primary" />
            </span>
          </span>
          <span className="flex items-center gap-2 text-sm font-semibold text-fg">
            {o.title}
            {o.badge}
          </span>
          {o.description && <span className="text-xs leading-relaxed text-fg-subtle">{o.description}</span>}
        </RadioGroupPrimitive.Item>
      ))}
    </RadioGroupPrimitive.Root>
  );
}

/* ---------------------------------- Select ---------------------------------- */
export interface SelectOption {
  value: string;
  label: React.ReactNode;
  description?: React.ReactNode;
  icon?: React.ReactNode;
  disabled?: boolean;
}

export function Select({
  value,
  onValueChange,
  options,
  placeholder = "Select…",
  size = "md",
  className,
  disabled,
  id,
  "aria-label": ariaLabel,
}: {
  value?: string;
  onValueChange: (v: string) => void;
  options: SelectOption[];
  placeholder?: string;
  size?: "sm" | "md";
  className?: string;
  disabled?: boolean;
  id?: string;
  "aria-label"?: string;
}) {
  return (
    <SelectPrimitive.Root value={value} onValueChange={onValueChange} disabled={disabled}>
      <SelectPrimitive.Trigger
        id={id}
        aria-label={ariaLabel}
        className={cn(
          "inline-flex w-full items-center justify-between gap-2 rounded-md border border-border-strong/80 bg-surface px-3 text-left text-fg shadow-xs transition-[border-color,box-shadow]",
          "hover:border-border-strong focus:border-primary focus:shadow-focus focus:outline-none data-[placeholder]:text-fg-faint",
          "disabled:cursor-not-allowed disabled:bg-surface-sunken disabled:opacity-70 [&>span]:truncate",
          size === "sm" ? "h-8 text-sm" : "h-9 text-base",
          className,
        )}
      >
        <SelectPrimitive.Value placeholder={placeholder} />
        <SelectPrimitive.Icon>
          <ChevronDown className="size-4 shrink-0 text-fg-subtle" />
        </SelectPrimitive.Icon>
      </SelectPrimitive.Trigger>
      <SelectPrimitive.Portal>
        <SelectPrimitive.Content
          position="popper"
          sideOffset={6}
          className={cn(
            "z-[70] max-h-[320px] min-w-[var(--radix-select-trigger-width)] overflow-hidden rounded-lg border border-border bg-surface shadow-md",
            "data-[state=open]:animate-in data-[state=open]:fade-in-0 data-[state=open]:zoom-in-95",
          )}
        >
          <SelectPrimitive.Viewport className="scroll-thin p-1">
            {options.map((o) => (
              <SelectPrimitive.Item
                key={o.value}
                value={o.value}
                disabled={o.disabled}
                className="relative flex cursor-default select-none items-start gap-2 rounded-md py-1.5 pl-8 pr-2 text-sm text-fg outline-none data-[disabled]:opacity-50 data-[highlighted]:bg-surface-sunken"
              >
                <span className="absolute left-2 top-2 flex size-4 items-center justify-center">
                  <SelectPrimitive.ItemIndicator>
                    <Check className="size-4 text-primary" />
                  </SelectPrimitive.ItemIndicator>
                </span>
                {o.icon && <span className="mt-0.5 text-fg-subtle [&_svg]:size-4">{o.icon}</span>}
                <span className="min-w-0">
                  <SelectPrimitive.ItemText>{o.label}</SelectPrimitive.ItemText>
                  {o.description && <span className="block text-xs text-fg-subtle">{o.description}</span>}
                </span>
              </SelectPrimitive.Item>
            ))}
          </SelectPrimitive.Viewport>
        </SelectPrimitive.Content>
      </SelectPrimitive.Portal>
    </SelectPrimitive.Root>
  );
}
