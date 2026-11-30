-- 0002 — metric registry, shared by T2 and T3. Requires 0001.
-- A registry version is a full snapshot; publishing copies unchanged metrics forward.
-- Files are numbered globally across migrations/<tool>/ folders.

CREATE TABLE metric_registry_version (
    version      integer PRIMARY KEY CHECK (version >= 1),
    note         text NOT NULL CHECK (btrim(note) <> ''),
    published_at timestamptz NOT NULL,
    published_by text NOT NULL CHECK (btrim(published_by) <> '')
);

CREATE TABLE metric_definition (
    version             integer NOT NULL REFERENCES metric_registry_version (version),
    metric_id           text NOT NULL CHECK (metric_id ~ '^[a-z][a-z0-9_]{2,63}$'),
    name                text NOT NULL,
    definition          text NOT NULL,
    unit                text NOT NULL
        CHECK (unit IN ('currency', 'count', 'percent', 'ratio', 'days')),
    period_type         text NOT NULL CHECK (period_type IN ('duration', 'instant')),
    allowed_bases       jsonb NOT NULL CHECK (
        CASE WHEN jsonb_typeof(allowed_bases) = 'array'
            THEN allowed_bases <@ '["reported", "adjusted", "estimate"]'::jsonb
                AND jsonb_array_length(allowed_bases) >= 1
            ELSE FALSE
        END
    ),
    allowed_sources     jsonb NOT NULL CHECK (
        CASE WHEN jsonb_typeof(allowed_sources) = 'array'
            THEN allowed_sources <@ '["xbrl", "filing", "company_release", "industry_report", "news"]'::jsonb
                AND jsonb_array_length(allowed_sources) >= 1
            ELSE FALSE
        END
    ),
    tolerance_pct       numeric NOT NULL CHECK (tolerance_pct >= 0 AND tolerance_pct <= 100),
    reconciliation_rule text NOT NULL
        CHECK (reconciliation_rule IN ('identity', 'tolerance', 'none')),
    owner               text NOT NULL CHECK (btrim(owner) <> ''),

    PRIMARY KEY (version, metric_id),

    CONSTRAINT metric_identity_tolerance CHECK (
        reconciliation_rule <> 'identity' OR tolerance_pct = 0
    )
);

ALTER TABLE fact
    ADD CONSTRAINT fact_metric_registry_fk
    FOREIGN KEY (registry_version, metric_id)
    REFERENCES metric_definition (version, metric_id);

CREATE FUNCTION registry_version_immutable() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'published registry versions are immutable; publish a new version';
END;
$$;

CREATE TRIGGER metric_registry_version_immutable
BEFORE UPDATE OR DELETE ON metric_registry_version
FOR EACH ROW EXECUTE FUNCTION registry_version_immutable();

CREATE TRIGGER metric_definition_immutable
BEFORE UPDATE OR DELETE ON metric_definition
FOR EACH ROW EXECUTE FUNCTION registry_version_immutable();
