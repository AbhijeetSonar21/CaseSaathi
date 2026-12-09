"use client";

import * as React from "react";
import { ArrowLeft, Gavel, Sparkles } from "lucide-react";
import { useAuth } from "@/context/AuthContext";
import { apiFetch, errorMessage } from "@/lib/api";
import type { HearingExtractionPreview } from "@/lib/types";
import { formatDate, pluralize } from "@/lib/utils";
import { useCase } from "@/components/case/CaseContext";
import {
  Button,
  Field,
  Input,
  Notice,
  Sheet,
  SheetBody,
  SheetContent,
  SheetFooter,
  SheetHeader,
  Textarea,
  toast,
  useConfirm,
} from "@/components/ui";
import { DictateButton } from "@/components/voice";
import { SmartEditor } from "@/components/editor";
import { AiLabel } from "@/components/common/AiLabel";
import { asIsoDate, todayIso } from "@/components/case/facts/common";
import { StringListEditor } from "./StringListEditor";
import { EXAMPLE_DICTATION } from "./hearingUtils";

interface ConfirmResult {
  status: string;
  hearing_id: string;
  next_hearing_date?: string | null;
  created_task_ids: string[];
  duplicate?: boolean;
}

/**
 * Post-hearing update: say or type what happened in court, check what was picked out
 * (orders, directions, next date, follow-ups), then confirm. Nothing is saved before that.
 */
