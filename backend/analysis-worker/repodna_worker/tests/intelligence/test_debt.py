import json
from pathlib import Path

from repodna_worker.intelligence.debt import scoring as s
from repodna_worker.intelligence.duplicates import detector as dup
from repodna_worker.intelligence.models import AnalysisContext, Finding, SectionResult, SectionStatus
from repodna_worker.intelligence.smells import detectors as smells
from repodna_worker.intelligence.solid import heuristics as solid
from repodna_worker.parsing.models import ParsedFile

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "parsed_files"
SIX = {"architecture", "complexity", "duplication", "testing", "dependencies", "documentation"}


def _f(category, rule_id, severity, confidence="high", file="a.py"):
    return Finding(rule_id=rule_id, file=file, symbol="x", severity=severity, category=category, confidence=confidence)


def _results(*findings, **statuses):
    out = {"all": SectionResult(status=SectionStatus.COMPLETE, findings=list(findings))}
    out.update({name: SectionResult(status=status) for name, status in statuses.items()})
    return out


def _ctx(core=None, parsed=(), repo=Path("/does/not/exist")):
    return AnalysisContext(repo, parsed_files=list(parsed), core_result=core or {})


def _debt(findings=(), core=None, parsed=(), repo=Path("/does/not/exist"), **statuses):
    return s.compute_debt(_ctx(core, parsed, repo), _results(*findings, **statuses))


# ---- the hand calculation -------------------------------------------------
def test_overall_score_matches_a_hand_calculation():
    # 10 files by default: every category's limit is max(10, 10) * 2.0 = 20 points.
    findings = [
        _f("smell", "SMELL_GOD_CLASS", "high"), _f("smell", "SMELL_GOD_MODULE", "medium"),
        _f("smell", "SMELL_ORPHAN_FILE", "low"),                                    # architecture 6+3+1 = 10
        _f("smell", "SMELL_LONG_METHOD", "medium"), _f("smell", "SMELL_LONG_PARAM_LIST", "low"),   # complexity 3+1 = 4
        *[_f("duplicate", "DUPLICATE_FUNCTION_EXACT", "medium") for _ in range(6)],
        *[_f("duplicate", "DUPLICATE_FUNCTION_NEAR", "low") for _ in range(2)],     # duplication 18+2 = 20
        _f("test", "TEST_NO_TESTS_FOUND", "high", file=""),                          # testing 6
        _f("doc", "DOC_README_TOO_SHORT", "low", file=""), _f("doc", "DOC_NO_API_DOCS", "low", file=""),  # documentation 2
    ]
    result = _debt(findings)
    assert result.metrics["breakdown"] == {
        "architecture": 50.0, "complexity": 80.0, "duplication": 0.0,
        "testing": 70.0, "dependencies": 100.0, "documentation": 90.0}
    # 0.25*50 + 0.20*80 + 0.15*0 + 0.15*70 + 0.15*100 + 0.10*90 = 63.0
    assert result.metrics["score"] == 63.0


def test_layered_fixture_end_to_end():
    raw = json.loads((FIXTURES / "layered_app_v2.json").read_text(encoding="utf-8"))
    parsed = [ParsedFile.from_dict(f) for f in raw]
    paths = {f["path"] for f in raw}
    edges = [{"from": f["path"], "to": imp["module"].replace(".", "/") + ".py"}
             for f in raw for imp in f["imports"] if imp["module"].replace(".", "/") + ".py" in paths]
    ctx = AnalysisContext(Path("/does/not/exist"), parsed_files=parsed,
                          core_result={"graph": {"edges": edges}, "files": []})
    results = {"smells": smells.detect_smells(ctx), "solid": solid.detect_solid(ctx),
               "duplicates": dup.find_duplicates(ctx)}
    out = s.compute_debt(ctx, results)
    assert out.status == SectionStatus.COMPLETE and out.findings == []
    # 9 source files -> limit 10 * 2.0 = 20. architecture 5.5, complexity 4, duplication 7 points.
    assert out.metrics["breakdown"] == {
        "architecture": 72.5, "complexity": 80.0, "duplication": 65.0,
        "testing": 100.0, "dependencies": 100.0, "documentation": 100.0}
    assert out.metrics["score"] == 83.9
    top = out.metrics["top_files"]
    assert [(t["file"], t["risk_score"]) for t in top] == [
        ("app/services/user_service.py", 41.5), ("app/utils/strings.py", 18.6),
        ("app/utils/formatters.py", 14.5), ("app/utils/validators.py", 4.1),
        ("app/utils/legacy_helpers.py", 2.1)]
    assert top[0]["reasons"] == ["god class", "long method", "mixed responsibilities",
                                 "long parameter list", "builds its own dependencies"]
    assert top[1]["reasons"] == ["duplicate function", "near duplicate"]


