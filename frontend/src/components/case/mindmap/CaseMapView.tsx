"use client";

import * as React from "react";
import {
  Background,
  BackgroundVariant,
  Controls,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
  type EdgeTypes,
  type NodeTypes,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { ChevronDown, ChevronUp, Loader2, Mic, Network, Search, Sparkles, X } from "lucide-react";
import { apiFetch, errorMessage } from "@/lib/api";
import { useApi } from "@/lib/data";
import { cn } from "@/lib/utils";
import { useAuth } from "@/context/AuthContext";
import { Button, EmptyState, Notice, Skeleton, toast } from "@/components/ui";
import { AiLabel } from "@/components/common/AiLabel";
import { DictateButton } from "@/components/voice";
import { useCase } from "../CaseContext";
import { SectionActions } from "../SectionActions";
import { linkParams } from "../assistant/sources";
import type { SectionId } from "../sections";
import { DetailPanel } from "./DetailPanel";
import { MapFocusContext, type MapFocus } from "./focus";
import { Hulls } from "./Hulls";
import { MapEdgeView, type MapFlowEdge } from "./MapEdge";
import { MapNodeView, type MapFlowNode } from "./MapNode";
import { CASE_H, CASE_W, layoutMap, type Pod } from "./layout";
import { CLUSTER_TONE, EDGE_STYLE, TONE_DOT } from "./palette";
import type { CaseMapData, ClusterId, MapLink } from "./types";

const nodeTypes: NodeTypes = { mapNode: MapNodeView };
const edgeTypes: EdgeTypes = { mapEdge: MapEdgeView };

function matchesQuery(text: string, query: string): boolean {
  const q = query.toLowerCase().split(/\s+/).filter(Boolean);
  const t = text.toLowerCase();
  return q.every((w) => t.includes(w));
}

/* -------------------------------------------------------------------------- */
/* Legend                                                                      */
/* -------------------------------------------------------------------------- */

const STATUS_KEY: { label: string; color: string }[] = [
  { label: "Verified or on file", color: TONE_DOT.success },
  { label: "Needs checking", color: TONE_DOT.warning },
  { label: "Overdue or missing", color: TONE_DOT.danger },
  { label: "Upcoming", color: TONE_DOT.info },
];

function Legend({ kinds }: { kinds: CaseMapData["edge_kinds"] }) {
  const [open, setOpen] = React.useState(false);
  React.useEffect(() => {
    try {
      if (localStorage.getItem("casesaathi:map-legend") === "open") setOpen(true);
    } catch {}
  }, []);
  const toggle = () => {
    setOpen((o) => {
      try {
        localStorage.setItem("casesaathi:map-legend", o ? "closed" : "open");
      } catch {}
      return !o;
    });
  };
  return (
    <div className="absolute bottom-3 left-14 z-20 rounded-xl border border-border bg-surface/95 shadow-sm backdrop-blur-sm">
      <button
        type="button"
        onClick={toggle}
        aria-expanded={open}
        className="flex w-full items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-medium text-fg-muted hover:text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/60"
      >
        How to read the map
        {open ? <ChevronDown className="ml-auto size-3.5" aria-hidden /> : <ChevronUp className="ml-auto size-3.5" aria-hidden />}
      </button>
      {open && (
        <div className="flex gap-x-8 border-t border-border px-3 pb-3 pt-2.5">
          <ul className="space-y-1">
            {kinds.map((k) => {
              const st = EDGE_STYLE[k.kind];
              return (
                <li key={k.kind} className="flex items-center gap-2 text-xs text-fg-muted" title={st.hint}>
                  <svg width="26" height="8" aria-hidden className="shrink-0">
                    <line x1="1" y1="4" x2="25" y2="4" stroke={st.color} strokeWidth="2" strokeDasharray={st.dash} strokeLinecap="round" />
                  </svg>
                  {k.label}
                </li>
              );
            })}
          </ul>
          <div className="space-y-1">
            {STATUS_KEY.map((s) => (
              <p key={s.label} className="flex items-center gap-2 text-xs text-fg-muted">
                <span className="size-2 rounded-full" style={{ backgroundColor: s.color }} aria-hidden />
                {s.label}
              </p>
            ))}
            <p className="max-w-[170px] pt-1 text-2xs leading-4 text-fg-subtle">Hover a card to see its links. Click it for details.</p>
          </div>
        </div>
      )}
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* Canvas                                                                      */
/* -------------------------------------------------------------------------- */

function MapCanvas({ data, status }: { data: CaseMapData; status?: React.ReactNode }) {
  const { setSection, openAssistant } = useCase();
  const { fitView } = useReactFlow();
  const layout = React.useMemo(() => layoutMap(data), [data]);

  const [selectedId, setSelectedId] = React.useState<string | null>(null);
  const [hoverId, setHoverId] = React.useState<string | null>(null);
  const [query, setQuery] = React.useState("");
  const [hidden, setHidden] = React.useState<Set<string>>(new Set());
  const wrapperRef = React.useRef<HTMLDivElement>(null);
  const toolbarRef = React.useRef<HTMLDivElement>(null);

  // The map is the point of this page: bring it up under the top bar the first time it appears.
  React.useEffect(() => {
    const el = toolbarRef.current;
    if (!el) return;
    const top = el.getBoundingClientRect().top;
    // Only on laptop-sized screens: on a phone or tablet the whole page is the map and the title should stay in view.
    if (window.innerWidth >= 1024 && top > window.innerHeight * 0.3) el.scrollIntoView({ block: "start", behavior: "smooth" });
  }, []);

  const byId = React.useMemo(() => new Map(data.nodes.map((n) => [n.id, n])), [data.nodes]);
  const neighbours = React.useMemo(() => {
    const m = new Map<string, Set<string>>();
    for (const e of data.edges) {
      if (!m.has(e.source)) m.set(e.source, new Set());
      if (!m.has(e.target)) m.set(e.target, new Set());
      m.get(e.source)!.add(e.target);
      m.get(e.target)!.add(e.source);
    }
    return m;
  }, [data.edges]);

  // A node that no longer exists (after refreshing the map) cannot stay selected.
  React.useEffect(() => {
    if (selectedId && !byId.has(selectedId)) setSelectedId(null);
  }, [byId, selectedId]);

  const matches = React.useMemo(() => {
    const q = query.trim();
    if (!q) return null;
    return new Set(data.nodes.filter((n) => matchesQuery(`${n.label} ${n.sublabel} ${n.detail}`, q)).map((n) => n.id));
  }, [data.nodes, query]);

  const focusId = hoverId ?? selectedId;
  const litSet = React.useMemo(() => (focusId ? new Set([focusId, ...Array.from(neighbours.get(focusId) ?? [])]) : null), [focusId, neighbours]);
  const focusCluster = focusId ? (byId.get(focusId)?.cluster ?? null) : null;

  const onHover = React.useCallback((id: string | null) => setHoverId(id), []);
  const onPick = React.useCallback((id: string) => setSelectedId((cur) => (cur === id ? null : id)), []);

  const focus = React.useMemo<MapFocus>(() => ({ focusId, selectedId, litSet, matches }), [focusId, selectedId, litSet, matches]);

  const nodes = React.useMemo<MapFlowNode[]>(
    () =>
      data.nodes.map((n) => {
        const pos = layout.positions.get(n.id) ?? { x: -CASE_W / 2, y: -CASE_H / 2 };
        return {
          id: n.id,
          type: "mapNode" as const,
          position: pos,
          hidden: n.cluster !== "case" && hidden.has(n.cluster),
          draggable: false,
          selectable: false,
          focusable: false,
          data: { node: n, onHover, onPick },
        };
      }),
    [data.nodes, layout, hidden, onHover, onPick],
  );

  const edges = React.useMemo<MapFlowEdge[]>(
    () =>
      data.edges.map((e) => {
        const s = byId.get(e.source);
        const t = byId.get(e.target);
        const isHidden = (n?: { cluster: string }) => !!n && n.cluster !== "case" && hidden.has(n.cluster);
        return {
          id: e.id,
          source: e.source,
          target: e.target,
          type: "mapEdge" as const,
          hidden: isHidden(s) || isHidden(t),
          selectable: false,
          focusable: false,
          data: { kind: e.kind, label: e.label, cross: s?.cluster !== t?.cluster },
        };
      }),
    [data.edges, byId, hidden],
  );

  // Frame what is visible whenever the map or the cluster filter changes.
  const hiddenKey = Array.from(hidden).sort().join(",");
  React.useEffect(() => {
    const id = window.setTimeout(() => void fitView({ padding: 0.1, duration: 450, maxZoom: 1.05 }), 80);
    return () => window.clearTimeout(id);
  }, [fitView, data.generated_at, data.nodes.length, hiddenKey]);

  const frameNodes = React.useCallback(
    (ids: string[], opts?: { maxZoom?: number; padding?: number }) => {
      const list = ids.filter((id) => byId.has(id)).map((id) => ({ id }));
      if (list.length) void fitView({ nodes: list, padding: opts?.padding ?? 0.35, maxZoom: opts?.maxZoom ?? 1, duration: 500 });
    },
    [byId, fitView],
  );

  const onFramePod = React.useCallback(
    (pod: Pod) => {
      void fitView({ nodes: pod.ids.map((id) => ({ id })), padding: 0.25, maxZoom: 0.95, duration: 550 });
    },
    [fitView],
  );

  const toggleCluster = (id: ClusterId) =>
    setHidden((cur) => {
      const next = new Set(cur);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const open = (link: MapLink) => setSection(link.section as SectionId, linkParams(link.params));
  const selected = selectedId ? byId.get(selectedId) : null;

  const matchCount = matches ? Array.from(matches).filter((id) => !hidden.has(byId.get(id)?.cluster ?? "")).length : 0;
  const total = data.nodes.length;

  return (
    <div className="flex min-w-0 flex-col gap-3">
      {/* Find and filter */}
      <div ref={toolbarRef} className="flex scroll-mt-[140px] flex-wrap items-center gap-x-3 gap-y-2">
        <div role="group" aria-label="Show or hide groups" className="flex flex-wrap items-center gap-1.5">
          {data.clusters.map((c) => {
            const tone = CLUSTER_TONE[c.id];
            const off = hidden.has(c.id);
            return (
              <button
                key={c.id}
                type="button"
                aria-pressed={!off}
                onClick={() => toggleCluster(c.id)}
                className={cn(
                  "inline-flex h-8 items-center gap-1.5 rounded-full border px-3 text-xs font-medium transition-colors",
                  "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/60",
                  off ? "border-dashed border-border-strong bg-transparent text-fg-subtle hover:bg-surface-sunken" : "text-fg hover:brightness-[0.98]",
                )}
                style={off ? undefined : { backgroundColor: tone.soft, borderColor: tone.border }}
              >
                <span className="size-2 rounded-full" style={{ backgroundColor: off ? "#CBD5E1" : tone.accent }} aria-hidden />
                <span className={off ? "line-through decoration-fg-faint" : undefined}>{c.label}</span>
                <span className="tnum text-fg-subtle">{c.count}</span>
              </button>
            );
          })}
          {hidden.size > 0 && (
            <button type="button" onClick={() => setHidden(new Set())} className="px-1.5 text-xs text-primary hover:underline">
              Show all
            </button>
          )}
        </div>
        {status && <div className="ml-auto flex items-center">{status}</div>}
      </div>

      {/* Canvas */}
      <div
        ref={wrapperRef}
        className="relative h-[calc(100vh-250px)] min-h-[520px] overflow-hidden rounded-xl border border-border bg-canvas"
        onKeyDown={(e) => {
          if (e.key === "Escape" && selectedId) setSelectedId(null);
        }}
      >
        <div className="absolute left-3 top-3 z-20 flex items-center gap-2">
        <div className="relative w-64 sm:w-72">
          <Search className="pointer-events-none absolute left-3 top-1/2 z-10 size-4 -translate-y-1/2 text-fg-subtle" aria-hidden />
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && matches?.size) frameNodes(Array.from(matches), { maxZoom: 1.1, padding: 0.4 });
              if (e.key === "Escape") setQuery("");
            }}
            placeholder="Find a person, fact, paper or date"
            aria-label="Find on the map"
            className="h-9 w-full rounded-lg border border-border-strong/80 bg-surface/95 backdrop-blur-sm pl-9 pr-16 text-base text-fg shadow-xs placeholder:text-fg-faint hover:border-border-strong focus:border-primary focus:outline-none focus:shadow-focus"
          />
          <span className="absolute right-1.5 top-1/2 flex -translate-y-1/2 items-center gap-0.5">
            {query && (
              <button type="button" onClick={() => setQuery("")} aria-label="Clear search" className="rounded p-1 text-fg-subtle hover:bg-surface-sunken hover:text-fg">
                <X className="size-3.5" />
              </button>
            )}
            <DictateButton size="xs" tooltip="Say what to find" onText={(t) => setQuery(t.replace(/[.?!]+$/, ""))} />
          </span>
        </div>
        {matches && (
          <span className="tnum rounded-md bg-surface/90 px-2 py-1 text-xs text-fg-subtle shadow-xs" aria-live="polite">
            {matchCount === 0 ? "Nothing matches" : `${matchCount} of ${total} match`}
          </span>
        )}
        </div>
        <MapFocusContext.Provider value={focus}>
        <ReactFlow
          nodes={nodes}
          edges={edges}
          nodeTypes={nodeTypes}
          edgeTypes={edgeTypes}
          onPaneClick={() => setSelectedId(null)}
          minZoom={0.1}
          maxZoom={1.6}
          fitView
          fitViewOptions={{ padding: 0.1, maxZoom: 1.05 }}
          nodesDraggable={false}
          nodesConnectable={false}
          elementsSelectable={false}
                    aria-label="Map of the case"
        >
          <Background variant={BackgroundVariant.Dots} gap={26} size={1.2} color="#D5DCE6" />
          <Hulls layout={layout} clusters={data.clusters} hidden={hidden} focusCluster={focusCluster} onFrame={onFramePod} />
          <Controls
            showInteractive={false}
            position="bottom-left"
            className="!m-3 overflow-hidden !rounded-lg !border !border-border !bg-surface !shadow-sm [&>button]:!h-8 [&>button]:!w-8 [&>button]:!border-border [&>button]:!bg-surface [&>button]:!text-fg-muted hover:[&>button]:!bg-surface-sunken"
          />
        </ReactFlow>
        </MapFocusContext.Provider>

        <Legend kinds={data.edge_kinds} />

        {selected && (
          <DetailPanel
            node={selected}
            map={data}
            onClose={() => setSelectedId(null)}
            onSelect={(id) => {
              const n = byId.get(id);
              if (n && n.cluster !== "case" && hidden.has(n.cluster)) toggleCluster(n.cluster as ClusterId);
              setSelectedId(id);
              frameNodes([id, ...Array.from(neighbours.get(id) ?? [])], { maxZoom: 0.95, padding: 0.3 });
            }}
            onOpen={open}
            onAsk={(q) => openAssistant(q)}
          />
        )}
      </div>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* Section                                                                     */
/* -------------------------------------------------------------------------- */

export function CaseMapView() {
  const { caseId, setSection } = useCase();
  const { user } = useAuth();
  const { data, error, isLoading, mutate } = useApi<CaseMapData>(`/api/cases/${caseId}/map`);
  const [organising, setOrganising] = React.useState(false);
  const canOrganise = user?.role === "senior_advocate" || user?.role === "junior_advocate";

  const organise = async () => {
    setOrganising(true);
    try {
      const res = await apiFetch<CaseMapData>(`/api/cases/${caseId}/map/enrich`, { method: "POST", timeoutMs: 240_000 });
      await mutate(res, { revalidate: false });
      const n = res.nodes.filter((x) => x.type === "issue").length;
      toast.success(n ? `${n} key issue${n === 1 ? "" : "s"} organised` : "Nothing to organise yet", {
        description: n ? "Facts are now tied to the issues they support." : "Add facts or confirm a consultation summary first.",
      });
    } catch (err) {
      toast.error("Couldn't organise the issues", { description: errorMessage(err) });
    } finally {
      setOrganising(false);
    }
  };

  const organised = data?.organised;
  const actions = canOrganise && data ? (
    <SectionActions>
      <Button variant={organised?.done && !organised.stale ? "secondary" : "primary"} onClick={() => void organise()} disabled={organising}>
        {organising ? <Loader2 className="animate-spin" /> : <Sparkles />}
        {organising ? "Organising…" : organised?.done ? (organised.stale ? "Update issues" : "Re-organise issues") : "Organise issues"}
      </Button>
    </SectionActions>
  ) : null;
  const status = organising ? (
    <span className="inline-flex items-center gap-1.5 text-xs text-fg-subtle" role="status">
      <Loader2 className="size-3.5 animate-spin" aria-hidden /> Reading the verified record. This can take a few seconds…
    </span>
  ) : organised?.done ? (
    <span className="inline-flex items-center gap-2 text-xs text-fg-subtle">
      Issues organised
      {organised.ai_assisted && <AiLabel />}
    </span>
  ) : null;

  if (isLoading && !data) {
    return (
      <div className="space-y-3" aria-busy="true">
        <div className="flex gap-2">
          <Skeleton className="h-8 w-28 rounded-full" />
          <Skeleton className="h-8 w-28 rounded-full" />
          <Skeleton className="h-8 w-28 rounded-full" />
          <Skeleton className="h-8 w-28 rounded-full" />
        </div>
        <div className="relative flex h-[calc(100vh-250px)] min-h-[520px] items-center justify-center rounded-xl border border-border bg-canvas">
          <div className="flex items-center gap-2 text-sm text-fg-subtle" role="status">
            <Loader2 className="size-4 animate-spin" aria-hidden /> Mapping this matter…
          </div>
        </div>
      </div>
    );
  }

  if (error && !data) {
    return (
      <Notice
        tone="danger"
        title="The map couldn't be loaded"
        action={
          <Button size="sm" variant="secondary" onClick={() => void mutate()}>
            Try again
          </Button>
        }
      >
        {error.message || "Check your connection and try again."}
      </Notice>
    );
  }

  if (!data) return null;

  const substantive = data.nodes.filter((n) => !["case", "advocate", "court", "judge", "client"].includes(n.type));
  if (substantive.length === 0) {
    return (
      <EmptyState
        icon={<Network />}
        title="Nothing to map yet"
        description="The map fills in as you record consultations, add facts and documents, set hearings and create tasks."
        action={
          <Button variant="primary" onClick={() => setSection("consultations", { start: "1" })}>
            <Mic /> Record a consultation
          </Button>
        }
      />
    );
  }

  return (
    <>
      {actions}
      {data.organised.stale && (
        <Notice tone="info" className="mb-3" title="Facts have changed since the issues were organised">
          Choose Update issues to refresh how facts are tied to issues.
        </Notice>
      )}
      <MapCanvas data={data} status={status} />
    </>
  );
}

export default function MapSection() {
  return (
    <ReactFlowProvider>
      <CaseMapView />
    </ReactFlowProvider>
  );
}
