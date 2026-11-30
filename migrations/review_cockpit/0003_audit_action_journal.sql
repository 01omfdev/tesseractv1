-- 0003 — append-only audit journal (P0-13). Requires PostgreSQL 15+.
-- Columns mirror the ten keys the JSONL action journal records in
-- src/cddw/review_cockpit/actions.py: action_id, claim_id, action, actor, "at",
-- proposed, evidence_fact_ids, flag_ids, reason, comment.
--
-- The journal stores the two id lists as uuid arrays rather than JSON, so a
-- malformed id is refused at insert. Order and de-duplication stay the writer's
-- job (ReviewAction requires sorted, unique ids); the table does not re-sort.
--
-- Writes are INSERT only. UPDATE, DELETE and TRUNCATE are refused by triggers,
-- so a decision cannot be edited or removed; a correction is a new row.

CREATE TABLE audit_action_journal (
    action_id         uuid PRIMARY KEY,
    claim_id          uuid NOT NULL,

    action            text NOT NULL
        CHECK (action IN ('approve', 'override', 'send_back')),
    actor             text NOT NULL
        CHECK (btrim(actor) <> '' AND actor !~ '[\r\n]'),
    "at"              timestamptz NOT NULL,
    proposed          text NOT NULL
        CHECK (proposed IN ('approve', 'override', 'send_back')),

    evidence_fact_ids uuid[] NOT NULL DEFAULT '{}'::uuid[],
    flag_ids          uuid[] NOT NULL DEFAULT '{}'::uuid[],

    reason            text
        CHECK (reason IN ('wrong_extraction', 'wrong_basis', 'wrong_period',
                          'superseded_source', 'definition_mismatch', 'other')),
    comment           text,

    CONSTRAINT audit_override_shape CHECK (
        (action = 'override' AND reason IS NOT NULL AND comment IS NOT NULL)
        OR (action <> 'override' AND reason IS NULL AND comment IS NULL)
    ),

    CONSTRAINT audit_comment_shape CHECK (
        comment IS NULL
        OR (char_length(comment) >= 10
            AND comment = btrim(comment)
            AND comment !~ '[\r\n]')
    )
);

CREATE INDEX audit_action_journal_claim_idx
    ON audit_action_journal (claim_id, "at");

CREATE FUNCTION audit_action_journal_append_only() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'audit rows are append-only: % is refused', TG_OP;
END;
$$;

CREATE TRIGGER audit_action_journal_append_only
BEFORE UPDATE OR DELETE ON audit_action_journal
FOR EACH ROW EXECUTE FUNCTION audit_action_journal_append_only();

CREATE TRIGGER audit_action_journal_no_truncate
BEFORE TRUNCATE ON audit_action_journal
FOR EACH STATEMENT EXECUTE FUNCTION audit_action_journal_append_only();
