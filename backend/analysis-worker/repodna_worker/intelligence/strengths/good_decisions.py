"""Strengths: what the repository does well, each backed by evidence.

find_strengths(ctx, results) runs after the analyzers. A strength is only
claimed when the section (or core result) it depends on actually has the data;
a missing, skipped or failed input never counts as good news.
"""

from __future__ import annotations

from collections.abc import Mapping

from ...architecture.layers import classify_layer
from ..catalog import canonical_rule_id, get_rule
from ..fingerprint import assign_occurrences
from ..models import AnalysisContext, Finding, SectionResult, SectionStatus
from ..testmap.mapper import find_critical_files, find_source_files

_MAX_FILES = 20
_USABLE = (SectionStatus.COMPLETE, SectionStatus.PARTIAL)
_DB_BYPASS_RULE = "controller_to_repository"


def _strength(rule_id: str, source: str, detail: str, files: list[str] | None = None) -> Finding:
    evidence: dict = {"source_section": source, "detail": detail[:300]}
    if files:
        evidence["files"] = files[:_MAX_FILES]
    return Finding(
        rule_id=rule_id,
        file="",
        symbol="",
        message=get_rule(rule_id).title,
        severity="info",
        category="strength",
        confidence="high",
        evidence=evidence,
    )


def _violations(ctx: AnalysisContext) -> list | None:
    value = ctx.core_result.get("architecture", {}).get("violations")
    return value if isinstance(value, list) else None


def no_cycles(ctx: AnalysisContext) -> Finding | None:
    cycles = ctx.core_result.get("cycles")
    edges = ctx.core_result.get("graph", {}).get("edges")
    # With no imports between files there is nothing to praise.
    if cycles == [] and edges:
        return _strength("STRENGTH_NO_CYCLES", "core", "0 dependency cycles")
    return None


def no_boundary_violations(ctx: AnalysisContext) -> Finding | None:
    layers = {classify_layer(f.path) for f in ctx.parsed_files} - {"unknown"}
    if _violations(ctx) == [] and len(layers) >= 2:
        return _strength(
            "STRENGTH_NO_BOUNDARY_VIOLATIONS", "core",
            f"0 violations across layers: {', '.join(sorted(layers))}",
        )
    return None


def _patterns(results: Mapping[str, SectionResult], *names: str) -> list[Mapping]:
    section = results.get("pattern")
    if section is None or section.status not in _USABLE:
        return []
    return [
        p for p in section.metrics.get("patterns", [])
        if p.get("name") in names and p.get("confidence") in ("medium", "high")
    ]


def dependency_injection(results: Mapping[str, SectionResult]) -> Finding | None:
    found = _patterns(results, "dependency_injection")
    if not found:
        return None
    return _strength(
        "STRENGTH_DEPENDENCY_INJECTION", "pattern", "Dependency injection detected",
        list(found[0].get("evidence_files", [])),
    )


def database_isolated(ctx: AnalysisContext, results: Mapping[str, SectionResult]) -> Finding | None:
    found = _patterns(results, "repository", "dao")
    violations = _violations(ctx)
    if not found or violations is None:
        return None
    if any(v.get("rule") == _DB_BYPASS_RULE for v in violations):
        return None
    files = sorted({f for p in found for f in p.get("evidence_files", [])})
    return _strength(
        "STRENGTH_DB_ISOLATED", "pattern", "Data access sits in its own layer", files
    )


def critical_code_tested(ctx: AnalysisContext, results: Mapping[str, SectionResult]) -> Finding | None:
    section = results.get("test")
    if section is None or section.status != SectionStatus.COMPLETE:
        return None
    metrics = section.metrics
    if not metrics.get("test_file_count") or metrics.get("untested_critical_files") != []:
        return None
    critical = find_critical_files(ctx, find_source_files(f.path for f in ctx.parsed_files))
    if not critical:
        return None
    return _strength(
        "STRENGTH_CRITICAL_CODE_TESTED", "test",
        f"All {len(critical)} critical files have a linked test (estimated)", sorted(critical),
    )


def no_secrets(results: Mapping[str, SectionResult]) -> Finding | None:
    section = results.get("security")
    if section is None or section.status not in _USABLE:
        return None
    # Only a finished secret scan with an untruncated list can say "none".
    if section.metrics.get("tools", {}).get("gitleaks") != "OK":
        return None
    if section.error and "limit" in section.error:
        return None
    if any("SECRET" in canonical_rule_id(f.rule_id) for f in section.findings):
        return None
    return _strength("STRENGTH_NO_SECRETS", "security", "The secret scan reported no credentials")


def find_strengths(ctx: AnalysisContext, results: Mapping[str, SectionResult]) -> SectionResult:
    candidates = (
        dependency_injection(results),
        database_isolated(ctx, results),
        no_cycles(ctx),
        no_boundary_violations(ctx),
        critical_code_tested(ctx, results),
        no_secrets(results),
    )
    findings = assign_occurrences(f for f in candidates if f is not None)
    return SectionResult(
        status=SectionStatus.COMPLETE, findings=findings, metrics={"count": len(findings)}
    )
