export type UserRole = "senior_advocate" | "junior_advocate" | "paralegal";

export interface UserProfile {
  id: string;
  email: string;
  phone?: string | null;
  full_name: string;
  role: UserRole;
  preferred_language: string;
  /** Language the user prefers to READ case content in (falls back to preferred_language). */
  reading_language?: string;
  /** Workspace connection flags from /api/auth/me ("mock" when that capability is simulated). */
  speech_provider?: string;
  llm_provider?: string;
  demo_mode?: boolean;
  /** Every engine runs on this computer: nothing is sent to an outside service. */
  on_device?: boolean;
  /** Online engines first; this computer takes over when they are busy or out of quota. */
  on_device_backup?: boolean;
  /** What this person's role may do right now (Team & roles). Absent on an older backend: nothing is disabled then. */
  capabilities?: string[];
}

export interface SystemStatus {
  status: string;
  app: string;
  demo_mode: boolean;
  speech_provider?: string;
  llm_provider?: string;
  has_sarvam?: boolean;
  has_gemini?: boolean;
}

export interface ClientInfo {
  id: string;
  name: string;
  language: string;
  phone?: string | null;
  email?: string | null;
}

export interface CaseStats {
  pending_tasks_count: number;
  overdue_tasks_count: number;
  unverified_facts_count: number;
  verified_facts_count: number;
  missing_documents_count: number;
  consultations_count: number;
  documents_count: number;
}

export interface CaseSummary {
  id: string;
  case_number: string;
  title: string;
  court: string;
  judge?: string | null;
  case_type: string;
  status: string;
  language: string;
  next_hearing_date?: string | null;
  deleted_at?: string | null;
  created_at?: string | null;
  client?: ClientInfo | null;
  stats: CaseStats;
  missing_documents: string[];
  /** Documents ticked off the list to collect (received, or not needed), newest last. */
  documents_collected?: CollectedDocument[];
  follow_up_questions: string[];
  latest_brief_summary?: string | null;
}

export interface CollectedDocument {
  item: string;
  status: "received" | "not_needed";
  document_id?: string | null;
  document_name?: string | null;
  by_name?: string | null;
  at?: string | null;
}

export interface CaseParticipantInfo {
  id: string;
  user_id: string;
  role: string;
  full_name: string;
  email: string;
  user_role: string;
}

export interface SummarySections {
  narrative_summary: string;
  background: string;
  parties_overview: string[];
  nature_of_dispute: string;
  sequence_of_events: string[];
  key_allegations_and_claims: string[];
  arguments_and_defenses: string[];
  evidence_mentioned: string[];
  current_stage: string;
}

export interface SnapshotItem {
  statement: string;
  source_basis: "explicitly_mentioned" | "ai_inferred" | "missing_needs_confirmation";
  source_segment_id?: string;
  start_time?: number;
  end_time?: number;
  /** Set when a document flagged missing has been ticked off. */
  resolution?: { status: "received" | "not_needed"; document_name?: string | null } | null;
}

export interface CaseSnapshotData {
  case_title: string;
  case_type: string;
  parties_involved: string[];
  important_people_and_roles: string[];
  important_dates_and_timeline: {
    date_text: string;
    event_date?: string | null;
    description: string;
    is_approximate?: boolean;
    source_segment_id?: string;
  }[];
  key_facts: SnapshotItem[];
  main_allegations_and_claims: SnapshotItem[];
  important_evidence_and_documents: SnapshotItem[];
  key_legal_issues: SnapshotItem[];
  important_highlights: string[];
  current_case_status: string;
  missing_information: string[];
  follow_up_questions: string[];
  suggested_tasks: string[];
}

