package com.repodna.api.cache;

import com.fasterxml.jackson.annotation.JsonProperty;

/** Body of POST /internal/jobs/{id}/fingerprint. stage is LOOKUP or CLONED. */
public record FingerprintRequest(
        @JsonProperty("repo_url") String repoUrl,
        @JsonProperty("commit_sha") String commitSha,
        @JsonProperty("analyzer_version") String analyzerVersion,
        @JsonProperty("stage") String stage) {
}