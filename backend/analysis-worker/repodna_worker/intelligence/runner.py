"""Parallel execution and reporting for intelligence analyzers."""

from __future__ import annotations

import logging
import time
from concurrent.futures import Future, ProcessPoolExecutor, TimeoutError
from dataclasses import dataclass
from typing import Any, Callable, Mapping

from ..consumer import api_client, config
from .catalog import canonical_rule_id, get_rule
from .fingerprint import assign_occurrences
from .models import AnalysisContext, Finding, SectionResult, SectionStatus
from .thresholds import is_test_file

log = logging.getLogger("repodna.intelligence.runner")

ANALYZER_TIMEOUT_SECONDS = config.ANALYZER_TIMEOUT_SECONDS
MAX_FINDINGS_PER_SECTION = config.MAX_FINDINGS_PER_SECTION

# Internal analyzer names are accepted as aliases for older integrations.
SECTION_NAMES = (
    "smell",
    "solid",
    "pattern",
    "security",
    "test",
    "duplicate",
    "doc",
)
SECTION_ALIASES = {
    "smell": "smells",
    "duplicate": "duplicates",
    "doc": "documentation",
    "test": "tests",
}

Severity = ("critical", "high", "medium", "low", "info")


@dataclass(frozen=True)
class RunnerContext:
    """Inputs required by the runner and its callback endpoints."""

    analysis: AnalysisContext
    job_id: str
    api: Any = api_client


def _stub_analyzer(_ctx: AnalysisContext) -> SectionResult:
    return SectionResult(status=SectionStatus.COMPLETE)


def _stub_strength(_ctx: AnalysisContext, _results: Mapping[str, SectionResult]) -> SectionResult:
    return SectionResult(status=SectionStatus.COMPLETE)


def _stub_debt(_ctx: AnalysisContext, _results: Mapping[str, SectionResult]) -> SectionResult:
    return SectionResult(status=SectionStatus.COMPLETE)


DEFAULT_ANALYZERS: dict[str, Callable[[AnalysisContext], Any]] = {
    name: _stub_analyzer for name in SECTION_NAMES
}
STRENGTH_ANALYZER: Callable[[AnalysisContext, Mapping[str, SectionResult]], Any] = _stub_strength
DEBT_ANALYZER: Callable[[AnalysisContext, Mapping[str, SectionResult]], Any] = _stub_debt


def run_one(
    section: str,
    analyzer: Callable[[AnalysisContext], Any],
    ctx: AnalysisContext | None = None,
) -> tuple[Any, int]:
    """Run one analyzer and return its output with elapsed milliseconds.

    The optional context keeps this function convenient for direct unit tests;
    ProcessPoolExecutor calls it with the immutable analysis context.
    """

    started = time.monotonic()
    output = analyzer(ctx) if ctx is not None else analyzer()  # type: ignore[call-arg]
    return output, round((time.monotonic() - started) * 1000)


def run_sections(
    ctx: AnalysisContext | RunnerContext,
    *,
    analyzers: Mapping[str, Callable[[AnalysisContext], Any]] | None = None,
    strength: Callable[[AnalysisContext, Mapping[str, SectionResult]], Any] | None = None,
    debt: Callable[[AnalysisContext, Mapping[str, SectionResult]], Any] | None = None,
    executor_factory: Callable[[], ProcessPoolExecutor] = ProcessPoolExecutor,
) -> dict[str, SectionResult]:
    """Run independent sections in parallel, then strength and debt serially."""

    runner = ctx if isinstance(ctx, RunnerContext) else None
    analysis = runner.analysis if runner else ctx
    job_id = runner.job_id if runner else _job_id_from_context(analysis)
    api = runner.api if runner else api_client
    selected = dict(analyzers or DEFAULT_ANALYZERS)
    results: dict[str, SectionResult] = {}
    futures: dict[str, Future[tuple[Any, int]]] = {}
    started: dict[str, float] = {}

    executor = executor_factory()
    try:
        for section in SECTION_NAMES:
            alias = SECTION_ALIASES.get(section)
            analyzer = selected.get(section, selected.get(alias, _stub_analyzer))
            unsupported = _unsupported_reason(analysis, analyzer)
            if unsupported:
                result = SectionResult(status=SectionStatus.SKIPPED, error=unsupported)
                results[section] = result
                _post_result(api, job_id, section, result, 0)
                continue
            _post_running(api, job_id, section)
            started[section] = time.monotonic()
            try:
                futures[section] = executor.submit(run_one, section, analyzer, analysis)
            except Exception as exc:
                log.exception("section=%s analyzer could not start", section)
                result = SectionResult(
                    status=SectionStatus.FAILED,
                    error=f"{type(exc).__name__}: {exc}",
                )
                results[section] = result
                _post_result(api, job_id, section, result, 0)

        for section, future in futures.items():
            results[section], duration_ms = _collect_section(section, future, started[section])
            _post_result(api, job_id, section, results[section], duration_ms)
    finally:
        timed_out = any(result.error == "analyzer timed out" for result in results.values())
        executor.shutdown(wait=not timed_out, cancel_futures=True)

    strength_result = _run_summary(
        "strength", strength or STRENGTH_ANALYZER, analysis, results, api, job_id
    )
    results["strength"] = strength_result
    debt_result = _run_summary("debt", debt or DEBT_ANALYZER, analysis, results, api, job_id)
    results["debt"] = debt_result
    return results


