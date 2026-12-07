package com.repodna.api.cache;

import com.repodna.api.job.Job;
import com.repodna.api.job.JobRepository;
import com.repodna.api.job.SourceType;
import com.repodna.api.result.InternalRequestException;
import com.repodna.api.section.JobSection;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

import java.util.List;
import java.util.Locale;
import java.util.UUID;
import java.util.regex.Pattern;

/**
 * Serves an identical, fully analysed public repository from an earlier job.
 *
 * <p>The cache key is repository URL + commit SHA + analyzer version. Only git jobs take part
 * (ZIP jobs never hit and are never reused), and only results whose nine sections are all OK
 * are reused. A HIT copies the stored rows to the new job in one transaction.
 */
@Service
public class AnalysisCacheService {

    private static final Pattern SHA = Pattern.compile("^([0-9a-f]{40}|[0-9a-f]{64})$");
    private static final int MAX_URL_LENGTH = 2048;
    private static final int MAX_VERSION_LENGTH = 100;

    /** The same normalisation as {@link #normaliseUrl}, applied to the stored URL. */
    private static final String NORMALISED_SQL =
            "lower(regexp_replace(regexp_replace(regexp_replace(j.repo_url, '/+$', ''), '\\.git$', ''), '/+$', ''))";

    private static final String FIND_SOURCE_SQL =
            "SELECT j.id FROM jobs j "
                    + "WHERE j.status = 'DONE' AND j.commit_sha = ? AND j.analyzer_version = ? "
                    + "AND j.repo_url IS NOT NULL AND " + NORMALISED_SQL + " = ? AND j.id <> ? "
                    + "AND EXISTS (SELECT 1 FROM job_results r WHERE r.job_id = j.id) "
                    + "AND (SELECT count(*) FROM job_sections s WHERE s.job_id = j.id AND s.status = 'OK') = ? "
                    + "ORDER BY j.finished_at DESC NULLS LAST LIMIT 1";

    private final JdbcTemplate jdbc;
    private final TransactionTemplate tx;
    private final JobRepository jobs;
    private final boolean enabled;

    public AnalysisCacheService(JdbcTemplate jdbc,
                                PlatformTransactionManager transactionManager,
                                JobRepository jobs,
                                @Value("${app.intelligence.cache-enabled:true}") boolean enabled) {
        this.jdbc = jdbc;
        this.tx = new TransactionTemplate(transactionManager);
        this.jobs = jobs;
        this.enabled = enabled;
    }

    public FingerprintResponse handle(UUID jobId, FingerprintRequest request) {
        String stage = request.stage() == null ? "" : request.stage();
        if (!stage.equals("LOOKUP") && !stage.equals("CLONED")) {
            throw badRequest("invalid_stage", "stage must be LOOKUP or CLONED");
        }
        String version = request.analyzerVersion() == null ? "" : request.analyzerVersion().trim();
        if (version.isEmpty() || version.length() > MAX_VERSION_LENGTH) {
            throw badRequest("invalid_analyzer_version", "analyzer_version is required (at most "
                    + MAX_VERSION_LENGTH + " characters)");
        }
        String sha = request.commitSha() == null ? "" : request.commitSha().trim().toLowerCase(Locale.ROOT);
        if (!SHA.matcher(sha).matches()) {
            throw badRequest("invalid_commit_sha", "commit_sha must be a full lowercase hex git commit id");
        }

        Job job = jobs.findById(jobId).orElseThrow(() ->
                new InternalRequestException(HttpStatus.NOT_FOUND, "job_not_found", "Job not found"));
        if (job.getSourceType() != SourceType.GIT) {
            return FingerprintResponse.miss(); // ZIP jobs are never cached
        }
        return stage.equals("CLONED") ? cloned(jobId, sha, version) : lookup(jobId, request.repoUrl(), sha, version);
    }

    /** Records what was really cloned so a later identical request can reuse this job. */
    private FingerprintResponse cloned(UUID jobId, String sha, String version) {
        int updated = jdbc.update(
                "UPDATE jobs SET commit_sha = ?, analyzer_version = ? "
                        + "WHERE id = ? AND status IN ('QUEUED', 'RUNNING')",
                sha, version, jobId);
        if (updated == 0) {
            throw alreadyFinished();
        }
        return FingerprintResponse.miss();
    }

