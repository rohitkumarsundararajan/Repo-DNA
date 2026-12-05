"""Security section checks with a fake scanner (no Docker needed)."""

import json
import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from jsonschema import Draft7Validator

from repodna_worker.intelligence.models import AnalysisContext, SectionStatus
from repodna_worker.intelligence.runner import (
    RunnerContext,
    _normalize_result,
    _result_payload,
    run_sections,
)
from repodna_worker.intelligence.security import gitleaks_runner, semgrep_runner
from repodna_worker.intelligence.security.scanner import UNSUPPORTED_REASON, run_security
from repodna_worker.sandbox.scan_container import PARTIAL_MARKER

SECRET = "fake-" + "value-12345"
SCHEMA = Path(__file__).resolve().parents[5] / "contract" / "section.schema.json"
LEAK = {"File": "/repo/src/config.py", "StartLine": 3, "EndLine": 3,
        "Match": SECRET, "Secret": SECRET, "RuleID": "generic-api-key"}
SQL = {"check_id": "rules.semgrep-rules.SECURITY_SQL_INJECTION", "path": "/repo/src/db.py",
       "start": {"line": 8}, "end": {"line": 9}, "extra": {"lines": SECRET, "metadata": {}}}
OUTPUT = {
    "gitleaks": json.dumps([LEAK, {**LEAK, "RuleID": "team-rule"}, {**LEAK, "StartLine": 7, "EndLine": 7}]),
    "semgrep": json.dumps({"results": [SQL], "errors": []}),
}


def _fake(monkeypatch, outputs):
    def run_scanner(_path, tool, timeout=None):
        if isinstance(outputs[tool], Exception):
            raise outputs[tool]
        return outputs[tool]

    for module in (gitleaks_runner, semgrep_runner):
        monkeypatch.setattr(module, "run_scanner", run_scanner)


def _run(tmp_path, languages=("Python",)):
    return run_security(AnalysisContext(repo_path=tmp_path, languages=languages))


def _payload(result):
    payload = _result_payload("security", _normalize_result("security", result), 5)
    Draft7Validator(json.loads(SCHEMA.read_text(encoding="utf-8"))).validate(payload)
    return payload


def test_findings_are_valid_distinct_and_leak_nothing(monkeypatch, tmp_path):
    _fake(monkeypatch, OUTPUT)
    payload = _payload(_run(tmp_path))
    assert payload["status"] == "OK"
    assert len({f["fingerprint"] for f in payload["findings"]}) == 3
    assert payload["summary"]["counts_by_severity"]["critical"] == 2
    assert SECRET not in json.dumps(payload)


def test_other_language_is_partial_and_skips_semgrep(monkeypatch, tmp_path):
    _fake(monkeypatch, OUTPUT)
    payload = _payload(_run(tmp_path, ("Java",)))
    assert (payload["status"], payload["reason"]) == ("PARTIAL", UNSUPPORTED_REASON)
    assert payload["summary"]["tools"] == {"semgrep": "SKIPPED", "gitleaks": "OK"}


def test_timeout_is_partial(monkeypatch, tmp_path):
    _fake(monkeypatch, {**OUTPUT, "semgrep": PARTIAL_MARKER + "\n"})
    payload = _payload(_run(tmp_path))
    assert payload["status"] == "PARTIAL"
    assert payload["summary"]["tools"]["semgrep"] == "PARTIAL"


@pytest.mark.parametrize("broken, status", [(["semgrep"], SectionStatus.PARTIAL),
                                            (["semgrep", "gitleaks"], SectionStatus.FAILED)])
def test_crashes_do_not_leak(monkeypatch, tmp_path, broken, status):
    _fake(monkeypatch, {**OUTPUT, **{tool: RuntimeError(SECRET) for tool in broken}})
    result = _run(tmp_path)
    assert result.status == status
    assert SECRET not in (result.error or "")
    _payload(result)


def test_secret_in_test_file_is_lowered_and_counted(monkeypatch, tmp_path):
    leak = {**LEAK, "File": "/repo/tests/test_auth.py"}
    _fake(monkeypatch, {**OUTPUT, "gitleaks": json.dumps([leak])})
    payload = _payload(_run(tmp_path))
    found = next(f for f in payload["findings"] if f["file"] == "tests/test_auth.py")
    assert (found["severity"], found["confidence"]) == ("high", "low")
    assert payload["summary"]["counts_by_severity"]["critical"] == 0
    assert payload["summary"]["counts_by_severity"]["high"] == 2


def test_secret_never_reaches_posts_or_logs(monkeypatch, tmp_path, caplog):
    _fake(monkeypatch, OUTPUT)
    posted = []

    class Api:
        def post_section_running(self, job_id, section):
            pass

        def post_section(self, job_id, section, payload):
            posted.append(payload)

    context = AnalysisContext(repo_path=tmp_path, languages=["Python"])
    with caplog.at_level(logging.DEBUG):
        run_sections(
            RunnerContext(context, "job", Api()),
            analyzers={"security": run_security},
            executor_factory=ThreadPoolExecutor,
        )
    assert any(p["section"] == "security" and p["findings"] for p in posted)
    assert SECRET not in json.dumps(posted) + caplog.text
