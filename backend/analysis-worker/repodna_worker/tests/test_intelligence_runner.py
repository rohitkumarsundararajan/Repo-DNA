from pathlib import Path

from pytest import MonkeyPatch

from repodna_worker.intelligence import catalog
from repodna_worker.intelligence.models import AnalysisContext, Finding, SectionResult, SectionStatus
from repodna_worker.intelligence.runner import RunnerContext, _normalize_result, run_sections


class _Api:
    def __init__(self):
        self.events = []

    def post_section_running(self, job_id, section):
        self.events.append((section, "RUNNING"))

    def post_section(self, job_id, section, payload):
        self.events.append((section, payload["status"]))


def _successful(_ctx):
    return SectionResult(status=SectionStatus.COMPLETE)


def _failed(_ctx):
    return SectionResult(status=SectionStatus.FAILED, error="boom")


def _summary(_ctx, results):
    return SectionResult(status=SectionStatus.COMPLETE)


def test_sections_run_and_summaries_are_reported_after_them():
    api = _Api()
    ctx = RunnerContext(AnalysisContext(Path(".")), "job-1", api)
    analyzers = {name: _successful for name in (
        "smells", "solid", "duplicates", "orphans", "documentation", "tests", "security"
    )}

    results = run_sections(ctx, analyzers=analyzers, strength=_summary, debt=_summary)

    assert all(results[name].status == SectionStatus.COMPLETE for name in results)
    assert [event[0] for event in api.events[-4:]] == ["strength", "strength", "debt", "debt"]
    assert api.events[-1] == ("debt", "COMPLETE")


def test_summary_is_partial_when_an_input_section_failed():
    api = _Api()
    ctx = RunnerContext(AnalysisContext(Path(".")), "job-2", api)
    analyzers = {name: _successful for name in (
        "smells", "solid", "duplicates", "orphans", "documentation", "tests", "security"
    )}
    analyzers["security"] = _failed

    results = run_sections(ctx, analyzers=analyzers, strength=_summary, debt=_summary)

    assert results["security"].status == SectionStatus.FAILED
    assert results["strength"].status == SectionStatus.PARTIAL
    assert results["debt"].status == SectionStatus.PARTIAL


def test_findings_are_validated_and_safety_adjusted(monkeypatch: MonkeyPatch):
    monkeypatch.setattr(
        catalog,
        "_CATALOG",
        {"security-rule": catalog.Rule("security-rule", "security", "Security")},
    )
    security = Finding(
        rule_id="security-rule",
        file="tests/example.py",
        severity="critical",
        category="security",
        confidence=0.9,
    )

    result = _normalize_result(
        "security", SectionResult(status=SectionStatus.COMPLETE, findings=[security])
    )

    assert result.status == SectionStatus.COMPLETE
    assert result.findings[0].severity == "high"
    assert result.findings[0].confidence == 0.2
