"use client";

import * as React from "react";
import { Button, Checkbox, Dialog, DialogBody, DialogContent, DialogFooter, DialogHeader } from "@/components/ui";
import { blockLabel } from "@/components/documents/ir-utils";
import type { DocFinding, DocIR } from "@/components/documents/draft-types";

export type FinalizeIssue =
  | { kind: "blocking"; message: string; findings: DocFinding[] }
  | { kind: "review"; message: string; findings: DocFinding[] };

/**
 * Finalising is blocked by blanks left in the document, and asks the advocate to confirm anything flagged for a look.
 */
export function FinalizeDialog({
  issue,
  ir,
  disclaimer,
  busy,
  onClose,
  onGo,
  onConfirm,
}: {
  issue: FinalizeIssue | null;
  ir: DocIR;
  disclaimer?: string;
  busy: boolean;
  onClose: () => void;
  onGo: (f: DocFinding) => void;
  onConfirm: (acknowledged: string[]) => void;
}) {
  const [ticked, setTicked] = React.useState<Set<string>>(new Set());
  React.useEffect(() => setTicked(new Set()), [issue]);
  const blockingOnly = issue?.kind === "blocking" ? issue.findings.filter((f) => f.severity === "blocking") : [];
  const list = issue?.kind === "blocking" ? blockingOnly : issue?.findings ?? [];
  const allTicked = issue?.kind === "review" && list.length > 0 && list.every((f) => ticked.has(f.id));

  return (
    <Dialog open={!!issue} onOpenChange={(o) => !o && !busy && onClose()}>
      <DialogContent className="max-w-lg">
        <DialogHeader
          title={issue?.kind === "blocking" ? "A few things to fill in first" : "Please confirm you have checked these"}
          description={issue?.message}
        />
        <DialogBody className="max-h-[50vh] space-y-1 overflow-y-auto">
          {list.map((f) => (
            <div key={f.id} className="flex items-start gap-2.5 rounded-lg px-2 py-1.5 hover:bg-surface-sunken">
              {issue?.kind === "review" && (
                <Checkbox
                  checked={ticked.has(f.id)}
                  onCheckedChange={(v) =>
                    setTicked((s) => {
                      const n = new Set(s);
                      if (v) n.add(f.id);
                      else n.delete(f.id);
                      return n;
                    })
                  }
                  className="mt-1"
                  aria-label={`I have checked: ${f.message}`}
                />
              )}
              <div className="min-w-0 flex-1 text-sm">
                <p className="text-fg">{f.message}</p>
                <p className="text-2xs text-fg-subtle">
                  {blockLabel(ir, f.container_id || f.block_id)}
                  {f.text ? ` · “${f.text.length > 60 ? f.text.slice(0, 60) + "…" : f.text}”` : ""}
                </p>
              </div>
              <button type="button" onClick={() => onGo(f)} className="shrink-0 text-xs font-medium text-primary hover:underline">
                Go to it
              </button>
            </div>
          ))}
        </DialogBody>
        {issue?.kind === "review" && disclaimer ? <p className="border-t border-border px-6 py-3 text-xs text-fg-subtle">{disclaimer}</p> : null}
        <DialogFooter>
          {issue?.kind === "review" ? (
            <>
              <Button variant="ghost" onClick={onClose} disabled={busy}>
                Go back and check
              </Button>
              <Button variant="primary" onClick={() => onConfirm(list.map((f) => f.id))} disabled={!allTicked} loading={busy}>
                Finalise
              </Button>
            </>
          ) : (
            <Button variant="secondary" onClick={onClose}>
              Back to the draft
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
