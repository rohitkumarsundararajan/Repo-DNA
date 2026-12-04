package com.repodna.api.job;

import com.fasterxml.jackson.annotation.JsonInclude;
import com.fasterxml.jackson.annotation.JsonProperty;
import com.repodna.api.section.SectionProgress;

import java.time.Instant;
import java.util.UUID;

/** What the API shows about a job. The server-side zip_path is deliberately not exposed. */
public record JobResponse(
        @JsonProperty("job_id") UUID jobId,
        @JsonProperty("status") String status,
        @JsonProperty("source_type") String sourceType,
        @JsonProperty("repo_url") String repoUrl,
        @JsonProperty("error") String error,
        @JsonProperty("created_at") Instant createdAt,
        @JsonProperty("finished_at") Instant finishedAt,
        // The section fields are filled for a single job only and left out of the job list.
        @JsonInclude(JsonInclude.Include.NON_NULL) @JsonProperty("sections_complete") Integer sectionsComplete,
        @JsonInclude(JsonInclude.Include.NON_NULL) @JsonProperty("sections_total") Integer sectionsTotal,
        @JsonInclude(JsonInclude.Include.NON_NULL) @JsonProperty("partial") Boolean partial
) {

    public static JobResponse from(Job job) {
        return new JobResponse(
                job.getId(),
                job.getStatus().name(),
                job.getSourceType().value(),
                job.getRepoUrl(),
                job.getError(),
                job.getCreatedAt(),
                job.getFinishedAt(),
                null,
                null,
                null);
    }

    public JobResponse withProgress(SectionProgress progress) {
        return new JobResponse(jobId, status, sourceType, repoUrl, error, createdAt, finishedAt,
                progress.complete(), progress.total(), progress.partial());
    }
}