    private FingerprintResponse lookup(UUID jobId, String repoUrl, String sha, String version) {
        if (repoUrl == null || repoUrl.isBlank() || repoUrl.length() > MAX_URL_LENGTH) {
            throw badRequest("invalid_repo_url", "repo_url is required for LOOKUP");
        }
        if (!enabled) {
            return FingerprintResponse.miss();
        }
        String url = normaliseUrl(repoUrl);

        return tx.execute(status -> {
            // Holds the job row, so a result posted at the same moment waits for us.
            List<String> current = jdbc.query("SELECT status FROM jobs WHERE id = ? FOR UPDATE",
                    (rs, i) -> rs.getString(1), jobId);
            if (current.isEmpty()) {
                throw new InternalRequestException(HttpStatus.NOT_FOUND, "job_not_found", "Job not found");
            }
            if (!"QUEUED".equals(current.get(0)) && !"RUNNING".equals(current.get(0))) {
                throw alreadyFinished();
            }

            List<UUID> found = jdbc.query(FIND_SOURCE_SQL,
                    (rs, i) -> rs.getObject(1, UUID.class),
                    sha, version, url, jobId, JobSection.SECTIONS.size());
            if (found.isEmpty()) {
                return FingerprintResponse.miss();
            }
            copyResults(jobId, found.get(0), sha, version);
            return FingerprintResponse.hit();
        });
    }

    /** Copies every stored row of the source job to the new job. Runs inside the lookup transaction. */
    private void copyResults(UUID target, UUID source, String sha, String version) {
        int updated = jdbc.update(
                "UPDATE jobs SET status = 'DONE', error = NULL, started_at = COALESCE(started_at, now()), "
                        + "finished_at = now(), commit_sha = ?, analyzer_version = ?, cached_from_job_id = ? "
                        + "WHERE id = ? AND status IN ('QUEUED', 'RUNNING')",
                sha, version, source, target);
        if (updated == 0) {
            throw alreadyFinished();
        }

        // The stored result names its own job, so the copy gets the new job id.
        jdbc.update(
                "INSERT INTO job_results (job_id, schema_version, result) "
                        + "SELECT ?, schema_version, jsonb_set(result, '{job_id}', to_jsonb(?::text)) "
                        + "FROM job_results WHERE job_id = ?",
                target, target.toString(), source);
        jdbc.update(
                "INSERT INTO file_metrics (job_id, path, loc, cyclomatic, cognitive, max_nesting) "
                        + "SELECT ?, path, loc, cyclomatic, cognitive, max_nesting "
                        + "FROM file_metrics WHERE job_id = ?",
                target, source);
        jdbc.update(
                "INSERT INTO dna_scores (job_id, architecture, code, quality) "
                        + "SELECT ?, architecture, code, quality FROM dna_scores WHERE job_id = ?",
                target, source);
        jdbc.update(
                "INSERT INTO job_sections (job_id, section, status, reason, duration_ms, summary, "
                        + "created_at, started_at, finished_at) "
                        + "SELECT ?, section, status, reason, duration_ms, summary, now(), started_at, finished_at "
                        + "FROM job_sections WHERE job_id = ?",
                target, source);
        jdbc.update(
                "INSERT INTO findings (job_id, fingerprint, category, rule_id, severity, confidence, "
                        + "file, line_start, line_end, symbol, message, evidence) "
                        + "SELECT ?, fingerprint, category, rule_id, severity, confidence, "
                        + "file, line_start, line_end, symbol, message, evidence "
                        + "FROM findings WHERE job_id = ? ORDER BY id",
                target, source);
        jdbc.update(
                "INSERT INTO debt_scores (job_id, score, breakdown, top_files) "
                        + "SELECT ?, score, breakdown, top_files FROM debt_scores WHERE job_id = ?",
                target, source);
    }

    /** Lowercase, no trailing slash, no ".git": the same repository always gives the same text. */
    static String normaliseUrl(String url) {
        String value = url.trim().toLowerCase(Locale.ROOT).replaceAll("/+$", "");
        if (value.endsWith(".git")) {
            value = value.substring(0, value.length() - 4);
        }
        return value.replaceAll("/+$", "");
    }

    private static InternalRequestException badRequest(String code, String message) {
        return new InternalRequestException(HttpStatus.BAD_REQUEST, code, message);
    }

    private static InternalRequestException alreadyFinished() {
        return new InternalRequestException(HttpStatus.CONFLICT, "job_already_finished",
                "Job is already finished");
    }
}