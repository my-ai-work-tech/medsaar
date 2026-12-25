-- 1. SOFT-DELETE COLUMNS (30-DAY RECOVERY WINDOW)
ALTER TABLE profiles
    ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ DEFAULT NULL,
    ADD COLUMN IF NOT EXISTS purge_after TIMESTAMPTZ DEFAULT NULL;

ALTER TABLE reports
    ADD COLUMN IF NOT EXISTS lab_name VARCHAR(160) DEFAULT NULL,
    ADD COLUMN IF NOT EXISTS report_date DATE DEFAULT CURRENT_DATE,
    ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ DEFAULT NULL,
    ADD COLUMN IF NOT EXISTS purge_after TIMESTAMPTZ DEFAULT NULL,
    ADD COLUMN IF NOT EXISTS deleted_with_profile BOOLEAN DEFAULT FALSE;

ALTER TABLE reports
    ADD COLUMN IF NOT EXISTS source_name_norm VARCHAR(160)
        GENERATED ALWAYS AS (
            LOWER(REGEXP_REPLACE(COALESCE(NULLIF(TRIM(lab_name), ''), source_type), '[^a-zA-Z0-9]+', ' ', 'g'))
        ) STORED;

CREATE INDEX IF NOT EXISTS idx_profiles_purge_after
    ON profiles (purge_after) WHERE deleted_at IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_reports_purge_after
    ON reports (purge_after) WHERE deleted_at IS NOT NULL;

-- 2. SOURCE + DATE DEDUPLICATION (HANDLES 'UNMAPPED' LOINC + PARTITIONS)
CREATE UNIQUE INDEX IF NOT EXISTS uq_active_report_source_date
    ON reports (profile_id, source_type, source_name_norm, report_date)
    WHERE deleted_at IS NULL AND profile_id IS NOT NULL;

ALTER TABLE lab_observations
    ADD COLUMN IF NOT EXISTS loinc_code VARCHAR(32) DEFAULT NULL;

ALTER TABLE lab_observations
    DROP COLUMN IF EXISTS param_norm;

ALTER TABLE lab_observations
    ADD COLUMN param_norm VARCHAR(128)
        GENERATED ALWAYS AS (
            LOWER(TRIM(
                CASE
                    WHEN UPPER(TRIM(COALESCE(loinc_code, ''))) IN ('', 'UNMAPPED', 'UNKNOWN', 'N/A', 'NONE')
                        THEN COALESCE(parameter_name, '')
                    ELSE loinc_code
                END
            ))
        ) STORED;

DELETE FROM lab_observations
WHERE (tableoid, ctid) IN (
    SELECT tableoid, ctid
    FROM (
        SELECT
            tableoid,
            ctid,
            ROW_NUMBER() OVER (
                PARTITION BY report_id, param_norm, observed_at
                ORDER BY tableoid, ctid DESC
            ) AS rn
        FROM lab_observations
    ) dups
    WHERE rn > 1
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_obs_report_param
    ON lab_observations (report_id, param_norm, observed_at);

-- 3. ABDM V3 HIU CONSENT & FIDELIUS ECDH KEYS
CREATE TABLE IF NOT EXISTS abdm_consent_requests (
    consent_request_id  UUID PRIMARY KEY,
    account_id          UUID NOT NULL REFERENCES accounts(account_id) ON DELETE CASCADE,
    profile_id          VARCHAR(20) NOT NULL REFERENCES profiles(profile_id) ON DELETE CASCADE,
    abha_address_enc    BYTEA NOT NULL,
    status              VARCHAR(32) NOT NULL DEFAULT 'REQUESTED',
    consent_artefact_id UUID,
    date_range_from     TIMESTAMPTZ NOT NULL,
    date_range_to       TIMESTAMPTZ NOT NULL,
    data_erase_at       TIMESTAMPTZ NOT NULL,
    created_at          TIMESTAMPTZ DEFAULT NOW(),
    updated_at          TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS abdm_hiu_keys (
    transaction_id      UUID PRIMARY KEY,
    consent_request_id  UUID NOT NULL REFERENCES abdm_consent_requests(consent_request_id) ON DELETE CASCADE,
    private_key_enc     BYTEA NOT NULL,
    nonce_enc           BYTEA NOT NULL,
    data_erase_at       TIMESTAMPTZ NOT NULL,
    created_at          TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_abdm_erase_at
    ON abdm_consent_requests (data_erase_at) WHERE status NOT IN ('REVOKED', 'EXPIRED');