# ---- bounds and empty input -----------------------------------------------
def test_scores_stay_between_zero_and_one_hundred():
    flood = [_f(c, "SMELL_GOD_CLASS" if c == "smell" else "X_RULE", "critical") for c in
             ("smell", "solid", "security", "test", "duplicate", "doc") for _ in range(50)]
    out = _debt(flood)
    values = list(out.metrics["breakdown"].values()) + [out.metrics["score"]]
    assert all(0.0 <= v <= 100.0 for v in values)
    assert out.metrics["breakdown"]["documentation"] == 0.0


def test_empty_input_is_perfectly_healthy():
    out = _debt()
    assert out.status == SectionStatus.COMPLETE
    assert out.metrics == {"score": 100.0, "breakdown": {c: 100.0 for c in SIX}, "top_files": []}


def test_summary_keys_match_the_contract():
    out = _debt([_f("smell", "SMELL_GOD_CLASS", "medium", file=f"f{i}.py") for i in range(15)])
    assert set(out.metrics) == {"score", "breakdown", "top_files"}
    assert set(out.metrics["breakdown"]) == SIX
    assert len(out.metrics["top_files"]) == 10                      # capped at ten
    for row in out.metrics["top_files"]:
        assert set(row) == {"file", "risk_score", "reasons"}
        assert 0 <= row["risk_score"] <= 100 and len(row["reasons"]) <= 10


# ---- what counts ----------------------------------------------------------
def test_low_confidence_pattern_and_strength_findings_do_not_count():
    ignored = [_f("smell", "SMELL_FEATURE_ENVY", "medium", "low"), _f("solid", "SOLID_OCP", "high", "low"),
               _f("pattern", "PATTERN_REPOSITORY", "high"), _f("strength", "STRENGTH_NO_CYCLES", "critical"),
               _f("security", "SECURITY_HARDCODED_SECRET", "critical", 0.2)]       # lowered security finding in tests
    assert _debt(ignored).metrics["score"] == 100.0
    assert s.counted_findings(_results(*ignored)) == []


def test_medium_confidence_counts_half_and_numeric_confidence_maps():
    assert [p for _, _, p in s.counted_findings(_results(_f("smell", "SMELL_GOD_CLASS", "medium", "medium")))] == [1.5]
    numeric = [_f("smell", "SMELL_GOD_CLASS", "medium", c) for c in (0.9, 0.6, 0.3)]
    assert [p for _, _, p in s.counted_findings(_results(*numeric))] == [3.0, 1.5]


def test_each_category_gets_the_right_findings():
    cases = {"architecture": _f("solid", "SOLID_SRP", "medium"), "complexity": _f("smell", "SMELL_DEEP_NESTING", "medium"),
             "duplication": _f("duplicate", "DUPLICATE_FUNCTION_EXACT", "medium"), "testing": _f("test", "TEST_NO_TESTS_FOUND", "medium"),
             "dependencies": _f("security", "SECURITY_SQL_INJECTION", "medium"), "documentation": _f("doc", "DOC_README_MISSING", "medium")}
    for name, finding in cases.items():
        breakdown = _debt([finding]).metrics["breakdown"]
        assert breakdown[name] == 85.0 and [v for k, v in breakdown.items() if k != name] == [100.0] * 5, name


def test_repo_size_softens_the_penalty():
    one = [_f("smell", "SMELL_GOD_CLASS", "high")]                              # 6 points
    small = _debt(one).metrics["breakdown"]["architecture"]                    # limit 20
    big_core = {"files": [{"path": f"src/f{i}.py", "cyclomatic": 1} for i in range(100)]}
    big = _debt(one, core=big_core).metrics["breakdown"]["architecture"]       # limit 200
    assert (small, big) == (70.0, 97.0)


def test_cycles_and_layer_violations_add_architecture_points():
    core = {"cycles": [["a.py", "b.py"]],
            "architecture": {"violations": [{"from": "routes/o.py", "to": "db/m.py", "rule": "r"}]}}
    out = _debt(core=core)
    assert out.metrics["breakdown"]["architecture"] == 55.0                    # (6 + 3) / 20
    reasons = {r["file"]: r["reasons"] for r in out.metrics["top_files"]}
    assert reasons == {"a.py": ["in an import cycle"], "b.py": ["in an import cycle"], "routes/o.py": ["layer violation"]}
    # a cycle member has 6 points (F = 0.5 -> risk 25.0); a violation source has 3 points (F = 0.25 -> 12.5)
    assert {r["file"]: r["risk_score"] for r in out.metrics["top_files"]} == {"a.py": 25.0, "b.py": 25.0, "routes/o.py": 12.5}


# ---- top risky files ------------------------------------------------------
def test_a_files_finding_weight_is_capped_at_twelve_points():
    findings = [_f("smell", "SMELL_GOD_CLASS", "high", file="mess.py") for _ in range(5)]   # 30 points
    row = _debt(findings).metrics["top_files"][0]
    assert row["file"] == "mess.py" and row["risk_score"] == 50.0                            # F = 1 -> 100 * 0.5


