"use client";

import * as React from "react";
import { ArrowUpRight, History, Mic, PenLine, RotateCcw, Sparkles, Wand2 } from "lucide-react";
import { Avatar, Button, Tooltip } from "@/components/ui";
import { formatDateTime } from "@/lib/utils";
import {
  canViewChanges,
  changedWhat,
  cleanSummary,
  formatClock,
  recordLabel,
  recordTarget,
  SOURCE_PHRASE,
  type ActivityItem,
} from "./model";

const SOURCE_ICON: Record<string, React.ReactNode> = {
  voice: <Mic />,
  ai: <Sparkles />,
  selection_edit: <Wand2 />,
  restore: <RotateCcw />,
  manual: <PenLine />,
};

/** One line of the activity log: who did what, how, when, with a way into the record and its changes. */
export function ActivityRow({
  item,
  caseNumber,
  labels,
  onOpen,
  onViewChanges,
}: {
  item: ActivityItem;
  caseNumber?: string | null;
  /** Names of the kinds of record, from the server. */
  labels?: Record<string, string>;
  onOpen: (item: ActivityItem) => void;
  onViewChanges: (item: ActivityItem) => void;
}) {
  const sentence = cleanSummary(item, caseNumber);
  const actor = item.actor_name?.trim();
  const startsWithActor = !!actor && sentence.startsWith(actor);
  const rest = startsWithActor ? sentence.slice(actor!.length) : sentence;
  const how = item.source && item.source !== "manual" ? SOURCE_PHRASE[item.source] : null;
  const target = recordTarget(item);
  const changes = canViewChanges(item);
  const kind = recordLabel(item.entity_type, labels);
  const changed = changedWhat(item, sentence);
  const rawName = item.entity_label?.trim();
  // "Client update · Client update" says nothing twice.
  const name = rawName && rawName.toLowerCase() !== kind.toLowerCase() ? rawName : "";

  return (
    <li className="flex gap-3 px-4 py-3 transition-colors hover:bg-surface-muted/70">
      <Avatar name={actor || "CaseSaathi"} size="md" className="mt-0.5" />
      <div className="min-w-0 flex-1">
        <div className="flex items-start justify-between gap-3">
          <p className="min-w-0 text-sm leading-6 text-fg">
            {startsWithActor ? <span className="font-medium">{actor}</span> : null}
            {rest}
          </p>
          <Tooltip content={formatDateTime(item.at)}>
            <time dateTime={item.at} className="tnum shrink-0 pt-0.5 text-xs text-fg-subtle">
              {formatClock(item.at)}
            </time>
          </Tooltip>
        </div>
        <div className="mt-0.5 flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
          <p className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-fg-subtle">
            {(kind || name) && (
              <span className="min-w-0 max-w-full truncate">
                {kind}
                {kind && name ? " · " : ""}
                {name && <span className="text-fg-muted">{name}</span>}
              </span>
            )}
            {how && (
              <span className="inline-flex items-center gap-1 [&_svg]:size-3">
                {SOURCE_ICON[item.source ?? ""]}
                {how}
              </span>
            )}
          </p>
          <div className="-mr-1.5 flex items-center gap-0.5">
            {changes && (
              <Button variant="ghost" size="xs" onClick={() => onViewChanges(item)} className="text-fg-muted">
                <History />
                View changes
              </Button>
            )}
            {target && (
              <Button variant="ghost" size="xs" onClick={() => onOpen(item)} className="text-fg-muted">
                <ArrowUpRight />
                {target.label}
              </Button>
            )}
          </div>
        </div>
        {changed && <p className="mt-1 text-xs text-fg-subtle">Changed: {changed}</p>}
        {item.note && <p className="mt-1 text-xs text-fg-muted">&ldquo;{item.note}&rdquo;</p>}
      </div>
    </li>
  );
}
