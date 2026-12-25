-- ============================================================================
-- MedSaar AI — PostgreSQL 18 Unified Schema (Zero-Redis + Annual Partitioning)
-- ============================================================================
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- Optional Cloud SQL extensions (skipped gracefully in local postgres:18 Docker)
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_available_extensions WHERE name = 'pgaudit') THEN
        CREATE EXTENSION IF NOT EXISTS pgaudit;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_available_extensions WHERE name = 'pg_cron') THEN
        CREATE EXTENSION IF NOT EXISTS pg_cron;
    END IF;
END $$;

-- ZONE 1: ENCRYPTED PII TABLES
CREATE TABLE IF NOT EXISTS accounts (
    account_id      UUID PRIMARY KEY DEFAULT uuidv7(),
    phone_hash      VARCHAR(64) UNIQUE NOT NULL,
    phone_encrypted BYTEA NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS profiles (
    profile_id        VARCHAR(20) PRIMARY KEY,
    account_id        UUID NOT NULL REFERENCES accounts(account_id) ON DELETE CASCADE,
    is_default        BOOLEAN NOT NULL DEFAULT FALSE,
    full_name_enc     BYTEA NOT NULL,
    age               SMALLINT NOT NULL CHECK (age >= 0 AND age <= 120),
    gender            VARCHAR(16) NOT NULL CHECK (gender IN ('male', 'female', 'other')),
    abha_address_enc  BYTEA,
    abha_verified     BOOLEAN NOT NULL DEFAULT FALSE,
    is_minor          BOOLEAN NOT NULL DEFAULT FALSE,
    parental_consent  BOOLEAN NOT NULL DEFAULT FALSE,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_profiles_account ON profiles (account_id);

-- ZONE 2: REPORTS & DE-IDENTIFIED OBSERVATIONS (ZERO PII)
CREATE TABLE IF NOT EXISTS reports (
    report_id         UUID PRIMARY KEY DEFAULT uuidv7(),
    account_id        UUID NOT NULL REFERENCES accounts(account_id) ON DELETE CASCADE,
    profile_id        VARCHAR(20) REFERENCES profiles(profile_id) ON DELETE SET NULL,
    source_type       VARCHAR(32) NOT NULL,
    lab_name          VARCHAR(160) NOT NULL DEFAULT 'Unknown Lab',
    report_date       DATE NOT NULL,
    gcs_uri           TEXT NOT NULL,
    status            VARCHAR(32) NOT NULL,
    match_confidence  NUMERIC(5,2),
    graph_thread_id   VARCHAR(64),
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_reports_account ON reports (account_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_reports_profile ON reports (profile_id, report_date DESC);

CREATE TABLE IF NOT EXISTS lab_observations (
    observation_id    UUID NOT NULL DEFAULT uuidv7(),
    report_id         UUID NOT NULL REFERENCES reports(report_id) ON DELETE CASCADE,
    profile_id        VARCHAR(20) NOT NULL REFERENCES profiles(profile_id) ON DELETE CASCADE,
    loinc_code        VARCHAR(32) NOT NULL DEFAULT 'UNMAPPED',
    parameter_name    VARCHAR(128) NOT NULL,
    value_numeric     DOUBLE PRECISION NOT NULL,
    unit              VARCHAR(32) NOT NULL,
    original_value    DOUBLE PRECISION,
    original_unit     VARCHAR(32),
    ref_low           DOUBLE PRECISION,
    ref_high          DOUBLE PRECISION,
    flag              VARCHAR(16) NOT NULL CHECK (flag IN ('NORMAL', 'LOW', 'HIGH')),
    observed_at       DATE NOT NULL,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (observation_id, observed_at)
) PARTITION BY RANGE (observed_at);

CREATE TABLE IF NOT EXISTS lab_observations_2025 PARTITION OF lab_observations
    FOR VALUES FROM ('2025-01-01') TO ('2026-01-01');
CREATE TABLE IF NOT EXISTS lab_observations_2026 PARTITION OF lab_observations
    FOR VALUES FROM ('2026-01-01') TO ('2027-01-01');
CREATE TABLE IF NOT EXISTS lab_observations_2027 PARTITION OF lab_observations
    FOR VALUES FROM ('2027-01-01') TO ('2028-01-01');
CREATE TABLE IF NOT EXISTS lab_observations_default PARTITION OF lab_observations DEFAULT;

CREATE INDEX IF NOT EXISTS idx_obs_profile_loinc_date
    ON lab_observations (profile_id, loinc_code, observed_at DESC);

-- ZONE 3: EPHEMERAL TABLES (REPLACES REDIS / MEMORYSTORE)
CREATE TABLE IF NOT EXISTS otp_verifications (
    phone_hash   VARCHAR(64) PRIMARY KEY,
    otp_hash     VARCHAR(64) NOT NULL,
    attempts     SMALLINT NOT NULL DEFAULT 0,
    expires_at   TIMESTAMPTZ NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_otp_expires ON otp_verifications (expires_at);

CREATE TABLE IF NOT EXISTS api_rate_limits (
    bucket_key   VARCHAR(128) PRIMARY KEY,
    hit_count    INTEGER NOT NULL DEFAULT 1,
    window_end   TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_rate_window ON api_rate_limits (window_end);

CREATE TABLE IF NOT EXISTS abdm_ephemeral_keys (
    transaction_id  UUID PRIMARY KEY,
    profile_id      VARCHAR(20) NOT NULL,
    private_key_enc BYTEA NOT NULL,
    nonce_enc       BYTEA NOT NULL,
    expires_at      TIMESTAMPTZ NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_abdm_keys_expires ON abdm_ephemeral_keys (expires_at);

-- ZONE 4: TAMPER-EVIDENT AUDIT LOGS
CREATE TABLE IF NOT EXISTS audit_logs (
    audit_id    UUID PRIMARY KEY DEFAULT uuidv7(),
    account_id  UUID,
    profile_id  VARCHAR(20),
    action      VARCHAR(64) NOT NULL,
    detail      TEXT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_logs (created_at DESC);

-- Automated 15-minute cleanup when pg_cron is active (GCP Cloud SQL)
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'pg_cron') THEN
        IF NOT EXISTS (SELECT 1 FROM cron.job WHERE jobname = 'medsaar-purge-ephemeral') THEN
            PERFORM cron.schedule(
                'medsaar-purge-ephemeral',
                '*/15 * * * *',
                $cron$
                DELETE FROM otp_verifications WHERE expires_at <= NOW();
                DELETE FROM api_rate_limits WHERE window_end <= NOW();
                DELETE FROM abdm_ephemeral_keys WHERE expires_at <= NOW();
                $cron$
            );
        END IF;
    END IF;
END $$;
