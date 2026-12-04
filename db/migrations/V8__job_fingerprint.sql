-- What was analysed, so an identical repository can be served from cache.
-- For ZIP jobs commit_sha holds the SHA-256 of the file (ZIP jobs are not cached).
ALTER TABLE jobs ADD COLUMN commit_sha TEXT;
ALTER TABLE jobs ADD COLUMN analyzer_version TEXT;
ALTER TABLE jobs ADD COLUMN cached_from_job_id UUID REFERENCES jobs (id) ON DELETE SET NULL;

CREATE INDEX idx_jobs_cache_lookup ON jobs (repo_url, commit_sha, analyzer_version)
    WHERE status = 'DONE';

-- Used by the submit rate limit.
CREATE INDEX idx_jobs_user_created ON jobs (user_id, created_at);
