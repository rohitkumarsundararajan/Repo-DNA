package com.repodna.api;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.ResultActions;

import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/** Section ingestion, the section query endpoints and the additions to the Phase 1 endpoints. */
class SectionApiTest extends ApiTestBase {

    private static final String RUNNING = "{\"status\":\"RUNNING\"}";

    private static String fixture(String name) throws IOException {
        return Files.readString(Path.of("../../contract/fixtures/sample_sections/" + name + ".json"));
    }

    private ResultActions postSection(UUID jobId, String section, String body, String key) throws Exception {
        var request = post("/internal/jobs/" + jobId + "/sections/" + section)
                .contentType(MediaType.APPLICATION_JSON)
                .content(body);
        if (key != null) {
            request.header("X-Internal-Key", key);
        }
        return mvc.perform(request);
    }

    @ParameterizedTest
    @ValueSource(strings = {"smell", "solid", "pattern", "security", "test", "duplicate", "doc",
            "strength", "debt"})
    void everySampleSectionIsAccepted(String section) throws Exception {
        String token = registerAndGetToken();
        UUID jobId = createDoneJob(token);

        postSection(jobId, section, fixture(section), INTERNAL_KEY)
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("OK"));
        getAs(token, "/jobs/" + jobId + "/sections/" + section)
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("OK"));
    }

    @Test
    void rejectsBadRequests() throws Exception {
        UUID jobId = createDoneJob(registerAndGetToken());

        postSection(jobId, "smell", fixture("smell"), null).andExpect(status().isUnauthorized());
        postSection(jobId, "nothing", RUNNING, INTERNAL_KEY).andExpect(status().isBadRequest());
        postSection(jobId, "smell", "{\"section\":\"smell\"}", INTERNAL_KEY).andExpect(status().isBadRequest());
        postSection(jobId, "solid", fixture("smell"), INTERNAL_KEY).andExpect(status().isBadRequest());
        postSection(jobId, "smell", fixture("smell").replace("SMELL_GOD_CLASS", "SMELL_NOT_REAL"), INTERNAL_KEY)
                .andExpect(status().isBadRequest());
        postSection(UUID.randomUUID(), "smell", RUNNING, INTERNAL_KEY).andExpect(status().isNotFound());
    }

    @Test
    void failedJobGives409() throws Exception {
        UUID jobId = createJob(registerAndGetToken());
        internalStatus(jobId, "{\"status\":\"FAILED\"}", INTERNAL_KEY).andExpect(status().isNoContent());

        postSection(jobId, "smell", RUNNING, INTERNAL_KEY).andExpect(status().isConflict());
    }

    @Test
    void progressMovesFromPendingToDoneAndRepeatReplaces() throws Exception {
        String token = registerAndGetToken();
        UUID jobId = createDoneJob(token);

        getAs(token, "/jobs/" + jobId + "/stages")
                .andExpect(jsonPath("$.sections_total").value(9))
                .andExpect(jsonPath("$.sections_complete").value(0));

        postSection(jobId, "smell", RUNNING, INTERNAL_KEY).andExpect(status().isOk());
        postSection(jobId, "smell", fixture("smell"), INTERNAL_KEY).andExpect(status().isOk());
        postSection(jobId, "smell", fixture("smell"), INTERNAL_KEY).andExpect(status().isOk());

        // one of the four sample findings has low confidence
        getAs(token, "/jobs/" + jobId + "/findings?category=smell")
                .andExpect(jsonPath("$.total_items").value(3));
        getAs(token, "/jobs/" + jobId + "/findings?category=smell&include_low=true&page_size=2")
                .andExpect(jsonPath("$.total_items").value(4))
                .andExpect(jsonPath("$.total_pages").value(2))
                .andExpect(jsonPath("$.items.length()").value(2));
        getAs(token, "/jobs/" + jobId + "/findings?file=src/utils/legacy.py")
                .andExpect(jsonPath("$.items[0].rule_id").value("SMELL_ORPHAN_FILE"));
        getAs(token, "/jobs/" + jobId)
                .andExpect(jsonPath("$.sections_complete").value(1))
                .andExpect(jsonPath("$.partial").value(false));
    }

    @Test
    void debtScoreAppearsOnceTheSectionHasOne() throws Exception {
        String token = registerAndGetToken();
        UUID jobId = createDoneJob(token);

        getAs(token, "/jobs/" + jobId + "/debt")
                .andExpect(jsonPath("$.status").value("PENDING"))
                .andExpect(jsonPath("$.score").isEmpty());

        String partial = fixture("debt").replaceFirst("\"status\"\\s*:\\s*\"OK\"",
                "\"status\": \"PARTIAL\", \"reason\": \"one input section failed\"");
        postSection(jobId, "debt", partial, INTERNAL_KEY).andExpect(status().isOk());

        getAs(token, "/jobs/" + jobId + "/debt")
                .andExpect(jsonPath("$.status").value("PARTIAL"))
                .andExpect(jsonPath("$.score").value(68.0));
        getAs(token, "/jobs/" + jobId + "/dashboard").andExpect(jsonPath("$.debt").value(68.0));
        getAs(token, "/jobs/" + jobId).andExpect(jsonPath("$.partial").value(true));
    }

    @Test
    void onlyTheOwnerCanReadAndBadValuesGive400() throws Exception {
        String token = registerAndGetToken();
        UUID jobId = createDoneJob(token);

        getAs(registerAndGetToken(), "/jobs/" + jobId + "/stages").andExpect(status().isNotFound());
        getAs(token, "/jobs/" + jobId + "/sections/nothing").andExpect(status().isBadRequest());
        getAs(token, "/jobs/" + jobId + "/findings?severity=huge").andExpect(status().isBadRequest());
        getAs(token, "/jobs/" + jobId + "/findings?page=-1").andExpect(status().isBadRequest());
    }
}
