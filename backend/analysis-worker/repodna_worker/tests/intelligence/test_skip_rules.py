"""Test and fixture files must be skipped by every analyzer (task 8).

Each analyzer gets the same file with planted problems, once at a skipped path
and once at a normal path. The normal path proves the planted problems really
are found, so an empty result at the skipped path means the skip rule worked.
"""

from pathlib import Path

import pytest

from repodna_worker.intelligence.debt import scoring as debt
from repodna_worker.intelligence.duplicates import detector as duplicates
from repodna_worker.intelligence.models import AnalysisContext, Finding, SectionResult, SectionStatus
from repodna_worker.intelligence.patterns import design_patterns as patterns
from repodna_worker.intelligence.smells import detectors as smells
from repodna_worker.intelligence.solid import heuristics as solid
from repodna_worker.parsing.models import ParsedFile

SKIPPED_PATHS = [
    "tests/a.py", "test/a.py", "src/__tests__/a.ts", "fixtures/a.py", "app/fixtures/a.py",
    "mocks/a.py", "src/__mocks__/a.js", "examples/a.py", "docs/a.py",
    "src/a.test.ts", "src/a.spec.js", "test_a.py", "a_test.py",
]
NORMAL_PATH = "src/a.py"
_LANGUAGES = {"py": "python", "ts": "typescript", "js": "javascript"}


def _planted(path):
    """One file that every analyzer should complain about."""
    twin = {"start_line": 1, "end_line": 90, "loc": 89, "params": list("abcdefg"), "param_count": 7,
            "max_nesting": 6, "max_typecheck_chain": 5, "body_hash": "n", "body_hash_exact": "e",
            "body_token_count": 80}
    return ParsedFile.from_dict({
        "path": path, "language": _LANGUAGES[path.rsplit(".", 1)[1]], "loc": 300,
        "imports": [{"module": "flask", "names": [], "is_relative": False, "level": 0},
                    {"module": "sqlalchemy", "names": [], "is_relative": False, "level": 0}],
        "functions": [dict(twin, name="build"), dict(twin, name="twin", start_line=100, end_line=190)],
        "classes": [],
        "calls": [],
        "comment_lines": 0,
        "class_details": [{
            "name": "UserRepository", "start_line": 1, "end_line": 200, "bases": [],
            "methods": [f"find_{i}" for i in range(22)], "attributes": [f"a{i}" for i in range(14)],
            "ctor_calls": ["Mailer"]}],
    })


def _ctx(path):
    return AnalysisContext(Path("."), parsed_files=[_planted(path)], core_result={"graph": {"edges": []}})


ANALYZERS = {
    "smells": smells.detect_smells,
    "solid": solid.detect_solid,
    "patterns": patterns.detect_patterns,
    "duplicates": duplicates.find_duplicates,
}


@pytest.mark.parametrize("name", sorted(ANALYZERS))
def test_the_planted_file_is_found_at_a_normal_path(name):
    result = ANALYZERS[name](_ctx(NORMAL_PATH))
    assert result.status == SectionStatus.COMPLETE and result.findings, name


@pytest.mark.parametrize("path", SKIPPED_PATHS)
@pytest.mark.parametrize("name", sorted(ANALYZERS))
def test_test_and_fixture_paths_are_skipped(name, path):
    result = ANALYZERS[name](_ctx(path))
    assert result.status == SectionStatus.COMPLETE, (name, path)
    assert result.findings == [], (name, path)


@pytest.mark.parametrize("path", SKIPPED_PATHS)
def test_the_debt_top_files_never_list_test_or_fixture_paths(path):
    finding = Finding(rule_id="SMELL_GOD_CLASS", file=path, symbol="X", severity="high",
                      category="smell", confidence="high")
    core = {"files": [{"path": path, "cyclomatic": 40}],
            "graph": {"nodes": [{"path": path, "fan_in": 12}]}}
    results = {"smells": SectionResult(status=SectionStatus.COMPLETE, findings=[finding])}
    out = debt.compute_debt(AnalysisContext(Path("."), core_result=core), results)
    assert out.metrics["top_files"] == [], path


def test_the_debt_control_lists_the_same_file_at_a_normal_path():
    finding = Finding(rule_id="SMELL_GOD_CLASS", file=NORMAL_PATH, symbol="X", severity="high",
                      category="smell", confidence="high")
    results = {"smells": SectionResult(status=SectionStatus.COMPLETE, findings=[finding])}
    out = debt.compute_debt(AnalysisContext(Path(".")), results)
    assert [row["file"] for row in out.metrics["top_files"]] == [NORMAL_PATH]
