"use client";

import * as React from "react";
import { ArrowLeft, ArrowRight, ArrowUpRight, ChevronRight, MessageSquareText, X } from "lucide-react";
import { cn, formatDate } from "@/lib/utils";
import { Button } from "@/components/ui";
import { AiLabel } from "@/components/common/AiLabel";
import { getSection } from "../sections";
import { CLUSTER_TONE, NODE_ICON, NODE_TYPE_LABEL, TONE_BADGE, statusTone } from "./palette";
import type { CaseMapData, MapLink, MapNode } from "./types";

/** A plain-language question about a node, for the case assistant. */
export function questionFor(n: MapNode): string {
  const name = n.label.replace(/…$/, "");
  switch (n.type) {
    case "client":
    case "opposite_party":
    case "party":
    case "witness":
    case "counsel":
    case "official":
    case "person":
    case "police_station":
      return `What do the records say about ${name}?`;
    case "advocate":
      return `What is ${name} handling on this case?`;
    case "judge":
      return `What has ${name} directed so far?`;
    case "court":
      return "What is the status of this case in court?";
    case "issue":
      return `What do the records say about this issue: ${name}?`;
    case "claim":
    case "opposing_claim":
    case "contradiction":
      return `What do the records say about this: ${name}?`;
    case "relief":
      return `What do the records say about the relief sought: ${name}?`;
    case "fact":
    case "evidence":
      return `Which records support this: ${name}?`;
    case "document":
      return `What does ${name} say?`;
    case "consultation":
      return `What was discussed in the ${name.toLowerCase()}?`;
    case "event":
      return `What happened: ${name}?`;
    case "hearing":
      return `What happened or is planned at the ${name.toLowerCase().replace("hearing · ", "hearing on ")}?`;
    case "task":
      return `Why is this task needed: ${name}?`;
    case "handover":
      return "What are the instructions in the handover?";
    case "client_update":
      return "What did we last tell the client?";
    case "gap":
      return `What do we still need, and why: ${name}?`;
    case "risk":
      return `What needs attention here: ${name}?`;
    default:
      return `What do the records say about ${name}?`;
  }
}

function sourceLink(n: MapNode): MapLink | null {
  const s = n.source;
  if (!s.id) return null;
  if (s.type === "transcript") return { section: "consultations", params: { session: s.id } };
  if (s.type === "document") return { section: "documents", params: { doc: s.id } };
  if (s.type === "brief") return { section: "brief", params: {} };
  return null;
}

