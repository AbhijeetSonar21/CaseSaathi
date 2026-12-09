/** Court formats: an uploaded Word or PDF layout that drafts are written into. */

export interface TemplatePlaceholder {
  /** The text as it appears in the format, e.g. {{plaintiff}} or [Place]. */
  token: string;
  label?: string;
  kind?: string;
  /** The case detail it is filled from (null when it could not be matched). */
  field?: string | null;
  count?: number;
}

export interface TemplateMargins {
  top?: number;
  bottom?: number;
  left?: number;
  right?: number;
}

export interface TemplateSpec {
  mode?: "fill" | "style" | string;
  source_format?: string;
  doc_type_guess?: string | null;
  suggested_name?: string;
  page?: { size?: string; width_mm?: number; height_mm?: number; margins_mm?: TemplateMargins };
  typography?: { font_family?: string; font_size_pt?: number; line_spacing?: number; space_after_pt?: number; align?: string; fonts_used?: string[] };
  header_text?: string | null;
  footer_text?: string | null;
  placeholders?: TemplatePlaceholder[];
  warnings?: string[];
  provides?: Record<string, boolean>;
  sections?: { key: string; label: string; present: boolean }[];
  [k: string]: unknown;
}

export interface TemplateSummary {
  id: string;
  name: string;
  description?: string | null;
  doc_type?: string | null;
  doc_type_label?: string | null;
  language: string;
  source_format: "docx" | "pdf";
  original_filename: string;
  file_size: number;
  status: "ready" | "needs_review" | string;
  is_sample: boolean;
  created_by?: string | null;
  created_by_name?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
  used_by_drafts?: number;
  /** The firm's default for this kind of document (see `default_court` for a single court). */
  is_default?: boolean;
  default_court?: string | null;
  summary: {
    mode?: string | null;
    page_size?: string | null;
    margins_mm?: TemplateMargins | null;
    font_family?: string | null;
    font_size_pt?: number | null;
    line_spacing?: number | null;
    placeholders: number;
    unmatched_placeholders: number;
    warnings: number;
  };
}

export interface TemplateFull extends TemplateSummary {
  spec: TemplateSpec;
  known_fields: { key: string; label: string }[];
  can_change?: boolean;
}
