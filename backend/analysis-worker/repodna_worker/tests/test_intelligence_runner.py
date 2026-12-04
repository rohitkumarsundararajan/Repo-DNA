import json
from pathlib import Path

from pytest import MonkeyPatch
from jsonschema import Draft7Validator

from repodna_worker.intelligence import catalog
from repodna_worker.intelligence.fingerprint import assign_occurrences, make_fingerprint
from repodna_worker.intelligence.models import AnalysisContext, Finding, SectionResult, SectionStatus
from repodna_worker.intelligence.runner import RunnerContext, _normalize_result, run_sections
from repodna_worker.intelligence.runner import _result_payload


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
        "smell", "solid", "pattern", "duplicate", "doc", "test", "security"
    )}

    results = run_sections(ctx, analyzers=analyzers, strength=_summary, debt=_summary)

    assert all(results[name].status == SectionStatus.COMPLETE for name in results)
    assert [event[0] for event in api.events[-4:]] == ["strength", "strength", "debt", "debt"]
    assert api.events[-1] == ("debt", "OK")


def test_summary_is_partial_when_an_input_section_failed():
    api = _Api()
    ctx = RunnerContext(AnalysisContext(Path(".")), "job-2", api)
    analyzers = {name: _successful for name in (
        "smell", "solid", "pattern", "duplicate", "doc", "test", "security"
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
    assert result.findings[0].confidence == "low"


def test_payload_matches_section_contract_without_internal_fields():
    schema_path = Path(__file__).resolve().parents[4] / "contract" / "section.schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    finding = Finding(
        rule_id="SMELL_LONG_METHOD", file="app.py", symbol="run", line=4,
        message="Long method", severity="medium", category="smell",
        confidence="high", evidence={"line_end": 20},
    )
    result = _normalize_result(
        "smell", SectionResult(status=SectionStatus.COMPLETE, findings=[finding])
    )
    payload = _result_payload("smell", result, 5)

    Draft7Validator(schema).validate(payload)
    assert set(payload) == {"section", "status", "duration_ms", "summary", "findings"}
    assert payload["status"] == "OK"
    assert payload["findings"][0]["line_start"] == 4
    assert payload["findings"][0]["line_end"] == 20
    assert payload["findings"][0]["fingerprint"]
    assert "body_hash" not in payload["findings"][0]


def test_empty_payload_summaries_match_each_contract_section():
    schema_path = Path(__file__).resolve().parents[4] / "contract" / "section.schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    validator = Draft7Validator(schema)

    for section in ("smell", "solid", "pattern", "security", "test", "duplicate", "doc", "strength", "debt"):
        payload = _result_payload(
            section, SectionResult(status=SectionStatus.COMPLETE), 0
        )
        validator.validate(payload)


def test_failed_payload_omits_summary_and_findings():
    schema_path = Path(__file__).resolve().parents[4] / "contract" / "section.schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    result = SectionResult(
        status=SectionStatus.FAILED,
        error="scanner failed",
        metrics={"unexpected": True},
        findings=[Finding(rule_id="SMELL_LONG_METHOD", file="app.py")],
    )

    payload = _result_payload("smell", result, 0)

    Draft7Validator(schema).validate(payload)
    assert payload["summary"] == {}
    assert payload["findings"] == []
    assert payload["reason"] == "scanner failed"


def test_security_payload_moves_line_end_out_of_restricted_evidence():
    schema_path = Path(__file__).resolve().parents[4] / "contract" / "section.schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    finding = Finding(
        rule_id="SECURITY_SQL_INJECTION", file="app.py", symbol="query", line=6,
        message="Potential SQL injection", severity="high", category="security",
        confidence="medium", evidence={"line_end": 9, "tool": "semgrep"},
    )
    result = _normalize_result(
        "security", SectionResult(status=SectionStatus.COMPLETE, findings=[finding])
    )

    payload = _result_payload("security", result, 2)

    Draft7Validator(schema).validate(payload)
    assert payload["findings"][0]["line_end"] == 9
    assert payload["findings"][0]["evidence"] == {"tool": "semgrep"}


def test_test_file_confidence_is_low_and_critical_is_schema_safe(monkeypatch):
    monkeypatch.setattr(
        catalog,
        "_CATALOG",
        {
            "SECURITY_HARDCODED_SECRET": catalog.Rule(
                "SECURITY_HARDCODED_SECRET", "security", "Secret", "critical"
            )
        },
    )
    finding = Finding(
        rule_id="SECURITY_HARDCODED_SECRET", file="tests/example.py",
        severity="critical", category="security", confidence="high",
    )
    result = _normalize_result(
        "security", SectionResult(status=SectionStatus.COMPLETE, findings=[finding])
    )
    assert result.findings[0].confidence == "low"
    assert result.findings[0].severity == "high"


def test_single_duplicate_finding_uses_body_hash_fingerprint():
    finding = Finding(
        rule_id="DUPLICATE_FUNCTION_EXACT", file="src/a.py", symbol="run",
        line=3, category="duplicate", body_hash="content-hash",
    )

    assign_occurrences([finding])

    assert finding.fingerprint == make_fingerprint(
        finding.rule_id, finding.file, finding.symbol, "content-hash"
    )


def test_legacy_secret_rule_ids_map_to_catalog_rule():
    assert catalog.canonical_rule_id("SECURITY_GITLEAKS_PRIVATE_KEY") == (
        "SECURITY_HARDCODED_SECRET"
    )
    assert catalog.get_rule("SECURITY_GITLEAKS_PRIVATE_KEY").rule_id == (
        "SECURITY_HARDCODED_SECRET"
    )
