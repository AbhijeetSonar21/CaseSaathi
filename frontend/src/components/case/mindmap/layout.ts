import { CLUSTER_ORDER } from "./palette";
import type { CaseMapData, ClusterId } from "./types";

/**
 * Constellation layout: the case sits at the centre and each cluster is a tidy pod of cards in one of eight slots
 * around it (a 3 x 3 orbit with the case in the middle cell). Pods lean toward the case so the whole map stays
 * compact. Deterministic for a given map, so positions never jump when the user filters, searches or hovers.
 */
export const NODE_W = 200;
export const NODE_H = 62;
export const CASE_W = 264;
export const CASE_H = 92;

const GAP_X = 12;
const GAP_Y = 10;
const PAD = 16;
const HEADER = 40;
const SLOT_GAP = 64;

export interface Point {
  x: number;
  y: number;
}

export interface Pod {
  cluster: ClusterId;
  ids: string[];
  cols: number;
  /** Centre and size of the hull, in flow coordinates. */
  cx: number;
  cy: number;
  width: number;
  height: number;
}

export interface MapLayout {
  /** Top-left corner of every node. */
  positions: Map<string, Point>;
  pods: Pod[];
  caseId: string;
}

type Slot = "TL" | "T" | "TR" | "L" | "R" | "BL" | "B" | "BR";

/** Slots by number of pods, clockwise from the top so neighbouring clusters (facts, evidence) stay neighbours. */
const SLOTS: Record<number, Slot[]> = {
  1: ["R"],
  2: ["L", "R"],
  3: ["TL", "TR", "B"],
  4: ["TL", "TR", "BR", "BL"],
  5: ["T", "R", "BR", "BL", "L"],
  6: ["TL", "TR", "R", "BR", "BL", "L"],
  7: ["T", "TR", "R", "BR", "B", "BL", "L"],
};

function columnsFor(n: number): number {
  if (n <= 2) return 1;
  if (n <= 8) return 2;
  return 3;
}

export function layoutMap(map: CaseMapData): MapLayout {
  const positions = new Map<string, Point>();
  const caseNode = map.nodes.find((n) => n.cluster === "case");
  const caseId = caseNode?.id ?? "case";
  positions.set(caseId, { x: -CASE_W / 2, y: -CASE_H / 2 });

  const byCluster = new Map<ClusterId, string[]>();
  for (const n of map.nodes) {
    if (n.cluster === "case") continue;
    const list = byCluster.get(n.cluster) ?? [];
    list.push(n.id);
    byCluster.set(n.cluster, list);
  }

  const pods: Pod[] = CLUSTER_ORDER.filter((c) => byCluster.has(c)).map((cluster) => {
    const ids = byCluster.get(cluster)!;
    const cols = columnsFor(ids.length);
    const rows = Math.ceil(ids.length / cols);
    return {
      cluster,
      ids,
      cols,
      cx: 0,
      cy: 0,
      width: cols * NODE_W + (cols - 1) * GAP_X + PAD * 2,
      height: rows * NODE_H + (rows - 1) * GAP_Y + PAD + HEADER,
    };
  });

  const slotsFor = SLOTS[Math.min(7, Math.max(1, pods.length))];
  const placed = pods.map((pod, i) => ({ pod, slot: slotsFor[i] }));
  const col = (s: Slot) => (s.endsWith("L") ? 0 : s.endsWith("R") ? 2 : 1);
  const row = (s: Slot) => (s.startsWith("T") ? 0 : s.startsWith("B") ? 2 : 1);

  const colW = [0, CASE_W, 0];
  const rowH = [0, CASE_H, 0];
  for (const { pod, slot } of placed) {
    colW[col(slot)] = Math.max(colW[col(slot)], pod.width);
    rowH[row(slot)] = Math.max(rowH[row(slot)], pod.height);
  }
  // Column and row edges around the case at (0, 0).
  const midHalfW = colW[1] / 2;
  const midHalfH = rowH[1] / 2;
  const colRange = [
    { a: -midHalfW - SLOT_GAP - colW[0], b: -midHalfW - SLOT_GAP },
    { a: -midHalfW, b: midHalfW },
    { a: midHalfW + SLOT_GAP, b: midHalfW + SLOT_GAP + colW[2] },
  ];
  const rowRange = [
    { a: -midHalfH - SLOT_GAP - rowH[0], b: -midHalfH - SLOT_GAP },
    { a: -midHalfH, b: midHalfH },
    { a: midHalfH + SLOT_GAP, b: midHalfH + SLOT_GAP + rowH[2] },
  ];

  for (const { pod, slot } of placed) {
    const c = col(slot);
    const r = row(slot);
    // Lean toward the case: left column hugs its right edge, right column its left edge, and so on.
    pod.cx = c === 0 ? colRange[0].b - pod.width / 2 : c === 2 ? colRange[2].a + pod.width / 2 : 0;
    pod.cy = r === 0 ? rowRange[0].b - pod.height / 2 : r === 2 ? rowRange[2].a + pod.height / 2 : 0;
    const left = pod.cx - pod.width / 2 + PAD;
    const top = pod.cy - pod.height / 2 + HEADER;
    pod.ids.forEach((id, k) => {
      positions.set(id, { x: left + (k % pod.cols) * (NODE_W + GAP_X), y: top + Math.floor(k / pod.cols) * (NODE_H + GAP_Y) });
    });
  }
  return { positions, pods, caseId };
}