def test_complexity_and_fan_in_alone_can_list_a_file():
    core = {"files": [{"path": "big.py", "cyclomatic": 30}, {"path": "calm.py", "cyclomatic": 14}],
            "graph": {"nodes": [{"path": "hub.py", "fan_in": 10}, {"path": "mid.py", "fan_in": 4}]}}
    top = {r["file"]: r for r in _debt(core=core).metrics["top_files"]}
    assert set(top) == {"big.py", "hub.py"}                                    # calm.py and mid.py stay below the bars
    assert top["big.py"]["risk_score"] == 30.0 and top["big.py"]["reasons"] == ["high complexity (cyclomatic 30)"]
    assert top["hub.py"]["risk_score"] == 20.0 and top["hub.py"]["reasons"] == ["high fan-in (10 files import it)"]


def test_top_files_skip_tests_and_repo_level_findings():
    findings = [_f("smell", "SMELL_GOD_CLASS", "high", file="tests/test_x.py"), _f("doc", "DOC_README_MISSING", "high", file="")]
    assert _debt(findings).metrics["top_files"] == []


def test_ties_sort_by_path():
    findings = [_f("smell", "SMELL_GOD_CLASS", "medium", file=p) for p in ("b.py", "a.py")]
    assert [r["file"] for r in _debt(findings).metrics["top_files"]] == ["a.py", "b.py"]


# ---- dependencies ---------------------------------------------------------
def _repo(tmp_path, files):
    for name, content in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return tmp_path


def _deps(tmp_path, files, *findings):
    return _debt(findings, repo=_repo(tmp_path, files)).metrics["breakdown"]["dependencies"]


def test_missing_lockfiles_and_unpinned_versions(tmp_path):
    files = {"requirements.txt": "a==1\nb>=2\nc\n# comment\n-r other.txt\n",
             "package.json": json.dumps({"dependencies": {"x": "^1.0.0", "y": "*"}})}
    # 5 deps, 3 unpinned (b, c, y): 20 * 3/5 = 12; no lockfile in two ecosystems: 20
    assert _deps(tmp_path, files) == 68.0


def test_lockfiles_remove_the_missing_deduction(tmp_path):
    files = {"requirements.txt": "a==1\nb>=2\nc\n", "package.json": json.dumps({"dependencies": {"x": "^1.0.0", "y": "*"}}),
             "poetry.lock": "", "package-lock.json": "{}"}
    assert _deps(tmp_path, files) == 88.0                                       # only the 12 for unpinned


def test_fully_pinned_requirements_count_as_locked(tmp_path):
    assert _deps(tmp_path, {"requirements.txt": "a==1\nb==2\n"}) == 100.0


def test_many_dependencies_cost_up_to_ten_points(tmp_path):
    pinned = "".join(f"pkg{i}==1\n" for i in range(80))
    assert _deps(tmp_path, {"requirements.txt": pinned}) == 97.0               # 30 above 50 -> 3
    assert _deps(tmp_path / "huge", {"requirements.txt": "".join(f"p{i}==1\n" for i in range(400))}) == 90.0


def test_security_findings_combine_with_the_offline_signals(tmp_path):
    finding = _f("security", "SECURITY_HARDCODED_SECRET", "high")             # 6 points -> 70 before deductions
    assert _deps(tmp_path, {"requirements.txt": "a==1\n"}, finding) == 70.0
    assert _deps(tmp_path / "two", {"package.json": json.dumps({"dependencies": {"x": "^1"}})}, finding) == 60.0


def test_dependencies_score_never_goes_below_zero(tmp_path):
    security = [_f("security", "SECURITY_HARDCODED_SECRET", "high") for _ in range(3)]        # 18 points -> 10 before deductions
    files = {"requirements.txt": "a>=1\n", "package.json": json.dumps({"dependencies": {"x": "^1"}})}   # deductions 30
    assert _deps(tmp_path, files, *security) == 0.0


def test_pyproject_dependencies_and_vendored_folders(tmp_path):
    files = {"pyproject.toml": '[project]\ndependencies = ["a==1", "b>=2"]\n',
             "node_modules/pkg/package.json": json.dumps({"dependencies": {"zzz": "*"}})}
    # b is unpinned: 20 * 1/2 = 10; pyproject-only has no lock: 10; node_modules is not scanned
    assert _deps(tmp_path, files) == 80.0


def test_unreadable_manifests_are_ignored(tmp_path):
    assert _deps(tmp_path, {"package.json": "{not json", "pyproject.toml": "= broken"}) == 100.0


# ---- status ---------------------------------------------------------------
def test_partial_inputs_still_give_a_score():
    out = _debt([_f("smell", "SMELL_GOD_CLASS", "medium")], security=SectionStatus.FAILED, tests=SectionStatus.PARTIAL)
    assert out.status == SectionStatus.PARTIAL
    assert "security" in out.error and "tests" in out.error
    assert out.metrics["score"] < 100.0 and set(out.metrics["breakdown"]) == SIX


def test_skipped_sections_are_not_a_problem():
    out = _debt(smells=SectionStatus.SKIPPED)
    assert out.status == SectionStatus.COMPLETE and out.error is None
