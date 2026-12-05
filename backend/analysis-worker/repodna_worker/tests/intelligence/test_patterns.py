import json
import re
from pathlib import Path

import pytest

from repodna_worker.intelligence.models import AnalysisContext, SectionStatus
from repodna_worker.intelligence.patterns import design_patterns as p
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
    return p.detect_patterns(AnalysisContext(Path("."), parsed_files=[ParsedFile.from_dict(f) for f in raw]))


def _pairs(result):
    return {(f.rule_id, f.symbol) for f in result.findings}


def _find(result, rule_id, symbol):
    return next(f for f in result.findings if f.rule_id == rule_id and f.symbol == symbol)


def _cls(name, start=1, end=40, methods=(), attributes=(), ctor_calls=()):
    return {"name": name, "start_line": start, "end_line": end, "bases": [],
            "methods": list(methods), "attributes": list(attributes), "ctor_calls": list(ctor_calls)}


def _fn(name, start=2, params=()):
    return {"name": name, "start_line": start, "end_line": start + 3, "loc": 3, "params": list(params)}


def _imp(module, relative=False):
    return {"module": module, "names": [], "is_relative": relative, "level": 0}


def _pf(path="a.py", language="python", imports=(), classes=(), functions=()):
    return ParsedFile.from_dict({
        "path": path, "language": language, "loc": 100, "imports": list(imports), "functions": list(functions),
        "classes": [], "calls": [], "comment_lines": 0, "class_details": list(classes)})


def _detect(*files, layers=None):
    return p.detect_patterns(AnalysisContext(Path("."), parsed_files=list(files), layers=layers or {}))


# ---- the v2 fixtures ------------------------------------------------------
def test_layered_app_patterns():
    result = _run("layered_app_v2.json")
    assert result.status == SectionStatus.COMPLETE
    assert _pairs(result) == {
        ("PATTERN_REPOSITORY", "UserRepository"),
        ("PATTERN_DEPENDENCY_INJECTION", "UserRepository"),
        ("PATTERN_DEPENDENCY_INJECTION", "UserService"),
    }
    repo = _find(result, "PATTERN_REPOSITORY", "UserRepository")
    assert repo.confidence == "high" and repo.evidence["methods"] == ["find_by_id", "find_all", "save", "delete"]
    assert "data_access_import" in repo.evidence["signals"]
    clean_di = _find(result, "PATTERN_DEPENDENCY_INJECTION", "UserRepository")
    assert (clean_di.confidence, clean_di.evidence["injected"]) == ("high", ["session"])
    mixed_di = _find(result, "PATTERN_DEPENDENCY_INJECTION", "UserService")
    assert mixed_di.confidence == "medium"   # receives db but also builds three dependencies itself
    assert mixed_di.evidence["also_builds"] == ["UserRepository", "EmailClient", "AuditLogger"]


def test_microservices_app_has_repository_dao_and_di():
    result = _run("microservices_app_v2.json")
    assert _pairs(result) == {
        ("PATTERN_REPOSITORY", "UserRepository"),
        ("PATTERN_DAO", "OrderDAO"),
        ("PATTERN_DEPENDENCY_INJECTION", "OrderService"),
    }
    assert result.metrics == {"patterns": [
        {"name": "repository", "confidence": "high", "evidence_files": ["user_service/repository.py"]},
        {"name": "dao", "confidence": "high", "evidence_files": ["order_service/dao.py"]},
        {"name": "dependency_injection", "confidence": "high", "evidence_files": ["order_service/service.py"]},
    ]}
    assert _find(result, "PATTERN_DEPENDENCY_INJECTION", "OrderService").evidence["injected"] == ["repo", "notifier"]


def test_clean_app_shows_di_but_a_one_method_repo_is_not_a_repository():
    assert _pairs(_run("clean_app_v2.json")) == {("PATTERN_DEPENDENCY_INJECTION", "ReportService")}


def test_other_fixtures_have_no_patterns():
    for name in ("mvc_app_v2.json", "cycle_app_v2.json", "js_ts_app_v2.json"):
        result = _run(name)
        assert result.findings == [] and result.metrics == {"patterns": []}, name


# ---- finding shape and the shared contract --------------------------------
def test_finding_shape():
    result = _run("microservices_app_v2.json")
    for f in result.findings:
        assert f.category == "pattern" and f.severity == "info" and f.message and f.symbol
        assert f.confidence in {"low", "medium", "high"}
        assert re.fullmatch(r"[0-9a-f]{40}", f.fingerprint)
        assert f.evidence["line_end"] >= f.line
    assert len({f.fingerprint for f in result.findings}) == len(result.findings)