def _collect_section(
    section: str, future: Future[tuple[Any, int]], started: float
) -> tuple[SectionResult, int]:
    try:
        output, duration_ms = future.result(timeout=ANALYZER_TIMEOUT_SECONDS)
        return _normalize_result(section, output), duration_ms
    except TimeoutError:
        future.cancel()
        return (
            SectionResult(status=SectionStatus.PARTIAL, error="analyzer timed out"),
            round((time.monotonic() - started) * 1000),
        )
    except Exception as exc:
        log.exception("section=%s analyzer failed", section)
        return (
            SectionResult(status=SectionStatus.FAILED, error=f"{type(exc).__name__}: {exc}"),
            round((time.monotonic() - started) * 1000),
        )


def _run_summary(
    section: str,
    analyzer: Callable[[AnalysisContext, Mapping[str, SectionResult]], Any],
    ctx: AnalysisContext,
    results: Mapping[str, SectionResult],
    api: Any,
    job_id: str | None,
) -> SectionResult:
    _post_running(api, job_id, section)
    started = time.monotonic()
    try:
        output = analyzer(ctx, results)
        result = _normalize_result(section, output)
        if any(value.status in (SectionStatus.FAILED, SectionStatus.PARTIAL) for value in results.values()):
            if result.status == SectionStatus.COMPLETE:
                result.status = SectionStatus.PARTIAL
                result.error = "one or more input sections were incomplete"
    except Exception as exc:
        log.exception("section=%s analyzer failed", section)
        result = SectionResult(status=SectionStatus.FAILED, error=f"{type(exc).__name__}: {exc}")
    _post_result(api, job_id, section, result, round((time.monotonic() - started) * 1000))
    return result


def _normalize_result(section: str, output: Any) -> SectionResult:
    if isinstance(output, SectionResult):
        result = output
    elif isinstance(output, list) and all(isinstance(item, Finding) for item in output):
        result = SectionResult(status=SectionStatus.COMPLETE, findings=output)
    else:
        return SectionResult(status=SectionStatus.PARTIAL, error=f"{section} returned partial output")

    if result.status == SectionStatus.COMPLETE and len(result.findings) > MAX_FINDINGS_PER_SECTION:
        result.findings = result.findings[:MAX_FINDINGS_PER_SECTION]
        result.status = SectionStatus.PARTIAL
        result.error = "finding limit reached"

    valid_findings: list[Finding] = []
    for finding in result.findings[:MAX_FINDINGS_PER_SECTION]:
        finding.rule_id = canonical_rule_id(finding.rule_id)
        try:
            finding.category = get_rule(finding.rule_id).category
        except KeyError:
            result.status = SectionStatus.PARTIAL
            result.error = result.error or f"unknown rule_id: {finding.rule_id}"
            continue
        _apply_safety_adjustments(finding)
        valid_findings.append(finding)
    result.findings = assign_occurrences(valid_findings)
    if "counts_by_severity" in result.metrics:
        # Count after the safety adjustments and the cap, so summary and findings agree.
        counts = dict.fromkeys(Severity, 0)
        for finding in result.findings:
            counts[finding.severity.lower()] += 1
        result.metrics = {**result.metrics, "counts_by_severity": counts}
    return result


def _apply_safety_adjustments(finding: Finding) -> None:
    is_security = finding.category.lower() == "security"
    if is_test_file(finding.file) or _is_fixture_path(finding.file):
        finding.confidence = "low"
        if is_security:
            finding.severity = _one_level_down(finding.severity.lower())
    elif isinstance(finding.confidence, (int, float)):
        finding.confidence = (
            "high" if finding.confidence >= 0.8
            else "medium" if finding.confidence >= 0.5
            else "low"
        )

    if finding.severity.lower() == "critical" and not (
        is_security and finding.confidence == "high"
    ):
        finding.severity = "high"


