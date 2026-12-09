"use client";

import * as React from "react";
import { Check, Lock, Minus, RotateCcw } from "lucide-react";
import { Button, LoadingBlock, Notice, PageHeader, Switch, Tooltip, toast, useConfirm } from "@/components/ui";
import { apiFetch, errorMessage } from "@/lib/api";
import { useApi } from "@/lib/data";
import { useAuth } from "@/context/AuthContext";
import { cn, pluralize } from "@/lib/utils";

type RoleKey = "senior_advocate" | "junior_advocate" | "paralegal";

interface RolesPayload {
  roles: { key: RoleKey; label: string; description: string }[];
  groups: { key: string; label: string; description: string }[];
  capabilities: {
    key: string;
    label: string;
    description: string;
    group: string;
    default_roles: RoleKey[];
    locked_roles: RoleKey[];
    risk: string;
  }[];
  matrix: Record<RoleKey, string[]>;
  defaults: Record<RoleKey, string[]>;
  customised: boolean;
  updated_at: string | null;
  updated_by: string | null;
  can_edit: boolean;
  mine: { role: RoleKey; capabilities: string[] };
}

type Draft = Record<RoleKey, Set<string>>;

const PATH = "/api/workspace/roles";
const COLUMNS = "grid-cols-[minmax(0,1fr)_repeat(3,4.25rem)] md:grid-cols-[minmax(0,1fr)_repeat(3,8rem)]";
const SHORT: Record<RoleKey, string> = { senior_advocate: "Senior", junior_advocate: "Junior", paralegal: "Paralegal" };

const toDraft = (m: Record<RoleKey, string[]>): Draft => ({
  senior_advocate: new Set(m.senior_advocate),
  junior_advocate: new Set(m.junior_advocate),
  paralegal: new Set(m.paralegal),
});

function when(iso: string | null) {
  if (!iso) return "";
  try {
    return new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", year: "numeric", hour: "numeric", minute: "2-digit", timeZone: "Asia/Kolkata" });
  } catch {
    return "";
  }
}

