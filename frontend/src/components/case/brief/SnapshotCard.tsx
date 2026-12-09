"use client";

import * as React from "react";
import { Check, ListPlus, Pencil } from "lucide-react";
import { cn } from "@/lib/utils";
import { Badge, Button, Card, CardHeader } from "@/components/ui";
import { SmartEditor } from "@/components/editor";
import { SourceBasisBadge, useEditSource, type ChangeSourceKind } from "@/components/case/facts/common";
import { SourceChip } from "@/components/case/facts/SourceChip";
import type { SnapshotItem } from "@/lib/types";

/* -------------------------------------------------------------------------- */
/* Card with an optional inline editor                                        */
/* -------------------------------------------------------------------------- */

export interface CardEdit {
  /** Text shown in the editor (one line per item for lists). */
  initial: string;
  hint?: string;
  /** Save the edited text. Return true when it was saved. */
  onSave: (text: string, source: ChangeSourceKind, note?: string) => Promise<boolean>;
}

export function SnapshotCard({
  title,
  icon,
  tone = "default",
  count,
  edit,
  actions,
  children,
  className,
  id,
}: {
  title: string;
  icon?: React.ReactNode;
  tone?: "default" | "warning";
  count?: number;
  /** Pass only when the person may edit and the content is shown as written. */
  edit?: CardEdit;
  actions?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
  id?: string;
}) {
  const [editing, setEditing] = React.useState(false);
  const [text, setText] = React.useState("");
  const [saving, setSaving] = React.useState(false);
  const source = useEditSource();

  const start = () => {
    setText(edit?.initial ?? "");
    source.reset();
    setEditing(true);
  };

  const save = async () => {
    if (!edit) return;
    const t = source.get();
    setSaving(true);
    const ok = await edit.onSave(text, t.source, t.source === "selection_edit" ? t.note : undefined);
    setSaving(false);
    if (ok) setEditing(false);
  };

  return (
    <Card id={id} className={cn(tone === "warning" && "border-warning-border/80", className)}>
      <CardHeader
        className="py-3"
        icon={icon}
        title={
          <span className="flex items-center gap-2">
            {title}
            {typeof count === "number" && <span className="tnum text-xs font-normal text-fg-subtle">{count}</span>}
          </span>
        }
        actions={
          <>
            {actions}
            {edit && !editing && (
              <Button variant="ghost" size="xs" onClick={start} aria-label={`Edit ${title}`}>
                <Pencil /> Edit
              </Button>
            )}
          </>
        }
      />
      <div className="px-5 py-4">
        {editing && edit ? (
          <div className="space-y-3">
            <SmartEditor
              value={text}
              onChange={setText}
              surface="snapshot"
              language="en"
              minHeight={110}
              autoFocus
              onEditSource={source.track}
              aria-label={title}
            />
            {edit.hint && <p className="text-xs text-fg-subtle">{edit.hint}</p>}
            <div className="flex justify-end gap-2">
              <Button size="sm" variant="ghost" onClick={() => setEditing(false)} disabled={saving}>
                Cancel
              </Button>
              <Button size="sm" variant="primary" onClick={() => void save()} loading={saving} disabled={text.trim() === edit.initial.trim()}>
                Save
              </Button>
            </div>
          </div>
        ) : (
          children
        )}
      </div>
    </Card>
  );
}

/* -------------------------------------------------------------------------- */
/* Content renderers                                                          */
/* -------------------------------------------------------------------------- */

export function Empty({ children }: { children: React.ReactNode }) {
  return <p className="text-sm text-fg-subtle">{children}</p>;
}

export function BulletList({ items, empty, langTag }: { items: string[]; empty: string; langTag?: string }) {
  if (!items.length) return <Empty>{empty}</Empty>;
  return (
    <ul lang={langTag} className="space-y-2">
      {items.map((it, i) => (
        <li key={i} className="flex gap-2.5 text-base leading-relaxed text-fg">
          <span className="mt-[0.6rem] size-1.5 shrink-0 rounded-full bg-fg-faint" aria-hidden />
          <span className="min-w-0">{it}</span>
        </li>
      ))}
    </ul>
  );
}

/** Statements with where they came from. */
export function ItemList({
  items,
  consultationId,
  empty,
  langTag,
}: {
  items: SnapshotItem[];
  consultationId?: string | null;
  empty: string;
  langTag?: string;
}) {
  if (!items.length) return <Empty>{empty}</Empty>;
  return (
    <ul lang={langTag} className="divide-y divide-border">
      {items.map((it, i) => (
        <li key={i} className="py-3 first:pt-0 last:pb-0">
          <p className="text-base leading-relaxed text-fg">{it.statement}</p>
          <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
            {it.source_segment_id ? (
              <SourceChip consultationId={consultationId} segmentId={it.source_segment_id} startTime={it.start_time} />
            ) : null}
            {it.resolution ? (
              <Badge tone={it.resolution.status === "received" ? "success" : "neutral"} size="sm">
                {it.resolution.status === "received" ? "Received" : "Not needed"}
              </Badge>
            ) : (
              <SourceBasisBadge basis={it.source_basis} />
            )}
          </div>
        </li>
      ))}
    </ul>
  );
}

/** Next steps proposed from the consultation. Each can become a task with one click. */
export function SuggestedStepList({
  items,
  titles,
  existingTitles,
  canAdd,
  onAdd,
  empty,
  langTag,
}: {
  items: string[];
  /** The task titles as recorded (tasks are always added in the written language, even when reading a translation). */
  titles?: string[];
  existingTitles: Set<string>;
  canAdd: boolean;
  onAdd: (title: string) => Promise<void>;
  empty: string;
  langTag?: string;
}) {
  const [busy, setBusy] = React.useState<string | null>(null);
  if (!items.length) return <Empty>{empty}</Empty>;
  return (
    <ul lang={langTag} className="space-y-2.5">
      {items.map((it, i) => {
        const title = titles?.[i] ?? it;
        const added = existingTitles.has(title.trim().toLowerCase());
        return (
          <li key={i} className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1.5">
            <span className="min-w-0 flex-1 text-base leading-relaxed text-fg">{it}</span>
            {added ? (
              <Badge tone="success" size="sm">
                <Check /> In your tasks
              </Badge>
            ) : canAdd ? (
              <Button
                size="xs"
                variant="secondary"
                loading={busy === title}
                onClick={async () => {
                  setBusy(title);
                  try {
                    await onAdd(title);
                  } finally {
                    setBusy(null);
                  }
                }}
              >
                <ListPlus /> Add to tasks
              </Button>
            ) : null}
          </li>
        );
      })}
    </ul>
  );
}
