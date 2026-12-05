import json
import re
from collections import Counter
from pathlib import Path

import pytest

from repodna_worker.intelligence.duplicates import detector as d
from repodna_worker.intelligence.models import AnalysisContext, SectionStatus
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
    return d.find_duplicates(AnalysisContext(Path("."), parsed_files=[ParsedFile.from_dict(f) for f in raw]))


def _fn(name, start=1, loc=8, tokens=60, norm="n", exact="e"):
    return {"name": name, "start_line": start, "end_line": start + loc, "loc": loc,
            "body_hash": norm, "body_hash_exact": exact, "body_token_count": tokens}


def _pf(path, functions, language="python"):
    return ParsedFile.from_dict({"path": path, "language": language, "loc": 50, "imports": [],
                                 "functions": list(functions), "classes": [], "calls": [],
                                 "comment_lines": 0, "class_details": []})


def _detect(*files):
    return d.find_duplicates(AnalysisContext(Path("."), parsed_files=list(files)))


EMPTY = {"group_count": 0, "duplicated_function_count": 0, "groups": []}


# ---- the v2 fixtures ------------------------------------------------------
def test_layered_app_has_one_exact_and_one_near_group():
    result = _run("layered_app_v2.json")
    assert result.status == SectionStatus.COMPLETE
    assert Counter((f.rule_id, f.symbol) for f in result.findings) == {
        ("DUPLICATE_FUNCTION_EXACT", "format_name"): 2,
        ("DUPLICATE_FUNCTION_NEAR", "check_email"): 1,
        ("DUPLICATE_FUNCTION_NEAR", "validate_email"): 1,
    }
    assert result.metrics == {
        "group_count": 2, "duplicated_function_count": 4,
        "groups": [
            {"group_id": "g1", "kind": "exact", "size_lines": 7, "locations": [
                {"file": "app/utils/formatters.py", "symbol": "format_name", "line_start": 4, "line_end": 11},
                {"file": "app/utils/strings.py", "symbol": "format_name", "line_start": 4, "line_end": 11}]},
            {"group_id": "g2", "kind": "near", "size_lines": 9, "locations": [
                {"file": "app/utils/strings.py", "symbol": "check_email", "line_start": 14, "line_end": 23},
                {"file": "app/utils/validators.py", "symbol": "validate_email", "line_start": 4, "line_end": 13}]},
        ]}


def test_the_copy_in_the_test_file_is_ignored():
    result = _run("layered_app_v2.json")   # tests/test_user_service.py holds a third copy of format_name
    assert not [f for f in result.findings if f.file.startswith("tests/")]


def test_mvc_and_js_ts_have_one_near_group_each():
    mvc = _run("mvc_app_v2.json")
    assert {(f.rule_id, f.symbol) for f in mvc.findings} == {
        ("DUPLICATE_FUNCTION_NEAR", "render_table"), ("DUPLICATE_FUNCTION_NEAR", "render_grid")}
    assert (mvc.metrics["group_count"], mvc.metrics["duplicated_function_count"]) == (1, 2)
    js = _run("js_ts_app_v2.json")
    assert {f.symbol for f in js.findings} == {"formatDate", "formatTime"}
    assert js.metrics["groups"][0]["kind"] == "near"


def test_clean_inputs_have_no_duplicates():
    for name in ("clean_app_v2.json", "cycle_app_v2.json", "microservices_app_v2.json"):
        result = _run(name)
        assert result.status == SectionStatus.COMPLETE and result.findings == [], name
        assert result.metrics == EMPTY, name


# ---- finding shape and the shared contract --------------------------------
def test_finding_shape():
    result = _run("layered_app_v2.json")
    for f in result.findings:
        assert f.category == "duplicate" and f.message and f.symbol
        assert (f.severity, f.confidence) in {("medium", "high"), ("low", "medium")}
        assert re.fullmatch(r"[0-9a-f]{40}", f.fingerprint)
        assert set(f.evidence["other_location"]) == {"file", "symbol", "line_start", "line_end"}
        assert f.evidence["group_id"] in {"g1", "g2"} and f.evidence["line_end"] >= f.line
    exact = [f for f in result.findings if f.rule_id == "DUPLICATE_FUNCTION_EXACT"]
    assert exact[0].evidence["other_location"]["file"] != exact[0].file


