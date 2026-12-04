package com.repodna.api.section;

import com.fasterxml.jackson.annotation.JsonProperty;
import tools.jackson.databind.JsonNode;

/** score and breakdown are null until the debt section is OK or PARTIAL. */
public record DebtResponse(
        String status,
        Double score,
        JsonNode breakdown,
        @JsonProperty("top_files") JsonNode topFiles) {
}
