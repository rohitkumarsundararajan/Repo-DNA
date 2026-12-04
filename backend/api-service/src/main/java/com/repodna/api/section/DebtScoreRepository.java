package com.repodna.api.section;

import org.springframework.data.jpa.repository.JpaRepository;

import java.util.UUID;

public interface DebtScoreRepository extends JpaRepository<DebtScore, UUID> {
}
