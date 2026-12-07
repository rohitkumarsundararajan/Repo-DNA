package com.repodna.api;

import com.repodna.api.job.Job;
import com.repodna.api.job.JobRepository;
import com.repodna.api.job.SourceType;
import com.repodna.api.section.JobSection;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.ResultActions;

import static org.hamcrest.Matchers.containsString;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.content;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/** The analysis cache: LOOKUP hit and miss, CLONED, and the cases that must never be served from cache. */
class CacheApiTest extends ApiTestBase {

    @Autowired
    private JobRepository jobRepository;

    // every test uses its own commit and version, so tests cannot reuse each other's jobs
    private static String newSha() {
        return (UUID.randomUUID().toString() + UUID.randomUUID()).replace("-", "").substring(0, 40);
    }

    private static String newVersion() {
        return "test-" + UUID.randomUUID();
    }

    private static String fixture(String name) throws IOException {
        return Files.readString(Path.of("../../contract/fixtures/sample_sections/" + name + ".json"));
    }

    private ResultActions fingerprint(UUID jobId, String url, String sha, String version, String stage,
                                      String key) throws Exception {
        String body = "{\"repo_url\":" + (url == null ? "null" : "\"" + url + "\"")
                + ",\"commit_sha\":\"" + sha + "\",\"analyzer_version\":\"" + version
                + "\",\"stage\":\"" + stage + "\"}";
        var request = post("/internal/jobs/" + jobId + "/fingerprint")
                .contentType(MediaType.APPLICATION_JSON)
                .content(body);
        if (key != null) {
            request.header("X-Internal-Key", key);
        }
        return mvc.perform(request);
    }

    private ResultActions lookup(UUID jobId, String url, String sha, String version) throws Exception {
        return fingerprint(jobId, url, sha, version, "LOOKUP", INTERNAL_KEY);
    }

    private void postSection(UUID jobId, String section, String body) throws Exception {
        mvc.perform(post("/internal/jobs/" + jobId + "/sections/" + section)
                        .header("X-Internal-Key", INTERNAL_KEY)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(body))
                .andExpect(status().isOk());
    }

    /** Plays a full worker run: CLONED, RUNNING, core result and all nine sections. */
    private UUID analysedJob(String token, String sha, String version, boolean partialDebt) throws Exception {
        UUID jobId = createJob(token);
        fingerprint(jobId, REPO_URL, sha, version, "CLONED", INTERNAL_KEY)
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.result").value("MISS"));
        internalStatus(jobId, "{\"status\":\"RUNNING\"}", INTERNAL_KEY).andExpect(status().isNoContent());
        internalResult(jobId, sampleResultFor(jobId), INTERNAL_KEY).andExpect(status().isNoContent());
        for (String section : JobSection.SECTIONS) {
            String body = fixture(section);
            if (partialDebt && section.equals("debt")) {
                body = body.replaceFirst("\"status\"\\s*:\\s*\"OK\"",
                        "\"status\": \"PARTIAL\", \"reason\": \"one input section failed\"");
            }
            postSection(jobId, section, body);
        }
        return jobId;
    }

    @Test
    void identicalRepositoryIsServedFromCache() throws Exception {
        String sha = newSha();
        String version = newVersion();
        String ownerToken = registerAndGetToken();
        UUID source = analysedJob(ownerToken, sha, version, false);

        String token = registerAndGetToken();
        UUID target = createJob(token);

        // the URL is typed differently: case, ".git" and a trailing slash do not matter
        lookup(target, "https://GitHub.com/repodna-demo/mini-flask-shop.git/", sha, version)
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.result").value("HIT"));

        getAs(token, "/jobs/" + target)
                .andExpect(content().string(containsString("DONE")))
                .andExpect(jsonPath("$.sections_complete").value(9))
                .andExpect(jsonPath("$.sections_total").value(9))
                .andExpect(jsonPath("$.partial").value(false));
        getAs(token, "/jobs/" + target + "/result")
                .andExpect(jsonPath("$.job_id").value(target.toString()));
        getAs(token, "/jobs/" + target + "/findings?category=smell")
                .andExpect(jsonPath("$.total_items").value(3));
        getAs(token, "/jobs/" + target + "/debt").andExpect(jsonPath("$.score").value(68.0));
        getAs(token, "/jobs/" + target + "/dashboard").andExpect(jsonPath("$.debt").value(68.0));

        // the source job is untouched
        getAs(ownerToken, "/jobs/" + source + "/result")
                .andExpect(jsonPath("$.job_id").value(source.toString()));

        // the job is finished now, so a second lookup is refused
        lookup(target, REPO_URL, sha, version).andExpect(status().isConflict());
    }