export function RolesView() {
  const { refreshUser } = useAuth();
  const confirm = useConfirm();
  const { data, error, isLoading, mutate } = useApi<RolesPayload>(PATH);
  const [draft, setDraft] = React.useState<Draft | null>(null);
  const [saving, setSaving] = React.useState(false);
  const [resetting, setResetting] = React.useState(false);

  // Start from what is saved; keep the person's unsaved choices when the data refreshes underneath them.
  const savedKey = data ? JSON.stringify(data.matrix) : "";
  const dirtyRef = React.useRef(false);
  React.useEffect(() => {
    if (data && !dirtyRef.current) setDraft(toDraft(data.matrix));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [savedKey]);

  const changes = React.useMemo(() => {
    if (!data || !draft) return [] as { role: RoleKey; key: string; on: boolean }[];
    const out: { role: RoleKey; key: string; on: boolean }[] = [];
    for (const r of data.roles) {
      for (const c of data.capabilities) {
        const was = data.matrix[r.key].includes(c.key);
        const now = draft[r.key].has(c.key);
        if (was !== now) out.push({ role: r.key, key: c.key, on: now });
      }
    }
    return out;
  }, [data, draft]);
  dirtyRef.current = changes.length > 0;

  if (isLoading && !data) return <LoadingBlock label="Opening Team & roles…" className="min-h-[50vh]" />;
  if (error || !data || !draft) {
    return (
      <div className="mx-auto w-full max-w-[1000px]">
        <Notice tone="danger" title="Team & roles couldn't be opened" action={<Button size="sm" onClick={() => void mutate()}>Try again</Button>}>
          {error ? errorMessage(error) : "Please try again in a moment."}
        </Notice>
      </div>
    );
  }

  const canEdit = data.can_edit;
  const byGroup = data.groups.map((g) => ({ ...g, items: data.capabilities.filter((c) => c.group === g.key) })).filter((g) => g.items.length > 0);
  const labelOf = (key: string) => data.capabilities.find((c) => c.key === key)?.label ?? key;
  const roleOf = (key: RoleKey) => data.roles.find((r) => r.key === key)?.label ?? key;

  const toggle = (role: RoleKey, key: string, on: boolean) => {
    setDraft((d) => {
      if (!d) return d;
      const next = new Set(d[role]);
      if (on) next.add(key);
      else next.delete(key);
      return { ...d, [role]: next };
    });
  };

  const discard = () => {
    dirtyRef.current = false;
    setDraft(toDraft(data.matrix));
  };

  const save = async () => {
    // Giving someone else a permission that carries weight deserves a second look.
    const risky = changes
      .map((c) => ({ ...c, cap: data.capabilities.find((x) => x.key === c.key)! }))
      .filter((c) => c.on && c.cap.risk && !c.cap.default_roles.includes(c.role));
    if (risky.length > 0) {
      const ok = await confirm({
        title: "Give these permissions?",
        description: (
          <span className="block space-y-2">
            {risky.map((c) => (
              <span key={`${c.role}-${c.key}`} className="block">
                <span className="font-medium text-fg">
                  {roleOf(c.role)}s will be able to {c.cap.label.charAt(0).toLowerCase() + c.cap.label.slice(1)}.
                </span>{" "}
                {c.cap.risk}
              </span>
            ))}
          </span>
        ),
        confirmLabel: "Save changes",
      });
      if (!ok) return;
    }
    setSaving(true);
    try {
      const body = Object.fromEntries(data.roles.map((r) => [r.key, data.capabilities.filter((c) => draft[r.key].has(c.key)).map((c) => c.key)]));
      const res = await apiFetch<RolesPayload & { changed: number }>(PATH, { method: "PUT", body: JSON.stringify({ matrix: body }) });
      dirtyRef.current = false;
      await mutate(res, { revalidate: false });
      setDraft(toDraft(res.matrix));
      void refreshUser();
      toast.success(`${pluralize(res.changed, "change")} saved`, { description: "They apply straight away, for everyone." });
    } catch (err) {
      toast.error("Couldn't save the changes", { description: errorMessage(err) });
    } finally {
      setSaving(false);
    }
  };

  const reset = async () => {
    const ok = await confirm({
      title: "Go back to the standard access?",
      description: "Every role goes back to what CaseSaathi allows by default. Your own choices on this page are cleared. You can set them again at any time.",
      confirmLabel: "Reset to standard",
      tone: "danger",
    });
    if (!ok) return;
    setResetting(true);
    try {
      const res = await apiFetch<RolesPayload>(`${PATH}/reset`, { method: "POST" });
      dirtyRef.current = false;
      await mutate(res, { revalidate: false });
      setDraft(toDraft(res.matrix));
      void refreshUser();
      toast.success("Back to the standard access");
    } catch (err) {
      toast.error("Couldn't reset", { description: errorMessage(err) });
    } finally {
      setResetting(false);
    }
  };

  return (
    <div className="mx-auto w-full max-w-[1000px] space-y-5 pb-20">
      <PageHeader
        title="Team & roles"
        description="Choose what each role can do in your practice. Changes apply as soon as they are saved, for everyone."
        actions={
          canEdit ? (
            <Button variant="secondary" onClick={() => void reset()} loading={resetting} disabled={!data.customised || saving}>
              <RotateCcw /> Reset to standard
            </Button>
          ) : undefined
        }
        meta={
          data.customised ? (
            <span className="text-xs text-fg-subtle">
              Customised{data.updated_by ? ` by ${data.updated_by}` : ""}
              {data.updated_at ? ` · ${when(data.updated_at)}` : ""}
            </span>
          ) : (
            <span className="text-xs text-fg-subtle">Standard access. Nothing has been changed yet.</span>
          )
        }
      />

      {!canEdit && (
        <Notice tone="neutral" title="You can see what each role can do">
          Only a senior advocate can change it. If something you need is switched off, ask a senior advocate.
        </Notice>
      )}

      <section aria-label="What each role can do" className="rounded-xl border border-border bg-surface shadow-xs">
        <div className={cn("sticky top-topbar z-10 grid items-start gap-x-2 rounded-t-xl border-b border-border bg-surface-muted px-4 py-3", COLUMNS)}>
          <p className="text-xs font-medium text-fg-subtle">What they can do</p>
          {data.roles.map((r) => {
            const you = data.mine.role === r.key;
            return (
              <div key={r.key} className="flex flex-col items-center text-center">
                <Tooltip content={r.description}>
                  <span className="text-xs font-semibold text-fg md:text-sm">
                    <span className="md:hidden">{SHORT[r.key]}</span>
                    <span className="hidden md:inline">{r.label}</span>
                  </span>
                </Tooltip>
                <span className="mt-0.5 hidden text-2xs text-fg-subtle md:block">
                  {you && <span className="font-semibold text-fg-muted">You · </span>}
                  {draft[r.key].size} of {data.capabilities.length}
                </span>
                {you && <span className="mt-0.5 text-2xs font-semibold text-fg-muted md:hidden">You</span>}
              </div>
            );
          })}
        </div>

        {byGroup.map((g, gi) => (
          <div key={g.key}>
            <div className={cn("border-b border-border bg-canvas px-4 py-2", gi > 0 && "border-t")}>
              <h2 className="text-xs font-semibold uppercase tracking-wide text-fg-muted">{g.label}</h2>
            </div>
            {g.items.map((c) => {
              const rowChanged = data.roles.some((r) => data.matrix[r.key].includes(c.key) !== draft[r.key].has(c.key));
              return (
                <div
                  key={c.key}
                  className={cn("grid items-center gap-x-2 border-b border-border px-4 py-3 last:border-b-0", COLUMNS, rowChanged && "bg-warning-soft/50")}
                >
                  <div className="min-w-0 pr-2">
                    <p className="text-sm font-medium text-fg">{c.label}</p>
                    <p className="mt-0.5 text-xs leading-snug text-fg-subtle">{c.description}</p>
                  </div>
                  {data.roles.map((r) => {
                    const on = draft[r.key].has(c.key);
                    const locked = c.locked_roles.includes(r.key);
                    const standard = c.default_roles.includes(r.key);
                    const differs = on !== standard;
                    const name = `${r.label}: ${c.label}`;
                    return (
                      <div key={r.key} className="flex items-center justify-center gap-1.5">
                        {canEdit ? (
                          <>
                            <Switch
                              size="md"
                              checked={on}
                              disabled={locked || saving}
                              onCheckedChange={(v) => toggle(r.key, c.key, v)}
                              aria-label={name}
                              className="data-[state=checked]:bg-navy-slate"
                            />
                            {locked ? (
                              <Tooltip content="Senior advocates always keep this, so the workspace can never be locked out.">
                                <span className="text-fg-subtle" aria-label="Always on">
                                  <Lock className="size-3.5" />
                                </span>
                              </Tooltip>
                            ) : differs ? (
                              <Tooltip content={`Standard: ${standard ? "on" : "off"}`}>
                                <span className="size-1.5 rounded-full bg-warning" aria-label={`Different from the standard (${standard ? "on" : "off"})`} />
                              </Tooltip>
                            ) : (
                              <span className="size-1.5" aria-hidden />
                            )}
                          </>
                        ) : on ? (
                          <span className="inline-flex items-center gap-1 text-success" aria-label={`${name}: allowed`}>
                            <Check className="size-4" />
                          </span>
                        ) : (
                          <span className="inline-flex items-center text-fg-faint" aria-label={`${name}: not allowed`}>
                            <Minus className="size-4" />
                          </span>
                        )}
                      </div>
                    );
                  })}
                </div>
              );
            })}
          </div>
        ))}
      </section>

      {canEdit && (
        <p className="text-xs text-fg-subtle">
          An amber dot marks a choice that differs from the standard access. Everything is recorded in the audit trail.
        </p>
      )}

      {changes.length > 0 && (
        <div className="sticky bottom-4 z-20 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-surface px-4 py-3 shadow-lg" role="region" aria-label="Unsaved changes">
          <div className="min-w-0">
            <p className="text-sm font-medium text-fg">{pluralize(changes.length, "unsaved change")}</p>
            <p className="truncate text-xs text-fg-subtle">
              {changes
                .slice(0, 2)
                .map((c) => `${SHORT[c.role]}: ${c.on ? "can" : "can't"} ${labelOf(c.key).toLowerCase()}`)
                .join(" · ")}
              {changes.length > 2 ? ` · and ${changes.length - 2} more` : ""}
            </p>
          </div>
          <div className="flex items-center gap-2">
            <Button variant="ghost" onClick={discard} disabled={saving}>
              Discard
            </Button>
            <Button variant="primary" onClick={() => void save()} loading={saving}>
              Save changes
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
