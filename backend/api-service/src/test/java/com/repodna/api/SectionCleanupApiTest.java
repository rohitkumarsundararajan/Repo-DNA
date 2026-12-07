package com.repodna.api;

import com.repodna.api.job.StuckJobCleanup;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.http.MediaType;
import org.springframework.jdbc.core.JdbcTemplate;

import static org.hamcrest.Matchers.containsString;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.content;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/** Stuck sections and stuck jobs are failed by the cleanup task. The task is called directly here. */
class SectionCleanupApiTest extends ApiTestBase {

    @Autowired
    private StuckJobCleanup cleanup;

    @Autowired
    private JdbcTemplate jdbc;

    private static String fixture(String name) throws IOException {
        return Files.readString(Path.of("../../contract/fixtures/sample_sections/" + name + ".json"));
    }

    private org.springframework.test.web.servlet.ResultActions postSection(UUID jobId, String section, String body)
            throws Exception {
        return mvc.perform(post("/internal/jobs/" + jobId + "/sections/" + section)
                .header("X-Internal-Key", INTERNAL_KEY)
                .contentType(MediaType.APPLICATION_JSON)
                .content(body));
    }

    @Test
    void oldPendingSectionFailsAndTheJobStaysDone() throws Exception {
        String token = registerAndGetToken();
        UUID jobId = createDoneJob(token);
        jdbc.update("UPDATE job_sections SET created_at = now() - interval '2 hours' "
                + "WHERE job_id = ? AND section = 'smell'", jobId);

        cleanup.cleanupStuckSections();

        getAs(token, "/jobs/" + jobId + "/stages")
                .andExpect(jsonPath("$.sections[?(@.section=='smell')].status").value("FAILED"))
                .andExpect(jsonPath("$.sections[?(@.section=='smell')].reason").value("section_timeout"))
                .andExpect(jsonPath("$.sections[?(@.section=='solid')].status").value("PENDING"))
                .andExpect(jsonPath("$.sections_complete").value(1));
        getAs(token, "/jobs/" + jobId)
                .andExpect(content().string(containsString("DONE")))
                .andExpect(jsonPath("$.partial").value(true));
    }

    @Test
    void oldRunningSectionFails() throws Exception {
        String token = registerAndGetToken();
        UUID jobId = createDoneJob(token);
        postSection(jobId, "solid", "{\"status\":\"RUNNING\"}").andExpect(status().isOk());
        jdbc.update("UPDATE job_sections SET started_at = now() - interval '2 hours' "
                + "WHERE job_id = ? AND section = 'solid'", jobId);

        cleanup.cleanupStuckSections();

        getAs(token, "/jobs/" + jobId + "/sections/solid")
                .andExpect(jsonPath("$.status").value("FAILED"))
                .andExpect(jsonPath("$.reason").value("section_timeout"));
    }

    @Test
    void recentSectionsAreLeftAlone() throws Exception {
        String token = registerAndGetToken();
        UUID jobId = createDoneJob(token);

        cleanup.cleanupStuckSections();

        getAs(token, "/jobs/" + jobId + "/stages")
                .andExpect(jsonPath("$.sections_total").value(9))
                .andExpect(jsonPath("$.sections_complete").value(0));
    }

    @Test
    void lateResultReplacesTheTimeoutFailure() throws Exception {
        String token = registerAndGetToken();
        UUID jobId = createDoneJob(token);
        jdbc.update("UPDATE job_sections SET created_at = now() - interval '2 hours' "
                + "WHERE job_id = ? AND section = 'smell'", jobId);
        cleanup.cleanupStuckSections();

        postSection(jobId, "smell", fixture("smell"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("OK"));

        getAs(token, "/jobs/" + jobId + "/sections/smell").andExpect(jsonPath("$.status").value("OK"));
    }

    @Test
    void jobRunningTooLongFailsWithWorkerTimeout() throws Exception {
        String token = registerAndGetToken();
        UUID jobId = createJob(token);
        internalStatus(jobId, "{\"status\":\"RUNNING\"}", INTERNAL_KEY).andExpect(status().isNoContent());
        jdbc.update("UPDATE jobs SET started_at = now() - interval '2 hours' WHERE id = ?", jobId);

        cleanup.failStuckJobs();

        getAs(token, "/jobs/" + jobId)
                .andExpect(content().string(containsString("FAILED")))
                .andExpect(content().string(containsString("worker_timeout")));
    }
}