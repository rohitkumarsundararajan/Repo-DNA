package com.repodna.api.section;

import com.fasterxml.jackson.annotation.JsonProperty;

import java.util.List;

public record FindingPage(
        List<FindingResponse> items,
        int page,
        @JsonProperty("page_size") int pageSize,
        @JsonProperty("total_items") long totalItems,
        @JsonProperty("total_pages") int totalPages) {
}