export interface BriefInfo {
  id: string;
  consultation_id?: string;
  summary: string;
  summary_status?: "draft" | "confirmed" | string;
  structured_snapshot?: {
    summary_sections?: SummarySections;
    snapshot?: CaseSnapshotData;
  } | null;
  confirmed_at?: string | null;
  parties: string[];
  missing_documents: string[];
  missing_information: string[];
  follow_up_questions: string[];
  suggested_tasks: string[];
  created_at?: string | null;
  ai_label?: string;
}

export interface CaseDetail extends CaseSummary {
  participants: CaseParticipantInfo[];
  overdue_tasks: TaskItem[];
  pending_tasks: TaskItem[];
  briefs: BriefInfo[];
}

export interface TranscriptSegment {
  id: string;
  segment_index: number;
  source_segment_id: string;
  speaker: string;
  language: string;
  original_text: string;
  translated_text?: string | null;
  edited_text?: string | null;
  display_text: string;
  start_time: number;
  end_time: number;
  confidence: number;
  snr_db?: number | null;
  quality_alert?: string | null;
}

export interface ConsultationItem {
  id: string;
  case_id: string;
  advocate_id: string;
  session_type: "dictation" | "live_no_audio" | "full_recording";
  consent_status: "pending" | "granted" | "declined";
  consent_language?: string | null;
  consent_timestamp_utc?: string | null;
  status: "recording" | "processing" | "completed";
  started_at?: string | null;
  ended_at?: string | null;
  has_audio: boolean;
  can_play_audio: boolean;
  audio_permission_note: string;
  segments_count: number;
  segments?: TranscriptSegment[];
  briefs?: BriefInfo[];
}

export interface CaseFactItem {
  id: string;
  case_id: string;
  brief_id?: string | null;
  category: "party" | "fact" | "claim" | "opposing_claim" | "evidence";
  statement: string;
  source_segment_id: string;
  start_time: number;
  end_time: number;
  confidence: "high" | "medium" | "low";
  source_basis?: "explicitly_mentioned" | "ai_inferred" | "missing_needs_confirmation" | string;
  needs_verification: boolean;
  verification_status: "unverified" | "verified" | "rejected";
  verified_by?: string | null;
  verified_at?: string | null;
  ai_label: string;
  source_quote?: {
    speaker: string;
    language: string;
    original_text: string;
    translated_text?: string | null;
    edited_text?: string | null;
    start_time: number;
    end_time: number;
  } | null;
}

export interface TimelineEventItem {
  id: string;
  date_text: string;
  event_date?: string | null;
  description: string;
  is_approximate: boolean;
  source_segment_id?: string | null;
  source_type: string;
}

export interface HearingItem {
  id: string;
  case_id: string;
  hearing_date: string;
  next_hearing_date?: string | null;
  court_directions: string[];
  orders_passed?: string | null;
  arguments_made: string[];
  pending_tasks: string[];
  status: string;
  notes?: string | null;
}

export interface HearingExtractionPreview {
  ai_label: string;
  provider: string;
  court_directions: string[];
  next_hearing_date?: string | null;
  orders_passed?: string | null;
  arguments_made: string[];
  pending_tasks: string[];
}

export interface TaskItem {
  id: string;
  case_id?: string;
  title: string;
  description?: string | null;
  assigned_to?: string | null;
  due_date?: string | null;
  status: "pending" | "in_progress" | "completed";
  priority: "high" | "medium" | "low";
  source: "manual" | "ai_suggested";
  ai_confirmed?: boolean;
  is_overdue?: boolean;
  ai_label?: string | null;
  created_at?: string | null;
}

export interface DocumentItem {
  id: string;
  case_id: string;
  filename: string;
  file_type: string;
  file_size: number;
  extracted_text_preview: string;
  chunks_count: number;
  created_at?: string | null;
  /** "text" read from the file, "ocr" read from a picture or scan, "placeholder" could not be read. */
  ocr_status?: "text" | "ocr" | "placeholder" | null;
  /** Main language of the text (registry code), when known. */
  text_language?: string | null;
  uploaded_by?: string | null;
  uploaded_by_name?: string | null;
  /** A short plain sentence when something needs attention (e.g. the text couldn't be read). */
  notice?: string | null;
}

