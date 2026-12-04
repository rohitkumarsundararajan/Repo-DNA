-- Phase 2 intelligence layer: section progress, findings and technical debt.
-- jobs.status is deliberately left unchanged.

CREATE TABLE job_sections (
    job_id      UUID        NOT NULL REFERENCES jobs (id) ON DELETE CASCADE,
    section     TEXT        NOT NULL
                CHECK (section IN ('smell', 'solid', 'pattern', 'security', 'test', 'duplicate', 'doc', 'strength', 'debt')),
    status      TEXT        NOT NULL DEFAULT 'PENDING'
                CHECK (status IN ('PENDING', 'RUNNING', 'OK', 'PARTIAL', 'SKIPPED', 'FAILED')),
    reason      TEXT,
    duration_ms INTEGER     CHECK (duration_ms >= 0),
    summary     JSONB       NOT NULL DEFAULT '{}'::jsonb,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    started_at  TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    PRIMARY KEY (job_id, section)
);

-- Used by the stuck section cleanup.
CREATE INDEX idx_job_sections_open ON job_sections (status)
    WHERE status IN ('PENDING', 'RUNNING');

CREATE TABLE findings (
    id          BIGINT  GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    job_id      UUID    NOT NULL REFERENCES jobs (id) ON DELETE CASCADE,
    fingerprint TEXT    NOT NULL,
    category    TEXT    NOT NULL
                CHECK (category IN ('smell', 'solid', 'pattern', 'security', 'test', 'duplicate', 'doc', 'strength')),
    rule_id     TEXT    NOT NULL,
    severity    TEXT    NOT NULL
                CHECK (severity IN ('info', 'low', 'medium', 'high', 'critical')),
    confidence  TEXT    NOT NULL
                CHECK (confidence IN ('low', 'medium', 'high')),
    file        TEXT    NOT NULL DEFAULT '',
    line_start  INTEGER CHECK (line_start >= 1),
    line_end    INTEGER CHECK (line_end >= 1),
    symbol      TEXT    NOT NULL DEFAULT '',
    message     TEXT    NOT NULL,
    evidence    JSONB   NOT NULL DEFAULT '{}'::jsonb,
    CONSTRAINT chk_findings_critical CHECK (
        severity <> 'critical' OR (category = 'security' AND confidence = 'high')
    )
);

CREATE INDEX idx_findings_job_category ON findings (job_id, category);
CREATE INDEX idx_findings_job_fingerprint ON findings (job_id, fingerprint);

CREATE TABLE debt_scores (
    job_id    UUID         PRIMARY KEY REFERENCES jobs (id) ON DELETE CASCADE,
    score     NUMERIC(5,2) NOT NULL CHECK (score >= 0 AND score <= 100),
    breakdown JSONB        NOT NULL,
    top_files JSONB        NOT NULL
);
