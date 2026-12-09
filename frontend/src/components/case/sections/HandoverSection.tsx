"use client";

import * as React from "react";
import { useSearchParams } from "next/navigation";
import { Plus, UserRoundCheck } from "lucide-react";
import { apiFetch, errorMessage } from "@/lib/api";
import { invalidate, useApi } from "@/lib/data";
import { cn, formatDate } from "@/lib/utils";
import { Badge, Button, EmptyState, Notice, Skeleton, SkeletonText, toast } from "@/components/ui";
import { useCase } from "../CaseContext";
import { SectionActions } from "../SectionActions";
import { HandoverDetail } from "../handover/HandoverDetail";
import { NewHandoverSheet, type NewHandoverInput } from "../handover/NewHandoverSheet";
import { STATUS_LABEL, STATUS_TONE, useMe, usePeople, type HandoverRecord } from "../handover/model";

/* -------------------------------------------------------------------------- */

const GEN_STAGES: [number, string][] = [
  [0, "Gathering the verified facts…"],
  [4, "Collecting the timeline, hearings and open tasks…"],
  [9, "Writing the briefing…"],
  [20, "Still writing. A long file takes a little longer…"],
];

function DraftingCard({ recipient }: { recipient?: string | null }) {
  const [s, setS] = React.useState(0);
  React.useEffect(() => {
    const t = window.setInterval(() => setS((x) => x + 1), 1000);
    return () => window.clearInterval(t);
  }, []);
  const label = [...GEN_STAGES].reverse().find(([from]) => s >= from)?.[1] ?? GEN_STAGES[0][1];
  return (
    <div role="status" aria-live="polite" className="rounded-xl border border-dashed border-border-strong bg-surface px-5 py-5">
      <p className="text-sm font-medium text-fg">Drafting the handover{recipient ? ` for ${recipient}` : ""}…</p>
      <p className="mt-0.5 text-xs text-fg-subtle">{label} You can keep working; it appears here when it&apos;s ready.</p>
      <div className="mt-4 space-y-2.5" aria-hidden>
        <Skeleton className="h-3.5 w-3/4" />
        <Skeleton className="h-3.5 w-full" />
        <Skeleton className="h-3.5 w-5/6" />
      </div>
    </div>
  );
}

function ListItem({ h, active, onSelect }: { h: HandoverRecord; active: boolean; onSelect: () => void }) {
  const people = usePeople();
  const to = (h.junior_id ? people.get(h.junior_id)?.name : null) ?? h.recipient_name ?? h.junior_name ?? "Team";
  return (
    <li>
      <button
        type="button"
        onClick={onSelect}
        aria-current={active ? "true" : undefined}
        className={cn(
          "w-full rounded-lg border px-3 py-2.5 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
          active ? "border-primary-border bg-primary-soft/60" : "border-border bg-surface hover:bg-surface-muted",
        )}
      >
        <span className="flex items-center justify-between gap-2">
          <span className="truncate text-sm font-medium text-fg">To {to}</span>
          <Badge size="sm" tone={STATUS_TONE[h.status]}>
            {STATUS_LABEL[h.status]}
          </Badge>
        </span>
        <span className="mt-0.5 block text-2xs text-fg-subtle">{formatDate(h.released_at || h.created_at)}</span>
      </button>
    </li>
  );
}

/* -------------------------------------------------------------------------- */

