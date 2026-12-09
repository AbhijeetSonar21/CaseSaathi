/**
 * The shapes of a court draft as the server sends them: a typed document (blocks of text with
 * stable ids), page setup, checks, citations and version. One structure drives the editor on
 * screen, the print preview and both exports.
 */

export interface DocRun {
  text: string;
  source_ids: string[];
  bold?: boolean | null;
  italic?: boolean | null;
  underline?: boolean | null;
}

export interface DocMargins {
  top_mm: number;
  bottom_mm: number;
  left_mm: number;
  right_mm: number;
}

export interface DocPageSpec {
  size: "A4" | "Legal" | "Letter";
  margins_mm: DocMargins;
  font_family: string;
  font_size_pt: number;
  line_spacing: number;
  paragraph_spacing_pt: number;
  align: "left" | "justify";
  page_numbers: boolean;
}

/** `page` on a full draft: what the on-screen sheet needs to look like the printed page. */
export interface PageCss {
  size: string;
  width_mm: number;
  height_mm: number;
  margins_mm: { top: number; bottom: number; left: number; right: number };
  content_width_mm: number;
  content_height_mm: number;
  font_family: string;
  font_stack: string;
  font_size_pt: number;
  line_height: number;
  paragraph_spacing_pt: number;
  text_align: "left" | "justify";
  numbered_para_hanging_indent_mm: number;
  page_numbers: boolean;
  footer_font_size_pt: number;
}

interface BlockBase {
  id: string;
  /** Written by the system from the case record (court heading, parties, verification…). Editing it turns this off. */
  composed: boolean;
  kind?: string | null;
}

export interface DocParty {
  name: string;
  role: string;
  detail: string;
}

export interface CourtHeaderBlock extends BlockBase {
  type: "court_header";
  lines: string[];
  subtitle?: string | null;
}

export interface CauseTitleBlock extends BlockBase {
  type: "cause_title";
  case_line: string;
  left: DocParty[];
  right: DocParty[];
  versus: string;
  matter_line?: string | null;
}

export interface HeadingBlock extends BlockBase {
  type: "heading";
  level: 1 | 2 | 3;
  align: "left" | "center";
  underline: boolean;
  runs: DocRun[];
}

export interface NumberedParaBlock extends BlockBase {
  type: "numbered_para";
  number: number;
  runs: DocRun[];
}

export interface ParaBlock extends BlockBase {
  type: "para";
  align?: "left" | "center" | "right" | "justify" | null;
  style: "normal" | "quote" | "note";
  indent: boolean;
  runs: DocRun[];
}

export interface PrayerItem {
  id: string;
  label: string;
  runs: DocRun[];
}

export interface PrayerListBlock extends BlockBase {
  type: "prayer_list";
  heading?: string | null;
  intro: string;
  items: PrayerItem[];
}

export interface VerificationBlock extends BlockBase {
  type: "verification";
  heading: string;
  runs: DocRun[];
  place?: string | null;
  date?: string | null;
}

export interface DocSignatory {
  label: string;
  name: string;
  detail: string;
}

export interface SignatureBlock extends BlockBase {
  type: "signature";
  place?: string | null;
  date?: string | null;
  signatories: DocSignatory[];
  attestation: string[];
}

export interface AnnexureItem {
  id: string;
  label: string;
  runs: DocRun[];
  document_id?: string | null;
}

export interface AnnexureListBlock extends BlockBase {
  type: "annexure_list";
  heading: string;
  items: AnnexureItem[];
}

export interface TableCellData {
  id: string;
  runs: DocRun[];
  bold: boolean;
}

export interface TableBlock extends BlockBase {
  type: "table";
  header_rows: number;
  col_widths_pct: number[];
  borders: boolean;
  rows: TableCellData[][];
}

export interface PageBreakBlock extends BlockBase {
  type: "page_break";
}

export type DocBlock =
  | CourtHeaderBlock
  | CauseTitleBlock
  | HeadingBlock
  | NumberedParaBlock
  | ParaBlock
  | PrayerListBlock
  | VerificationBlock
  | SignatureBlock
  | AnnexureListBlock
  | TableBlock
  | PageBreakBlock;

export interface DocIR {
  schema_version: number;
  doc_type: string;
  language: string;
  template_id?: string | null;
  title: string;
  page: DocPageSpec;
  /** Values the court heading, parties, deponent lines and signature are built from. */
  fields: Record<string, string>;
  blocks: DocBlock[];
  meta: Record<string, unknown>;
}

