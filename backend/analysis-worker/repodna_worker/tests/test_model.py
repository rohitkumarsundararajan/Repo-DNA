from repodna_worker.parsing.models import (
    CallInfo,
    ClassDetail,
    ClassInfo,
    FunctionInfo,
    ParsedFile,
)

V1_DICT = {
    "path": "a.py",
    "language": "python",
    "loc": 10,
    "imports": [{"module": "os", "names": [], "is_relative": False, "level": 0}],
    "functions": [{"name": "f", "start_line": 1, "end_line": 3, "loc": 3}],
    "classes": [{"name": "C", "start_line": 5, "end_line": 9, "loc": 5}],
    "calls": [{"name": "g", "start_line": 2, "caller": "f"}],
}


def test_v1_dict_still_loads_with_empty_defaults():
    pf = ParsedFile.from_dict(V1_DICT)
    fn = pf.functions[0]
    assert (fn.name, fn.start_line, fn.end_line, fn.loc) == ("f", 1, 3, 3)
    assert fn.params == [] and fn.param_count == 0
    assert fn.body_hash == "" and fn.body_hash_exact == ""
    assert fn.body_token_count == 0 and fn.max_typecheck_chain == 0 and fn.max_nesting == 0
    assert pf.calls[0].receiver is None and pf.calls[0].caller == "f"
    assert pf.comment_lines == 0 and pf.class_details == []
    assert pf.classes[0].loc == 5


def test_phase1_constructors_still_work_positionally():
    assert FunctionInfo("f", 1, 2, 2).loc == 2
    assert ClassInfo("C", 1, 2, 2).name == "C"
    assert CallInfo("g", 3).caller is None
    assert ParsedFile("a.py", "python", 1).functions == []


def test_v2_round_trip():
    pf = ParsedFile(
        path="a.py", language="python", loc=20, comment_lines=4,
        functions=[FunctionInfo(
            "f", 1, 9, 9, params=["a", "b"], param_count=2, comment_lines=1,
            body_hash="n1", body_hash_exact="e1", body_token_count=30,
            max_typecheck_chain=3, max_nesting=2)],
        classes=[ClassInfo("C", 11, 19, 9)],
        class_details=[ClassDetail(
            "C", 11, 19, bases=["B"], methods=["__init__", "m"],
            attributes=["x"], ctor_calls=["setup"])],
        calls=[CallInfo("m", 5, caller="f", receiver="self")],
    )
    assert ParsedFile.from_dict(pf.to_dict()) == pf


def test_phase1_keys_unchanged_in_output():
    d = ParsedFile.from_dict(V1_DICT).to_dict()
    assert {"path", "language", "loc", "imports", "functions", "classes", "calls"} <= d.keys()
    assert set(d["classes"][0]) == {"name", "start_line", "end_line", "loc"}
    assert {"name", "start_line", "end_line", "loc"} <= d["functions"][0].keys()


def test_param_count_falls_back_to_params_length():
    fn = FunctionInfo.from_dict(
        {"name": "f", "start_line": 1, "end_line": 2, "loc": 2, "params": ["a", "b"]})
    assert fn.param_count == 2


def test_exact_and_near_duplicate_rules():
    a = FunctionInfo("a", 1, 2, 2, body_hash="n", body_hash_exact="e1")
    b = FunctionInfo("b", 3, 4, 2, body_hash="n", body_hash_exact="e1")
    c = FunctionInfo("c", 5, 6, 2, body_hash="n", body_hash_exact="e2")
    exact = lambda x, y: bool(x.body_hash_exact) and x.body_hash_exact == y.body_hash_exact
    near = lambda x, y: (bool(x.body_hash) and x.body_hash == y.body_hash
                         and x.body_hash_exact != y.body_hash_exact)
    assert exact(a, b) and not near(a, b)
    assert near(a, c) and not exact(a, c)


def test_class_detail_lists_are_not_shared():
    a, b = ClassDetail("A", 1, 2), ClassDetail("B", 1, 2)
    a.bases.append("X")
    assert b.bases == []