package com.repodna.api.job;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.util.Arrays;
import java.util.function.Supplier;

/**
 * Per-user limits on submitting jobs: a number per rolling hour and a number of jobs
 * still being analysed. Counts come from the jobs table. The per-user lock covers one
 * API instance, which is how this project is deployed.
 */
@Component
public class SubmitRateLimiter {

    private static final long ACTIVE_RETRY_SECONDS = 30;
    private static final int LOCK_STRIPES = 64;

    private final JdbcTemplate jdbc;
    private final int maxPerHour;
    private final int maxActive;
    private final Object[] locks = new Object[LOCK_STRIPES];

    public SubmitRateLimiter(JdbcTemplate jdbc,
                             @Value("${app.intelligence.submit-rate-limit-per-hour:20}") int maxPerHour,
                             @Value("${app.intelligence.max-active-jobs-per-user:3}") int maxActive) {
        this.jdbc = jdbc;
        this.maxPerHour = Math.max(maxPerHour, 1);
        this.maxActive = Math.max(maxActive, 1);
        Arrays.setAll(locks, i -> new Object());
    }

    /** Checks the limits and creates the job as one step, so parallel requests cannot slip through. */
    public <T> T submit(Long userId, Supplier<T> createJob) {
        synchronized (locks[Math.floorMod(userId.hashCode(), LOCK_STRIPES)]) {
            check(userId);
            return createJob.get();
        }
    }

    /** Throws {@link SubmitLimitExceededException} when the user may not submit now. */
    public void check(Long userId) {
        Integer lastHour = jdbc.queryForObject(
                "SELECT count(*) FROM jobs WHERE user_id = ? AND created_at > now() - interval '1 hour'",
                Integer.class, userId);
        if (lastHour != null && lastHour >= maxPerHour) {
            // A slot opens when the oldest of the newest maxPerHour jobs leaves the window.
            Long wait = jdbc.queryForObject(
                    "SELECT CEIL(EXTRACT(EPOCH FROM (created_at + interval '1 hour' - now())))::bigint "
                            + "FROM jobs WHERE user_id = ? AND created_at > now() - interval '1 hour' "
                            + "ORDER BY created_at DESC OFFSET ? LIMIT 1",
                    Long.class, userId, maxPerHour - 1);
            throw new SubmitLimitExceededException(
                    "Submit limit reached: at most " + maxPerHour + " jobs per hour",
                    Math.max(wait == null ? 1 : wait, 1));
        }

        Integer active = jdbc.queryForObject(
                "SELECT count(*) FROM jobs j WHERE j.user_id = ? AND (j.status IN ('QUEUED', 'RUNNING') "
                        + "OR (j.status = 'DONE' AND EXISTS (SELECT 1 FROM job_sections s "
                        + "WHERE s.job_id = j.id AND s.status IN ('PENDING', 'RUNNING'))))",
                Integer.class, userId);
        if (active != null && active >= maxActive) {
            throw new SubmitLimitExceededException(
                    "Active job limit reached: at most " + maxActive + " jobs can be analysed at once",
                    ACTIVE_RETRY_SECONDS);
        }
    }
}
