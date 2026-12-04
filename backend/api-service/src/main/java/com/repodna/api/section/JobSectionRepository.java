package com.repodna.api.section;

import org.springframework.data.jpa.repository.JpaRepository;

import java.util.List;
import java.util.Optional;
import java.util.UUID;

public interface JobSectionRepository extends JpaRepository<JobSection, JobSection.Key> {

    List<JobSection> findByJobId(UUID jobId);

    Optional<JobSection> findByJobIdAndSection(UUID jobId, String section);
}
