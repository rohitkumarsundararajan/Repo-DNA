"""Strengths are only claimed when their input really has the data."""

from repodna_worker.intelligence.models import AnalysisContext, Finding, SectionResult, SectionStatus
from repodna_worker.intelligence.strengths.good_decisions import find_strengths
from repodna_worker.parsing.models import ParsedFile

CORE = {
    "cycles": [],
    "graph": {"edges": [{"from": "src/routes/a.py", "to": "src/services/b.py"}]},
    "architecture": {"violations": []},
}
FILES = [ParsedFile("src/routes/a.py", "python", 10), ParsedFile("src/services/b.py", "python", 10)]


def _security(findings=(), gitleaks="OK", status=SectionStatus.COMPLETE):
    return SectionResult(status=status, findings=list(findings), metrics={"tools": {"gitleaks": gitleaks}})


def _rules(tmp_path, results, core=CORE):
    result = find_strengths(AnalysisContext(tmp_path, parsed_files=FILES, core_result=core), results)
    assert result.metrics["count"] == len(result.findings)
    return {f.rule_id for f in result.findings}


def test_core_and_section_strengths(tmp_path):
    pattern = SectionResult(status=SectionStatus.COMPLETE, metrics={"patterns": [
        {"name": "repository", "confidence": "high", "evidence_files": ["src/db/repo.py"]},
        {"name": "dependency_injection", "confidence": "medium", "evidence_files": []},
    ]})
    assert _rules(tmp_path, {"pattern": pattern, "security": _security()}) == {
        "STRENGTH_NO_CYCLES", "STRENGTH_NO_BOUNDARY_VIOLATIONS", "STRENGTH_NO_SECRETS",
        "STRENGTH_DB_ISOLATED", "STRENGTH_DEPENDENCY_INJECTION",
    }


def test_bad_or_missing_input_is_never_praised(tmp_path):
    secret = Finding("SECURITY_HARDCODED_SECRET", "a.py")
    for security in (
        _security([secret]),
        _security(gitleaks="SKIPPED", status=SectionStatus.PARTIAL),
        _security(status=SectionStatus.FAILED),
    ):
        assert _rules(tmp_path, {"security": security}, core={}) == set()


def test_critical_code_tested(tmp_path):
    test = SectionResult(status=SectionStatus.COMPLETE,
                         metrics={"test_file_count": 1, "untested_critical_files": []})
    assert "STRENGTH_CRITICAL_CODE_TESTED" in _rules(tmp_path, {"test": test})
    test.status = SectionStatus.SKIPPED
    assert "STRENGTH_CRITICAL_CODE_TESTED" not in _rules(tmp_path, {"test": test})