def test_fingerprints_are_unique_and_stable():
    first, second = _run("layered_app_v2.json"), _run("layered_app_v2.json")
    prints = [f.fingerprint for f in first.findings]
    assert len(set(prints)) == len(prints) == 4
    assert prints == [f.fingerprint for f in second.findings]


def test_rule_metadata_matches_the_shared_contract():
    contract = _contract_rules()
    if contract is None:
        pytest.skip("contract/rules_catalog.json is not available here")
    for rule_id, title, severity, confidence in d.RULES.values():
        rule = contract[rule_id]
        assert (rule["title"], rule["severity"], rule["confidence"], rule["category"]) == (
            title, severity, confidence, "duplicate")


# ---- rules ----------------------------------------------------------------
def test_minimum_size_boundaries():
    def pair(**kw):
        return _detect(_pf("a.py", [_fn("one", **kw)]), _pf("b.py", [_fn("two", **kw)]))
    assert len(pair(tokens=40, loc=6).findings) == 2
    assert pair(tokens=39, loc=6).findings == []
    assert pair(tokens=40, loc=5).findings == []


def test_functions_without_hashes_are_never_duplicates():
    result = _detect(_pf("a.py", [_fn("one", norm="", exact="")]), _pf("b.py", [_fn("two", norm="", exact="")]))
    assert result.findings == [] and result.metrics == EMPTY


def test_test_and_fixture_files_are_skipped():
    result = _detect(_pf("a.py", [_fn("one")]), _pf("tests/test_a.py", [_fn("two")]), _pf("fixtures/b.py", [_fn("three")]))
    assert result.findings == []


def test_same_file_duplicates_and_three_copies():
    same = _detect(_pf("a.py", [_fn("first", start=1), _fn("second", start=20)]))
    assert sorted(f.symbol for f in same.findings) == ["first", "second"]
    three = _detect(_pf("a.py", [_fn("x")]), _pf("b.py", [_fn("x")]), _pf("c.py", [_fn("x")]))
    assert (three.metrics["group_count"], three.metrics["duplicated_function_count"]) == (1, 3)
    assert {f.file: f.evidence["other_location"]["file"] for f in three.findings} == {
        "a.py": "b.py", "b.py": "a.py", "c.py": "a.py"}
    assert all(f.evidence["copies"] == 3 for f in three.findings)


def test_exact_copies_and_a_near_copy_make_two_groups():
    result = _detect(
        _pf("a.py", [_fn("one", exact="E1")]), _pf("b.py", [_fn("one", exact="E1")]),
        _pf("c.py", [_fn("two", exact="E2")]))
    kinds = [g["kind"] for g in result.metrics["groups"]]
    assert kinds == ["exact", "near"]
    near = result.metrics["groups"][1]["locations"]
    assert [loc["file"] for loc in near] == ["a.py", "c.py"]   # one copy per distinct exact body


def test_different_bodies_do_not_group():
    result = _detect(_pf("a.py", [_fn("one", norm="N1", exact="E1")]), _pf("b.py", [_fn("two", norm="N2", exact="E2")]))
    assert result.findings == [] and result.metrics == EMPTY


# ---- skipping and status --------------------------------------------------
def test_unsupported_language_is_skipped():
    result = _detect(_pf("a.go", [_fn("one")], language="go"), _pf("b.go", [_fn("two")], language="go"))
    assert result.status == SectionStatus.SKIPPED and "unsupported" in result.error


def test_empty_input_is_complete_with_no_groups():
    result = _detect()
    assert result.status == SectionStatus.COMPLETE and result.metrics == EMPTY