def _one_level_down(severity: str) -> str:
    if severity not in Severity:
        return severity
    return Severity[min(Severity.index(severity) + 1, len(Severity) - 1)]


def _unsupported_reason(ctx: AnalysisContext, analyzer: Any) -> str | None:
    supported = getattr(analyzer, "supported_languages", None)
    if supported and ctx.languages and not set(ctx.languages).intersection(supported):
        return f"unsupported language; analyzer supports {', '.join(sorted(supported))}"
    return None


def _is_fixture_path(path: str) -> bool:
    normalized = path.replace("\\", "/").strip("/")
    return normalized == "fixtures" or "/fixtures/" in f"/{normalized}/" or normalized.startswith("fixtures/")


def _job_id_from_context(ctx: AnalysisContext) -> str | None:
    value = ctx.core_result.get("job_id")
    return value if isinstance(value, str) else None


def _post_running(api: Any, job_id: str | None, section: str) -> None:
    if job_id is None:
        return
    try:
        api.post_section_running(job_id, section)
    except Exception:
        log.exception("section=%s could not post RUNNING", section)


def _post_result(
    api: Any,
    job_id: str | None,
    section: str,
    result: SectionResult,
    duration_ms: int,
) -> None:
    if job_id is None:
        return
    payload = _result_payload(section, result, duration_ms)
    try:
        api.post_section(job_id, section, payload)
    except Exception:
        log.exception("section=%s could not post result", section)


def _result_payload(section: str, result: SectionResult, duration_ms: int) -> dict[str, Any]:
    status = "OK" if result.status == SectionStatus.COMPLETE else result.status.value.upper()
    summary = _summary_for_section(section, result)
    if result.status in (SectionStatus.SKIPPED, SectionStatus.FAILED):
        summary = {}
    findings = (
        []
        if result.status in (SectionStatus.SKIPPED, SectionStatus.FAILED)
        else [_finding_payload(finding) for finding in result.findings]
    )
    payload: dict[str, Any] = {
        "section": section,
        "status": status,
        "duration_ms": duration_ms,
        "summary": summary,
        "findings": findings,
    }
    if result.status in (SectionStatus.PARTIAL, SectionStatus.SKIPPED, SectionStatus.FAILED):
        payload["reason"] = (result.error or f"{section} section {status.lower()}")[:300]
    return payload


def _summary_for_section(section: str, result: SectionResult) -> dict[str, Any]:
    summaries: dict[str, dict[str, Any]] = {
        "smell": {"counts_by_rule": {}},
        "solid": {"counts_by_rule": {}},
        "pattern": {"patterns": []},
        "security": {
            "counts_by_severity": {severity: 0 for severity in Severity},
            "tools": {"semgrep": "SKIPPED", "gitleaks": "SKIPPED"},
        },
        "test": {
            "test_file_count": 0, "source_file_count": 0, "test_to_code_ratio": 0,
            "link_method": "names_only", "by_layer": [], "untested_critical_files": [],
        },
        "duplicate": {"group_count": 0, "duplicated_function_count": 0, "groups": []},
        "doc": {"comment_density": None, "checks": []},
        "strength": {"count": 0},
        "debt": {
            "score": 0,
            "breakdown": {
                "architecture": 0, "duplication": 0, "complexity": 0,
                "testing": 0, "dependencies": 0, "documentation": 0,
            },
            "top_files": [],
        },
    }
    summary = summaries.get(section, {}).copy()
    summary.update(result.metrics)
    return summary


def _finding_payload(finding: Finding) -> dict[str, Any]:
    confidence = finding.confidence
    if isinstance(confidence, (int, float)):
        confidence = "high" if confidence >= 0.8 else "medium" if confidence >= 0.5 else "low"
    if confidence not in ("low", "medium", "high"):
        confidence = "medium"
    evidence = dict(finding.evidence)
    line_end = evidence.pop("line_end", finding.line)
    return {
        "fingerprint": finding.fingerprint or "",
        "category": finding.category,
        "rule_id": canonical_rule_id(finding.rule_id),
        "severity": finding.severity.lower(),
        "confidence": confidence,
        "file": finding.file,
        "line_start": finding.line,
        "line_end": line_end,
        "symbol": finding.symbol or "",
        "message": finding.message,
        "evidence": evidence,
    }
