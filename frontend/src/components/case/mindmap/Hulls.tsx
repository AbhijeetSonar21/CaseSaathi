"use client";

import * as React from "react";
import { ViewportPortal, useStore } from "@xyflow/react";
import type { MapLayout, Pod } from "./layout";
import { CLUSTER_TONE } from "./palette";
import type { MapCluster } from "./types";

/**
 * The cartography under the nodes: one soft hull per cluster with its name and count, and a faint strand from the
 * case at the centre to each hull. Drawn in flow coordinates through ViewportPortal, so it pans and zooms with the
 * canvas but never takes part in selection.
 */
export const Hulls = React.memo(function Hulls({
  layout,
  clusters,
  hidden,
  focusCluster,
  onFrame,
}: {
  layout: MapLayout;
  clusters: MapCluster[];
  hidden: Set<string>;
  /** Cluster of the node in focus, so its hull reads a little stronger. */
  focusCluster: string | null;
  onFrame: (pod: Pod) => void;
}) {
  const zoom = useStore((s) => Math.round(s.transform[2] * 20) / 20);
  const inv = Math.min(2.2, Math.max(1, 1 / zoom));
  const labelOf = (id: string) => clusters.find((c) => c.id === id);
  const visible = layout.pods.filter((p) => !hidden.has(p.cluster));
  return (
    <ViewportPortal>
      <div className="pointer-events-none absolute left-0 top-0" style={{ zIndex: -1 }}>
        <svg aria-hidden className="absolute overflow-visible" width={1} height={1} style={{ left: 0, top: 0 }}>
          {visible.map((pod) => (
            <line
              key={pod.cluster}
              x1={0}
              y1={0}
              x2={pod.cx}
              y2={pod.cy}
              stroke={CLUSTER_TONE[pod.cluster].border}
              strokeWidth={2}
              strokeDasharray="2 7"
              strokeLinecap="round"
              vectorEffect="non-scaling-stroke"
              opacity={0.9}
            />
          ))}
        </svg>
        {visible.map((pod) => {
          const tone = CLUSTER_TONE[pod.cluster];
          const info = labelOf(pod.cluster);
          const left = pod.cx - pod.width / 2;
          const top = pod.cy - pod.height / 2;
          return (
            <div key={pod.cluster} className="absolute" style={{ left, top, width: pod.width, height: pod.height }}>
              <div
                className="absolute inset-0 rounded-[26px] transition-opacity duration-200"
                style={{
                  backgroundColor: tone.soft,
                  opacity: focusCluster === pod.cluster ? 1 : 0.78,
                  boxShadow: `inset 0 0 0 1.5px ${tone.border}`,
                }}
              />
              <button
                type="button"
                onClick={() => onFrame(pod)}
                title={`Zoom to ${info?.label ?? pod.cluster}`}
                className="pointer-events-auto absolute flex items-center gap-1.5 whitespace-nowrap rounded-full border bg-surface px-2.5 py-1 text-[12px] font-semibold leading-4 shadow-xs transition-colors hover:bg-surface-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/60"
                style={{ left: 14, bottom: "calc(100% - 20px)", transformOrigin: "left bottom", transform: `scale(${inv})`, borderColor: tone.border, color: tone.accent }}
              >
                <span className="size-2 rounded-full" style={{ backgroundColor: tone.accent }} aria-hidden />
                {info?.label ?? pod.cluster}
                <span className="tnum font-medium text-fg-subtle">{info?.count ?? pod.ids.length}</span>
              </button>
            </div>
          );
        })}
      </div>
    </ViewportPortal>
  );
});
