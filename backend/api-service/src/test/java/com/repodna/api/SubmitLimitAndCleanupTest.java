package com.repodna.api;

import com.repodna.api.job.StuckJobCleanup;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.http.MediaType;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.web.servlet.ResultActions;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.header;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/** Submit limits and the cleanup of sections that never finished. */
class SubmitLimitAndCleanupTest extends ApiTestBase {

    @Autowired
    private JdbcTemplate jdbc;

    @Autowired
    private StuckJobCleanup cleanup;

    private ResultActions submit(String token) throws Exception {
        return mvc.perform(post("/jobs")
                .header("Authorization", bearer(token))
                .contentType(MediaType.APPLICATION_JSON)
                .content("{\"repo_url\":\"" + REPO_URL + "\"}"));
    }

    @Test
    void fourthActiveJobIsRejected() throws Exception {
        String token = registerAndGetToken();
        UUID first = createJob(token);
        createJob(token);
        createJob(token);

        submit(token)
                .andExpect(status().isTooManyRequests())
                .andExpect(header().string("Retry-After", "30"))
                .andExpect(jsonPath("$.message").value(
                        "Active job limit reached: at most 3 jobs can be analysed at once"));

        jdbc.update("UPDATE jobs SET status = 'FAILED' WHERE id = ?", first);
        submit(token).andExpect(status().isCreated());
    }

    @Test
    void hourlyLimitIsEnforced() throws Exception {
        String token = registerAndGetToken();
        for (int i = 0; i < 20; i++) {
            UUID jobId = createJob(token);
            jdbc.update("UPDATE jobs SET status = 'FAILED' WHERE id = ?", jobId);
        }

        submit(token)
                .andExpect(status().isTooManyRequests())
                .andExpect(header().exists("Retry-After"))
                .andExpect(jsonPath("$.message").value("Submit limit reached: at most 20 jobs per hour"));
    }

    @Test
    void oldOpenSectionsAreFailed() throws Exception {
        UUID jobId = createDoneJob(registerAndGetToken());
        jdbc.update("UPDATE job_sections SET created_at = now() - interval '1 hour' "
                + "WHERE job_id = ? AND section <> 'debt'", jobId);

        cleanup.cleanupStuckSections();

        assertEquals(8, jdbc.queryForObject("SELECT count(*) FROM job_sections WHERE job_id = ? "
                + "AND status = 'FAILED' AND reason = 'section_timeout'", Integer.class, jobId));
        assertEquals("PENDING", jdbc.queryForObject(
                "SELECT status FROM job_sections WHERE job_id = ? AND section = 'debt'", String.class, jobId));
        assertEquals("DONE", jdbc.queryForObject(
                "SELECT status FROM jobs WHERE id = ?", String.class, jobId));
    }
}
