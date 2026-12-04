import json
import posixpath
import re
from pathlib import Path

from repodna_worker.intelligence.catalog import get_rule
from repodna_worker.intelligence.models import AnalysisContext, SectionStatus
from repodna_worker.intelligence.smells import detectors as d
from repodna_worker.parsing.models import ParsedFile

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "parsed_files"
JS_EXT = (".ts", ".tsx", ".js", ".jsx")


def _raw(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _resolve(importer, imp, paths):
    if importer.endswith(".py"):
        if imp["is_relative"]:
            return None
        base = imp["module"].replace(".", "/")
        return next((c for c in (base + ".py", base + "/__init__.py") if c in paths), None)
    if imp["is_relative"]:
        base = posixpath.normpath(posixpath.join(posixpath.dirname(importer), imp["module"]))
        for ext in JS_EXT:
            for cand in (base + ext, base + "/index" + ext):
                if cand in paths:
                    return cand
    return None


def _edges(raw_files):
    paths = {f["path"] for f in raw_files}
    out = []
    for f in raw_files:
        for imp in f["imports"]:
            target = _resolve(f["path"], imp, paths)
            if target and target != f["path"]:
                out.append({"from": f["path"], "to": target})
    return out


def _run(name, core_files=None):
    raw = _raw(name)
    ctx = AnalysisContext(
        Path("."),
        parsed_files=[ParsedFile.from_dict(f) for f in raw],
        core_result={"graph": {"edges": _edges(raw)}, "files": core_files or []},
    )
    return d.detect_smells(ctx)


def _pairs(result):
    return {(f.rule_id, f.symbol) for f in result.findings}


def _pf(path="a.py", language="python", loc=10, functions=(), class_details=(), calls=()):
    return ParsedFile.from_dict({
        "path": path, "language": language, "loc": loc, "imports": [], "functions": list(functions),
        "classes": [], "calls": list(calls), "comment_lines": 0, "class_details": list(class_details)})


def _fn(name="f", loc=5, params=(), nesting=1, start=1):
    return {"name": name, "start_line": start, "end_line": start + loc, "loc": loc,
            "params": list(params), "param_count": len(params), "max_nesting": nesting}


def _ctx(files, core=None, repo=Path(".")):
    # By default every file counts as imported, so unit tests see only the smell they test.
    edges = [{"from": "other.py", "to": f.path} for f in files]
    return AnalysisContext(repo, parsed_files=files, core_result=core or {"graph": {"edges": edges}})


# ---- planted issues in the v2 fixtures ------------------------------------
def test_layered_app_finds_every_planted_smell():
    result = _run("layered_app_v2.json")
    assert result.status == SectionStatus.COMPLETE
    assert _pairs(result) == {
        ("SMELL_GOD_CLASS", "UserService"),
        ("SMELL_LONG_METHOD", "create_account"),
        ("SMELL_LONG_PARAM_LIST", "create_account"),
        ("SMELL_ORPHAN_FILE", ""),
    }
    orphan = next(f for f in result.findings if f.rule_id == "SMELL_ORPHAN_FILE")
    assert orphan.file == "app/utils/legacy_helpers.py"


def test_test_files_are_never_analyzed():
    result = _run("layered_app_v2.json")  # its tests/ file has a 70-line function
    assert not [f for f in result.findings if f.file.startswith("tests/")]


def test_mvc_app_finds_every_planted_smell():
    result = _run("mvc_app_v2.json")
    assert _pairs(result) == {
        ("SMELL_LONG_PARAM_LIST", "build_report"),
        ("SMELL_DEEP_NESTING", "process_rows"),
        ("SMELL_FEATURE_ENVY", "summarize_order"),
        ("SMELL_ORPHAN_FILE", ""),
    }
    assert next(f for f in result.findings if f.rule_id == "SMELL_ORPHAN_FILE").file == "shop/views/old_view.py"


def test_js_ts_app_finds_only_the_orphan():
    result = _run("js_ts_app_v2.json")
    assert _pairs(result) == {("SMELL_ORPHAN_FILE", "")}
    assert result.findings[0].file == "src/utils/unused.js"


def test_clean_inputs_give_no_findings():
    for name in ("clean_app_v2.json", "cycle_app_v2.json", "microservices_app_v2.json"):
        result = _run(name)
        assert result.status == SectionStatus.COMPLETE and result.findings == [], name


# ---- finding shape and the contract --------------------------------------
def test_finding_shape_matches_the_contract():
    result = _run("layered_app_v2.json")
    for f in result.findings:
        assert f.category == "smell"
        assert get_rule(f.rule_id).category == "smell"
        assert f.severity in {"info", "low", "medium", "high", "critical"} and f.severity != "critical"
        assert f.confidence in {"low", "medium", "high"}
        assert f.message and isinstance(f.symbol, str)
        assert re.fullmatch(r"[0-9a-f]{40}", f.fingerprint)
    god = next(f for f in result.findings if f.rule_id == "SMELL_GOD_CLASS")
    assert (god.line, god.evidence["line_end"]) == (10, 288)
    assert (god.evidence["methods"], god.evidence["attributes"]) == (22, 14)
    orphan = next(f for f in result.findings if f.rule_id == "SMELL_ORPHAN_FILE")
    assert orphan.line is None and orphan.evidence == {"imported_by": 0}
    assert result.metrics == {"counts_by_rule": {
        "SMELL_GOD_CLASS": 1, "SMELL_LONG_METHOD": 1, "SMELL_LONG_PARAM_LIST": 1, "SMELL_ORPHAN_FILE": 1}}


def test_fingerprints_are_unique_and_stable():
    first, second = _run("mvc_app_v2.json"), _run("mvc_app_v2.json")
    prints = [f.fingerprint for f in first.findings]
    assert len(set(prints)) == len(prints)
    assert prints == [f.fingerprint for f in second.findings]


def test_every_rule_is_in_the_catalogue():
    for rule_id in d.RULES:
        assert get_rule(rule_id).category == "smell"


# ---- thresholds ----------------------------------------------------------
def test_long_method_boundary():
    result = d.detect_smells(_ctx([_pf(functions=[_fn("short", 59), _fn("long", 60, start=100)])]))
    assert _pairs(result) == {("SMELL_LONG_METHOD", "long")}


def test_param_and_nesting_boundaries():
    five, six = ["a", "b", "c", "d", "e"], ["a", "b", "c", "d", "e", "f"]
    result = d.detect_smells(_ctx([_pf(functions=[
        _fn("five", params=five, nesting=4), _fn("six", params=six, nesting=5, start=50)])]))
    assert _pairs(result) == {("SMELL_LONG_PARAM_LIST", "six"), ("SMELL_DEEP_NESTING", "six")}


def test_god_class_by_methods_or_attributes():
    def cls(name, methods, attributes):
        return {"name": name, "start_line": 1, "end_line": 50, "bases": [],
                "methods": [f"m{i}" for i in range(methods)],
                "attributes": [f"a{i}" for i in range(attributes)], "ctor_calls": []}
    result = d.detect_smells(_ctx([_pf(class_details=[
        cls("Fine", 19, 11), cls("ManyMethods", 20, 0), cls("ManyFields", 0, 12)])]))
    assert _pairs(result) == {("SMELL_GOD_CLASS", "ManyMethods"), ("SMELL_GOD_CLASS", "ManyFields")}


def test_god_module_by_size_or_function_count():
    many = [_fn(f"f{i}", start=i * 10) for i in range(40)]
    result = d.detect_smells(_ctx([_pf("big.py", loc=800), _pf("wide.py", functions=many), _pf("ok.py", loc=799)],
                                  core={"graph": {"edges": [{"from": "x", "to": p} for p in ("big.py", "wide.py", "ok.py")]}}))
    assert {(f.rule_id, f.file) for f in result.findings} == {
        ("SMELL_GOD_MODULE", "big.py"), ("SMELL_GOD_MODULE", "wide.py")}


def test_feature_envy_needs_five_foreign_calls_and_more_than_own():
    def calls(foreign, own):
        return ([{"name": "x", "start_line": 3, "caller": "f", "receiver": "order"}] * foreign
                + [{"name": "y", "start_line": 4, "caller": "f", "receiver": "self"}] * own)
    fn = [_fn("f")]
    assert not d.find_feature_envy([_pf(functions=fn, calls=calls(4, 0))])
    assert not d.find_feature_envy([_pf(functions=fn, calls=calls(6, 6))])
    assert [x.symbol for x in d.find_feature_envy([_pf(functions=fn, calls=calls(6, 2))])] == ["f"]


def test_high_complexity_uses_core_files_and_skips_tests():
    core_files = [
        {"path": "app/services/user_service.py", "cyclomatic": 20, "cognitive": 5},
        {"path": "app/main.py", "cyclomatic": 14, "cognitive": 14},
        {"path": "tests/test_user_service.py", "cyclomatic": 50, "cognitive": 50},
    ]
    result = _run("layered_app_v2.json", core_files=core_files)
    high = [f for f in result.findings if f.rule_id == "SMELL_HIGH_COMPLEXITY"]
    assert [f.file for f in high] == ["app/services/user_service.py"]
    assert high[0].evidence["cyclomatic"] == 20


# ---- orphans, entry points and section status ----------------------------
def test_package_json_main_and_bin_are_entry_points(tmp_path):
    (tmp_path / "package.json").write_text(json.dumps({"main": "./lib/start.js", "bin": {"tool": "lib/cli_tool.js"}}))
    files = [_pf(p, "javascript") for p in ("lib/start.js", "lib/cli_tool.js", "lib/dead.js")]
    result = d.detect_smells(_ctx(files, core={"graph": {"edges": []}}, repo=tmp_path))
    assert [f.file for f in result.findings] == ["lib/dead.js"]


def test_missing_graph_makes_the_section_partial_but_keeps_other_findings():
    raw = _raw("layered_app_v2.json")
    ctx = AnalysisContext(Path("."), parsed_files=[ParsedFile.from_dict(f) for f in raw], core_result={})
    result = d.detect_smells(ctx)
    assert result.status == SectionStatus.PARTIAL and "graph" in result.error
    assert ("SMELL_GOD_CLASS", "UserService") in _pairs(result)
    assert not [f for f in result.findings if f.rule_id == "SMELL_ORPHAN_FILE"]


def test_unsupported_language_is_skipped():
    result = d.detect_smells(_ctx([_pf("main.go", "go")]))
    assert result.status == SectionStatus.SKIPPED and "unsupported" in result.error


def test_empty_input_is_complete_with_no_findings():
    result = d.detect_smells(_ctx([]))
    assert result.status == SectionStatus.COMPLETE and result.findings == []
