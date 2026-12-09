"use client";

import { Toaster as SonnerToaster, toast } from "sonner";

/**
 * App-wide toasts. Usage:
 *   toast.success("Hearing saved");
 *   toast.error("Couldn't save", { description: err.message });
 *   toast.promise(p, { loading: "Generating…", success: "Draft ready", error: "Couldn't generate" });
 */
export function Toaster() {
  return (
    <SonnerToaster
      position="bottom-center"
      closeButton
      gap={8}
      offset={20}
      toastOptions={{
        duration: 4000,
        classNames: {
          toast:
            "!rounded-xl !border !border-border !bg-surface !text-fg !shadow-lg !font-sans !text-sm !gap-2.5 !px-4 !py-3",
          title: "!font-medium !text-fg",
          description: "!text-fg-subtle !text-xs",
          actionButton: "!bg-primary !text-white !rounded-md !text-xs !font-medium",
          cancelButton: "!bg-surface-sunken !text-fg !rounded-md !text-xs",
          closeButton: "!bg-surface !border-border !text-fg-subtle hover:!text-fg",
          success: "[&_[data-icon]]:!text-success",
          error: "[&_[data-icon]]:!text-danger",
          warning: "[&_[data-icon]]:!text-warning",
          info: "[&_[data-icon]]:!text-info",
        },
      }}
    />
  );
}

export { toast };
