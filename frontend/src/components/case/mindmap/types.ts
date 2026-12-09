/** Shapes returned by GET /api/cases/{id}/map and POST /api/cases/{id}/map/enrich. */

export type ClusterId = "people" | "issues" | "facts" | "evidence" | "events" | "tasks" | "risks";

export type EdgeKind =
  | "part_of"
  | "alleges"
  | "supports"
  | "contradicts"
  | "evidences"
  | "filed_at"
  | "scheduled"
  | "assigned_to"
  | "mentions"
  | "flags";

export interface MapSource {
  type: string;
  id: string | null;
  label: string;
  location: string;
}

export interface MapLink {
  section: string;
  params: Record<string, string>;
}

export interface MapNode {
  id: string;
  type: string;
  cluster: ClusterId | "case";
  label: string;
  sublabel: string;
  status: string | null;
  status_label: string | null;
  date: string | null;
  source: MapSource;
  record: { type: string; id: string } | null;
  link: MapLink | null;
  detail: string;
  /** Only on "+N more" nodes. */
  count?: number;
}

export interface MapEdge {
  id: string;
  source: string;
  target: string;
  kind: EdgeKind;
  label: string;
}

export interface MapCluster {
  id: ClusterId;
  label: string;
  count: number;
}

export interface CaseMapData {
  case_id: string;
  nodes: MapNode[];
  edges: MapEdge[];
  clusters: MapCluster[];
  edge_kinds: { kind: EdgeKind; label: string }[];
  generated_at: string;
  viewer_role: string;
  hidden_count: number;
  organised: {
    done: boolean;
    stale: boolean;
    at: string | null;
    ai_assisted: boolean;
    ai_label: string | null;
  };
}
