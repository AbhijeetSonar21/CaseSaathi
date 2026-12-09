"use client";

import * as React from "react";
import { apiFetch, errorMessage } from "@/lib/api";
import { invalidate } from "@/lib/data";
import { forgetRecentCase } from "@/lib/recent";
import { invalidateCaseIndex } from "@/components/shell/CommandPalette";
import { toast, useConfirm } from "@/components/ui";

export type LifecycleAction = "close" | "reopen" | "trash" | "restore" | "permanent";

interface CaseRef {
  id: string;
  case_number: string;
  title: string;
}

const REVERSE: Partial<Record<LifecycleAction, LifecycleAction>> = {
  close: "reopen",
  reopen: "close",
  trash: "restore",
};

const DONE: Record<LifecycleAction, string> = {
  close: "Case closed",
  reopen: "Case reopened",
  trash: "Moved to trash",
  restore: "Case restored",
  permanent: "Case deleted permanently",
};

const FAILED: Record<LifecycleAction, string> = {
  close: "Couldn't close the case",
  reopen: "Couldn't reopen the case",
  trash: "Couldn't move the case to trash",
  restore: "Couldn't restore the case",
  permanent: "Couldn't delete the case",
};

async function call(action: LifecycleAction, id: string) {
  if (action === "permanent") return apiFetch(`/api/cases/${id}/permanent`, { method: "DELETE" });
  return apiFetch(`/api/cases/${id}/${action}`, { method: "POST" });
}

function refreshLists() {
  invalidateCaseIndex();
  return invalidate("/api/cases", "/api/tasks");
}

/**
 * Close / reopen / trash / restore / delete a case from a list.
 * Reversible actions run straight away and offer Undo in the toast; permanent deletion asks for the case number.
 */
export function useCaseLifecycle() {
  const confirm = useConfirm();
  const [busyId, setBusyId] = React.useState<string | null>(null);

  const run = React.useCallback(
    async (action: LifecycleAction, c: CaseRef): Promise<boolean> => {
      if (action === "permanent") {
        const ok = await confirm({
          title: "Delete this case permanently?",
          description: (
            <>
              <p>
                <span className="font-medium text-fg">{c.case_number}</span> · {c.title}
              </p>
              <p className="mt-2">
                This erases its consultations, recordings, transcripts, facts, case briefs, hearings, documents, tasks, handovers and client updates. The audit trail keeps a note that the case was deleted. This can&apos;t be undone.
              </p>
            </>
          ),
          confirmLabel: "Delete permanently",
          tone: "danger",
          typeToConfirm: c.case_number,
        });
        if (!ok) return false;
      }

      setBusyId(c.id);
      try {
        await call(action, c.id);
        await refreshLists();
        if (action === "trash" || action === "permanent") forgetRecentCase(c.id);

        const reverse = REVERSE[action];
        toast.success(DONE[action], {
          description: `${c.case_number} · ${c.title}`,
          action: reverse
            ? {
                label: "Undo",
                onClick: () => {
                  call(reverse, c.id)
                    .then(refreshLists)
                    .then(() => toast.success(DONE[reverse]))
                    .catch((err) => toast.error("Couldn't undo", { description: errorMessage(err) }));
                },
              }
            : undefined,
        });
        return true;
      } catch (err) {
        toast.error(FAILED[action], { description: errorMessage(err) });
        return false;
      } finally {
        setBusyId(null);
      }
    },
    [confirm],
  );

  return { run, busyId };
}
