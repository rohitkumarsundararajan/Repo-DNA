package com.repodna.api;

import com.jayway.jsonpath.JsonPath;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.http.MediaType;
import org.springframework.jdbc.core.JdbcTemplate;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/** The findings endpoint (order, paging, filters, low confidence) and the section endpoints around it. */
class FindingApiTest extends ApiTestBase {

    private static final List<String> SEVERITY_ORDER = List.of("critical", "high", "medium", "low", "info");
    private static final List<String> CATEGORIES = List.of("smell", "solid", "security", "duplicate");

    @Autowired
    private JdbcTemplate jdbc;

    private static String fixture(String name) throws IOException {
        return Files.readString(Path.of("../../contract/fixtures/sample_sections/" + name + ".json"));
    }

    /** A DONE job whose given sections hold the sample findings. */
    private UUID jobWith(String token, String... sections) throws Exception {
        UUID jobId = createDoneJob(token);
        for (String section : sections) {
            mvc.perform(post("/internal/jobs/" + jobId + "/sections/" + section)
                            .header("X-Internal-Key", INTERNAL_KEY)
                            .contentType(MediaType.APPLICATION_JSON)
                            .content(fixture(section)))
                    .andExpect(status().isOk());
        }
        return jobId;
    }

    private String body(String token, String path) throws Exception {
        return getAs(token, path).andExpect(status().isOk()).andReturn().getResponse().getContentAsString();
    }

    private static int total(String json) {
        return JsonPath.<Integer>read(json, "$.total_items");
    }

    @Test
    void findingsAreOrderedWorstFirstAndNoCategoryMeansAll() throws Exception {
        String token = registerAndGetToken();
        UUID jobId = jobWith(token, "smell", "solid", "security", "duplicate");

        String all = body(token, "/jobs/" + jobId + "/findings?include_low=true&page_size=200");
        List<String> severities = JsonPath.read(all, "$.items[*].severity");
        assertTrue(total(all) > 0);
        for (int i = 1; i < severities.size(); i++) {
            assertTrue(SEVERITY_ORDER.indexOf(severities.get(i - 1)) <= SEVERITY_ORDER.indexOf(severities.get(i)),
                    "findings must be ordered by severity, worst first: " + severities);
        }

        int sum = 0;
        for (String category : CATEGORIES) {
            sum += total(body(token, "/jobs/" + jobId + "/findings?category=" + category
                    + "&include_low=true&page_size=1"));
        }
        assertEquals(sum, total(all));
    }

    @Test
    void pagingSplitsWithoutOverlapAndCapsThePageSize() throws Exception {
        String token = registerAndGetToken();
        UUID jobId = jobWith(token, "smell");
        String base = "/jobs/" + jobId + "/findings?category=smell&include_low=true&page_size=2";

        String first = body(token, base + "&page=0");
        String second = body(token, base + "&page=1");
        Set<String> seen = new HashSet<>(JsonPath.<List<String>>read(first, "$.items[*].fingerprint"));
        List<String> next = JsonPath.read(second, "$.items[*].fingerprint");
        assertEquals(2, seen.size());
        assertEquals(2, next.size());
        for (String fingerprint : next) {
            assertFalse(seen.contains(fingerprint), "page 2 repeats a finding of page 1");
        }

        getAs(token, base + "&page=2").andExpect(jsonPath("$.items.length()").value(0));
        getAs(token, "/jobs/" + jobId + "/findings?page_size=1000").andExpect(jsonPath("$.page_size").value(200));
    }

    @Test
    void filtersNarrowTheResult() throws Exception {
        String token = registerAndGetToken();
        UUID jobId = jobWith(token, "smell");
        String path = "/jobs/" + jobId + "/findings?include_low=true";

        String all = body(token, path);
        String severity = JsonPath.<List<String>>read(all, "$.items[*].severity").get(0);
        String filtered = body(token, path + "&severity=" + severity);
        List<String> severities = JsonPath.read(filtered, "$.items[*].severity");
        assertFalse(severities.isEmpty());
        for (String found : severities) {
            assertEquals(severity, found);
        }

        // the file filter is an exact match
        getAs(token, path + "&file=src/utils").andExpect(jsonPath("$.total_items").value(0));
        getAs(token, path + "&category=nothing").andExpect(status().isBadRequest());
        getAs(token, path + "&category=debt").andExpect(status().isBadRequest());
    }

    @Test
    void lowConfidenceFindingsAreHiddenUnlessAsked() throws Exception {
        String token = registerAndGetToken();
        UUID jobId = jobWith(token, "smell");

        List<String> normal = JsonPath.read(
                body(token, "/jobs/" + jobId + "/findings?category=smell"), "$.items[*].confidence");
        List<String> withLow = JsonPath.read(
                body(token, "/jobs/" + jobId + "/findings?category=smell&include_low=true"), "$.items[*].confidence");

        assertFalse(normal.contains("low"));
        assertTrue(withLow.contains("low"));
        assertEquals(normal.size() + 1, withLow.size());
    }

    @Test
    void jobWithoutSectionRowsStopsPolling() throws Exception {
        String token = registerAndGetToken();
        UUID jobId = createDoneJob(token);
        // what a DONE job from before the intelligence layer looks like
        jdbc.update("DELETE FROM job_sections WHERE job_id = ?", jobId);

        getAs(token, "/jobs/" + jobId + "/stages")
                .andExpect(jsonPath("$.sections_total").value(0))
                .andExpect(jsonPath("$.sections_complete").value(0))
                .andExpect(jsonPath("$.sections.length()").value(0));
        getAs(token, "/jobs/" + jobId)
                .andExpect(jsonPath("$.sections_total").value(0))
                .andExpect(jsonPath("$.partial").value(false));
        getAs(token, "/jobs/" + jobId + "/sections/smell").andExpect(jsonPath("$.status").value("SKIPPED"));
        getAs(token, "/jobs/" + jobId + "/debt")
                .andExpect(jsonPath("$.status").value("SKIPPED"))
                .andExpect(jsonPath("$.score").isEmpty());
    }

    @Test
    void otherUsersAndMissingTokensAreRefused() throws Exception {
        String token = registerAndGetToken();
        UUID jobId = jobWith(token, "smell");
        String other = registerAndGetToken();

        for (String path : List.of("/stages", "/findings", "/debt", "/sections/smell")) {
            getAs(other, "/jobs/" + jobId + path).andExpect(status().isNotFound());
            mvc.perform(get("/jobs/" + jobId + path)).andExpect(status().isUnauthorized());
        }
        getAs(token, "/jobs/not-a-uuid/stages").andExpect(status().isBadRequest());
    }
}