"use client";

import * as React from "react";
import { CheckCheck, FileSearch, Plus, Search, ShieldCheck, Trash2 } from "lucide-react";
import { apiFetch, errorMessage } from "@/lib/api";
import { invalidate, useApi } from "@/lib/data";
import { languageTag } from "@/lib/languages";
import { pluralize } from "@/lib/utils";
import { useCase } from "@/components/case/CaseContext";
import { SectionActions } from "@/components/case/SectionActions";
import { Button, Card, EmptyState, Input, Notice, Segmented, Select, Skeleton, Toolbar, toast, useConfirm } from "@/components/ui";
import { AiLabel } from "@/components/common/AiLabel";
import { ReadInSwitch, TranslatedNote, useEntityTranslation } from "@/components/translate/ReadIn";
import {
  ClosedNotice,
  FACT_CATEGORY_LABEL,
  FACT_CATEGORY_ORDER,
  useCanChange,
  useCaseQuery,
  useScrollHighlight,
} from "@/components/case/facts/common";
import { AddFactSheet, FACT_CATEGORY_OPTIONS } from "@/components/case/facts/AddFactSheet";
import { FactCard, type FactEditInput } from "@/components/case/facts/FactCard";
import { RejectDialog } from "@/components/case/facts/RejectDialog";
import { useConsultationIndex } from "@/components/case/facts/SourceChip";
import { bulkEligible, isNoise, type FactFilter } from "@/components/case/facts/factUtils";
import type { FactRow } from "@/components/case/facts/types";

const ALL = "all";

interface FactTranslation {
  facts?: { id: string; statement: string }[];
}

