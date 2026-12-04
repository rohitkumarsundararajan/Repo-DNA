package com.repodna.api.section;

import jakarta.persistence.Column;
import jakarta.persistence.Convert;
import jakarta.persistence.Entity;
import jakarta.persistence.GeneratedValue;
import jakarta.persistence.GenerationType;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import lombok.Getter;
import lombok.NoArgsConstructor;
import lombok.Setter;
import org.hibernate.annotations.JdbcTypeCode;
import org.hibernate.type.SqlTypes;

import java.util.UUID;

/** One finding reported by an analyzer (table findings). */
@Entity
@Table(name = "findings")
@Getter
@Setter
@NoArgsConstructor
public class Finding {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "job_id", nullable = false, updatable = false)
    private UUID jobId;

    @Column(name = "fingerprint", nullable = false)
    private String fingerprint;

    /** Same as the section name the finding was posted in. */
    @Column(name = "category", nullable = false)
    private String category;

    @Column(name = "rule_id", nullable = false)
    private String ruleId;

    @Convert(converter = Severity.JpaConverter.class)
    @Column(name = "severity", nullable = false)
    private Severity severity;

    @Convert(converter = Confidence.JpaConverter.class)
    @Column(name = "confidence", nullable = false)
    private Confidence confidence;

    /** Empty for repository-level findings. */
    @Column(name = "file", nullable = false)
    private String file = "";

    @Column(name = "line_start")
    private Integer lineStart;

    @Column(name = "line_end")
    private Integer lineEnd;

    @Column(name = "symbol", nullable = false)
    private String symbol = "";

    @Column(name = "message", nullable = false)
    private String message;

    /** Raw JSON object. */
    @JdbcTypeCode(SqlTypes.JSON)
    @Column(name = "evidence", nullable = false)
    private String evidence = "{}";
}