export interface CitationItem {
  source_type: "transcript" | "document";
  source_label: string;
  location: string;
  quote: string;
}

export interface QAResponse {
  found_in_records: boolean;
  answer: string;
  citations: CitationItem[];
  ai_label: string;
  provider: string;
}

export interface HandoverItem {
  id: string;
  case_id: string;
  senior_id: string;
  junior_id?: string | null;
  senior_instructions?: string | null;
  case_background?: string | null;
  status: "draft" | "released" | "acknowledged";
  released_at?: string | null;
  acknowledged_at?: string | null;
  created_at?: string | null;
  ai_label: string;
  package?: {
    case_number: string;
    title: string;
    court: string;
    client_name: string;
    next_hearing_date?: string | null;
    parties: string[];
    verified_facts: { id: string; category: string; statement: string }[];
    unverified_count: number;
    timeline_events: { date_text: string; description: string }[];
    missing_documents: string[];
    pending_tasks: { id: string; title: string; due_date?: string | null; priority: string }[];
    hearings: { hearing_date: string; status: string; orders_passed?: string | null; court_directions: string[] }[];
    evidence_count: number;
  } | null;
}

export interface ClientUpdateItem {
  id: string;
  case_id: string;
  language: string;
  content: string;
  status: "draft" | "approved" | "sent";
  approved_by?: string | null;
  approved_at?: string | null;
  created_at?: string | null;
  share_unlocked: boolean;
  whatsapp_url?: string | null;
  ai_label: string;
}

export type VoiceCommandIntent =
  | "create_task"
  | "set_reminder"
  | "add_hearing"
  | "open_case"
  | "create_case"
  | "ask_question"
  | "translate"
  | "unknown";

export interface VoiceCommandCandidate {
  id: string;
  case_number: string;
  title: string;
  client_name?: string | null;
  reason?: string | null;
}

export interface VoiceCommandPreview {
  ai_label: string;
  provider: string;
  intent: VoiceCommandIntent;
  case_query?: string | null;
  matched_case_id?: string | null;
  matched_case_title?: string | null;
  matched_case_number?: string | null;
  task_title: string;
  due_date?: string | null;
  ist_reference_date: string;
  available_cases: { id: string; case_number: string; title: string; client_name: string }[];
  /** Ranked possible cases when the match is ambiguous (never silently pick one). */
  candidates?: VoiceCommandCandidate[];
  priority?: "low" | "medium" | "high" | null;
  /** add_hearing */
  hearing_date?: string | null;
  hearing_purpose?: string | null;
  /** ask_question */
  question?: string | null;
  /** translate */
  target_language?: string | null;
  entity_type?: string | null;
  /** create_case: prefilled fields from the spoken request */
  case_fields?: Record<string, { value: string | null; evidence?: string | null; confidence?: "clear" | "check" } | string | null> | null;
  /** Plain-language explanation shown when nothing actionable was understood. */
  message?: string | null;
  original_text?: string | null;
}

export interface AuditLogItem {
  id: string;
  user_id: string;
  user_name: string;
  user_email: string;
  user_role: string;
  case_id?: string | null;
  action: string;
  details: Record<string, unknown>;
  ip_address?: string | null;
  created_at?: string | null;
}

export type LegalDocType =
  | "case_brief"
  | "case_summary"
  | "consultation_notes"
  | "legal_notice"
  | "affidavit_draft"
  | "petition_draft"
  | "chronology_of_events"
  | "preparation_notes";

export interface GeneratedDocItem {
  id: string;
  case_id: string;
  brief_id?: string | null;
  doc_type: LegalDocType;
  title: string;
  content: string;
  missing_placeholders: string[];
  status: "draft" | "finalized";
  created_by: string;
  created_at?: string | null;
  updated_at?: string | null;
  ai_label: string;
}
