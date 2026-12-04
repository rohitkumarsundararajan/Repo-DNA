"""Stable finding fingerprints and occurrence assignment."""

from __future__ import annotations

import hashlib
from collections import defaultdict
from collections.abc import Iterable

from .models import Finding


def make_fingerprint(
    rule_id: str, file: str, symbol: str | None, tiebreaker: object
) -> str:
    """Build the stable SHA-1 fingerprint for a finding."""

    value = "|".join((rule_id, file, symbol or "", str(tiebreaker)))
    return hashlib.sha1(value.encode("utf-8")).hexdigest()


def assign_occurrences(findings: Iterable[Finding]) -> list[Finding]:
    """Assign fingerprints using occurrence order, without changing finding order.

    Occurrences are counted by source line within each rule/file/symbol group.
    For duplicate source locations, a supplied body hash is used as the
    tiebreaker so that equivalent findings remain stable when other findings
    are inserted.
    """

    result = list(findings)
    groups: defaultdict[tuple[str, str, str], list[tuple[int, Finding]]] = defaultdict(list)
    for index, finding in enumerate(result):
        groups[(finding.rule_id, finding.file, finding.symbol or "")].append((index, finding))

    for group in groups.values():
        group.sort(key=lambda item: (item[1].line is None, item[1].line or 0, item[0]))
        occurrence = 0
        seen_lines: set[int | None] = set()
        for _, finding in group:
            occurrence += 1
            duplicate = finding.line in seen_lines
            seen_lines.add(finding.line)
            is_duplicate_finding = (
                finding.category.lower() == "duplicate"
                or finding.rule_id.startswith("DUPLICATE_")
            )
            if (duplicate or is_duplicate_finding) and finding.body_hash:
                tiebreaker: object = finding.body_hash
            else:
                tiebreaker = occurrence
            finding.fingerprint = make_fingerprint(
                finding.rule_id, finding.file, finding.symbol, tiebreaker
            )
    return result
