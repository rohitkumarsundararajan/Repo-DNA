package com.repodna.api;

import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.springframework.http.MediaType;
import org.springframework.test.context.TestPropertySource;
import org.springframework.test.web.servlet.ResultActions;

import static org.hamcrest.Matchers.containsString;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.header;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/** Submit limits, with small limits so the tests stay fast: 3 jobs per hour and 2 active jobs. */
@TestPropertySource(properties = {
        "app.intelligence.submit-rate-limit-per-hour=3",
        "app.intelligence.max-active-jobs-per-user=2"
})
class RateLimitApiTest extends ApiTestBase {

    private ResultActions submit(String token) throws Exception {
        return mvc.perform(post("/jobs")
                .header("Authorization", bearer(token))
                .contentType(MediaType.APPLICATION_JSON)
                .content("{\"repo_url\":\"" + REPO_URL + "\"}"));
    }

    @Test
    void activeJobCapGives429WithRetryAfter() throws Exception {
        String token = registerAndGetToken();
        createJob(token);
        createJob(token);

        submit(token)
                .andExpect(status().isTooManyRequests())
                .andExpect(header().string("Retry-After", "30"))
                .andExpect(jsonPath("$.status").value(429))
                .andExpect(jsonPath("$.message").value(containsString("Active job limit")));
    }

    @Test
    void finishedJobsFreeASlotButTheHourlyLimitStillApplies() throws Exception {
        String token = registerAndGetToken();
        UUID first = createJob(token);
        createJob(token);
        internalStatus(first, "{\"status\":\"FAILED\"}", INTERNAL_KEY).andExpect(status().isNoContent());

        createJob(token); // one slot was free again, and this is the third job of the hour

        String retryAfter = submit(token)
                .andExpect(status().isTooManyRequests())
                .andExpect(jsonPath("$.message").value(containsString("3 jobs per hour")))
                .andReturn().getResponse().getHeader("Retry-After");
        assertNotNull(retryAfter);
        long seconds = Long.parseLong(retryAfter);
        assertTrue(seconds >= 1 && seconds <= 3600, "Retry-After out of range: " + seconds);
    }

    @Test
    void doneJobWithOpenSectionsStillCountsAsActive() throws Exception {
        String token = registerAndGetToken();
        createDoneJob(token);
        createDoneJob(token);

        submit(token)
                .andExpect(status().isTooManyRequests())
                .andExpect(jsonPath("$.message").value(containsString("Active job limit")));
    }

    @Test
    void anotherUserIsNotAffected() throws Exception {
        String busy = registerAndGetToken();
        createJob(busy);
        createJob(busy);
        submit(busy).andExpect(status().isTooManyRequests());

        submit(registerAndGetToken()).andExpect(status().isCreated());
    }
}