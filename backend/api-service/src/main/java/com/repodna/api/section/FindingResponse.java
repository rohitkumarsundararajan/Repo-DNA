package com.repodna.api.section;

import com.fasterxml.jackson.annotation.JsonProperty;
import tools.jackson.databind.JsonNode;

/** One finding, with the same fields as in section.schema.json. */
public record FindingResponse(
        String fingerprint,
        String category,
        @JsonProperty("rule_id") String ruleId,
        String severity,
        String confidence,
        String file,
        @JsonProperty("line_start") Integer lineStart,
        @JsonProperty("line_end") Integer lineEnd,
        String symbol,
        String message,
        JsonNode evidence) {
}
