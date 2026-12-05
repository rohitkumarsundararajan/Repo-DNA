"""The security analyzer: run both scanners and build the section result."""

from __future__ import annotations

import logging

from ..fingerprint import assign_occurrences
from ..models import AnalysisContext, Finding, SectionResult, SectionStatus
from ..thresholds import is_test_file
from .gitleaks_runner import run_gitleaks
from .normalize import normalize_findings
from .semgrep_runner import ToolRun, run_semgrep

log = logging.getLogger("repodna.intelligence.security")

SEMGREP_LANGUAGES = {"python", "javascript", "typescript", "tsx"}
UNSUPPORTED_REASON = "code-pattern rules cover Python and JS/TS only"
_SEVERITIES = ("info", "low", "medium", "high", "critical")


def _safe_run(tool: str, runner, ctx: AnalysisContext) -> tuple[ToolRun, list[Finding], bool]:
    """Run one tool. A crash is reported by type only, never by message."""

    try:
        run = runner(ctx.repo_path)
        return run, normalize_findings(tool, run.hits, ctx.parsed_files), False
    except Exception as exc:
        log.error("%s failed: %s", tool, type(exc).__name__)
        return ToolRun("PARTIAL", reason=f"{tool} failed to run"), [], True


def _counts(findings: list[Finding]) -> dict[str, int]:
    counts = dict.fromkeys(_SEVERITIES, 0)
    for finding in findings:
        severity = finding.severity
        # Mirrors the runner: a critical finding in a test or fixture file becomes high.
        in_test = is_test_file(finding.file) or "/fixtures/" in f"/{finding.file}"
        if severity == "critical" and (in_test or finding.confidence != "high"):
            severity = "high"
        counts[severity] += 1
    return counts


def run_security(ctx: AnalysisContext) -> SectionResult:
    tools = {"semgrep": "SKIPPED", "gitleaks": "SKIPPED"}
    reasons: list[str] = []
    findings: list[Finding] = []
    crashed: list[bool] = []

    languages = {str(language).lower() for language in ctx.languages} or {
        str(parsed.language).lower() for parsed in ctx.parsed_files
    }
    selected = [("gitleaks", run_gitleaks)]
    if languages & SEMGREP_LANGUAGES:
        selected.append(("semgrep", run_semgrep))
    else:
        reasons.append(UNSUPPORTED_REASON)

    for tool, runner in selected:
        run, found, failed = _safe_run(tool, runner, ctx)
        tools[tool] = run.status
        findings += found
        crashed.append(failed)
        if run.reason:
            reasons.append(run.reason)

    if all(crashed):
        return SectionResult(status=SectionStatus.FAILED, error="; ".join(reasons))

    findings = assign_occurrences(findings)
    return SectionResult(
        status=SectionStatus.PARTIAL if reasons else SectionStatus.COMPLETE,
        findings=findings,
        metrics={"counts_by_severity": _counts(findings), "tools": tools},
        error="; ".join(reasons) or None,
    )