export default function HandoverSection() {
  const { caseId, api, isClosed, isTrashed } = useCase();
  const { isSenior, canWrite } = useMe();
  const params = useSearchParams();
  const wanted = params.get("handover");
  const { data, error, isLoading, mutate } = useApi<HandoverRecord[]>(api.handovers);

  const [selected, setSelected] = React.useState<string | null>(wanted);
  const [sheetOpen, setSheetOpen] = React.useState(false);
  const [generating, setGenerating] = React.useState<{ recipient?: string | null } | null>(null);
  const people = usePeople();

  // A senior advocate sees every handover; everyone else only those that have been released.
  const list = React.useMemo(() => (data ?? []).filter((h) => isSenior || h.status !== "draft"), [data, isSenior]);

  React.useEffect(() => {
    if (wanted) setSelected(wanted);
  }, [wanted]);

  const current = list.find((h) => h.id === selected) ?? list[0] ?? null;

  const generate = async (input: NewHandoverInput) => {
    setSheetOpen(false);
    setGenerating({ recipient: input.junior_id ? (people.get(input.junior_id)?.name ?? null) : null });
    try {
      const created = await apiFetch<HandoverRecord>(`/api/cases/${caseId}/handovers/generate`, {
        method: "POST",
        body: JSON.stringify(input),
        timeoutMs: 120_000,
      });
      toast.success("Handover drafted", { description: "Review it, then release it when you're ready." });
      invalidate(`/api/cases/${caseId}/handovers`);
      await mutate();
      if (created?.id) setSelected(created.id);
    } catch (err) {
      toast.error("Couldn't draft the handover", {
        description: errorMessage(err),
        action: { label: "Try again", onClick: () => setSheetOpen(true) },
      });
    } finally {
      setGenerating(null);
    }
  };

  const canCreate = canWrite && !isClosed && !isTrashed;

  return (
    <div className="space-y-5">
      {canCreate && (
        <SectionActions>
          <Button
            variant={list.length === 0 && !generating ? "primary" : "secondary"}
            onClick={() => setSheetOpen(true)}
            disabled={!!generating}
          >
            <Plus />
            New handover
          </Button>
        </SectionActions>
      )}
      {canCreate && <NewHandoverSheet open={sheetOpen} onOpenChange={setSheetOpen} onSubmit={(i) => void generate(i)} />}

      {(isClosed || isTrashed) && (
        <Notice tone="neutral">This case is {isTrashed ? "in the trash" : "closed"}, so handovers can be read but not changed.</Notice>
      )}

      {isLoading && !data ? (
        <div className="space-y-4">
          <Skeleton className="h-24 w-full rounded-xl" />
          <SkeletonText lines={6} />
        </div>
      ) : error && !data ? (
        <Notice
          tone="danger"
          title="Couldn't load the handovers"
          action={
            <Button size="xs" variant="secondary" onClick={() => void mutate()}>
              Retry
            </Button>
          }
        >
          {error.message}
        </Notice>
      ) : list.length === 0 && !generating ? (
        <EmptyState
          icon={<UserRoundCheck />}
          title={isSenior ? "No handover for this case yet" : "Nothing has been handed over to you on this case"}
          description={
            isSenior
              ? "Brief a junior with the verified record and your instructions, in any language."
              : "Released handovers appear here in your language."
          }
          action={
            canCreate ? (
              <Button variant="primary" onClick={() => setSheetOpen(true)}>
                <Plus />
                New handover
              </Button>
            ) : undefined
          }
        />
      ) : (
        <div className={cn("grid gap-6", list.length > 1 && "lg:grid-cols-[240px_minmax(0,1fr)]")}>
          {(list.length > 1 || generating) && (
            <aside aria-label="Handovers on this case" className="min-w-0">
              <h3 className="mb-2 text-2xs font-semibold uppercase tracking-wider text-fg-subtle">Handovers</h3>
              <ul className="space-y-2 lg:sticky lg:top-[120px]">
                {list.map((h) => (
                  <ListItem key={h.id} h={h} active={current?.id === h.id} onSelect={() => setSelected(h.id)} />
                ))}
              </ul>
            </aside>
          )}
          <div className="min-w-0 space-y-5">
            {generating && <DraftingCard recipient={generating.recipient} />}
            {current && <HandoverDetail key={current.id} handover={current} onChanged={() => mutate()} />}
          </div>
        </div>
      )}
    </div>
  );
}
