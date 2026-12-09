"""
Idempotent database migrations and guards for the records / history work.

Called from init_db.create_tables() inside the startup transaction. Every statement runs in
its own SAVEPOINT, so one failing statement (for example a unique index on an old volume that
already holds duplicate rows) is logged and skipped instead of aborting start-up.

What lives here:
  * new columns on existing tables (consultations, case_facts, timeline_events, record_versions)
  * new consultation status values (failed, abandoned)
  * audit_logs.case_id -> ON DELETE SET NULL, so audit rows outlive a permanently deleted case
  * an append-only guard on audit_logs (deletes are ignored, updates are refused)
  * a trigger that stamps the case number/title into audit rows just before a case is erased
  * integrity indexes (unique record version numbers, unique segment index per consultation)
"""

from __future__ import annotations

from sqlalchemy import text

_COLUMN_STATEMENTS = (
    # consultations: lifecycle + persisted off-the-record flag
    "ALTER TABLE consultations ADD COLUMN IF NOT EXISTS processing_error TEXT",
    "ALTER TABLE consultations ADD COLUMN IF NOT EXISTS processing_started_at TIMESTAMPTZ",
    "ALTER TABLE consultations ADD COLUMN IF NOT EXISTS off_the_record BOOLEAN NOT NULL DEFAULT false",
    # case_facts: exact provenance (nullable when a fact has no transcript source)
    "ALTER TABLE case_facts ADD COLUMN IF NOT EXISTS consultation_id UUID REFERENCES consultations(id) ON DELETE SET NULL",
    "ALTER TABLE case_facts ALTER COLUMN source_segment_id DROP NOT NULL",
    "ALTER TABLE case_facts ALTER COLUMN start_time DROP NOT NULL",
    "ALTER TABLE case_facts ALTER COLUMN end_time DROP NOT NULL",
    (
        "UPDATE case_facts f SET consultation_id = b.consultation_id "
        "FROM briefs b WHERE f.brief_id = b.id AND f.consultation_id IS NULL"
    ),
    # timeline_events: which consultation a candidate event came from
    "ALTER TABLE timeline_events ADD COLUMN IF NOT EXISTS consultation_id UUID REFERENCES consultations(id) ON DELETE SET NULL",
    # record_versions: extra context
    "ALTER TABLE record_versions ADD COLUMN IF NOT EXISTS meta JSON",
)

_ENUM_STATEMENTS = (
    "ALTER TYPE consultationstatus ADD VALUE IF NOT EXISTS 'FAILED'",
    "ALTER TYPE consultationstatus ADD VALUE IF NOT EXISTS 'ABANDONED'",
)

_INDEX_STATEMENTS = (
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_record_versions_entity_version "
    "ON record_versions (entity_type, entity_id, version)",
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_segments_consultation_index "
    "ON transcript_segments (consultation_id, segment_index)",
    "CREATE INDEX IF NOT EXISTS ix_audit_logs_case_time ON audit_logs (case_id, created_at DESC)",
    "CREATE INDEX IF NOT EXISTS ix_audit_logs_user_time ON audit_logs (user_id, created_at DESC)",
    "CREATE INDEX IF NOT EXISTS ix_case_facts_case ON case_facts (case_id)",
    "CREATE INDEX IF NOT EXISTS ix_tasks_case ON tasks (case_id)",
    "CREATE INDEX IF NOT EXISTS ix_consultations_case ON consultations (case_id, started_at DESC)",
)

_AUDIT_FK = """
DO $$
DECLARE
    rule text;
BEGIN
    SELECT rc.delete_rule INTO rule
    FROM information_schema.referential_constraints rc
    WHERE rc.constraint_name = 'audit_logs_case_id_fkey';
    IF rule IS NOT NULL AND rule <> 'SET NULL' THEN
        ALTER TABLE audit_logs DROP CONSTRAINT audit_logs_case_id_fkey;
        ALTER TABLE audit_logs ADD CONSTRAINT audit_logs_case_id_fkey
            FOREIGN KEY (case_id) REFERENCES cases(id) ON DELETE SET NULL;
    END IF;
END
$$
"""

