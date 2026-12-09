"use client";

import * as React from "react";
import { Gavel, Trash2 } from "lucide-react";
import { apiFetch, errorMessage } from "@/lib/api";
import { formatDate } from "@/lib/utils";
import { useCase } from "@/components/case/CaseContext";
import { Button, Field, Input, Select, Sheet, SheetBody, SheetContent, SheetFooter, SheetHeader, toast, useConfirm } from "@/components/ui";
import { DictateButton } from "@/components/voice";
import { SmartEditor } from "@/components/editor";
import { HistoryButton } from "@/components/history/VersionHistory";
import { todayIso, useEditSource } from "@/components/case/facts/common";
import type { HearingMutationResult, HearingRow } from "@/components/case/facts/types";
import { StringListEditor } from "./StringListEditor";
import { HEARING_STATUS_OPTIONS, splitNotes } from "./hearingUtils";

export interface HearingPrefill {
  hearing_date?: string;
  purpose?: string;
}

/** Add a hearing, or edit one. Paralegals can do both (they keep the court calendar). */
export function HearingSheet({
  hearing,
  prefill,
  open,
  onOpenChange,
  onSaved,
  onDelete,
  onRestored,
  canDelete,
}: {
  hearing: HearingRow | null;
  prefill?: HearingPrefill | null;
  open: boolean;
  onOpenChange: (o: boolean) => void;
  onSaved: (h: HearingMutationResult) => void;
  onDelete?: (h: HearingRow) => void;
  onRestored?: () => void;
  canDelete: boolean;
}) {
  const { caseId, data, can } = useCase();
  const confirm = useConfirm();
  const editing = !!hearing;

  const initial = React.useMemo(() => {
    const { purpose, rest } = splitNotes(hearing?.notes);
    return {
      date: hearing?.hearing_date ?? prefill?.hearing_date ?? "",
      status: hearing?.status ?? "scheduled",
      purpose: hearing ? purpose : prefill?.purpose ?? "",
      next: hearing?.next_hearing_date ?? "",
      orders: hearing?.orders_passed ?? "",
      directions: hearing?.court_directions ?? [],
      notes: hearing ? rest : "",
    };
  }, [hearing, prefill]);

  const [date, setDate] = React.useState(initial.date);
  const [status, setStatus] = React.useState<string>(initial.status);
  const [statusTouched, setStatusTouched] = React.useState(false);
  const [purpose, setPurpose] = React.useState(initial.purpose);
  const [next, setNext] = React.useState(initial.next);
  const [orders, setOrders] = React.useState(initial.orders);
  const [directions, setDirections] = React.useState<string[]>(initial.directions);
  const [notes, setNotes] = React.useState(initial.notes);
  const [spoken, setSpoken] = React.useState(false);
  const edit = useEditSource();
  const [saving, setSaving] = React.useState(false);
  const [touched, setTouched] = React.useState(false);

  React.useEffect(() => {
    if (!open) return;
    setDate(initial.date);
    setStatus(initial.status);
    setStatusTouched(false);
    setPurpose(initial.purpose);
    setNext(initial.next);
    setOrders(initial.orders);
    setDirections(initial.directions);
    setNotes(initial.notes);
    setSpoken(false);
    setTouched(false);
    edit.reset();
  }, [open, initial, edit]);

  // New hearings: the status follows the date until the user chooses one.
  React.useEffect(() => {
    if (editing || statusTouched || !date) return;
    setStatus(date >= todayIso() ? "scheduled" : "completed");
  }, [date, editing, statusTouched]);

  const cleanDirections = directions.map((d) => d.trim()).filter(Boolean);
  const dirty =
    date !== initial.date ||
    status !== initial.status ||
    purpose.trim() !== initial.purpose ||
    next !== initial.next ||
    orders.trim() !== initial.orders.trim() ||
    JSON.stringify(cleanDirections) !== JSON.stringify(initial.directions) ||
    notes.trim() !== initial.notes.trim();

  const dateError = touched && !date ? "Choose the hearing date" : null;
  const nextError = next && date && next < date ? "The next date must be on or after the hearing date" : null;
  const showOutcome = status !== "scheduled" || !!initial.orders || initial.directions.length > 0;

  const requestClose = async () => {
    if (dirty && !(await confirm({ title: "Discard your changes?", description: "What you entered for this hearing hasn't been saved.", confirmLabel: "Discard", cancelLabel: "Keep editing" }))) return;
    onOpenChange(false);
  };

  const save = async () => {
    setTouched(true);
    if (!date || nextError) return;
    const tracked = edit.get();
    const source = spoken ? "voice" : tracked.source;
    const body: Record<string, unknown> = { source };
    if (source === "selection_edit" && tracked.note) body.note = tracked.note;

    if (editing && hearing) {
      if (date !== hearing.hearing_date) body.hearing_date = date;
      if (status !== hearing.status) body.status = status;
      if (next !== (hearing.next_hearing_date ?? "")) body.next_hearing_date = next || null;
      if (orders.trim() !== (hearing.orders_passed ?? "").trim()) body.orders_passed = orders.trim() || null;
      if (JSON.stringify(cleanDirections) !== JSON.stringify(hearing.court_directions ?? [])) body.court_directions = cleanDirections;
      if (purpose.trim() !== initial.purpose || notes.trim() !== initial.notes.trim()) {
        // purpose and notes are stored together; send both so neither is lost
        body.purpose = purpose.trim();
        body.notes = notes.trim() || null;
      }
    } else {
      Object.assign(body, {
        hearing_date: date,
        status,
        purpose: purpose.trim() || undefined,
        next_hearing_date: next || null,
        orders_passed: orders.trim() || undefined,
        court_directions: cleanDirections,
        notes: notes.trim() || undefined,
      });
    }

    setSaving(true);
    try {
      const saved = await apiFetch<HearingMutationResult>(editing && hearing ? `/api/hearings/${hearing.id}` : `/api/cases/${caseId}/hearings`, {
        method: editing ? "PATCH" : "POST",
        body: JSON.stringify(body),
      });
      const caseDate = saved.case_next_hearing_date;
      toast.success(editing ? "Hearing updated" : "Hearing added", {
        description:
          caseDate && caseDate !== data?.next_hearing_date
            ? `The case's next date is now ${formatDate(caseDate)}`
            : formatDate(saved.hearing_date),
      });
      onSaved(saved);
      onOpenChange(false);
    } catch (err) {
      toast.error(editing ? "Couldn't update the hearing" : "Couldn't add the hearing", { description: errorMessage(err) });
    } finally {
      setSaving(false);
    }
  };

  return (
    <Sheet open={open} onOpenChange={(o) => (o ? onOpenChange(true) : void requestClose())}>
      <SheetContent size="md">
        <SheetHeader
          title={editing ? "Edit hearing" : "Add hearing"}
          description={editing ? "Correct the date, outcome or notes." : "Put a court date on the calendar, or log one that has already happened."}
          icon={<Gavel />}
          meta={
            editing && hearing ? (
              <HistoryButton
                caseId={caseId}
                entityType="hearing"
                entityId={hearing.id}
                title="Hearing history"
                subtitle={formatDate(hearing.hearing_date)}
                canRestore={can.lifecycle}
                onRestored={onRestored}
              />
            ) : undefined
          }
        />
        <SheetBody>
          <form
            className="space-y-5"
            onSubmit={(e) => {
              e.preventDefault();
              void save();
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
                e.preventDefault();
                void save();
              }
            }}
          >
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Hearing date" htmlFor="hearing-date" required error={dateError}>
                <Input id="hearing-date" type="date" value={date} onChange={(e) => setDate(e.target.value)} aria-invalid={!!dateError} />
              </Field>
              <Field label="Status" htmlFor="hearing-status">
                <Select
                  id="hearing-status"
                  value={status}
                  onValueChange={(v) => {
                    setStatus(v);
                    setStatusTouched(true);
                  }}
                  options={HEARING_STATUS_OPTIONS}
                />
              </Field>
            </div>

            <Field label="Purpose of the hearing" htmlFor="hearing-purpose" optional hint="For example: arguments on the injunction application">
              <Input
                id="hearing-purpose"
                value={purpose}
                onChange={(e) => setPurpose(e.target.value)}
                maxLength={140}
                trailing={
                  <DictateButton
                    size="xs"
                    contextHint="hearing"
                    output="english"
                    tooltip="Say the purpose"
                    onText={(t) => {
                      setPurpose(t);
                      setSpoken(true);
                    }}
                  />
                }
              />
            </Field>

            {showOutcome && (
              <>
                <Field label="Orders passed" optional>
                  <SmartEditor
                    value={orders}
                    onChange={setOrders}
                    caseId={caseId}
                    surface="note"
                    language="en"
                    minHeight={84}
                    placeholder="What the court ordered"
                    onEditSource={edit.track}
                    aria-label="Orders passed"
                  />
                </Field>
                <Field label="Court directions" optional>
                  <StringListEditor
                    ariaLabel="Direction"
                    items={directions}
                    onChange={setDirections}
                    addLabel="Add a direction"
                    placeholder="For example: file the survey sketch within 10 days"
                    emptyHint="No directions recorded."
                  />
                </Field>
              </>
            )}

            <Field label="Next date given by the court" htmlFor="hearing-next" optional error={nextError}>
              <Input id="hearing-next" type="date" value={next} min={date || undefined} onChange={(e) => setNext(e.target.value)} aria-invalid={!!nextError} />
            </Field>

            <Field label="Notes" optional>
              <SmartEditor
                value={notes}
                onChange={setNotes}
                caseId={caseId}
                surface="note"
                language="en"
                minHeight={84}
                placeholder="Anything to remember about this hearing"
                onEditSource={edit.track}
                aria-label="Hearing notes"
              />
            </Field>
          </form>
        </SheetBody>
        <SheetFooter>
          {editing && hearing && canDelete && onDelete && (
            <Button type="button" variant="danger-ghost" className="mr-auto" onClick={() => onDelete(hearing)}>
              <Trash2 /> Delete
            </Button>
          )}
          <Button type="button" variant="ghost" onClick={() => void requestClose()}>
            Cancel
          </Button>
          <Button type="button" variant="primary" onClick={() => void save()} loading={saving} disabled={editing ? !dirty : !date}>
            {editing ? "Save changes" : "Add hearing"}
          </Button>
        </SheetFooter>
      </SheetContent>
    </Sheet>
  );
}
