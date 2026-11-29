-- KINSHIP Postgres schema for Supabase. GENERATED FILE, do not edit by hand.
-- Source of truth: alembic/versions/*. Regenerate with: make supabase-sql
-- Deployments apply migrations with `alembic upgrade head` (see .github/workflows/deploy.yml).
-- This file is for review and for bootstrapping a database from the Supabase SQL editor.
-- It contains no data and no secrets.

BEGIN;

CREATE TABLE alembic_version (
    version_num VARCHAR(32) NOT NULL, 
    CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num)
);

-- Running upgrade  -> 0001_initial

CREATE TABLE subjects (
    id UUID NOT NULL, 
    app_id VARCHAR(64) NOT NULL, 
    timezone VARCHAR(64) NOT NULL, 
    locale VARCHAR(35) NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    profile JSONB NOT NULL, 
    baseline JSONB NOT NULL, 
    current_plan JSONB NOT NULL, 
    open_flags JSONB NOT NULL, 
    last_reflected_at TIMESTAMP WITH TIME ZONE, 
    version INTEGER NOT NULL, 
    computed_through UUID NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    PRIMARY KEY (id)
);

CREATE INDEX ix_subjects_app_id ON subjects (app_id);

CREATE TABLE events (
    id UUID NOT NULL, 
    subject_id UUID NOT NULL, 
    seq INTEGER NOT NULL, 
    timestamp TIMESTAMP WITH TIME ZONE NOT NULL, 
    recorded_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    event_type VARCHAR(64) NOT NULL, 
    payload JSONB NOT NULL, 
    source VARCHAR(220) NOT NULL, 
    audit JSONB NOT NULL, 
    citations JSONB NOT NULL, 
    causation_id UUID, 
    correlation_id UUID, 
    prev_hash VARCHAR(64) NOT NULL, 
    hash VARCHAR(64) NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT uq_events_subject_seq UNIQUE (subject_id, seq), 
    FOREIGN KEY(subject_id) REFERENCES subjects (id) ON DELETE RESTRICT
);

CREATE INDEX ix_events_subject_timestamp ON events (subject_id, timestamp);

CREATE INDEX ix_events_subject_type ON events (subject_id, event_type);

CREATE INDEX ix_events_correlation_id ON events (correlation_id);

CREATE TABLE audit_log (
    id UUID NOT NULL, 
    run_id UUID, 
    subject_id UUID, 
    node VARCHAR(100) NOT NULL, 
    kind VARCHAR(64) NOT NULL, 
    payload JSONB NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(subject_id) REFERENCES subjects (id) ON DELETE RESTRICT
);

CREATE INDEX ix_audit_log_run_id ON audit_log (run_id);

CREATE INDEX ix_audit_log_subject_id ON audit_log (subject_id);

CREATE TABLE reflections (
    id UUID NOT NULL, 
    subject_id UUID NOT NULL, 
    event_id UUID NOT NULL, 
    window_start TIMESTAMP WITH TIME ZONE NOT NULL, 
    window_end TIMESTAMP WITH TIME ZONE NOT NULL, 
    route VARCHAR(16) NOT NULL, 
    report JSONB NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(subject_id) REFERENCES subjects (id) ON DELETE RESTRICT, 
    UNIQUE (event_id), 
    FOREIGN KEY(event_id) REFERENCES events (id) ON DELETE RESTRICT
);

CREATE INDEX ix_reflections_subject_id ON reflections (subject_id);

CREATE TABLE teach_back_results (
    id UUID NOT NULL, 
    subject_id UUID NOT NULL, 
    event_id UUID NOT NULL, 
    topic VARCHAR(100) NOT NULL, 
    attempt INTEGER NOT NULL, 
    literacy_level INTEGER NOT NULL, 
    score FLOAT NOT NULL, 
    passed BOOLEAN NOT NULL, 
    notes TEXT, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(subject_id) REFERENCES subjects (id) ON DELETE RESTRICT, 
    UNIQUE (event_id), 
    FOREIGN KEY(event_id) REFERENCES events (id) ON DELETE RESTRICT
);

CREATE INDEX ix_teach_back_results_subject_id ON teach_back_results (subject_id);

CREATE OR REPLACE FUNCTION kinship_reject_mutation() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION '% is append-only', TG_TABLE_NAME
                USING ERRCODE = 'integrity_constraint_violation';
        END;
        $$ LANGUAGE plpgsql;

CREATE TRIGGER events_append_only BEFORE UPDATE OR DELETE ON events FOR EACH ROW EXECUTE FUNCTION kinship_reject_mutation();

CREATE TRIGGER events_no_truncate BEFORE TRUNCATE ON events FOR EACH STATEMENT EXECUTE FUNCTION kinship_reject_mutation();

REVOKE UPDATE, DELETE, TRUNCATE ON events FROM PUBLIC;

CREATE TRIGGER audit_log_append_only BEFORE UPDATE OR DELETE ON audit_log FOR EACH ROW EXECUTE FUNCTION kinship_reject_mutation();

CREATE TRIGGER audit_log_no_truncate BEFORE TRUNCATE ON audit_log FOR EACH STATEMENT EXECUTE FUNCTION kinship_reject_mutation();

REVOKE UPDATE, DELETE, TRUNCATE ON audit_log FROM PUBLIC;

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE episodic_memories (
    memory_id UUID NOT NULL, 
    subject_id UUID NOT NULL, 
    source_event_id UUID NOT NULL, 
    event_type VARCHAR(64) NOT NULL, 
    text TEXT NOT NULL, 
    occurred_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    model_id VARCHAR(200) NOT NULL, 
    embedding VECTOR(384) NOT NULL, 
    PRIMARY KEY (memory_id)
);

CREATE INDEX ix_episodic_memories_subject_id ON episodic_memories (subject_id);

CREATE INDEX ix_episodic_memories_embedding ON episodic_memories USING hnsw (embedding vector_cosine_ops);

INSERT INTO alembic_version (version_num) VALUES ('0001_initial') RETURNING alembic_version.version_num;

-- Running upgrade 0001_initial -> 0002_api

CREATE TABLE api_users (
    sub VARCHAR(128) NOT NULL, 
    roles JSONB NOT NULL, 
    first_seen_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    last_seen_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    PRIMARY KEY (sub)
);

CREATE TABLE subject_access (
    subject_id UUID NOT NULL, 
    user_sub VARCHAR(128) NOT NULL, 
    role VARCHAR(32) NOT NULL, 
    granted_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    PRIMARY KEY (subject_id, user_sub), 
    FOREIGN KEY(subject_id) REFERENCES subjects (id) ON DELETE RESTRICT
);

CREATE INDEX ix_subject_access_user_sub ON subject_access (user_sub);

CREATE TABLE api_turns (
    id UUID NOT NULL, 
    subject_id UUID NOT NULL, 
    app_id VARCHAR(64) NOT NULL, 
    user_sub VARCHAR(128), 
    channel VARCHAR(16) NOT NULL, 
    origin VARCHAR(16) NOT NULL, 
    status VARCHAR(16) NOT NULL, 
    idempotency_key VARCHAR(200), 
    active_subject_id UUID, 
    pending_decision_id VARCHAR(64), 
    error_code VARCHAR(64), 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT uq_api_turns_idempotency UNIQUE (subject_id, idempotency_key), 
    CONSTRAINT uq_api_turns_active_subject UNIQUE (active_subject_id), 
    FOREIGN KEY(subject_id) REFERENCES subjects (id) ON DELETE RESTRICT
);

CREATE INDEX ix_api_turns_subject_created ON api_turns (subject_id, created_at);

CREATE TABLE channel_contacts (
    channel VARCHAR(16) NOT NULL, 
    contact_hash VARCHAR(64) NOT NULL, 
    subject_id UUID NOT NULL, 
    app_id VARCHAR(64) NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    PRIMARY KEY (channel, contact_hash), 
    FOREIGN KEY(subject_id) REFERENCES subjects (id) ON DELETE RESTRICT
);

CREATE INDEX ix_channel_contacts_subject_id ON channel_contacts (subject_id);

CREATE TABLE revoked_tokens (
    jti VARCHAR(128) NOT NULL, 
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    revoked_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    PRIMARY KEY (jti)
);

UPDATE alembic_version SET version_num='0002_api' WHERE alembic_version.version_num = '0001_initial';

COMMIT;
