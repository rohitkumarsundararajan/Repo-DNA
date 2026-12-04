package com.repodna.api.job;

import jakarta.persistence.Column;
import jakarta.persistence.Convert;
import jakarta.persistence.Entity;
import jakarta.persistence.EnumType;
import jakarta.persistence.Enumerated;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import lombok.Getter;
import lombok.NoArgsConstructor;
import lombok.Setter;

import java.time.Instant;
import java.util.UUID;

@Entity
@Table(name = "jobs")
@Getter
@Setter
@NoArgsConstructor
public class Job {

    /** Assigned by the service (not by the database) so the ZIP file can be named after it. */
    @Id
    private UUID id;

    @Column(name = "user_id", nullable = false, updatable = false)
    private Long userId;

    @Convert(converter = SourceTypeConverter.class)
    @Column(name = "source_type", nullable = false, updatable = false)
    private SourceType sourceType;

    @Column(name = "repo_url", updatable = false)
    private String repoUrl;

    @Column(name = "zip_path", updatable = false)
    private String zipPath;

    @Enumerated(EnumType.STRING)
    @Column(name = "status", nullable = false)
    private JobStatus status = JobStatus.QUEUED;

    @Column(name = "error")
    private String error;

    @Column(name = "created_at", nullable = false, updatable = false)
    private Instant createdAt = Instant.now();

    @Column(name = "finished_at")
    private Instant finishedAt;

    @Column(name = "started_at")
    private Instant startedAt;

    /** Commit analysed (git) or SHA-256 of the file (zip). Null until the worker reports it. */
    @Column(name = "commit_sha")
    private String commitSha;

    @Column(name = "analyzer_version")
    private String analyzerVersion;

    /** Set when this job's results were copied from an earlier identical analysis. */
    @Column(name = "cached_from_job_id")
    private UUID cachedFromJobId;
}
