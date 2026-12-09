"use client";

import * as React from "react";
import { CheckCircle2, Circle, PencilLine, RefreshCw, Send, UserRoundCheck } from "lucide-react";
import { AiLabel } from "@/components/common/AiLabel";
import { Badge, Button, Card, Notice, Skeleton, Tooltip, toast, useConfirm } from "@/components/ui";
import { SmartEditor, type EditSource } from "@/components/editor";
import { ChangedByLine, HistoryButton } from "@/components/history/VersionHistory";
import { ReadInSwitch, TranslatedNote, useEntityTranslation } from "@/components/translate/ReadIn";
import { apiFetch, errorMessage } from "@/lib/api";
import { invalidate } from "@/lib/data";
import { languageTag, normalizeLanguage } from "@/lib/languages";
import { cn, formatDate } from "@/lib/utils";
import { useCase } from "../CaseContext";
import { HandoverAsk } from "./HandoverAsk";
import { HandoverPackage, type Pkg } from "./HandoverPackage";
import { handoverLanguage, parseBackground, STATUS_LABEL, STATUS_TONE, useMe, usePeople, type HandoverRecord } from "./model";

type Fields = {
  senior_instructions?: string | null;
  case_background?: string | null;
  package?: Partial<Pkg> | null;
};

/* -------------------------------------------------------------------------- */
/* Progress: drafted → released → acknowledged                                  */
/* -------------------------------------------------------------------------- */

function Step({ done, label, children }: { done: boolean; label: string; children: React.ReactNode }) {
  return (
    <li className="flex gap-2.5">
      <span className={cn("mt-0.5 shrink-0 [&_svg]:size-4", done ? "text-success" : "text-fg-faint")}>
        {done ? <CheckCircle2 /> : <Circle />}
      </span>
      <div className="min-w-0">
        <p className={cn("text-sm font-medium", done ? "text-fg" : "text-fg-subtle")}>{label}</p>
        <div className="text-2xs text-fg-subtle">{children}</div>
      </div>
    </li>
  );
}

function Progress({ h }: { h: HandoverRecord }) {
  const people = usePeople();
  const nameOf = (id?: string | null, fallback?: string | null) => (id ? people.get(id)?.name : undefined) ?? fallback ?? null;
  const senior = nameOf(h.senior_id, h.senior_name);
  const junior = nameOf(h.junior_id, h.junior_name);
  const releasedBy = nameOf(h.released_by, h.released_by_name) ?? senior;
  const ackBy = nameOf(h.acknowledged_by, h.acknowledged_by_name) ?? junior;
  const released = h.status !== "draft";
  const acked = h.status === "acknowledged";
  return (
    <ol className="grid gap-3 sm:grid-cols-3" aria-label="Handover progress">
      <Step done label="Drafted">
        <ChangedByLine verb="" name={senior} at={h.created_at} />
      </Step>
      <Step done={released} label={released && junior ? `Released to ${junior}` : "Released"}>
        {released ? <ChangedByLine verb="" name={releasedBy} at={h.released_at} /> : <span>Not released yet. Only you can see it.</span>}
      </Step>
      <Step done={acked} label="Acknowledged">
        {acked ? (
          <ChangedByLine verb="" name={ackBy} at={h.acknowledged_at} />
        ) : released ? (
          <span>Waiting for {junior ?? "the recipient"} to confirm.</span>
        ) : (
          <span>After release.</span>
        )}
      </Step>
    </ol>
  );
}

/* -------------------------------------------------------------------------- */

function Paragraphs({ text, lang, className }: { text: string; lang?: string; className?: string }) {
  return (
    <div lang={lang} className={cn("space-y-3 text-md leading-7 text-fg", className)}>
      {text
        .split(/\n{2,}/)
        .filter((p) => p.trim())
        .map((p, i) => (
          <p key={i} className="whitespace-pre-line">
            {p.trim()}
          </p>
        ))}
    </div>
  );
}

function SectionLabel({ children }: { children: React.ReactNode }) {
  return <h4 className="mb-1.5 text-2xs font-semibold uppercase tracking-wider text-fg-subtle">{children}</h4>;
}

/* -------------------------------------------------------------------------- */

