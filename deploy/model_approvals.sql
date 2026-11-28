-- Chapter 16: the approval table, ml.model_approvals, and the trigger that makes it append-only.
--
-- Safe to run again: scripts/up.sh runs it when it starts PostgreSQL, and deploy/promote.py runs it before it adds a
-- row, so a new database and an old one end up the same.
--
-- Why a trigger and not REVOKE: the lab's user gift is the database's superuser and owns the table, and REVOKE does
-- not bind an owner or a superuser. A trigger refuses UPDATE, DELETE and TRUNCATE for everyone, gift included; a
-- mistake in a row is corrected by adding a new row that says so. A superuser can still drop or disable the trigger,
-- so on a shared database also run promotion as a role that may only INSERT and SELECT on this table.

SET client_min_messages = warning;  -- no "already exists, skipping" notices when it runs again

CREATE SCHEMA IF NOT EXISTS ml;

CREATE TABLE IF NOT EXISTS ml.model_approvals (
    promoted_at timestamptz, model text, version text, replaced text, approved_by text, reason text,
    candidate_auc double precision, replaced_auc double precision);

CREATE OR REPLACE FUNCTION ml.refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% is append-only: % is refused (correct a mistake with a new row)', TG_TABLE_NAME, TG_OP
        USING ERRCODE = 'insufficient_privilege';
END
$$;

CREATE OR REPLACE TRIGGER model_approvals_append_only
    BEFORE UPDATE OR DELETE OR TRUNCATE ON ml.model_approvals
    FOR EACH STATEMENT EXECUTE FUNCTION ml.refuse_change();