export function DetailPanel({
  node,
  map,
  onSelect,
  onClose,
  onOpen,
  onAsk,
}: {
  node: MapNode;
  map: CaseMapData;
  onSelect: (id: string) => void;
  onClose: () => void;
  onOpen: (link: MapLink) => void;
  onAsk: (question: string) => void;
}) {
  const tone = node.cluster === "case" ? { accent: "#1E3A5F", soft: "#E8EDF4", border: "#C5D0E0" } : CLUSTER_TONE[node.cluster];
  const Icon = NODE_ICON[node.type] ?? NODE_ICON.more;
  const [showAll, setShowAll] = React.useState(false);
  React.useEffect(() => setShowAll(false), [node.id]);

  const byId = React.useMemo(() => new Map(map.nodes.map((n) => [n.id, n])), [map.nodes]);
  const links = React.useMemo(
    () =>
      map.edges
        .filter((e) => e.source === node.id || e.target === node.id)
        .map((e) => {
          const out = e.source === node.id;
          return { id: e.id, other: byId.get(out ? e.target : e.source)!, label: e.label, out };
        })
        .filter((l) => l.other)
        .sort((a, b) => a.other.cluster.localeCompare(b.other.cluster) || a.other.label.localeCompare(b.other.label)),
    [map.edges, node.id, byId],
  );
  const shown = showAll ? links : links.slice(0, 7);
  const section = node.link ? getSection(node.link.section as never) : null;
  const src = sourceLink(node);
  const body = node.detail.trim() === node.label.trim() ? "" : node.detail;
  const assisted = node.type === "issue" && map.organised.ai_assisted;
  const showSource = node.source.type !== "derived" && !!node.source.label && node.source.label !== node.label && !(node.record && node.source.id === node.record.id);

  return (
    <aside
      aria-label={`Details: ${node.label}`}
      className="absolute inset-y-0 right-0 z-30 flex w-full flex-col border-l border-border bg-surface shadow-xl sm:w-[380px]"
    >
      <div className="flex shrink-0 items-start gap-3 border-b border-border px-5 pb-4 pt-4">
        <span className="flex size-9 shrink-0 items-center justify-center rounded-lg" style={{ backgroundColor: tone.soft }}>
          <Icon className="size-[18px]" style={{ color: tone.accent }} strokeWidth={1.9} aria-hidden />
        </span>
        <div className="min-w-0 flex-1">
          <p className="text-2xs font-semibold uppercase tracking-wider text-fg-subtle">{NODE_TYPE_LABEL[node.type] ?? "Record"}</p>
          <h3 className="mt-0.5 break-words text-md font-semibold leading-snug text-fg">{node.label}</h3>
          {(node.status_label || node.date) && (
            <div className="mt-2 flex flex-wrap items-center gap-2">
              {node.status_label && (
                <span className={cn("inline-flex h-5 items-center rounded-full border px-2 text-2xs font-medium", TONE_BADGE[statusTone(node.status)])}>{node.status_label}</span>
              )}
              {node.date && <span className="tnum text-xs text-fg-subtle">{formatDate(node.date)}</span>}
            </div>
          )}
        </div>
        <Button variant="ghost" size="icon-sm" onClick={onClose} aria-label="Close details" className="-mr-1.5 -mt-1">
          <X />
        </Button>
      </div>

      <div className="scroll-thin min-h-0 flex-1 space-y-5 overflow-y-auto px-5 py-4">
        {body && <p className="whitespace-pre-line text-sm leading-relaxed text-fg">{body}</p>}
        {!body && node.sublabel && <p className="text-sm text-fg-muted">{node.sublabel}</p>}

        {showSource && (
          <div>
            <p className="text-2xs font-semibold uppercase tracking-wider text-fg-subtle">Source</p>
            <div className="mt-1 flex flex-wrap items-center gap-x-2 text-sm text-fg-muted">
              <span>
                {node.source.label}
                {node.source.location ? ` · ${node.source.location}` : ""}
              </span>
              {src && (
                <button type="button" onClick={() => onOpen(src)} className="inline-flex items-center gap-0.5 text-primary hover:underline">
                  Open source <ArrowUpRight className="size-3.5" aria-hidden />
                </button>
              )}
            </div>
          </div>
        )}

        {links.length > 0 && (
          <div>
            <p className="text-2xs font-semibold uppercase tracking-wider text-fg-subtle">Connected to</p>
            <ul className="mt-1.5 space-y-0.5">
              {shown.map((l) => {
                const t = l.other.cluster === "case" ? { accent: "#1E3A5F" } : CLUSTER_TONE[l.other.cluster];
                return (
                  <li key={l.id}>
                    <button
                      type="button"
                      onClick={() => onSelect(l.other.id)}
                      className="group flex w-full items-start gap-2 rounded-md px-2 py-1.5 text-left transition-colors hover:bg-surface-sunken focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/60"
                    >
                      <span className="mt-1.5 size-1.5 shrink-0 rounded-full" style={{ backgroundColor: t.accent }} aria-hidden />
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-sm text-fg">{l.other.label}</span>
                        <span className="flex items-center gap-1 text-xs text-fg-subtle">
                          {l.out ? <ArrowRight className="size-3" aria-label="to" /> : <ArrowLeft className="size-3" aria-label="from" />}
                          {l.label}
                        </span>
                      </span>
                      <ChevronRight className="mt-1 size-3.5 shrink-0 text-fg-faint group-hover:text-fg-muted" aria-hidden />
                    </button>
                  </li>
                );
              })}
            </ul>
            {links.length > 7 && (
              <button type="button" onClick={() => setShowAll((v) => !v)} className="mt-1 px-2 text-xs text-primary hover:underline">
                {showAll ? "Show fewer" : `Show all ${links.length}`}
              </button>
            )}
          </div>
        )}

        {assisted && <AiLabel />}
      </div>

      <div className="flex shrink-0 flex-wrap items-center gap-2 border-t border-border bg-surface-muted/70 px-5 py-3">
        <Button variant="primary" size="sm" onClick={() => onAsk(questionFor(node))}>
          <MessageSquareText /> Ask about this
        </Button>
        {node.link && section && (
          <Button variant="secondary" size="sm" onClick={() => onOpen(node.link!)}>
            Open in {section.label}
            <ArrowUpRight />
          </Button>
        )}
      </div>
    </aside>
  );
}