    @Test
    void nothingMatchingGivesMissAndJobStaysQueued() throws Exception {
        String sha = newSha();
        String version = newVersion();
        analysedJob(registerAndGetToken(), sha, version, false);

        String token = registerAndGetToken();
        UUID target = createJob(token);

        lookup(target, REPO_URL, newSha(), version)
                .andExpect(status().isOk()).andExpect(jsonPath("$.result").value("MISS"));
        lookup(target, "https://github.com/someone-else/other-repo", sha, version)
                .andExpect(status().isOk()).andExpect(jsonPath("$.result").value("MISS"));

        getAs(token, "/jobs/" + target).andExpect(content().string(containsString("QUEUED")));
    }

    @Test
    void newAnalyzerVersionMisses() throws Exception {
        String sha = newSha();
        String version = newVersion();
        analysedJob(registerAndGetToken(), sha, version, false);

        UUID target = createJob(registerAndGetToken());

        lookup(target, REPO_URL, sha, newVersion())
                .andExpect(status().isOk()).andExpect(jsonPath("$.result").value("MISS"));
        lookup(target, REPO_URL, sha, version)
                .andExpect(status().isOk()).andExpect(jsonPath("$.result").value("HIT"));
    }

    @Test
    void resultThatIsNotFullyOkIsNotReused() throws Exception {
        String sha = newSha();
        String version = newVersion();
        analysedJob(registerAndGetToken(), sha, version, true);

        UUID target = createJob(registerAndGetToken());

        lookup(target, REPO_URL, sha, version)
                .andExpect(status().isOk()).andExpect(jsonPath("$.result").value("MISS"));
    }

    @Test
    void zipJobsNeverHitAndStoreNothing() throws Exception {
        String sha = newSha();
        String version = newVersion();
        analysedJob(registerAndGetToken(), sha, version, false);

        Long userId = jobRepository.findById(createJob(registerAndGetToken())).orElseThrow().getUserId();
        Job zip = new Job();
        zip.setId(UUID.randomUUID());
        zip.setUserId(userId);
        zip.setSourceType(SourceType.ZIP);
        zip.setZipPath("cache-test.zip");
        jobRepository.save(zip);

        lookup(zip.getId(), REPO_URL, sha, version)
                .andExpect(status().isOk()).andExpect(jsonPath("$.result").value("MISS"));
        fingerprint(zip.getId(), null, sha, version, "CLONED", INTERNAL_KEY)
                .andExpect(status().isOk()).andExpect(jsonPath("$.result").value("MISS"));

        assertNull(jobRepository.findById(zip.getId()).orElseThrow().getCommitSha());
    }

    @Test
    void clonedStageStoresTheCommitAndVersion() throws Exception {
        String sha = newSha();
        String version = newVersion();
        UUID jobId = createJob(registerAndGetToken());

        fingerprint(jobId, null, sha.toUpperCase(), version, "CLONED", INTERNAL_KEY)
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.result").value("MISS"));

        Job job = jobRepository.findById(jobId).orElseThrow();
        assertEquals(sha, job.getCommitSha());
        assertEquals(version, job.getAnalyzerVersion());
    }

    @Test
    void badRequestsAreRejected() throws Exception {
        UUID jobId = createJob(registerAndGetToken());
        String sha = newSha();
        String version = newVersion();

        fingerprint(jobId, REPO_URL, sha, version, "LOOKUP", null).andExpect(status().isUnauthorized());
        fingerprint(jobId, REPO_URL, sha, version, "LOOKUP", "wrong-key").andExpect(status().isUnauthorized());
        fingerprint(UUID.randomUUID(), REPO_URL, sha, version, "LOOKUP", INTERNAL_KEY)
                .andExpect(status().isNotFound());

        fingerprint(jobId, REPO_URL, sha, version, "NOPE", INTERNAL_KEY).andExpect(status().isBadRequest());
        fingerprint(jobId, REPO_URL, sha, "", "LOOKUP", INTERNAL_KEY).andExpect(status().isBadRequest());
        fingerprint(jobId, REPO_URL, "not-a-sha", version, "LOOKUP", INTERNAL_KEY)
                .andExpect(status().isBadRequest());
        fingerprint(jobId, null, sha, version, "LOOKUP", INTERNAL_KEY).andExpect(status().isBadRequest());
    }

    @Test
    void finishedJobGives409() throws Exception {
        UUID jobId = createDoneJob(registerAndGetToken());

        lookup(jobId, REPO_URL, newSha(), newVersion()).andExpect(status().isConflict());
        fingerprint(jobId, null, newSha(), newVersion(), "CLONED", INTERNAL_KEY)
                .andExpect(status().isConflict());
    }
}