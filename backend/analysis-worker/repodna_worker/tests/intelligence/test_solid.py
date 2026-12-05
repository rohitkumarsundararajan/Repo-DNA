import json
import re
from pathlib import Path

import pytest

from repodna_worker.intelligence.models import AnalysisContext, SectionStatus
from repodna_worker.intelligence.solid import heuristics as a
from repodna_worker.parsing.models import ParsedFile

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "parsed_files"


def _contract_rules():
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "contract" / "rules_catalog.json"
        if candidate.is_file():
            return {r["rule_id"]: r for r in json.loads(candidate.read_text(encoding="utf-8"))["rules"]}
    return None


def _run(name):
    raw = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return a.detect_solid(AnalysisContext(Path("."), parsed_files=[ParsedFile.from_dict(f) for f in raw]))


def _pairs(result):
    return {(f.rule_id, f.symbol) for f in result.findings}


def _cls(name="C", methods=0, attributes=0, ctor_calls=()):
    return {"name": name, "start_line": 1, "end_line": 80, "bases": [],
            "methods": [f"m{i}" for i in range(methods)],
            "attributes": [f"a{i}" for i in range(attributes)], "ctor_calls": list(ctor_calls)}


def _fn(name="f", chain=0):
    return {"name": name, "start_line": 5, "end_line": 15, "loc": 10, "max_typecheck_chain": chain}


def _pf(path="a.py", language="python", imports=(), classes=(), functions=()):
    return ParsedFile.from_dict({
        "path": path, "language": language, "loc": 100, "imports": list(imports), "functions": list(functions),
        "classes": [], "calls": [], "comment_lines": 0, "class_details": list(classes)})


def _imp(module, relative=False):
    return {"module": module, "names": [], "is_relative": relative, "level": 0}


def _detect(*files, layers=None):
    return a.detect_solid(AnalysisContext(Path("."), parsed_files=list(files), layers=layers or {}))


# ---- planted issues in the v2 fixtures ------------------------------------
def test_layered_app_finds_every_planted_solid_issue():
    result = _run("layered_app_v2.json")
    assert result.status == SectionStatus.COMPLETE
    assert _pairs(result) == {
        ("SOLID_SRP", "UserService"), ("SOLID_DIP", "UserService"), ("SOLID_OCP", "apply_discount")}
    srp = next(f for f in result.findings if f.rule_id == "SOLID_SRP")
    assert srp.evidence["layers"] == ["controller", "repository", "service"]
    dip = next(f for f in result.findings if f.rule_id == "SOLID_DIP")
    assert dip.evidence["built_in_constructor"] == ["UserRepository", "EmailClient", "AuditLogger"]


def test_mvc_app_finds_only_the_type_check_chain():
    assert _pairs(_run("mvc_app_v2.json")) == {("SOLID_OCP", "render_item")}


def test_js_ts_app_finds_dip_and_ocp_only():
    assert _pairs(_run("js_ts_app_v2.json")) == {("SOLID_DIP", "UserService"), ("SOLID_OCP", "formatValue")}


def test_clean_inputs_give_no_findings():
    for name in ("clean_app_v2.json", "cycle_app_v2.json", "microservices_app_v2.json"):
        result = _run(name)
        assert result.status == SectionStatus.COMPLETE and result.findings == [], name


# ---- finding shape and the shared contract --------------------------------
def test_finding_shape():
    result = _run("layered_app_v2.json")
    for f in result.findings:
        assert f.category == "solid" and f.message and f.symbol
        assert f.severity in {"low", "medium"} and f.confidence in {"low", "medium", "high"}
        assert re.fullmatch(r"[0-9a-f]{40}", f.fingerprint)
        assert f.evidence["line_end"] >= f.line
    assert result.metrics == {"counts_by_rule": {"SOLID_DIP": 1, "SOLID_OCP": 1, "SOLID_SRP": 1}}