def test_rule_metadata_matches_the_shared_contract():
    contract = _contract_rules()
    if contract is None:
        pytest.skip("contract/rules_catalog.json is not available here")
    for rule_id, (title, _) in p.RULES.items():
        rule = contract[rule_id]
        assert (rule["title"], rule["severity"], rule["category"]) == (title, "info", "pattern")


# ---- Repository and DAO ---------------------------------------------------
def test_name_alone_is_not_enough():
    one = _cls("UserRepository", methods=["find"])
    assert _detect(_pf(classes=[one])).findings == []


def test_methods_alone_are_not_enough():
    not_a_repo = _cls("Order", methods=["get_items", "save", "delete"])
    assert _detect(_pf(classes=[not_a_repo])).findings == []


def test_min_crud_methods_boundary_and_naming_variants():
    two = ["find_by_id", "save"]
    for name, rule in (("UserRepository", "PATTERN_REPOSITORY"), ("UserRepo", "PATTERN_REPOSITORY"),
                       ("OrderDAO", "PATTERN_DAO"), ("OrderDao", "PATTERN_DAO")):
        assert _pairs(_detect(_pf(classes=[_cls(name, methods=two)]))) == {(rule, name)}, name
    assert _detect(_pf(classes=[_cls("UserRepository", methods=["getter", "settings"])])).findings == []


def test_camel_case_methods_count():
    result = _detect(_pf("repo.ts", "typescript", classes=[_cls("UserRepository", methods=["findById", "saveUser"])]))
    assert [f.evidence["methods"] for f in result.findings] == [["findById", "saveUser"]]


def test_repository_confidence_from_imports_and_layer():
    cls = _cls("UserRepository", methods=["find", "save"])
    assert _detect(_pf("x.py", classes=[cls])).findings[0].confidence == "medium"
    assert _detect(_pf("x.py", imports=[_imp("sqlalchemy.orm")], classes=[cls])).findings[0].confidence == "high"
    assert _detect(_pf("app/repositories/x.py", classes=[cls])).findings[0].confidence == "high"
    assert _detect(_pf("x.py", classes=[cls]), layers={"x.py": "repository"}).findings[0].confidence == "high"


# ---- dependency injection -------------------------------------------------
def _di(params, attributes=(), ctor_calls=(), name="Service"):
    cls = _cls(name, start=1, end=30, attributes=attributes, ctor_calls=ctor_calls)
    return _detect(_pf(classes=[cls], functions=[_fn("__init__", 2, params)]))


def test_di_needs_dependency_like_parameters():
    assert _di(["name", "timeout"], attributes=["name", "timeout"]).findings == []
    assert [f.evidence["injected"] for f in _di(["name", "user_repo"], ["user_repo"]).findings] == [["user_repo"]]


def test_di_confidence_levels():
    assert _di(["repo"], ["_repo"]).findings[0].confidence == "high"
    assert _di(["repo"], ["_repo"], ctor_calls=["Mailer"]).findings[0].confidence == "medium"
    assert _di(["repo"], []).findings[0].confidence == "low"


def test_di_accepts_self_prefixed_and_camel_case_names():
    result = _di(["self", "userRepo"], ["this.userRepo"])
    assert [(f.confidence, f.evidence["injected"]) for f in result.findings] == [("high", ["userRepo"])]


def test_di_finds_each_classes_own_constructor_by_line_range():
    first = _cls("First", start=1, end=10)
    second = _cls("Second", start=11, end=20, attributes=["_repo"])
    result = _detect(_pf(classes=[first, second], functions=[_fn("__init__", 2, ["x"]), _fn("__init__", 12, ["repo"])]))
    assert _pairs(result) == {("PATTERN_DEPENDENCY_INJECTION", "Second")}


def test_class_without_constructor_has_no_di():
    assert _detect(_pf(classes=[_cls("NoCtor", attributes=["_repo"])])).findings == []


# ---- skipping and status --------------------------------------------------
def test_test_files_are_never_analyzed():
    test_file = _pf("tests/test_x.py", classes=[_cls("UserRepository", methods=["find", "save"])])
    assert _detect(test_file).findings == []


def test_unsupported_language_is_skipped():
    result = _detect(_pf("repo.go", "go", classes=[_cls("UserRepository", methods=["find", "save"])]))
    assert result.status == SectionStatus.SKIPPED and "unsupported" in result.error


def test_empty_input_is_complete_with_no_patterns():
    result = _detect()
    assert result.status == SectionStatus.COMPLETE and result.metrics == {"patterns": []}
