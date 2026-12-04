package com.repodna.api.section;

import com.fasterxml.jackson.databind.JsonNode;
import com.repodna.api.result.InternalRequestException;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import java.util.stream.Collectors;

/** Stores what the worker reports per section. Never changes jobs.status. */
@Service
public class SectionIngestionService {

    private static final int BATCH_SIZE = 500;
    private static final int MAX_BODY_CHARS = 5_000_000;

    private final JdbcTemplate jdbc;
    private final TransactionTemplate tx;
    private final SectionSchemaValidator validator;
    private final int maxFindings;

    public SectionIngestionService(JdbcTemplate jdbc,
                                   PlatformTransactionManager transactionManager,
                                   SectionSchemaValidator validator,
                                   @Value("${app.intelligence.max-findings-per-section:500}") int maxFindings) {
        this.jdbc = jdbc;
        this.tx = new TransactionTemplate(transactionManager);
        this.validator = validator;
        this.maxFindings = maxFindings;
    }

    /** One PENDING row per section. Rows that already exist are left alone. */
    public void createPendingSections(UUID jobId) {
        jdbc.batchUpdate(
                "INSERT INTO job_sections (job_id, section) VALUES (?, ?) "
                        + "ON CONFLICT (job_id, section) DO NOTHING",
                JobSection.SECTIONS, JobSection.SECTIONS.size(),
                (ps, section) -> {
                    ps.setObject(1, jobId);
                    ps.setString(2, section);
                });
    }

    /** Handles a RUNNING marker or a finished payload and returns the stored status. */
    public SectionStatus ingest(UUID jobId, String section, String body) {
        if (!JobSection.SECTIONS.contains(section)) {
            throw badRequest("unknown_section", "Unknown section");
        }
        requireWritableJob(jobId, false);

        if (body.length() > MAX_BODY_CHARS) {
            throw badRequest("body_too_large", "Section payload is too large");
        }
        JsonNode root = validator.parse(body);
        if (root == null) {
            throw badRequest("invalid_section", "body must be a JSON object");
        }
        if (validator.isRunningMarker(root)) {
            markRunning(jobId, section);
            return SectionStatus.RUNNING;
        }
        check(section, root);

        SectionStatus status = SectionStatus.valueOf(root.path("status").asText());
        // One transaction: the section is replaced completely, or not at all.
        tx.executeWithoutResult(t -> {
            requireWritableJob(jobId, true);
            replace(jobId, section, status, root);
        });
        return status;
    }

    /** Marks a section as running and drops anything an earlier attempt stored. */
    public void markRunning(UUID jobId, String section) {
        tx.executeWithoutResult(t -> {
            requireWritableJob(jobId, true);
            jdbc.update(
                    "INSERT INTO job_sections (job_id, section, status, started_at) "
                            + "VALUES (?, ?, 'RUNNING', now()) "
                            + "ON CONFLICT (job_id, section) DO UPDATE SET status = 'RUNNING', "
                            + "reason = NULL, duration_ms = NULL, summary = '{}'::jsonb, "
                            + "started_at = now(), finished_at = NULL",
                    jobId, section);
            deleteResults(jobId, section);
        });
    }

    private void check(String section, JsonNode root) {
        List<String> errors = validator.validate(root);
        if (!errors.isEmpty()) {
            throw badRequest("invalid_section", errors.stream().limit(5).collect(Collectors.joining("; ")));
        }
        if (!section.equals(root.path("section").asText())) {
            throw badRequest("section_mismatch", "section in the body does not match the URL");
        }
        JsonNode findings = root.path("findings");
        if (findings.size() > maxFindings) {
            throw badRequest("too_many_findings", "A section may hold at most " + maxFindings + " findings");
        }
        for (JsonNode finding : findings) {
            if (!validator.isKnownRule(finding.path("rule_id").asText(), section)) {
                throw badRequest("unknown_rule_id",
                        "rule_id is not in the catalogue for this section: " + finding.path("rule_id").asText());
            }
        }
    }