def test_rule_metadata_matches_the_shared_contract():
    contract = _contract_rules()
    if contract is None:
        pytest.skip("contract/rules_catalog.json is not available here")
    for rule_id, (title, severity, confidence) in a.RULES.items():
        rule = contract[rule_id]
        assert (rule["title"], rule["severity"], rule["confidence"], rule["category"]) == (
            title, severity, confidence, "solid")


def test_fingerprints_are_unique_and_stable():
    first, second = _run("layered_app_v2.json"), _run("layered_app_v2.json")
    prints = [f.fingerprint for f in first.findings]
    assert len(set(prints)) == len(prints) == 3
    assert prints == [f.fingerprint for f in second.findings]


# ---- OCP -----------------------------------------------------------------
def test_ocp_chain_boundary():
    result = _detect(_pf(functions=[_fn("three", 3), _fn("four", 4)]))
    assert _pairs(result) == {("SOLID_OCP", "four")}


# ---- DIP -----------------------------------------------------------------
def test_dip_counts_only_class_like_dependencies():
    value_only = _cls("A", ctor_calls=["dict", "list", "Date", "ValueError", "RuntimeError", "Path"])
    assert _detect(_pf(classes=[value_only])).findings == []
    dotted = _cls("B", ctor_calls=["db.Session", "super", "logging.getLogger"])
    result = _detect(_pf(classes=[dotted]))
    assert [f.evidence["built_in_constructor"] for f in result.findings] == [["Session"]]


def test_dip_ignores_classes_without_constructor_calls():
    assert _detect(_pf(classes=[_cls("Injected")])).findings == []


# ---- SRP -----------------------------------------------------------------
def test_srp_needs_a_god_class():
    small = _cls("Small", methods=5)
    result = _detect(_pf("services/x.py", imports=[_imp("flask"), _imp("sqlalchemy")], classes=[small]))
    assert result.findings == []


def test_srp_counts_own_layer_and_framework_imports():
    god = _cls("Big", methods=20)
    mixed = _detect(_pf("services/x.py", imports=[_imp("flask")], classes=[god]))
    assert [(f.rule_id, f.evidence["layers"]) for f in mixed.findings] == [("SOLID_SRP", ["controller", "service"])]
    single = _detect(_pf("services/x.py", imports=[_imp("requests")], classes=[god]))
    assert single.findings == []


def test_srp_by_attributes_with_two_libraries():
    god = _cls("Fields", attributes=12)
    result = _detect(_pf("a.py", imports=[_imp("flask"), _imp("sqlalchemy.orm")], classes=[god]))
    assert [f.evidence["layers"] for f in result.findings] == [["controller", "repository"]]


def test_srp_ignores_project_imports():
    god = _cls("Big", methods=25)
    result = _detect(_pf("services/x.ts", "typescript", imports=[_imp("../db/models", True)], classes=[god]))
    assert result.findings == []


def test_srp_can_use_the_layer_map_from_the_context():
    god = _cls("Big", methods=20)
    files = [_pf("x.py", imports=[_imp("flask")], classes=[god])]
    assert _detect(*files).findings == []
    result = _detect(*files, layers={"x.py": "service"})
    assert [f.rule_id for f in result.findings] == ["SOLID_SRP"]


# ---- skipping and status -------------------------------------------------
def test_test_files_are_never_analyzed():
    test_file = _pf("tests/test_x.py", imports=[_imp("flask")],
                    classes=[_cls("T", methods=30, ctor_calls=["Mailer"])], functions=[_fn("t", 9)])
    assert _detect(test_file).findings == []


def test_unsupported_language_is_skipped():
    result = _detect(_pf("main.go", "go", classes=[_cls("T", ctor_calls=["Mailer"])]))
    assert result.status == SectionStatus.SKIPPED and "unsupported" in result.error


def test_empty_input_is_complete_with_no_findings():
    result = _detect()
    assert result.status == SectionStatus.COMPLETE and result.findings == []
