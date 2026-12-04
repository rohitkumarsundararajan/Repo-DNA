package com.repodna.api.section;

import jakarta.persistence.Column;
import jakarta.persistence.Convert;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.IdClass;
import jakarta.persistence.Table;
import lombok.AllArgsConstructor;
import lombok.EqualsAndHashCode;
import lombok.Getter;
import lombok.NoArgsConstructor;
import lombok.Setter;
import org.hibernate.annotations.JdbcTypeCode;
import org.hibernate.type.SqlTypes;

import java.io.Serializable;
import java.time.Instant;
import java.util.List;
import java.util.UUID;

/** One analysis section of one job (table job_sections). */
@Entity
@Table(name = "job_sections")
@IdClass(JobSection.Key.class)
@Getter
@Setter
@NoArgsConstructor
public class JobSection {

    /** All sections, in the order they are shown. */
    public static final List<String> SECTIONS = List.of(
            "smell", "solid", "pattern", "security", "test", "duplicate", "doc", "strength", "debt");

    @Id
    @Column(name = "job_id", nullable = false, updatable = false)
    private UUID jobId;

    @Id
    @Column(name = "section", nullable = false, updatable = false)
    private String section;

    @Convert(converter = SectionStatus.JpaConverter.class)
    @Column(name = "status", nullable = false)
    private SectionStatus status = SectionStatus.PENDING;

    @Column(name = "reason")
    private String reason;

    @Column(name = "duration_ms")
    private Integer durationMs;

    /** Raw JSON object with the per-panel numbers. */
    @JdbcTypeCode(SqlTypes.JSON)
    @Column(name = "summary", nullable = false)
    private String summary = "{}";

    @Column(name = "created_at", nullable = false, updatable = false)
    private Instant createdAt = Instant.now();

    @Column(name = "started_at")
    private Instant startedAt;

    @Column(name = "finished_at")
    private Instant finishedAt;

    public JobSection(UUID jobId, String section) {
        this.jobId = jobId;
        this.section = section;
    }

    @NoArgsConstructor
    @AllArgsConstructor
    @EqualsAndHashCode
    public static class Key implements Serializable {
        private UUID jobId;
        private String section;
    }
}
