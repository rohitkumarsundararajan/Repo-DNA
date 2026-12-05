"""Duplicate function detection (Phase 2, task 6).

find_duplicates(ctx) is the section entry point the runner calls. It works on
Python, JavaScript and TypeScript, skips tests and fixtures, and groups functions
by hash, never by comparing pairs:

* EXACT: the same body_hash_exact.
* NEAR: the same body_hash (names and literals abstracted) but a different
  body_hash_exact. Each distinct exact copy takes part once, as its first copy.

Functions with an empty hash (not computed, e.g. v1 data) are ignored, and so are
tiny ones: SMELL_THRESHOLDS["duplicates"] sets the minimum token count and lines.
There is one finding per copy, with another copy in evidence["other_location"].
The summary the contract freezes (group_count, duplicated_function_count, groups)
is returned in metrics. Like detectors.py, the end line goes in evidence["line_end"]
and the result uses COMPLETE; update both when the models change.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from ..fingerprint import assign_occurrences
from ..models import AnalysisContext, Finding, SectionResult, SectionStatus
from ..thresholds import SMELL_THRESHOLDS, is_test_or_fixture

SUPPORTED_LANGUAGES = frozenset({"python", "javascript", "typescript"})
MAX_GROUPS = 100
MAX_LOCATIONS = 50

# kind -> (rule_id, title, severity, confidence), from contract/rules_catalog.json.
RULES: dict[str, tuple[str, str, str, str]] = {
    "exact": ("DUPLICATE_FUNCTION_EXACT", "Exact duplicate function", "medium", "high"),
    "near": ("DUPLICATE_FUNCTION_NEAR", "Near-duplicate function", "low", "medium"),
}


def _key(item: tuple[str, Any]) -> tuple[str, int, str]:
    path, fn = item
    return (path, fn.start_line, fn.name)


def _location(item: tuple[str, Any]) -> dict[str, Any]:
    path, fn = item
    return {"file": path, "symbol": fn.name, "line_start": fn.start_line, "line_end": fn.end_line}


def _groups(copies: list[tuple[str, Any]]) -> list[tuple[str, list[tuple[str, Any]]]]:
    by_exact: dict[str, list] = defaultdict(list)
    by_norm: dict[str, list] = defaultdict(list)
    for item in copies:
        by_exact[item[1].body_hash_exact].append(item)
        by_norm[item[1].body_hash].append(item)

    exact = [sorted(v, key=_key) for v in by_exact.values() if len(v) > 1]
    near = []
    for members in by_norm.values():
        clusters: dict[str, list] = defaultdict(list)
        for item in members:
            clusters[item[1].body_hash_exact].append(item)
        if len(clusters) > 1:
            near.append(sorted((min(c, key=_key) for c in clusters.values()), key=_key))
    return ([("exact", g) for g in sorted(exact, key=lambda g: _key(g[0]))]
            + [("near", g) for g in sorted(near, key=lambda g: _key(g[0]))])


def find_duplicates(ctx: AnalysisContext) -> SectionResult:
    """Find exact and near-duplicate functions and return one SectionResult."""
    parsed = list(ctx.parsed_files)
    supported = [f for f in parsed if f.language.lower() in SUPPORTED_LANGUAGES]
    if parsed and not supported:
        return SectionResult(
            status=SectionStatus.SKIPPED,
            error="unsupported language; duplicates support python, javascript and typescript",
        )
    limits = SMELL_THRESHOLDS["duplicates"]
    copies = [
        (f.path, fn)
        for f in supported if not is_test_or_fixture(f.path)
        for fn in f.functions
        if fn.body_hash and fn.body_hash_exact
        and fn.body_token_count >= limits["min_tokens"] and fn.loc >= limits["min_loc"]
    ]

    findings: list[Finding] = []
    groups: list[dict[str, Any]] = []
    for number, (kind, members) in enumerate(_groups(copies), start=1):
        group_id = f"g{number}"
        rule_id, title, severity, confidence = RULES[kind]
        for item in members:
            path, fn = item
            other = next(o for o in members if o is not item)
            findings.append(Finding(
                rule_id=rule_id, file=path, symbol=fn.name, line=fn.start_line, message=title,
                severity=severity, category="duplicate", confidence=confidence,
                evidence={"group_id": group_id, "copies": len(members), "size_lines": fn.loc,
                          "other_location": _location(other), "line_end": fn.end_line},
                body_hash=fn.body_hash_exact if kind == "exact" else fn.body_hash,
            ))
        groups.append({"group_id": group_id, "kind": kind, "size_lines": members[0][1].loc,
                       "locations": [_location(m) for m in members[:MAX_LOCATIONS]]})

    findings.sort(key=lambda f: (f.file, f.line is None, f.line or 0, f.rule_id, f.symbol or ""))
    findings = assign_occurrences(findings)
    return SectionResult(
        status=SectionStatus.COMPLETE,
        findings=findings,
        metrics={
            "group_count": len(groups),
            "duplicated_function_count": sum(len(m) for _, m in _groups(copies)),
            "groups": groups[:MAX_GROUPS],
        },
    )