_AUDIT_GUARD_FN = """
CREATE OR REPLACE FUNCTION cs_audit_logs_guard() RETURNS trigger AS $$
DECLARE
    v_num text;
    v_title text;
BEGIN
    IF TG_OP = 'DELETE' THEN
        -- Audit rows are append-only: deletes are silently ignored.
        RETURN NULL;
    END IF;
    IF current_setting('cs.audit_maintenance', true) = 'on' THEN
        RETURN NEW;
    END IF;
    -- The only change ever allowed: the case link is cleared when the case is erased.
    -- The case number and title are written into the row first, so it still says which case it was.
    IF OLD.case_id IS NOT NULL AND NEW.case_id IS NULL
       AND NEW.id = OLD.id AND NEW.user_id = OLD.user_id AND NEW.action = OLD.action
       AND NEW.ip_address IS NOT DISTINCT FROM OLD.ip_address
       AND NEW.created_at IS NOT DISTINCT FROM OLD.created_at
       AND NEW.details::text IS NOT DISTINCT FROM OLD.details::text THEN
        IF NOT (COALESCE(OLD.details::jsonb, '{}'::jsonb) ? 'case_ref') THEN
            SELECT case_number, title INTO v_num, v_title FROM cases WHERE id = OLD.case_id;
            IF FOUND THEN
                NEW.details = (
                    COALESCE(OLD.details::jsonb, '{}'::jsonb)
                    || jsonb_build_object(
                        'case_ref',
                        jsonb_build_object(
                            'id', OLD.case_id::text,
                            'case_number', v_num,
                            'title', v_title,
                            'erased', true
                        )
                    )
                )::json;
            END IF;
        END IF;
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'audit_logs is append-only';
END;
$$ LANGUAGE plpgsql
"""

_AUDIT_GUARD_DROP = "DROP TRIGGER IF EXISTS cs_audit_logs_guard_trg ON audit_logs"
_AUDIT_GUARD_TRG = (
    "CREATE TRIGGER cs_audit_logs_guard_trg BEFORE UPDATE OR DELETE ON audit_logs "
    "FOR EACH ROW EXECUTE FUNCTION cs_audit_logs_guard()"
)

_CASE_STAMP_FN = """
CREATE OR REPLACE FUNCTION cs_cases_stamp_audit() RETURNS trigger AS $$
BEGIN
    PERFORM set_config('cs.audit_maintenance', 'on', true);
    UPDATE audit_logs
       SET details = (
            COALESCE(details::jsonb, '{}'::jsonb)
            || jsonb_build_object(
                'case_ref',
                jsonb_build_object(
                    'id', OLD.id::text,
                    'case_number', OLD.case_number,
                    'title', OLD.title,
                    'erased', true
                )
            )
       )::json
     WHERE case_id = OLD.id;
    PERFORM set_config('cs.audit_maintenance', 'off', true);
    RETURN OLD;
END;
$$ LANGUAGE plpgsql
"""
_CASE_STAMP_DROP = "DROP TRIGGER IF EXISTS cs_cases_stamp_audit_trg ON cases"
_CASE_STAMP_TRG = (
    "CREATE TRIGGER cs_cases_stamp_audit_trg BEFORE DELETE ON cases "
    "FOR EACH ROW EXECUTE FUNCTION cs_cases_stamp_audit()"
)


async def _run(conn, statement: str, label: str) -> None:
    try:
        async with conn.begin_nested():
            await conn.execute(text(statement))
    except Exception as exc:  # pragma: no cover - logged, never fatal
        print(f"  (history migration skipped: {label}: {type(exc).__name__}: {str(exc).splitlines()[0][:120]})")


async def apply_history_migrations(conn) -> None:
    """Apply all history/records migrations on an open AsyncConnection (idempotent)."""
    for stmt in _ENUM_STATEMENTS:
        await _run(conn, stmt, stmt[:60])
    for stmt in _COLUMN_STATEMENTS:
        await _run(conn, stmt, stmt[:70])
    for stmt in _INDEX_STATEMENTS:
        await _run(conn, stmt, stmt[:70])
    await _run(conn, _AUDIT_FK, "audit_logs.case_id ON DELETE SET NULL")
    await _run(conn, _AUDIT_GUARD_FN, "audit guard function")
    await _run(conn, _AUDIT_GUARD_DROP, "audit guard drop")
    await _run(conn, _AUDIT_GUARD_TRG, "audit guard trigger")
    await _run(conn, _CASE_STAMP_FN, "case stamp function")
    await _run(conn, _CASE_STAMP_DROP, "case stamp drop")
    await _run(conn, _CASE_STAMP_TRG, "case stamp trigger")
