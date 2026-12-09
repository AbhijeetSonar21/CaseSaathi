"use client";

import * as React from "react";
import { useSearchParams } from "next/navigation";
import { CheckCircle2, MessageSquareText, Sparkles } from "lucide-react";
import { apiFetch, errorMessage } from "@/lib/api";
import { invalidate, useApi } from "@/lib/data";
import { languageLabel, normalizeLanguage, useLanguages } from "@/lib/languages";
import { Button, Card, EmptyState, Field, Notice, Select, Skeleton, SkeletonText, toast } from "@/components/ui";
import { useCase } from "../CaseContext";
import { UpdateCard } from "../client-updates/UpdateCard";
import type { ClientUpdateRecord } from "../client-updates/model";

const GEN_STAGES: [number, string][] = [
  [0, "Reading the verified facts…"],
  [4, "Writing in plain language…"],
  [12, "Still writing. This can take a little longer…"],
];

function WritingCard({ language }: { language: string }) {
  const [s, setS] = React.useState(0);
  React.useEffect(() => {
    const t = window.setInterval(() => setS((x) => x + 1), 1000);
    return () => window.clearInterval(t);
  }, []);
  const label = [...GEN_STAGES].reverse().find(([from]) => s >= from)?.[1] ?? GEN_STAGES[0][1];
  return (
    <div role="status" aria-live="polite" className="rounded-xl border border-dashed border-border-strong bg-surface px-5 py-5">
      <p className="text-sm font-medium text-fg">Drafting the update in {languageLabel(language)}…</p>
      <p className="mt-0.5 text-xs text-fg-subtle">{label} It appears here when it&apos;s ready.</p>
      <div className="mt-4 space-y-2.5" aria-hidden>
        <Skeleton className="h-3.5 w-2/3" />
        <Skeleton className="h-3.5 w-full" />
        <Skeleton className="h-3.5 w-4/5" />
      </div>
    </div>
  );
}

export default function ClientUpdatesSection() {
  const { caseId, api, data: caseData, can, isClosed, isTrashed, setSection } = useCase();
  const languages = useLanguages();
  const params = useSearchParams();
  const wanted = params.get("update");
  const { data, error, isLoading, mutate } = useApi<ClientUpdateRecord[]>(api.clientUpdates);

  const verified = caseData?.stats?.verified_facts_count ?? 0;
  const defaultLanguage = normalizeLanguage(caseData?.client?.language || caseData?.language || "hi");
  const [language, setLanguage] = React.useState<string>("");
  const chosen = language || defaultLanguage;
  const [generating, setGenerating] = React.useState<string | null>(null);
  const [highlight, setHighlight] = React.useState<string | null>(null);

  const list = data ?? [];
  const pendingApproval = can.approve && list.some((u) => u.status === "draft");
  const readOnly = isTrashed || isClosed;

  const flash = (id: string) => {
    setHighlight(id);
    window.setTimeout(() => setHighlight(null), 2800);
    window.setTimeout(() => document.getElementById(`update-${id}`)?.scrollIntoView({ block: "center", behavior: "smooth" }), 200);
  };

  const generate = async () => {
    setGenerating(chosen);
    try {
      const created = await apiFetch<ClientUpdateRecord>(`/api/cases/${caseId}/client-updates/generate`, {
        method: "POST",
        body: JSON.stringify({ language: chosen }),
        timeoutMs: 120_000,
      });
      toast.success("Draft ready", {
        description: can.approve ? "Read it through, then approve it." : "A senior advocate needs to approve it before it can be shared.",
      });
      // The server says when it had to write in another language than asked, or when a number or name needs a second look.
      if (created?.note) toast.message("A note about this draft", { description: created.note });
      if (created?.needs_review)
        toast.message("Read it through before approving", { description: "Check names, dates and amounts against the case." });
      invalidate(`/api/cases/${caseId}/client-updates`);
      await mutate();
      if (created?.id) flash(created.id);
    } catch (err) {
      toast.error("Couldn't draft the update", { description: errorMessage(err) });
    } finally {
      setGenerating(null);
    }
  };

  // Deep link: ?update=<id> scrolls to that update and marks it for a moment.
  const scrolled = React.useRef<string | null>(null);
  React.useEffect(() => {
    if (!wanted || !data || scrolled.current === wanted) return;
    const el = document.getElementById(`update-${wanted}`);
    if (!el) return;
    scrolled.current = wanted;
    el.scrollIntoView({ block: "center", behavior: "smooth" });
    setHighlight(wanted);
    const t = window.setTimeout(() => setHighlight(null), 2800);
    return () => window.clearTimeout(t);
  }, [wanted, data]);

  const generator = !readOnly && (
    <Card>
      <div className="flex flex-wrap items-end gap-x-4 gap-y-3 px-5 py-4">
        <div className="min-w-0 flex-1 basis-[260px]">
          <h3 className="text-sm font-semibold text-fg">Draft a new update</h3>
          <p className="mt-0.5 text-xs text-fg-subtle">
            {verified > 0
              ? `Written in plain language from the ${verified} fact${verified === 1 ? "" : "s"} an advocate has verified. Nothing else is used.`
              : "Client updates use only facts an advocate has verified. Verify at least one fact first."}
          </p>
        </div>
        <Field label="Language" htmlFor="update-language" className="w-[200px]">
          <Select
            id="update-language"
            value={chosen}
            onValueChange={setLanguage}
            options={languages.map((l) => ({ value: l.code, label: languageLabel(l.code) }))}
            disabled={!!generating}
          />
        </Field>
        {verified > 0 ? (
          <Button variant={pendingApproval ? "secondary" : "primary"} onClick={() => void generate()} loading={!!generating}>
            <Sparkles />
            Draft update
          </Button>
        ) : (
          <Button variant="secondary" onClick={() => setSection("facts")}>
            <CheckCircle2 />
            Go to Facts
          </Button>
        )}
      </div>
    </Card>
  );

  return (
    <div className="space-y-5">
      {isTrashed && <Notice tone="neutral">This case is in the trash, so client updates can't be changed or shared.</Notice>}
      {isClosed && <Notice tone="neutral">This case is closed. Approved updates can still be copied and shared.</Notice>}

      {generator}

      {generating && <WritingCard language={generating} />}

      {isLoading && !data ? (
        <div className="space-y-4">
          <Skeleton className="h-40 w-full rounded-xl" />
          <SkeletonText lines={3} />
        </div>
      ) : error && !data ? (
        <Notice
          tone="danger"
          title="Couldn't load the client updates"
          action={
            <Button size="xs" variant="secondary" onClick={() => void mutate()}>
              Retry
            </Button>
          }
        >
          {error.message}
        </Notice>
      ) : list.length === 0 ? (
        !generating && (
          <EmptyState
            icon={<MessageSquareText />}
            title="No client updates yet"
            description={
              verified > 0
                ? "Draft one above, from verified facts in the client's language. A senior approves it before sharing."
                : "Verify facts first, then draft an update here."
            }
          />
        )
      ) : (
        <div className="space-y-5">
          {list.map((u) => (
            <UpdateCard
              key={u.id}
              update={u}
              highlighted={highlight === u.id}
              onChanged={() => mutate()}
              onCreated={(c) => {
                void mutate().then(() => flash(c.id));
              }}
            />
          ))}
        </div>
      )}
    </div>
  );
}
