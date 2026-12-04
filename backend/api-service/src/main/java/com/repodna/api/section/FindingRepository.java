package com.repodna.api.section;

import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.UUID;

public interface FindingRepository extends JpaRepository<Finding, Long> {

    /**
     * Filtered page of a job's findings, worst first. A null filter means "any".
     * severity and confidence are the lowercase values. Low-confidence findings are left out
     * unless includeLow is true or confidence "low" is asked for. Pass an unsorted Pageable.
     */
    @Query(value = """
            SELECT f.* FROM findings f
            WHERE f.job_id = :jobId
              AND (CAST(:category AS text) IS NULL OR f.category = CAST(:category AS text))
              AND (CAST(:severity AS text) IS NULL OR f.severity = CAST(:severity AS text))
              AND (CAST(:file AS text) IS NULL OR f.file = CAST(:file AS text))
              AND (CAST(:confidence AS text) IS NULL OR f.confidence = CAST(:confidence AS text))
              AND (:includeLow OR f.confidence <> 'low' OR CAST(:confidence AS text) = 'low')
            ORDER BY CASE f.severity
                       WHEN 'critical' THEN 0
                       WHEN 'high' THEN 1
                       WHEN 'medium' THEN 2
                       WHEN 'low' THEN 3
                       ELSE 4
                     END,
                     f.file, f.line_start NULLS FIRST, f.id
            """,
            countQuery = """
            SELECT count(*) FROM findings f
            WHERE f.job_id = :jobId
              AND (CAST(:category AS text) IS NULL OR f.category = CAST(:category AS text))
              AND (CAST(:severity AS text) IS NULL OR f.severity = CAST(:severity AS text))
              AND (CAST(:file AS text) IS NULL OR f.file = CAST(:file AS text))
              AND (CAST(:confidence AS text) IS NULL OR f.confidence = CAST(:confidence AS text))
              AND (:includeLow OR f.confidence <> 'low' OR CAST(:confidence AS text) = 'low')
            """,
            nativeQuery = true)
    Page<Finding> search(@Param("jobId") UUID jobId,
                         @Param("category") String category,
                         @Param("severity") String severity,
                         @Param("file") String file,
                         @Param("confidence") String confidence,
                         @Param("includeLow") boolean includeLow,
                         Pageable pageable);

    long countByJobId(UUID jobId);

    /** Needs a surrounding transaction. */
    @Modifying
    @Query("delete from Finding f where f.jobId = :jobId and f.category = :category")
    int deleteByJobIdAndCategory(@Param("jobId") UUID jobId, @Param("category") String category);
}