/* ------------------------------ checks ------------------------------ */

export interface DocFinding {
  id: string;
  type: string;
  severity: "blocking" | "review";
  block_id: string;
  container_id: string | null;
  start: number | null;
  end: number | null;
  text: string;
  message: string;
  suggestion?: string | null;
}

export interface DocLint {
  can_finalize: boolean;
  blocking_count: number;
  review_count: number;
  findings: DocFinding[];
}

export interface DocSource {
  kind: string;
  label: string;
  text: string;
  verified: boolean;
  short?: string;
}

/* ------------------------------ drafts ------------------------------ */

export type DraftStatus = "draft" | "finalized";

export interface DraftSummary {
  id: string;
  case_id: string;
  brief_id?: string | null;
  doc_type: string;
  doc_type_label: string;
  title: string;
  content: string;
  missing_placeholders: string[];
  status: DraftStatus;
  language: string;
  version: number;
  template_id?: string | null;
  template_name?: string | null;
  translated_from_id?: string | null;
  created_by: string;
  created_by_name?: string | null;
  created_at?: string | null;
  /** Who saved the latest version, and when. */
  updated_by?: string | null;
  updated_by_name?: string | null;
  updated_at?: string | null;
  finalized_by?: string | null;
  finalized_by_name?: string | null;
  finalized_at?: string | null;
  ai_label: string;
  /** "Draft for the advocate's review. It is not a filing until an advocate has checked and finalised it." */
  disclaimer?: string;
}

export interface DraftTranslationLink {
  id: string;
  language: string;
  title: string;
  status: DraftStatus;
  is_original: boolean;
  current: boolean;
}

export interface DraftFull extends DraftSummary {
  ir: DocIR;
  page: PageCss;
  lint: DocLint | null;
  sources: Record<string, DocSource>;
  generation: {
    mode?: string;
    warnings?: string[];
    missing_details?: string[];
    generated_at?: string;
    instructions?: string;
    /** chosen = picked for this draft, default = the firm's default was used, none = standard layout */
    template_source?: "chosen" | "default" | "none" | string;
  };
  template: { id: string; name: string; source_format: string; mode?: string | null; status?: string } | null;
  translations: DraftTranslationLink[];
  editable: boolean;
  can_finalize: boolean;
  legacy: boolean;
  plain_text: string;
  /** PATCH responses only */
  changed_block_ids?: string[];
  unchanged?: boolean;
  /** translate responses only */
  translated?: boolean;
  warnings?: string[];
}

export interface DocTypeOption {
  key: string;
  label: string;
  description: string;
  family: "filing" | "notice" | "authority" | "internal" | string;
  court_formatted: boolean;
  supports_template: boolean;
  needs_summary_or_facts?: boolean;
}

export interface DocLanguageOption {
  code: string;
  name: string;
  native_name: string;
  script: string;
  core: boolean;
  /** Standard clauses (verification, signature…) exist in this language; otherwise they print in English. */
  fully_localised: boolean;
}

export interface DocTypesResponse {
  types: DocTypeOption[];
  languages: DocLanguageOption[];
  ai_label: string;
}

/* ------------------------------ revising ------------------------------ */

export type DocOp = {
  op: "set_text" | "replace_range" | "replace_block" | "insert_after" | "delete_block" | "move_block" | "set_fields" | "set_page";
  id?: string;
  text?: string;
  start?: number;
  end?: number;
  expect?: string;
  block?: Record<string, unknown>;
  after_id?: string | null;
  fields?: Record<string, string>;
  page?: Record<string, unknown>;
};

export interface ReviseChange {
  block_id: string;
  container_id: string;
  start: number;
  end: number;
  original: string;
  proposed: string;
  unchanged: boolean;
  lint: DocFinding[];
  warnings: string[];
  apply: DocOp;
}

export interface ReviseResponse {
  suggestion_id: string;
  base_version: number;
  action: string;
  instruction?: string | null;
  scope: "selection" | "blocks";
  changes: ReviseChange[];
  any_change: boolean;
  needs_review: boolean;
  apply: DocOp[];
  note_for_history?: string;
}

export type EditSourceKind = "manual" | "voice" | "selection_edit" | "ai";
