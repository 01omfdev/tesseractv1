-- 0001 — fact contract. Requires PostgreSQL 15+.
-- Mirrors src/cddw/facts/models.py. Change this file only by adding 0002.
--
-- Hard deletion for retention (BENCHMARK B-S8) is a privileged retention job that
-- disables the delete guard inside a transaction; nothing else may delete a fact.

CREATE TABLE fact (
    fact_id                  uuid PRIMARY KEY,
    client_id                uuid NOT NULL,
    engagement_id            uuid NOT NULL,
    entity_id                uuid NOT NULL,
    metric_id                text NOT NULL CHECK (metric_id ~ '^[a-z][a-z0-9_]{2,63}$'),
    registry_version         integer NOT NULL CHECK (registry_version >= 1),

    period_start             date,
    period_end               date,
    instant                  date,

    value                    numeric NOT NULL,
    unit                     text NOT NULL
        CHECK (unit IN ('currency', 'count', 'percent', 'ratio', 'days')),
    scale                    integer NOT NULL CHECK (scale IN (1, 1000, 1000000, 1000000000)),
    currency                 char(3),
    basis                    text NOT NULL CHECK (basis IN ('reported', 'adjusted', 'estimate')),

    source_doc_id            uuid NOT NULL,
    source_page              integer CHECK (source_page >= 1),
    source_locator           text,
    quote                    text,
    quote_char_start         integer CHECK (quote_char_start >= 0),
    quote_char_end           integer CHECK (quote_char_end >= 1),
    bbox                     jsonb,

    extraction_method        text NOT NULL
        CHECK (extraction_method IN ('xbrl', 'table', 'text', 'vlm', 'manual')),
    extractor_version        text NOT NULL,

    verified_quote_on_page   boolean,
    verified_bbox_contains   boolean,
    verified_table_reconciles boolean,
    verified_locator_resolves boolean,

    confidence               numeric(4, 3) CHECK (confidence >= 0 AND confidence <= 1),
    status                   text NOT NULL DEFAULT 'proposed'
        CHECK (status IN ('proposed', 'verified', 'approved', 'overridden', 'rejected', 'superseded')),
    supersedes_fact_id       uuid REFERENCES fact (fact_id),

    created_at               timestamptz NOT NULL,
    created_by               text NOT NULL,

    CONSTRAINT fact_value_finite CHECK (
        value <> 'NaN'::numeric
        AND value <> 'Infinity'::numeric
        AND value <> '-Infinity'::numeric
    ),

    CONSTRAINT fact_period_shape CHECK (
        (instant IS NOT NULL AND period_start IS NULL AND period_end IS NULL)
        OR (instant IS NULL AND period_start IS NOT NULL AND period_end IS NOT NULL
            AND period_start <= period_end)
    ),

    CONSTRAINT fact_currency_shape CHECK ((unit = 'currency') = (currency IS NOT NULL)),

    CONSTRAINT fact_evidence_shape CHECK (
        (
            extraction_method = 'xbrl'
            AND source_locator IS NOT NULL
            AND quote IS NULL AND bbox IS NULL
            AND quote_char_start IS NULL AND quote_char_end IS NULL
            AND verified_table_reconciles IS NULL
        )
        OR (
            extraction_method IN ('table', 'text', 'vlm', 'manual')
            AND source_page IS NOT NULL
            AND quote IS NOT NULL
            AND bbox IS NOT NULL
            AND quote_char_start IS NOT NULL
            AND quote_char_end IS NOT NULL
            AND quote_char_end > quote_char_start
            AND quote_char_end - quote_char_start = char_length(quote)
            AND char_length(btrim(quote)) > 0
        )
    ),

    CONSTRAINT fact_verification_applicability CHECK (
        (extraction_method = 'xbrl'
            AND verified_quote_on_page IS NULL
            AND verified_bbox_contains IS NULL)
        OR (extraction_method <> 'xbrl' AND verified_locator_resolves IS NULL)
    ),

    CONSTRAINT fact_approved_verified CHECK (
        status NOT IN ('approved', 'overridden')
        OR (
            CASE WHEN extraction_method = 'xbrl'
                THEN verified_locator_resolves IS TRUE
                ELSE verified_quote_on_page IS TRUE
                    AND verified_bbox_contains IS TRUE
                    AND COALESCE(verified_table_reconciles, TRUE)
            END
        )
    ),

    CONSTRAINT fact_no_self_supersede CHECK (
        supersedes_fact_id IS NULL OR supersedes_fact_id <> fact_id
    )
);

CREATE INDEX fact_entity_metric_period_idx ON fact (entity_id, metric_id, period_start);
CREATE INDEX fact_client_status_idx ON fact (client_id, status);
CREATE INDEX fact_source_doc_idx ON fact (source_doc_id);
CREATE INDEX fact_supersedes_idx ON fact (supersedes_fact_id) WHERE supersedes_fact_id IS NOT NULL;

CREATE FUNCTION fact_protect_published() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.status IN ('approved', 'overridden', 'superseded') THEN
            RAISE EXCEPTION 'published facts cannot be deleted';
        END IF;
        RETURN OLD;
    END IF;

    IF OLD.status IN ('approved', 'overridden') THEN
        IF NEW.value IS DISTINCT FROM OLD.value
            OR NEW.metric_id IS DISTINCT FROM OLD.metric_id
            OR NEW.entity_id IS DISTINCT FROM OLD.entity_id
            OR NEW.period_start IS DISTINCT FROM OLD.period_start
            OR NEW.period_end IS DISTINCT FROM OLD.period_end
            OR NEW.instant IS DISTINCT FROM OLD.instant
            OR NEW.unit IS DISTINCT FROM OLD.unit
            OR NEW.scale IS DISTINCT FROM OLD.scale
            OR NEW.currency IS DISTINCT FROM OLD.currency
            OR NEW.basis IS DISTINCT FROM OLD.basis
            OR NEW.source_doc_id IS DISTINCT FROM OLD.source_doc_id
            OR NEW.source_page IS DISTINCT FROM OLD.source_page
            OR NEW.source_locator IS DISTINCT FROM OLD.source_locator
            OR NEW.quote IS DISTINCT FROM OLD.quote
            OR NEW.quote_char_start IS DISTINCT FROM OLD.quote_char_start
            OR NEW.quote_char_end IS DISTINCT FROM OLD.quote_char_end
            OR NEW.bbox IS DISTINCT FROM OLD.bbox
        THEN
            RAISE EXCEPTION 'published fact evidence is immutable; insert a superseding fact';
        END IF;
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER fact_protect_published
BEFORE UPDATE OR DELETE ON fact
FOR EACH ROW EXECUTE FUNCTION fact_protect_published();
