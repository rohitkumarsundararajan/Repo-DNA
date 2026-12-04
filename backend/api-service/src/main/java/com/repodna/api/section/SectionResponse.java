package com.repodna.api.section;

import com.fasterxml.jackson.annotation.JsonProperty;
import tools.jackson.databind.JsonNode;

import java.util.UUID;

public record SectionResponse(
        @JsonProperty("job_id") UUID jobId,
        String section,
        String status,
        String reason,
        @JsonProperty("duration_ms") Integer durationMs,
        JsonNode summary) {
}
