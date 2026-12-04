package com.repodna.api.section;

import com.fasterxml.jackson.annotation.JsonProperty;

import java.util.List;
import java.util.UUID;

public record StageResponse(
        @JsonProperty("job_id") UUID jobId,
        @JsonProperty("sections_complete") int sectionsComplete,
        @JsonProperty("sections_total") int sectionsTotal,
        List<Stage> sections) {

    public record Stage(
            String section,
            String status,
            String reason,
            @JsonProperty("duration_ms") Integer durationMs) {
    }
}
