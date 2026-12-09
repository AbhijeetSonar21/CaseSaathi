"use client";

import * as React from "react";
import * as AlertDialogPrimitive from "@radix-ui/react-alert-dialog";
import { AlertTriangle, Info } from "lucide-react";
import { cn } from "@/lib/utils";
import { Button } from "./button";
import { Input } from "./input";

/**
 * Promise-based confirmation dialog.
 *
 *   const confirm = useConfirm();
 *   if (await confirm({ title: "Move to trash?", tone: "danger", confirmLabel: "Move to trash" })) { ... }
 *
 * For irreversible actions pass `typeToConfirm` (e.g. the case number).
 */
export interface ConfirmOptions {
  title: React.ReactNode;
  description?: React.ReactNode;
  confirmLabel?: string;
  cancelLabel?: string;
  tone?: "default" | "danger";
  typeToConfirm?: string;
}

type Resolver = (ok: boolean) => void;

const ConfirmContext = React.createContext<((o: ConfirmOptions) => Promise<boolean>) | null>(null);

export function ConfirmProvider({ children }: { children: React.ReactNode }) {
  const [opts, setOpts] = React.useState<ConfirmOptions | null>(null);
  const [typed, setTyped] = React.useState("");
  const resolver = React.useRef<Resolver | null>(null);

  const confirm = React.useCallback((o: ConfirmOptions) => {
    setTyped("");
    setOpts(o);
    return new Promise<boolean>((resolve) => {
      resolver.current = resolve;
    });
  }, []);

  const close = (ok: boolean) => {
    resolver.current?.(ok);
    resolver.current = null;
    setOpts(null);
  };

  const danger = opts?.tone === "danger";
  const blocked = !!opts?.typeToConfirm && typed.trim() !== opts.typeToConfirm;

  return (
    <ConfirmContext.Provider value={confirm}>
      {children}
      <AlertDialogPrimitive.Root open={!!opts} onOpenChange={(o) => !o && close(false)}>
        <AlertDialogPrimitive.Portal>
          <AlertDialogPrimitive.Overlay className="fixed inset-0 z-[60] bg-navy/40 backdrop-blur-[2px] data-[state=open]:animate-in data-[state=open]:fade-in-0" />
          <AlertDialogPrimitive.Content
            className={cn(
              "fixed left-1/2 top-1/2 z-[60] w-[calc(100vw-2rem)] max-w-[440px] -translate-x-1/2 -translate-y-1/2",
              "rounded-2xl border border-border/60 bg-surface shadow-xl outline-none",
              "data-[state=open]:animate-in data-[state=open]:fade-in-0 data-[state=open]:zoom-in-[0.97]",
            )}
          >
            <div className="flex gap-3.5 px-6 pb-5 pt-6">
              <span
                className={cn(
                  "flex size-9 shrink-0 items-center justify-center rounded-full",
                  danger ? "bg-danger-soft text-danger" : "bg-primary-soft text-primary",
                )}
              >
                {danger ? <AlertTriangle className="size-[18px]" /> : <Info className="size-[18px]" />}
              </span>
              <div className="min-w-0 flex-1">
                <AlertDialogPrimitive.Title className="text-lg font-semibold text-fg">{opts?.title}</AlertDialogPrimitive.Title>
                <AlertDialogPrimitive.Description asChild>
                  <div className="mt-1.5 text-sm leading-relaxed text-fg-muted">{opts?.description}</div>
                </AlertDialogPrimitive.Description>
                {opts?.typeToConfirm && (
                  <div className="mt-4 space-y-1.5">
                    <p className="text-xs text-fg-subtle">
                      Type <span className="font-mono font-semibold text-fg">{opts.typeToConfirm}</span> to confirm
                    </p>
                    <Input
                      autoFocus
                      value={typed}
                      onChange={(e) => setTyped(e.target.value)}
                      inputSize="sm"
                      aria-label="Confirmation text"
                    />
                  </div>
                )}
              </div>
            </div>
            <div className="flex justify-end gap-2 rounded-b-2xl border-t border-border/60 bg-surface-muted/70 px-6 py-3.5">
              <AlertDialogPrimitive.Cancel asChild>
                <Button variant="secondary" size="sm">
                  {opts?.cancelLabel ?? "Cancel"}
                </Button>
              </AlertDialogPrimitive.Cancel>
              <Button
                variant={danger ? "danger" : "primary"}
                size="sm"
                disabled={blocked}
                onClick={() => close(true)}
                autoFocus={!opts?.typeToConfirm}
              >
                {opts?.confirmLabel ?? "Confirm"}
              </Button>
            </div>
          </AlertDialogPrimitive.Content>
        </AlertDialogPrimitive.Portal>
      </AlertDialogPrimitive.Root>
    </ConfirmContext.Provider>
  );
}

export function useConfirm() {
  const ctx = React.useContext(ConfirmContext);
  if (!ctx) throw new Error("useConfirm must be used inside <ConfirmProvider>");
  return ctx;
}