export function HandoverDetail({ handover: h, onChanged }: { handover: HandoverRecord; onChanged: () => Promise<unknown> }) {
  const { caseId, readIn, setReadIn, isClosed, isTrashed } = useCase();
  const { user, isSenior } = useMe();
  const people = usePeople();
  const confirm = useConfirm();
  const [busy, setBusy] = React.useState<"release" | "ack" | "save" | "rebuild" | null>(null);

  const src = handoverLanguage(h);
  const recipient = (h.junior_id ? people.get(h.junior_id)?.name : null) ?? h.recipient_name ?? h.junior_name ?? null;
  const senior = people.get(h.senior_id)?.name ?? h.senior_name ?? "the senior advocate";
  const locked = isClosed || isTrashed;

  /* ---- reading language: the reader's own, unless they wrote it ---- */
  React.useEffect(() => {
    if (!user || typeof window === "undefined") return;
    const key = `casesaathi_read_default:${caseId}`;
    if (window.sessionStorage.getItem(key)) return;
    window.sessionStorage.setItem(key, "1");
    if (readIn !== "original" || h.senior_id === user.id) return;
    const mine = normalizeLanguage(user.reading_language || user.preferred_language || "en");
    if (mine && mine !== normalizeLanguage(src)) setReadIn(mine);
    // only once per case and browser session
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user?.id, caseId]);

  const tr = useEntityTranslation<Fields>(caseId, "handover", h.id, readIn, src);
  const showTranslated = tr.isTranslated && !!tr.translation;
  const target = readIn === "original" ? null : normalizeLanguage(readIn);

  /* ---- editing (the senior who wrote it, until the junior has acknowledged it) ---- */
  const isAuthor = !!user && user.id === h.senior_id;
  const canEdit = isAuthor && h.status !== "acknowledged" && !locked;
  const canRebuild = isAuthor && h.status === "draft" && !locked;
  const [editing, setEditing] = React.useState(false);
  const [editInstr, setEditInstr] = React.useState("");
  const [editBg, setEditBg] = React.useState("");
  const sourceRef = React.useRef<{ source: EditSource; note?: string }>({ source: "manual" });
  const dirty = editing && (editInstr !== (h.senior_instructions ?? "") || editBg !== (h.case_background ?? ""));

  const startEdit = () => {
    setReadIn("original");
    setEditInstr(h.senior_instructions ?? "");
    setEditBg(h.case_background ?? "");
    sourceRef.current = { source: "manual" };
    setEditing(true);
  };

  React.useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => {
      e.preventDefault();
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  const save = async () => {
    setBusy("save");
    try {
      await apiFetch(`/api/handovers/${h.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          senior_instructions: editInstr,
          case_background: editBg,
          source: sourceRef.current.source,
          note: sourceRef.current.note,
        }),
      });
      toast.success("Handover saved");
      setEditing(false);
      invalidate(`/api/cases/${caseId}/handovers`, `/api/cases/${caseId}/history`, `/api/cases/${caseId}/translate`);
      await onChanged();
    } catch (err) {
      toast.error("Couldn't save the handover", { description: errorMessage(err) });
    } finally {
      setBusy(null);
    }
  };

  /* ---- rebuild the background from the case as it stands now ---- */
  const rebuild = async () => {
    const ok = await confirm({
      title: "Rebuild the background?",
      description:
        "The background is written again from the case records as they stand now. Your instructions stay as they are. Any changes you made to the background are replaced, and the earlier wording stays in the history.",
      confirmLabel: "Rebuild background",
    });
    if (!ok) return;
    setBusy("rebuild");
    try {
      await apiFetch(`/api/handovers/${h.id}/regenerate`, { method: "POST", timeoutMs: 120_000 });
      toast.success("Background rebuilt", { description: "It now reflects the case records as they stand today." });
      invalidate(`/api/cases/${caseId}/handovers`, `/api/cases/${caseId}/history`, `/api/cases/${caseId}/translate`);
      await onChanged();
    } catch (err) {
      toast.error("Couldn't rebuild the background", { description: errorMessage(err) });
    } finally {
      setBusy(null);
    }
  };

  /* ---- release / acknowledge ---- */
  const release = async () => {
    const ok = await confirm({
      title: recipient ? `Release this handover to ${recipient}?` : "Release this handover?",
      description: recipient
        ? `${recipient} will see it straight away and is added to this case's team if they aren't on it already. You can't unrelease it, but you can generate a new one.`
        : "The team will see it straight away.",
      confirmLabel: "Release handover",
    });
    if (!ok) return;
    setBusy("release");
    try {
      await apiFetch(`/api/handovers/${h.id}/release`, { method: "POST", body: JSON.stringify({ junior_id: h.junior_id ?? null }) });
      toast.success(recipient ? `Handover released to ${recipient}` : "Handover released");
      invalidate(`/api/cases/${caseId}`);
      await onChanged();
    } catch (err) {
      toast.error("Couldn't release the handover", { description: errorMessage(err) });
    } finally {
      setBusy(null);
    }
  };

  const acknowledge = async () => {
    setBusy("ack");
    try {
      await apiFetch(`/api/handovers/${h.id}/acknowledge`, { method: "POST" });
      toast.success("Handover acknowledged", { description: `${senior} can see that you've read it.` });
      invalidate(`/api/cases/${caseId}`);
      await onChanged();
    } catch (err) {
      toast.error("Couldn't acknowledge the handover", { description: errorMessage(err) });
    } finally {
      setBusy(null);
    }
  };

  const canRelease = isAuthor && h.status === "draft" && !locked;
  const canAck = !!user && h.status === "released" && !locked && (h.junior_id ? h.junior_id === user.id : !isSenior);

  /* ---- what to show ---- */
  const instructions = showTranslated ? (tr.translation?.fields?.senior_instructions ?? h.senior_instructions) : h.senior_instructions;
  const background = showTranslated ? (tr.translation?.fields?.case_background ?? h.case_background) : h.case_background;
  const parts = React.useMemo(() => (showTranslated ? [] : parseBackground(background)), [showTranslated, background]);
  const shownLang = languageTag(showTranslated && target ? target : src);
  const pkg = React.useMemo(() => {
    if (!h.package) return null;
    const translated = showTranslated ? tr.translation?.fields?.package : null;
    return translated ? { ...h.package, ...translated } : h.package;
  }, [h.package, showTranslated, tr.translation]);

  return (
    <div className="space-y-5">
      <Card>
        <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-3 border-b border-border px-5 py-4">
          <div className="flex min-w-0 items-start gap-3">
            <span className="mt-0.5 flex size-9 shrink-0 items-center justify-center rounded-lg border border-border bg-surface-muted text-fg-muted">
              <UserRoundCheck className="size-[18px]" />
            </span>
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="text-md font-semibold text-fg">{recipient ? `Handover to ${recipient}` : "Handover"}</h3>
                <Badge tone={STATUS_TONE[h.status]} dot>
                  {STATUS_LABEL[h.status]}
                </Badge>
              </div>
              <p className="mt-0.5 flex flex-wrap items-center gap-x-2 text-xs text-fg-subtle">
                <span>From {senior}</span>
                <span aria-hidden>·</span>
                <span>{formatDate(h.created_at)}</span>
                <AiLabel className="ml-1" />
              </p>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-1.5 sm:ml-auto">
            <ReadInSwitch value={readIn} onChange={setReadIn} sourceLanguage={src} loading={tr.loading} />
            <HistoryButton
              caseId={caseId}
              entityType="handover"
              entityId={h.id}
              title="Handover history"
              subtitle="Every edit, release and acknowledgement."
              lang={languageTag(src)}
            />
            {canAck && (
              <Button variant="primary" size="sm" onClick={() => void acknowledge()} loading={busy === "ack"}>
                <CheckCircle2 />
                Acknowledge
              </Button>
            )}
            {canRelease && (
              <Button variant="primary" size="sm" onClick={() => void release()} loading={busy === "release"} disabled={editing}>
                <Send />
                Release{recipient ? ` to ${recipient.replace(/^Adv\.\s*/i, "").split(" ")[0]}` : ""}
              </Button>
            )}
          </div>
        </div>
        <div className="px-5 py-4">
          <Progress h={h} />
        </div>
      </Card>

      <>
        {h.status === "draft" && isAuthor && !locked && (
          <Notice tone="warning" title="Only you can see this draft">
            Review it, change anything you like, then release it{recipient ? ` to ${recipient}` : ""}.
          </Notice>
        )}

        {tr.error && target && (
          <Notice
            tone="danger"
            title="Couldn't translate this handover"
            action={
              <div className="flex gap-2">
                <Button size="xs" variant="secondary" onClick={() => tr.retry()}>
                  Retry
                </Button>
                <Button size="xs" variant="ghost" onClick={() => setReadIn("original")}>
                  Show original
                </Button>
              </div>
            }
          >
            {tr.error.status === 404 || tr.error.status === 405 ? "Translation isn't available right now." : tr.error.message} Showing the
            original for now.
          </Notice>
        )}

        <Card>
          <div className="flex items-center justify-between gap-3 border-b border-border px-5 py-3">
            <h3 className="text-sm font-semibold text-fg">The briefing</h3>
            <div className="flex items-center gap-1.5">
              {dirty && <span className="text-xs text-warning">Unsaved changes</span>}
              {canRebuild && !editing && (
                <Tooltip content="Write the background again from the case records as they stand now">
                  <Button variant="ghost" size="sm" onClick={() => void rebuild()} loading={busy === "rebuild"}>
                    <RefreshCw />
                    Rebuild background
                  </Button>
                </Tooltip>
              )}
              {canEdit && !editing && (
                <Tooltip content={showTranslated ? "Edit the original wording" : undefined}>
                  <Button variant="secondary" size="sm" onClick={startEdit}>
                    <PencilLine />
                    Edit
                  </Button>
                </Tooltip>
              )}
              {editing && (
                <>
                  <Button variant="ghost" size="sm" onClick={() => setEditing(false)} disabled={busy === "save"}>
                    Cancel
                  </Button>
                  <Button variant="secondary" size="sm" onClick={() => void save()} loading={busy === "save"} disabled={!dirty}>
                    Save changes
                  </Button>
                </>
              )}
            </div>
          </div>
          <div className="space-y-6 px-5 py-5">
            {tr.loading && target ? (
              <div className="space-y-3" aria-busy>
                <p className="text-sm text-fg-subtle">Translating the handover…</p>
                <Skeleton className="h-4 w-3/4" />
                <Skeleton className="h-4 w-full" />
                <Skeleton className="h-4 w-5/6" />
              </div>
            ) : editing ? (
              <>
                <div>
                  <SectionLabel>Instructions from {senior}</SectionLabel>
                  <SmartEditor
                    value={editInstr}
                    onChange={setEditInstr}
                    caseId={caseId}
                    surface="handover"
                    language={src}
                    minHeight={140}
                    maxHeight={320}
                    aria-label="Instructions"
                    placeholder="What should they do first, and what should they watch for?"
                    onEditSource={(source, note) => (sourceRef.current = { source, note })}
                  />
                </div>
                <div>
                  <SectionLabel>Background</SectionLabel>
                  <SmartEditor
                    value={editBg}
                    onChange={setEditBg}
                    caseId={caseId}
                    surface="handover"
                    language={src}
                    minHeight={220}
                    maxHeight={420}
                    aria-label="Background"
                    onEditSource={(source, note) => (sourceRef.current = { source, note })}
                  />
                </div>
              </>
            ) : (
              <>
                {instructions?.trim() ? (
                  <div className="rounded-xl border border-warning-border bg-warning-soft/60 px-4 py-3.5">
                    <SectionLabel>Instructions from {senior}</SectionLabel>
                    <Paragraphs text={instructions} lang={shownLang} />
                  </div>
                ) : (
                  <p className="text-sm text-fg-subtle">{senior} left no special instructions.</p>
                )}

                {showTranslated
                  ? background?.trim() && (
                      <div>
                        <SectionLabel>Background</SectionLabel>
                        <Paragraphs text={background} lang={shownLang} />
                      </div>
                    )
                  : parts.length > 0
                    ? parts.map((p, i) => (
                        <div key={`${p.key}-${i}`}>
                          {p.title && <SectionLabel>{p.title}</SectionLabel>}
                          {p.bullets ? (
                            <ul lang={shownLang} className="list-disc space-y-1.5 pl-5 text-md leading-7 text-fg marker:text-fg-faint">
                              {p.bullets.map((b) => (
                                <li key={b}>{b}</li>
                              ))}
                            </ul>
                          ) : (
                            <Paragraphs text={p.text} lang={shownLang} />
                          )}
                        </div>
                      ))
                    : null}

                {showTranslated && target && (
                  <TranslatedNote
                    sourceLanguage={src}
                    targetLanguage={target}
                    needsReview={tr.translation?.needs_review}
                    onShowOriginal={() => setReadIn("original")}
                  />
                )}
              </>
            )}
          </div>
        </Card>

        {pkg && (
          <>
            <p className="-mb-2 text-xs text-fg-subtle">
              {h.package_frozen
                ? `The case as it stood when it was released${h.released_at ? ` on ${formatDate(h.released_at)}` : ""}.`
                : h.status === "draft"
                  ? "The case as it stands now. It is saved as it is when you release the handover."
                  : null}
            </p>
            <HandoverPackage pkg={pkg} lang={showTranslated ? shownLang : undefined} />
          </>
        )}
        <HandoverAsk />
      </>
    </div>
  );
}