export default function FactsSection() {
  const { caseId, api, can, refresh, readIn, setReadIn } = useCase();
  const confirm = useConfirm();
  const canChange = useCanChange();
  const consultationIndex = useConsultationIndex();
  const { data: facts, error, isLoading, mutate } = useApi<FactRow[]>(api.facts);

  const [filter, setFilter] = React.useState<FactFilter | null>(null);
  const [category, setCategory] = React.useState<string>(ALL);
  const [consultation, setConsultation] = React.useState<string>(ALL);
  const [query, setQuery] = React.useState("");
  const [busyId, setBusyId] = React.useState<string | null>(null);
  const [editingId, setEditingId] = React.useState<string | null>(null);
  const [rejecting, setRejecting] = React.useState<FactRow | null>(null);
  const [addOpen, setAddOpen] = React.useState(false);
  const [bulkBusy, setBulkBusy] = React.useState(false);
  const [clearBusy, setClearBusy] = React.useState(false);

  /* ---- deep link: ?fact=<id> ---- */
  const { params, clear } = useCaseQuery();
  const factParam = params.get("fact");
  const highlighted = useScrollHighlight(factParam ? `fact-${factParam}` : null, !!facts);
  React.useEffect(() => {
    if (!factParam || !facts) return;
    setFilter("all");
    setCategory(ALL);
    setConsultation(ALL);
    setQuery("");
    const t = setTimeout(() => clear("fact"), 3600);
    return () => clearTimeout(t);
  }, [factParam, facts, clear]);

  const all = React.useMemo(() => facts ?? [], [facts]);
  const counts = React.useMemo(
    () => ({
      unverified: all.filter((f) => f.verification_status === "unverified").length,
      verified: all.filter((f) => f.verification_status === "verified").length,
      rejected: all.filter((f) => f.verification_status === "rejected").length,
      all: all.length,
    }),
    [all],
  );
  // Start on what needs the advocate's attention, then stay put so the list doesn't jump after the last verify.
  React.useEffect(() => {
    if (facts && filter === null) setFilter(counts.unverified > 0 ? "unverified" : "all");
  }, [facts, filter, counts.unverified]);
  const effectiveFilter: FactFilter = filter ?? "all";

  /* ---- translation (one request for the whole list) ---- */
  const tr = useEntityTranslation<FactTranslation>(caseId, "fact", null, readIn, "en");
  const [staleIds, setStaleIds] = React.useState<Set<string>>(new Set());
  const translatedById = React.useMemo(() => {
    const map = new Map<string, string>();
    for (const t of tr.translation?.fields?.facts ?? []) map.set(t.id, t.statement);
    return map;
  }, [tr.translation]);
  const readTag = tr.isTranslated ? languageTag(readIn) : "en-IN";

  /* ---- consultations that have facts (for the filter) ---- */
  const consultationOptions = React.useMemo(() => {
    const ids = Array.from(new Set(all.map((f) => f.consultation_id).filter((x): x is string => !!x)));
    const rows = ids
      .map((id) => ({ id, info: consultationIndex.get(id) }))
      .filter((r) => !!r.info)
      .sort((a, b) => (b.info!.number ?? 0) - (a.info!.number ?? 0));
    return rows.map((r) => ({
      value: r.id,
      label: `Consultation ${r.info!.number}${r.info!.date ? ` · ${new Date(r.info!.date).toLocaleDateString("en-IN", { day: "numeric", month: "short", timeZone: "Asia/Kolkata" })}` : ""}`,
    }));
  }, [all, consultationIndex]);

  /* ---- visible set ---- */
  const visible = React.useMemo(() => {
    const q = query.trim().toLowerCase();
    return all.filter((f) => {
      if (effectiveFilter !== "all" && f.verification_status !== effectiveFilter) return false;
      if (category !== ALL && f.category !== category) return false;
      if (consultation !== ALL && f.consultation_id !== consultation) return false;
      if (q) {
        const shown = translatedById.get(f.id) ?? "";
        if (!f.statement.toLowerCase().includes(q) && !shown.toLowerCase().includes(q)) return false;
      }
      return true;
    });
  }, [all, effectiveFilter, category, consultation, query, translatedById]);

  const groups = React.useMemo(() => {
    const order = (c: string) => {
      const i = (FACT_CATEGORY_ORDER as readonly string[]).indexOf(c);
      return i === -1 ? 99 : i;
    };
    const rank = (f: FactRow) => (f.verification_status === "unverified" ? 0 : f.verification_status === "verified" ? 1 : 2);
    const by = new Map<string, FactRow[]>();
    for (const f of visible) by.set(f.category, [...(by.get(f.category) ?? []), f]);
    return Array.from(by.entries())
      .sort((a, b) => order(a[0]) - order(b[0]))
      .map(([cat, rows]) => ({
        category: cat,
        rows: [...rows].sort((a, b) => {
          if (effectiveFilter === "all" && rank(a) !== rank(b)) return rank(a) - rank(b);
          const ca = consultationIndex.get(a.consultation_id ?? "")?.number ?? 0;
          const cb = consultationIndex.get(b.consultation_id ?? "")?.number ?? 0;
          if (ca !== cb) return cb - ca;
          return (a.start_time ?? 0) - (b.start_time ?? 0);
        }),
      }));
  }, [visible, effectiveFilter, consultationIndex]);

  const eligible = React.useMemo(() => visible.filter(bulkEligible), [visible]);
  const unverifiedShown = visible.filter((f) => f.verification_status === "unverified").length;
  const noiseCount = React.useMemo(() => all.filter(isNoise).length, [all]);
  const narrowed = category !== ALL || consultation !== ALL || !!query.trim();

  /* ---- mutations ---- */
  const afterVerifyChange = React.useCallback(() => {
    void invalidate(api.timeline);
    void refresh();
  }, [api.timeline, refresh]);

  const replace = React.useCallback(
    (updated: FactRow) =>
      mutate((cur) => cur?.map((x) => (x.id === updated.id ? { ...x, ...updated } : x)), { revalidate: false }),
    [mutate],
  );

  const post = <T,>(path: string, body: unknown, method = "POST") => apiFetch<T>(path, { method, body: JSON.stringify(body) });

  const reopen = async (f: FactRow, opts?: { quiet?: boolean }) => {
    setBusyId(f.id);
    try {
      const updated = await post<FactRow>(`/api/facts/${f.id}/verify`, { action: "reopen", source: "manual" });
      await replace(updated);
      afterVerifyChange();
      if (!opts?.quiet) toast.success("Sent back for checking", { description: "It is no longer in the timeline." });
    } catch (err) {
      toast.error("Couldn't reopen the fact", { description: errorMessage(err) });
    } finally {
      setBusyId(null);
    }
  };

  const verify = async (f: FactRow) => {
    setBusyId(f.id);
    try {
      const updated = await post<FactRow>(`/api/facts/${f.id}/verify`, { action: "approve", source: "manual" });
      await replace(updated);
      afterVerifyChange();
      toast.success("Fact verified", {
        description: "It now appears in the timeline.",
        action: { label: "Undo", onClick: () => void reopen(f, { quiet: true }) },
      });
    } catch (err) {
      toast.error("Couldn't verify the fact", { description: errorMessage(err) });
    } finally {
      setBusyId(null);
    }
  };

  const reject = async (f: FactRow, reason: string, spoken: boolean) => {
    setBusyId(f.id);
    try {
      const updated = await post<FactRow>(`/api/facts/${f.id}/verify`, {
        action: "reject",
        source: spoken ? "voice" : "manual",
        ...(reason ? { reason } : {}),
      });
      await replace(updated);
      afterVerifyChange();
      setRejecting(null);
      toast.success("Fact rejected", { action: { label: "Undo", onClick: () => void reopen(f, { quiet: true }) } });
    } catch (err) {
      toast.error("Couldn't reject the fact", { description: errorMessage(err) });
    } finally {
      setBusyId(null);
    }
  };

  const saveEdit = async (f: FactRow, input: FactEditInput): Promise<boolean> => {
    setBusyId(f.id);
    try {
      const textChanged = input.text !== f.statement.trim();
      const categoryChanged = input.category !== f.category;
      let updated: FactRow;
      let notice: string | null = null;
      if (input.verify) {
        if (categoryChanged) await post<FactRow>(`/api/facts/${f.id}`, { category: input.category, source: "manual" }, "PATCH");
        updated = await post<FactRow>(`/api/facts/${f.id}/verify`, {
          action: textChanged ? "edit_approve" : "approve",
          ...(textChanged ? { edited_statement: input.text } : {}),
          source: textChanged ? input.source : "manual",
          ...(textChanged && input.note ? { note: input.note } : {}),
        });
      } else {
        const res = await post<FactRow & { change_notice?: string | null }>(
          `/api/facts/${f.id}`,
          {
            ...(textChanged ? { statement: input.text } : {}),
            ...(categoryChanged ? { category: input.category } : {}),
            source: textChanged ? input.source : "manual",
            ...(textChanged && input.note ? { note: input.note } : {}),
          },
          "PATCH",
        );
        notice = res.change_notice ?? null;
        updated = res;
      }
      await replace(updated);
      setEditingId(null);
      afterVerifyChange();
      toast.success(input.verify ? "Saved and verified" : can.verify ? "Fact updated" : "Suggestion saved", {
        description: notice ?? (!can.verify ? "An advocate will verify it." : undefined),
      });
      if (tr.isTranslated && textChanged) {
        setStaleIds((s) => new Set(s).add(f.id));
        void Promise.resolve(tr.retry()).finally(() =>
          setStaleIds((s) => {
            const n = new Set(s);
            n.delete(f.id);
            return n;
          }),
        );
      }
      return true;
    } catch (err) {
      toast.error("Couldn't save the fact", { description: errorMessage(err) });
      return false;
    } finally {
      setBusyId(null);
    }
  };

  const verifyShown = async () => {
    if (!eligible.length) return;
    const skipped = unverifiedShown - eligible.length;
    const ok = await confirm({
      title: `Verify ${pluralize(eligible.length, "fact")}?`,
      description: (
        <>
          Verified facts appear in the timeline and can be used in client updates.
          {skipped > 0 && (
            <>
              {" "}
              {pluralize(skipped, "fact")} will be left for you to check one by one: they are marked "needs confirmation" or have no transcript line.
            </>
          )}
        </>
      ),
      confirmLabel: `Verify ${eligible.length}`,
    });
    if (!ok) return;
    setBulkBusy(true);
    try {
      const res = await post<{ approved_count: number; skipped_count: number }>(`/api/cases/${caseId}/facts/bulk-verify`, {
        action: "approve_all_unverified",
        fact_ids: eligible.map((f) => f.id),
        source: "manual",
      });
      await mutate();
      afterVerifyChange();
      toast.success(`${pluralize(res.approved_count, "fact")} verified`, {
        description: res.skipped_count ? `${res.skipped_count} left for you to check.` : undefined,
      });
    } catch (err) {
      toast.error("Couldn't verify the facts", { description: errorMessage(err) });
    } finally {
      setBulkBusy(false);
    }
  };

  const clearUnclear = async () => {
    setClearBusy(true);
    try {
      const preview = await apiFetch<{ would_remove: number; facts: { id: string; statement: string }[] }>(
        `/api/cases/${caseId}/facts/clear-noise?dry_run=true`,
        { method: "DELETE" },
      );
      if (!preview.would_remove) {
        toast.message("Nothing to clear", { description: "No unclear or very short facts are waiting." });
        return;
      }
      const ok = await confirm({
        title: `Remove ${pluralize(preview.would_remove, "unclear fact")}?`,
        description: (
          <>
            Very short or empty lines from the recording. Edited facts are kept; removals stay in history.
            <ul className="mt-2 max-h-40 list-disc space-y-0.5 overflow-y-auto pl-5 text-xs text-fg-muted">
              {preview.facts.slice(0, 8).map((f) => (
                <li key={f.id}>{f.statement || "(empty)"}</li>
              ))}
              {preview.facts.length > 8 && <li>and {preview.facts.length - 8} more</li>}
            </ul>
          </>
        ),
        confirmLabel: "Remove them",
        tone: "danger",
      });
      if (!ok) return;
      const res = await apiFetch<{ removed: number }>(`/api/cases/${caseId}/facts/clear-noise`, { method: "DELETE" });
      await mutate();
      void refresh();
      toast.success(`${pluralize(res.removed, "unclear fact")} removed`, { description: "They stay in the history." });
    } catch (err) {
      toast.error("Couldn't clear the facts", { description: errorMessage(err) });
    } finally {
      setClearBusy(false);
    }
  };

  /* ---- render ---- */
  if (error && !facts) {
    return (
      <Notice
        tone="danger"
        title="Couldn't load the facts"
        action={
          <Button size="sm" variant="secondary" onClick={() => void mutate()}>
            Try again
          </Button>
        }
      >
        {error.message}
      </Notice>
    );
  }

  const canVerify = can.verify && canChange;
  const verifyLabel = !narrowed && effectiveFilter === "unverified" ? `Verify all (${eligible.length})` : `Verify shown (${eligible.length})`;

  return (
    <div className="space-y-4">
      {canChange && (
        <SectionActions>
          {canVerify && noiseCount > 0 && (
            <Button variant="ghost" loading={clearBusy} onClick={() => void clearUnclear()}>
              <Trash2 /> Clear unclear
            </Button>
          )}
          <Button variant="secondary" onClick={() => setAddOpen(true)}>
            <Plus /> Add fact
          </Button>
          {canVerify && eligible.length > 0 && (
            <Button variant="primary" loading={bulkBusy} onClick={() => void verifyShown()}>
              <CheckCheck /> {verifyLabel}
            </Button>
          )}
        </SectionActions>
      )}

      <ClosedNotice />

      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 rounded-lg border border-border bg-surface px-4 py-2.5 text-sm text-fg-muted">
        <ShieldCheck className="size-4 shrink-0 text-fg-subtle" aria-hidden />
        <span className="min-w-[14rem] flex-1">
          {can.verify
            ? "Only verified facts appear in the timeline and in client updates."
            : "Your edits to facts are saved as suggestions. An advocate verifies them before they are used."}
        </span>
        <AiLabel />
      </div>

      {isLoading && !facts ? (
        <Card className="divide-y divide-border">
          {[0, 1, 2].map((i) => (
            <div key={i} className="space-y-3 px-5 py-4">
              <Skeleton className="h-4 w-4/5" />
              <Skeleton className="h-3 w-1/3" />
              <Skeleton className="h-14 w-full" />
            </div>
          ))}
        </Card>
      ) : all.length === 0 ? (
        <Card>
          <EmptyState
            icon={<FileSearch />}
            title="No facts yet"
            description={
              canChange
                ? "Facts are picked out of each consultation for you to check. You can also add one yourself, typed or spoken."
                : "Nothing has been recorded on this case."
            }
            action={
              canChange ? (
                <Button variant="secondary" onClick={() => setAddOpen(true)}>
                  <Plus /> Add a fact
                </Button>
              ) : undefined
            }
          />
        </Card>
      ) : (
        <>
          <Toolbar className="justify-between gap-y-2">
            <div className="flex flex-wrap items-center gap-2">
              <Segmented<FactFilter>
                aria-label="Show facts"
                value={effectiveFilter}
                onValueChange={setFilter}
                options={[
                  { value: "unverified", label: "To verify", count: counts.unverified },
                  { value: "verified", label: "Verified", count: counts.verified },
                  ...(counts.rejected ? [{ value: "rejected" as const, label: "Rejected", count: counts.rejected }] : []),
                  { value: "all", label: "All", count: counts.all },
                ]}
              />
              <Select
                size="sm"
                value={category}
                onValueChange={setCategory}
                aria-label="Type of fact"
                className="w-[170px]"
                options={[{ value: ALL, label: "All types" }, ...FACT_CATEGORY_OPTIONS.map((o) => ({ value: o.value, label: FACT_CATEGORY_LABEL[o.value] ?? o.label }))]}
              />
              {consultationOptions.length > 1 && (
                <Select
                  size="sm"
                  value={consultation}
                  onValueChange={setConsultation}
                  aria-label="Consultation"
                  className="w-[190px]"
                  options={[{ value: ALL, label: "All consultations" }, ...consultationOptions]}
                />
              )}
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Input
                inputSize="md"
                className="h-8 w-[200px]"
                leading={<Search />}
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Search facts"
                aria-label="Search facts"
              />
              <ReadInSwitch value={readIn} onChange={setReadIn} sourceLanguage="en" loading={tr.loading} />
            </div>
          </Toolbar>

          {tr.isTranslated && (
            <TranslatedNote
              sourceLanguage="en"
              targetLanguage={readIn}
              needsReview={tr.translation?.needs_review}
              onShowOriginal={() => setReadIn("original")}
            />
          )}
          {tr.error && readIn !== "original" && (
            <Notice
              tone="warning"
              title="Couldn't translate the facts"
              action={
                <Button size="sm" variant="secondary" onClick={() => tr.retry()}>
                  Try again
                </Button>
              }
            >
              Showing them as written for now.
            </Notice>
          )}

          {groups.length === 0 ? (
            <Card>
              {effectiveFilter === "unverified" && !narrowed ? (
                <EmptyState
                  compact
                  icon={<CheckCheck />}
                  title="Everything is verified"
                  description="Nothing is waiting for your check."
                  action={
                    <Button size="sm" variant="secondary" onClick={() => setFilter("all")}>
                      Show all facts
                    </Button>
                  }
                />
              ) : (
                <EmptyState
                  compact
                  icon={<FileSearch />}
                  title="No facts match"
                  description="Try a different filter or search."
                  action={
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={() => {
                        setFilter("all");
                        setCategory(ALL);
                        setConsultation(ALL);
                        setQuery("");
                      }}
                    >
                      Clear filters
                    </Button>
                  }
                />
              )}
            </Card>
          ) : (
            <div className="space-y-6">
              {groups.map((g) => {
                const toVerify = g.rows.filter((f) => f.verification_status === "unverified").length;
                return (
                  <section key={g.category} aria-label={FACT_CATEGORY_LABEL[g.category] ?? g.category}>
                    <div className="mb-2 flex items-baseline gap-2 px-1">
                      <h2 className="text-sm font-semibold text-fg">{FACT_CATEGORY_LABEL[g.category] ?? g.category}</h2>
                      <span className="tnum text-xs text-fg-subtle">{g.rows.length}</span>
                      {effectiveFilter === "all" && toVerify > 0 && <span className="text-xs text-warning">{toVerify} to verify</span>}
                    </div>
                    <Card className="overflow-hidden">
                      <ul className="divide-y divide-border">
                        {g.rows.map((f) => {
                          const translated = !staleIds.has(f.id) ? translatedById.get(f.id) : undefined;
                          return (
                            <FactCard
                              key={f.id}
                              fact={f}
                              caseId={caseId}
                              shownText={translated ?? f.statement}
                              langTag={translated ? readTag : "en-IN"}
                              canVerify={canVerify}
                              canEdit={canChange && (can.verify || f.verification_status === "unverified")}
                              canRestore={can.verify && canChange}
                              busy={busyId === f.id}
                              highlighted={highlighted === `fact-${f.id}`}
                              editing={editingId === f.id}
                              onVerify={(x) => void verify(x)}
                              onReject={setRejecting}
                              onReopen={(x) => void reopen(x)}
                              onStartEdit={(x) => setEditingId(x.id)}
                              onCancelEdit={() => setEditingId(null)}
                              onSave={saveEdit}
                              onRestored={() => {
                                void mutate();
                                afterVerifyChange();
                              }}
                            />
                          );
                        })}
                      </ul>
                    </Card>
                  </section>
                );
              })}
            </div>
          )}
        </>
      )}

      <AddFactSheet
        open={addOpen}
        onOpenChange={setAddOpen}
        onCreated={(f) => {
          void mutate((cur) => [f, ...(cur ?? [])], { revalidate: false });
          setFilter(f.verification_status === "verified" ? "all" : "unverified");
          afterVerifyChange();
        }}
      />
      <RejectDialog fact={rejecting} onOpenChange={(o) => !o && setRejecting(null)} onConfirm={reject} />
    </div>
  );
}