export function PostHearingSheet({
  open,
  onOpenChange,
  defaultDate,
  onDone,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Date of the hearing being recorded (defaults to today). */
  defaultDate?: string | null;
  onDone?: () => void;
}) {
  const { caseId, refreshAll, setSection } = useCase();
  const { systemStatus } = useAuth();
  const confirm = useConfirm();

  const [step, setStep] = React.useState<"dictate" | "review">("dictate");
  const [dictation, setDictation] = React.useState("");
  const [usedVoice, setUsedVoice] = React.useState(false);
  const [hearingDate, setHearingDate] = React.useState(defaultDate || todayIso());
  const [nextDate, setNextDate] = React.useState("");
  const [unreadableDate, setUnreadableDate] = React.useState<string | null>(null);
  const [orders, setOrders] = React.useState("");
  const [directions, setDirections] = React.useState<string[]>([]);
  const [tasks, setTasks] = React.useState<string[]>([]);
  const [argumentsMade, setArgumentsMade] = React.useState<string[]>([]);
  const [extracting, setExtracting] = React.useState(false);
  const [confirming, setConfirming] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  React.useEffect(() => {
    if (!open) return;
    setStep("dictate");
    setDictation("");
    setUsedVoice(false);
    setHearingDate(defaultDate || todayIso());
    setNextDate("");
    setUnreadableDate(null);
    setOrders("");
    setDirections([]);
    setTasks([]);
    setArgumentsMade([]);
    setError(null);
  }, [open, defaultDate]);

  const requestClose = async () => {
    if (dictation.trim() && !(await confirm({ title: "Discard this update?", description: "Nothing has been saved to the case yet.", confirmLabel: "Discard", cancelLabel: "Keep editing" }))) return;
    onOpenChange(false);
  };

  const extract = async () => {
    if (!dictation.trim()) return;
    setExtracting(true);
    setError(null);
    try {
      const res = await apiFetch<HearingExtractionPreview>(`/api/cases/${caseId}/hearings/extract`, {
        method: "POST",
        body: JSON.stringify({ dictation_text: dictation.trim() }),
        timeoutMs: 90_000,
      });
      const iso = asIsoDate(res.next_hearing_date);
      setNextDate(iso ?? "");
      setUnreadableDate(res.next_hearing_date && !iso ? res.next_hearing_date : null);
      setOrders(res.orders_passed ?? "");
      setDirections(res.court_directions ?? []);
      setTasks(res.pending_tasks ?? []);
      setArgumentsMade(res.arguments_made ?? []);
      setStep("review");
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setExtracting(false);
    }
  };

  const nextError = nextDate && hearingDate && nextDate < hearingDate ? "The next date must be on or after the hearing date" : null;

  const confirmUpdate = async () => {
    if (nextError || !hearingDate) return;
    setConfirming(true);
    setError(null);
    const clean = (xs: string[]) => xs.map((x) => x.trim()).filter(Boolean);
    try {
      const res = await apiFetch<ConfirmResult>(`/api/cases/${caseId}/hearings/confirm`, {
        method: "POST",
        body: JSON.stringify({
          hearing_date: hearingDate,
          court_directions: clean(directions),
          next_hearing_date: nextDate || null,
          orders_passed: orders.trim() || null,
          arguments_made: clean(argumentsMade),
          pending_tasks: clean(tasks),
          notes: dictation.trim(),
          source: usedVoice ? "voice" : "manual",
        }),
        timeoutMs: 60_000,
      });
      if (res.duplicate) {
        toast.info("This update was already recorded", { description: "Nothing was added twice." });
      } else {
        const bits = [
          res.next_hearing_date ? `Next date ${formatDate(res.next_hearing_date)}` : "No next date set",
          res.created_task_ids.length ? `${pluralize(res.created_task_ids.length, "follow-up task")} added` : null,
        ].filter(Boolean);
        toast.success("Hearing recorded", {
          description: bits.join(" · "),
          action: res.created_task_ids.length ? { label: "View tasks", onClick: () => setSection("tasks") } : undefined,
        });
      }
      await refreshAll();
      onOpenChange(false);
      onDone?.();
    } catch (err) {
      setError(errorMessage(err));
      toast.error("Couldn't record the hearing", { description: errorMessage(err) });
    } finally {
      setConfirming(false);
    }
  };

  return (
    <Sheet open={open} onOpenChange={(o) => (o ? onOpenChange(true) : void requestClose())}>
      <SheetContent size="lg">
        <SheetHeader
          title="Record what happened in court"
          description={
            step === "dictate"
              ? "Say or type the proceedings. You check everything before it is saved."
              : "Check what was picked out. Nothing is saved until you confirm."
          }
          icon={<Gavel />}
          meta={step === "review" ? <AiLabel /> : undefined}
        />
        <SheetBody>
          {error && (
            <Notice tone="danger" className="mb-4" title={step === "dictate" ? "Couldn't read the update" : "Couldn't save the update"} onDismiss={() => setError(null)}>
              {error}
            </Notice>
          )}

          {step === "dictate" ? (
            <div className="space-y-5">
              <Field label="Date of the hearing" htmlFor="ph-date">
                <Input id="ph-date" type="date" value={hearingDate} onChange={(e) => setHearingDate(e.target.value)} className="max-w-[200px]" />
              </Field>
              <Field
                label="What happened"
                htmlFor="ph-text"
                hint="Orders passed, directions to either side, the next date, and anything you need to do before it."
              >
                <div className="rounded-md">
                  <Textarea
                    id="ph-text"
                    rows={9}
                    value={dictation}
                    onChange={(e) => setDictation(e.target.value)}
                    placeholder="For example: the court heard the injunction application, directed the defendant to file a reply in 10 days, and listed the matter on 22 January…"
                    className="min-h-[200px]"
                    onKeyDown={(e) => {
                      if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) void extract();
                    }}
                  />
                  <div className="mt-2 flex flex-wrap items-center gap-2">
                    <DictateButton
                      variant="label"
                      size="sm"
                      label="Dictate"
                      contextHint="hearing"
                      onText={(t) => {
                        setUsedVoice(true);
                        setDictation((cur) => (cur.trim() ? `${cur.trim()} ${t}` : t));
                      }}
                    />
                    {systemStatus?.demo_mode && (
                      <Button type="button" variant="ghost" size="sm" onClick={() => setDictation(EXAMPLE_DICTATION)}>
                        Use an example
                      </Button>
                    )}
                    <span className="text-xs text-fg-subtle">You can dictate in any language, more than once.</span>
                  </div>
                </div>
              </Field>
              {extracting && (
                <p className="flex items-center gap-2 text-sm text-fg-muted" role="status">
                  <Sparkles className="size-4 animate-pulse text-violet" /> Reading your update and picking out the orders, directions and dates…
                </p>
              )}
            </div>
          ) : (
            <div className="space-y-5">
              <div className="grid gap-4 sm:grid-cols-2">
                <Field label="Date of the hearing" htmlFor="ph-hdate" required>
                  <Input id="ph-hdate" type="date" value={hearingDate} onChange={(e) => setHearingDate(e.target.value)} />
                </Field>
                <Field label="Next date" htmlFor="ph-next" optional error={nextError}>
                  <Input id="ph-next" type="date" value={nextDate} min={hearingDate || undefined} onChange={(e) => setNextDate(e.target.value)} aria-invalid={!!nextError} />
                </Field>
              </div>
              {unreadableDate && (
                <Notice tone="warning" title="Please choose the next date">
                  The update mentions “{unreadableDate}”, which couldn&rsquo;t be turned into a date. Pick it above, or leave it empty.
                </Notice>
              )}
              <Field label="Orders passed" optional>
                <SmartEditor
                  value={orders}
                  onChange={setOrders}
                  caseId={caseId}
                  surface="note"
                  language="en"
                  minHeight={84}
                  placeholder="What the court ordered"
                  aria-label="Orders passed"
                />
              </Field>
              <Field label="Court directions" optional>
                <StringListEditor
                  ariaLabel="Direction"
                  items={directions}
                  onChange={setDirections}
                  addLabel="Add a direction"
                  emptyHint="No directions were picked out."
                />
              </Field>
              <Field label="Follow-up tasks" optional hint="High priority, due two days before the next date.">
                <StringListEditor
                  ariaLabel="Follow-up task"
                  items={tasks}
                  onChange={setTasks}
                  addLabel="Add a task"
                  emptyHint="No follow-up tasks were picked out."
                />
              </Field>
              <details className="rounded-lg border border-border bg-surface-muted/50 px-4 py-3">
                <summary className="cursor-pointer select-none text-sm font-medium text-fg">
                  Arguments made <span className="text-fg-subtle">({argumentsMade.length})</span>
                </summary>
                <div className="mt-3">
                  <StringListEditor
                    ariaLabel="Argument"
                    items={argumentsMade}
                    onChange={setArgumentsMade}
                    addLabel="Add an argument"
                    emptyHint="No arguments were picked out."
                  />
                </div>
              </details>
              <details className="rounded-lg border border-border bg-surface-muted/50 px-4 py-3">
                <summary className="cursor-pointer select-none text-sm font-medium text-fg">What you said</summary>
                <p className="mt-2 whitespace-pre-wrap text-sm leading-relaxed text-fg-muted">{dictation}</p>
              </details>
            </div>
          )}
        </SheetBody>
        <SheetFooter>
          {step === "review" && (
            <Button type="button" variant="ghost" className="mr-auto" onClick={() => setStep("dictate")} disabled={confirming}>
              <ArrowLeft /> Edit what I said
            </Button>
          )}
          <Button type="button" variant="ghost" onClick={() => void requestClose()} disabled={confirming}>
            Cancel
          </Button>
          {step === "dictate" ? (
            <Button type="button" variant="primary" onClick={() => void extract()} loading={extracting} disabled={!dictation.trim() || !hearingDate}>
              Pick out the details
            </Button>
          ) : (
            <Button type="button" variant="primary" onClick={() => void confirmUpdate()} loading={confirming} disabled={!!nextError || !hearingDate}>
              Confirm and update the case
            </Button>
          )}
        </SheetFooter>
      </SheetContent>
    </Sheet>
  );
}