    private void replace(UUID jobId, String section, SectionStatus status, JsonNode root) {
        String reason = root.hasNonNull("reason") ? root.path("reason").asText() : null;
        int durationMs = (int) Math.min(root.path("duration_ms").asLong(), Integer.MAX_VALUE);

        jdbc.update(
                "INSERT INTO job_sections "
                        + "(job_id, section, status, reason, duration_ms, summary, finished_at) "
                        + "VALUES (?, ?, ?, ?, ?, ?::jsonb, now()) "
                        + "ON CONFLICT (job_id, section) DO UPDATE SET status = EXCLUDED.status, "
                        + "reason = EXCLUDED.reason, duration_ms = EXCLUDED.duration_ms, "
                        + "summary = EXCLUDED.summary, finished_at = now()",
                jobId, section, status.name(), reason, durationMs, root.path("summary").toString());

        deleteResults(jobId, section);

        List<JsonNode> findings = new ArrayList<>();
        root.path("findings").forEach(findings::add);
        jdbc.batchUpdate(
                "INSERT INTO findings (job_id, fingerprint, category, rule_id, severity, confidence, "
                        + "file, line_start, line_end, symbol, message, evidence) "
                        + "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?::jsonb)",
                findings, BATCH_SIZE,
                (ps, f) -> {
                    ps.setObject(1, jobId);
                    ps.setString(2, f.path("fingerprint").asText());
                    ps.setString(3, f.path("category").asText());
                    ps.setString(4, f.path("rule_id").asText());
                    ps.setString(5, f.path("severity").asText());
                    ps.setString(6, f.path("confidence").asText());
                    ps.setString(7, f.path("file").asText());
                    ps.setObject(8, lineNumber(f, "line_start"), java.sql.Types.INTEGER);
                    ps.setObject(9, lineNumber(f, "line_end"), java.sql.Types.INTEGER);
                    ps.setString(10, f.path("symbol").asText());
                    ps.setString(11, f.path("message").asText());
                    ps.setString(12, f.path("evidence").toString());
                });

        if ("debt".equals(section) && (status == SectionStatus.OK || status == SectionStatus.PARTIAL)) {
            JsonNode summary = root.path("summary");
            jdbc.update(
                    "INSERT INTO debt_scores (job_id, score, breakdown, top_files) "
                            + "VALUES (?, ?, ?::jsonb, ?::jsonb)",
                    jobId, summary.path("score").decimalValue(),
                    summary.path("breakdown").toString(), summary.path("top_files").toString());
        }
    }

    private void deleteResults(UUID jobId, String section) {
        jdbc.update("DELETE FROM findings WHERE job_id = ? AND category = ?", jobId, section);
        if ("debt".equals(section)) {
            jdbc.update("DELETE FROM debt_scores WHERE job_id = ?", jobId);
        }
    }

    /** 404 if the job does not exist, 409 if it FAILED. With lock, holds the job row. */
    private void requireWritableJob(UUID jobId, boolean lock) {
        List<String> found = jdbc.query(
                "SELECT status FROM jobs WHERE id = ?" + (lock ? " FOR UPDATE" : ""),
                (rs, i) -> rs.getString(1), jobId);
        if (found.isEmpty()) {
            throw new InternalRequestException(HttpStatus.NOT_FOUND, "job_not_found", "Job not found");
        }
        if ("FAILED".equals(found.get(0))) {
            throw new InternalRequestException(HttpStatus.CONFLICT, "job_failed", "Job has failed");
        }
    }

    private static Integer lineNumber(JsonNode finding, String field) {
        JsonNode value = finding.path(field);
        return value.isNumber() ? value.intValue() : null;
    }

    private static InternalRequestException badRequest(String code, String message) {
        return new InternalRequestException(HttpStatus.BAD_REQUEST, code, message);
    }
}
