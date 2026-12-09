"use client";

import * as React from "react";
import { XCircle } from "lucide-react";
import { Button, Dialog, DialogBody, DialogContent, DialogFooter, DialogHeader, Field, Textarea } from "@/components/ui";
import { DictateButton } from "@/components/voice";
import type { FactRow } from "./types";

/** Asks for an optional reason before a fact is rejected. The reason is kept in the fact's history. */
export function RejectDialog({
  fact,
  onOpenChange,
  onConfirm,
}: {
  fact: FactRow | null;
  onOpenChange: (open: boolean) => void;
  onConfirm: (fact: FactRow, reason: string, spoken: boolean) => Promise<void>;
}) {
  const [reason, setReason] = React.useState("");
  const [spoken, setSpoken] = React.useState(false);
  const [busy, setBusy] = React.useState(false);

  React.useEffect(() => {
    if (fact) {
      setReason("");
      setSpoken(false);
      setBusy(false);
    }
  }, [fact]);

  const submit = async () => {
    if (!fact) return;
    setBusy(true);
    try {
      await onConfirm(fact, reason.trim(), spoken);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open={!!fact} onOpenChange={(o) => !busy && onOpenChange(o)}>
      <DialogContent size="md">
        <DialogHeader
          icon={<XCircle className="text-danger" />}
          title="Reject this fact?"
          description="It will stay out of the timeline and client updates. You can reopen it later, and the history keeps a record."
        />
        <DialogBody className="space-y-4">
          {fact && (
            <blockquote className="rounded-lg border-l-2 border-border-strong bg-surface-muted px-3.5 py-2.5 text-sm leading-relaxed text-fg-muted">
              {fact.statement}
            </blockquote>
          )}
          <Field label="Why is it being rejected?" htmlFor="reject-reason" optional hint="For example: client corrected this, or it was misheard.">
            <div className="space-y-2">
              <Textarea
                id="reject-reason"
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                rows={3}
                maxLength={1000}
                placeholder="Add a short reason, or say it"
              />
              <DictateButton
                variant="label"
                size="xs"
                contextHint="note"
                output="english"
                label="Say the reason"
                onText={(t) => {
                  setReason((cur) => (cur.trim() ? `${cur.trim()} ${t}` : t));
                  setSpoken(true);
                }}
              />
            </div>
          </Field>
        </DialogBody>
        <DialogFooter>
          <Button variant="ghost" onClick={() => onOpenChange(false)} disabled={busy}>
            Cancel
          </Button>
          <Button variant="danger" onClick={() => void submit()} loading={busy}>
            Reject fact
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
