"use client";

import * as React from "react";
import { Handle, Position, useStore, type Node, type NodeProps } from "@xyflow/react";
import { cn } from "@/lib/utils";
import { useMapFocus } from "./focus";
import { CASE_H, CASE_W, NODE_H, NODE_W } from "./layout";
import { CLUSTER_TONE, NODE_ICON, NODE_TYPE_LABEL, TONE_DOT, statusTone } from "./palette";
import type { MapNode } from "./types";

export interface MapNodeData extends Record<string, unknown> {
  node: MapNode;
  onHover: (id: string | null) => void;
  onPick: (id: string) => void;
}

export type MapFlowNode = Node<MapNodeData, "mapNode">;

const hiddenHandle: React.CSSProperties = { opacity: 0, pointerEvents: "none", width: 1, height: 1, minWidth: 1, minHeight: 1 };

/** Below this zoom normal card text cannot be read, so cards switch to a large one-line label (still readable zoomed out). */
const TILE_ZOOM = 0.52;

export const MapNodeView = React.memo(function MapNodeView({ data }: NodeProps<MapFlowNode>) {
  const { node } = data;
  const focus = useMapFocus();
  const selected = focus.selectedId === node.id;
  const lit = !!focus.litSet?.has(node.id);
  const dimmed = focus.litSet ? !focus.litSet.has(node.id) : focus.matches ? !focus.matches.has(node.id) : false;
  const matched = !!focus.matches?.has(node.id);
  const tile = useStore((s) => s.transform[2] < TILE_ZOOM);
  const isCase = node.cluster === "case";
  const tone = node.cluster === "case" ? null : CLUSTER_TONE[node.cluster];
  const Icon = NODE_ICON[node.type] ?? NODE_ICON.more;
  const dot = node.status ? TONE_DOT[statusTone(node.status)] : null;
  const isMore = node.type === "more";

  const activate = () => data.onPick(node.id);
  const aria = [NODE_TYPE_LABEL[node.type] ?? "Record", node.label, node.status_label, node.sublabel].filter(Boolean).join(", ");

  return (
    <div
      role="button"
      tabIndex={0}
      aria-label={aria}
      aria-pressed={selected}
      onClick={activate}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          activate();
        }
      }}
      onMouseEnter={() => data.onHover(node.id)}
      onMouseLeave={() => data.onHover(null)}
      onFocus={() => data.onHover(node.id)}
      onBlur={() => data.onHover(null)}
      className={cn(
        "group pointer-events-auto relative cursor-pointer select-none rounded-xl border text-left outline-none transition-[opacity,box-shadow,border-color] duration-200",
        "focus-visible:ring-2 focus-visible:ring-primary/60 focus-visible:ring-offset-1",
        isCase ? "bg-navy text-fg-inverse" : "bg-surface hover:shadow-md",
        isMore && "border-dashed bg-surface-muted",
        dimmed && !selected && "opacity-[0.22]",
        matched && !selected && "ring-2 ring-navy-slate/45 ring-offset-1",
        selected ? "border-primary shadow-[0_6px_20px_rgba(37,99,235,0.18)]" : "shadow-[0_1px_2px_rgba(15,23,42,0.07)]",
        lit && !selected && !isCase && "shadow-md",
      )}
      style={{
        width: isCase ? CASE_W : NODE_W,
        minHeight: isCase ? CASE_H : NODE_H,
        borderColor: selected ? undefined : isCase ? "#1E3A5F" : tone?.border,
        borderWidth: selected ? 2 : 1,
      }}
    >
      <Handle type="target" position={Position.Top} isConnectable={false} style={hiddenHandle} />
      <Handle type="source" position={Position.Bottom} isConnectable={false} style={hiddenHandle} />
      <div className={cn("flex items-center gap-2.5", isCase ? "px-4 py-3.5" : "px-2.5 py-2", tile && isCase && "justify-center")} style={tile ? { minHeight: isCase ? CASE_H : NODE_H } : undefined}>
        <span
          className={cn("flex shrink-0 items-center justify-center rounded-lg", isCase ? "size-10 bg-white/10" : "size-8", tile && (isCase ? "hidden" : "size-9"))}
          style={isCase ? undefined : { backgroundColor: tone?.soft }}
        >
          <Icon className={cn(isCase ? "size-5 text-white" : "size-4", tile && (isCase ? "size-8" : "size-5"))} style={isCase ? undefined : { color: tone?.accent }} strokeWidth={1.9} aria-hidden />
        </span>
        <span className="min-w-0 flex-1">
          <span
            className={cn(
              "block font-medium",
              isCase ? "line-clamp-2 text-[15px] leading-5 text-white" : "line-clamp-2 text-[12.5px] leading-[16px] text-fg",
              tile && isCase && "text-[26px] font-semibold leading-8",
              tile && !isCase && "line-clamp-2 text-[20px] font-semibold leading-[23px]",
            )}
            title={node.label}
          >
            {node.label}
          </span>
          {node.sublabel && !tile && (
            <span className={cn("mt-0.5 block truncate text-[11px] leading-4", isCase ? "text-slate-300" : "text-fg-subtle")}>{node.sublabel}</span>
          )}
        </span>
      </div>
      {dot && !isCase && (
        <span
          className="absolute right-2 top-2 size-2 rounded-full ring-2 ring-surface"
          style={{ backgroundColor: dot }}
          title={node.status_label ?? undefined}
          aria-hidden
        />
      )}
    </div>
  );
});
