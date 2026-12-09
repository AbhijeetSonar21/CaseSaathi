import * as React from "react";
import { cn } from "@/lib/utils";

export const inputBase = [
  "w-full rounded-md border border-border-strong/80 bg-surface text-fg shadow-xs",
  "placeholder:text-fg-faint",
  "transition-[border-color,box-shadow] duration-150",
  "hover:border-border-strong",
  "focus:border-primary focus:outline-none focus:shadow-focus",
  "disabled:cursor-not-allowed disabled:bg-surface-sunken disabled:text-fg-subtle",
  "aria-[invalid=true]:border-danger aria-[invalid=true]:focus:shadow-[0_0_0_3px_rgb(var(--danger)/0.2)]",
].join(" ");

export interface InputProps extends React.InputHTMLAttributes<HTMLInputElement> {
  leading?: React.ReactNode;
  trailing?: React.ReactNode;
  inputSize?: "sm" | "md" | "lg";
}

export const Input = React.forwardRef<HTMLInputElement, InputProps>(
  ({ className, leading, trailing, inputSize = "md", type = "text", ...props }, ref) => {
    const height = inputSize === "sm" ? "h-8 text-sm" : inputSize === "lg" ? "h-10 text-md" : "h-9 text-base";
    if (!leading && !trailing) {
      return <input ref={ref} type={type} className={cn(inputBase, height, "px-3", className)} {...props} />;
    }
    return (
      <div className={cn("relative flex items-center", className)}>
        {leading && (
          <span className="pointer-events-none absolute left-3 flex items-center text-fg-subtle [&_svg]:size-4">
            {leading}
          </span>
        )}
        <input
          ref={ref}
          type={type}
          className={cn(inputBase, height, leading ? "pl-9" : "pl-3", trailing ? "pr-10" : "pr-3")}
          {...props}
        />
        {trailing && <span className="absolute right-1.5 flex items-center">{trailing}</span>}
      </div>
    );
  },
);
Input.displayName = "Input";

export interface TextareaProps extends React.TextareaHTMLAttributes<HTMLTextAreaElement> {
  autoResize?: boolean;
  maxRows?: number;
}

export const Textarea = React.forwardRef<HTMLTextAreaElement, TextareaProps>(
  ({ className, autoResize = false, maxRows = 16, onChange, ...props }, ref) => {
    const innerRef = React.useRef<HTMLTextAreaElement | null>(null);
    React.useImperativeHandle(ref, () => innerRef.current as HTMLTextAreaElement);

    const resize = React.useCallback(() => {
      const el = innerRef.current;
      if (!el || !autoResize) return;
      el.style.height = "auto";
      const lineHeight = parseFloat(getComputedStyle(el).lineHeight || "22");
      const max = lineHeight * maxRows + 20;
      el.style.height = `${Math.min(el.scrollHeight + 2, max)}px`;
      el.style.overflowY = el.scrollHeight > max ? "auto" : "hidden";
    }, [autoResize, maxRows]);

    React.useLayoutEffect(resize, [resize, props.value]);

    return (
      <textarea
        ref={innerRef}
        className={cn(inputBase, "scroll-thin min-h-[80px] px-3 py-2 text-base leading-relaxed", className)}
        onChange={(e) => {
          onChange?.(e);
          resize();
        }}
        {...props}
      />
    );
  },
);
Textarea.displayName = "Textarea";
