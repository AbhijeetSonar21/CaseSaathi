"use client";

import * as React from "react";
import { BaseEdge, EdgeLabelRenderer, useInternalNode, type Edge, type EdgeProps, type InternalNode } from "@xyflow/react";
import { useMapFocus } from "./focus";
import { EDGE_STYLE } from "./palette";
import type { EdgeKind } from "./types";

export interface MapEdgeData extends Record<string, unknown> {
  kind: EdgeKind;
  label: string;
  /** Joins two clusters (drawn lighter at rest). */
  cross: boolean;
}

export type MapFlowEdge = Edge<MapEdgeData, "mapEdge">;

function rectOf(n: InternalNode) {
  const w = n.measured.width ?? 0;
  const h = n.measured.height ?? 0;
  const { x, y } = n.internals.positionAbsolute;
  return { cx: x + w / 2, cy: y + h / 2, hw: w / 2, hh: h / 2 };
}

/** Point where the line from this rect's centre to (tx, ty) leaves the rect. */
function borderPoint(r: { cx: number; cy: number; hw: number; hh: number }, tx: number, ty: number) {
  const dx = tx - r.cx;
  const dy = ty - r.cy;
  if (!dx && !dy) return { x: r.cx, y: r.cy };
  const k = Math.min(dx ? r.hw / Math.abs(dx) : Infinity, dy ? r.hh / Math.abs(dy) : Infinity);
  return { x: r.cx + dx * k, y: r.cy + dy * k };
}

function hash(s: string) {
  let h = 0;
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) | 0;
  return h;
}

export const MapEdgeView = React.memo(function MapEdgeView({ id, source, target, data }: EdgeProps<MapFlowEdge>) {
  const s = useInternalNode(source);
  const t = useInternalNode(target);
  const focus = useMapFocus();
  if (!s || !t || !data) return null;
  // Touches the node in focus, or sits outside what is in focus / matched.
  const lit = !!focus.focusId && (source === focus.focusId || target === focus.focusId);
  const dimmed = focus.focusId ? !lit : focus.matches ? !(focus.matches.has(source) && focus.matches.has(target)) : false;
  const a = rectOf(s);
  const b = rectOf(t);
  const p1 = borderPoint(a, b.cx, b.cy);
  const p2 = borderPoint(b, a.cx, a.cy);
  const style = EDGE_STYLE[data.kind];
  const dx = p2.x - p1.x;
  const dy = p2.y - p1.y;
  const len = Math.hypot(dx, dy) || 1;
  const bow = Math.min(36, len * 0.09) * (hash(id) % 2 === 0 ? 1 : -1);
  const mx = (p1.x + p2.x) / 2 + (-dy / len) * bow;
  const my = (p1.y + p2.y) / 2 + (dx / len) * bow;
  const path = `M ${p1.x},${p1.y} Q ${mx},${my} ${p2.x},${p2.y}`;
  const lx = 0.25 * p1.x + 0.5 * mx + 0.25 * p2.x;
  const ly = 0.25 * p1.y + 0.5 * my + 0.25 * p2.y;

  const rest = data.cross ? 0.14 : 0.4;
  const opacity = lit ? 1 : dimmed ? 0.05 : data.kind === "part_of" ? rest * 0.7 : rest;
  // Arrowhead on the target end, only on lit edges (direction matters when you are reading one relationship).
  const angle = (Math.atan2(p2.y - my, p2.x - mx) * 180) / Math.PI;

  return (
    <>
      <BaseEdge
        id={id}
        path={path}
        style={{
          stroke: style.color,
          strokeWidth: lit ? 2 : 1.25,
          strokeDasharray: style.dash,
          opacity,
          transition: "opacity 180ms, stroke-width 180ms",
        }}
      />
      {lit && (
        <path d="M0,0 L-8,-4 L-8,4 Z" fill={style.color} transform={`translate(${p2.x},${p2.y}) rotate(${angle})`} pointerEvents="none" />
      )}
      {lit && (
        <EdgeLabelRenderer>
          <span
            className="pointer-events-none absolute z-10 whitespace-nowrap rounded-full border bg-surface px-2 py-0.5 text-[10.5px] font-medium shadow-sm"
            style={{ transform: `translate(-50%, -50%) translate(${lx}px, ${ly}px)`, borderColor: style.color, color: style.color }}
          >
            {data.label}
          </span>
        </EdgeLabelRenderer>
      )}
    </>
  );
});
