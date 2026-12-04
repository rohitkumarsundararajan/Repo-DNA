package com.repodna.api.section;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import lombok.Getter;
import lombok.NoArgsConstructor;
import lombok.Setter;
import org.hibernate.annotations.JdbcTypeCode;
import org.hibernate.type.SqlTypes;

import java.math.BigDecimal;
import java.util.UUID;

/** Technical debt roll-up of one job (table debt_scores). */
@Entity
@Table(name = "debt_scores")
@Getter
@Setter
@NoArgsConstructor
public class DebtScore {

    @Id
    @Column(name = "job_id", nullable = false, updatable = false)
    private UUID jobId;

    @Column(name = "score", nullable = false, precision = 5, scale = 2)
    private BigDecimal score;

    /** Raw JSON object: score per debt category. */
    @JdbcTypeCode(SqlTypes.JSON)
    @Column(name = "breakdown", nullable = false)
    private String breakdown;

    /** Raw JSON array: the riskiest files. */
    @JdbcTypeCode(SqlTypes.JSON)
    @Column(name = "top_files", nullable = false)
    private String topFiles;
}
