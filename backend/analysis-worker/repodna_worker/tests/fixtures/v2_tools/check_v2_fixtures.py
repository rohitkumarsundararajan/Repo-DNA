#!/usr/bin/env python3
"""Check the v2 fixtures.

1. Structure: every file/function/class has the agreed v2 fields and is consistent.
2. Planted issues: recompute findings from the raw fields and compare with
   expected_v2.json (exactly: nothing missing, nothing extra).
3. Phase 1 regression: the v1 loader still reads every v2 file (optional).

Run:  python check_v2_fixtures.py
      python check_v2_fixtures.py --repo C:\\path\\to\\Repo-DNA   (adds the v1 loader check)

The numbers below are PROVISIONAL stand-ins for thresholds.py (task 2).
"""
import argparse
import json
import pathlib
import posixpath
import sys

HERE = pathlib.Path(__file__).resolve().parent

LONG_METHOD_LOC, GOD_METHODS, GOD_ATTRS = 60, 20, 12
LONG_PARAMS, DEEP_NESTING, TYPECHECK_CHAIN, MIN_DUP_TOKENS = 6, 5, 4, 40
ENTRY = {"main.py", "__main__.py", "app.py", "manage.py", "wsgi.py", "asgi.py", "setup.py",
         "__init__.py", "index.js", "index.ts", "main.js", "main.ts", "server.js",
         "server.ts", "app.js", "app.ts"}
JS_EXT = (".ts", ".tsx", ".js", ".jsx")
SELF = (None, "self", "cls", "this")

FILE_KEYS = {"path", "language", "loc", "imports", "functions", "classes", "calls",
             "comment_lines", "class_details"}
FUNC_KEYS = {"name", "start_line", "end_line", "loc", "params", "param_count", "comment_lines",
             "body_hash", "body_hash_exact", "body_token_count", "max_typecheck_chain",
             "max_nesting"}
CLASS_KEYS = {"name", "start_line", "end_line", "loc"}
DETAIL_KEYS = {"name", "start_line", "end_line", "bases", "methods", "attributes", "ctor_calls"}
CALL_KEYS = {"name", "start_line", "caller", "receiver"}
IMPORT_KEYS = {"module", "names", "is_relative", "level"}


def is_test(path):
    base = posixpath.basename(path)
    return ("tests/" in path or "__tests__/" in path or base.startswith("test_")
            or ".test." in base or base.endswith("_test.py"))


def is_entry(path):
    return posixpath.basename(path) in ENTRY


def resolve(importer, imp, paths):
    mod = imp["module"]
    if importer.endswith(".py"):
        if imp["is_relative"]:
            return None  # these fixtures use absolute Python imports only
        base = mod.replace(".", "/")
        for cand in (base + ".py", base + "/__init__.py"):
            if cand in paths:
                return cand
        return None
    if imp["is_relative"]:
        base = posixpath.normpath(posixpath.join(posixpath.dirname(importer), mod))
        for ext in JS_EXT:
            for cand in (base + ext, base + "/index" + ext):
                if cand in paths:
                    return cand
    return None  # external package: ignored


def structure_errors(files):
    errs = []

    def need(obj, keys, where):
        if set(obj) != keys:
            errs.append(f"{where}: keys {sorted(set(obj) ^ keys)} differ from the v2 schema")

    for f in files:
        p = f["path"]
        need(f, FILE_KEYS, p)
        fnames = {fn["name"] for fn in f["functions"]}
        for imp in f["imports"]:
            need(imp, IMPORT_KEYS, f"{p} import")
        for fn in f["functions"]:
            need(fn, FUNC_KEYS, f"{p}::{fn['name']}")
            if fn["param_count"] != len(fn["params"]):
                errs.append(f"{p}::{fn['name']}: param_count != len(params)")
            if fn["start_line"] > fn["end_line"]:
                errs.append(f"{p}::{fn['name']}: start_line > end_line")
            for k in ("body_hash", "body_hash_exact"):
                if len(fn[k]) != 16:
                    errs.append(f"{p}::{fn['name']}: {k} is not a 16-char hash")
        for c in f["calls"]:
            need(c, CALL_KEYS, f"{p} call")
        for c in f["classes"]:
            need(c, CLASS_KEYS, f"{p}::{c['name']}")
        for d in f["class_details"]:
            need(d, DETAIL_KEYS, f"{p}::{d['name']} detail")
            for m in d["methods"]:
                if m not in fnames:
                    errs.append(f"{p}::{d['name']}: method {m} missing from functions[]")
        if {c["name"] for c in f["classes"]} != {d["name"] for d in f["class_details"]}:
            errs.append(f"{p}: classes[] and class_details[] list different classes")
    return errs


def compute(files):
    paths = {f["path"] for f in files}
    real = [f for f in files if not is_test(f["path"])]
    out = {k: [] for k in ("god_class", "long_method", "long_param_list", "deep_nesting",
                           "type_check_chain", "ctor_builds_deps", "feature_envy")}

    for f in real:
        for fn in f["functions"]:
            if fn["loc"] >= LONG_METHOD_LOC:
                out["long_method"].append(fn["name"])
            if fn["param_count"] >= LONG_PARAMS:
                out["long_param_list"].append(fn["name"])
            if fn["max_nesting"] >= DEEP_NESTING:
                out["deep_nesting"].append(fn["name"])
            if fn["max_typecheck_chain"] >= TYPECHECK_CHAIN:
                out["type_check_chain"].append(fn["name"])
        for d in f["class_details"]:
            if len(d["methods"]) >= GOD_METHODS or len(d["attributes"]) >= GOD_ATTRS:
                out["god_class"].append(d["name"])
            if d["ctor_calls"]:
                out["ctor_builds_deps"].append(d["name"])
        counts = {}
        for c in f["calls"]:
            if c["caller"]:
                key = (c["caller"], "self" if c["receiver"] in SELF else c["receiver"])
                counts[key] = counts.get(key, 0) + 1
        for caller in {k[0] for k in counts}:
            own = counts.get((caller, "self"), 0)
            foreign = max([n for (cl, r), n in counts.items() if cl == caller and r != "self"] or [0])
            if foreign >= 5 and own < foreign:
                out["feature_envy"].append(caller)

    exact, near = {}, {}
    for f in real:
        for fn in f["functions"]:
            if fn["body_token_count"] >= MIN_DUP_TOKENS:
                tag = f"{f['path']}::{fn['name']}"
                exact.setdefault(fn["body_hash_exact"], []).append(tag)
                near.setdefault(fn["body_hash"], []).append((tag, fn["body_hash_exact"]))
    out["exact_dup_groups"] = [sorted(v) for v in exact.values() if len(v) > 1]
    out["near_dup_groups"] = [sorted(t for t, _ in v) for v in near.values()
                              if len(v) > 1 and len({e for _, e in v}) > 1]

    edges = {p: set() for p in paths}
    imported = set()
    for f in files:
        for imp in f["imports"]:
            tgt = resolve(f["path"], imp, paths)
            if tgt and tgt != f["path"]:
                edges[f["path"]].add(tgt)
                imported.add(tgt)
    unimported = [p for p in sorted(paths) if p not in imported and not is_test(p)]
    out["orphans"] = [p for p in unimported if not is_entry(p)]
    out["entry_points"] = [p for p in unimported if is_entry(p)]

    def reach(start):
        seen, stack = set(), [start]
        while stack:
            for n in edges[stack.pop()]:
                if n not in seen:
                    seen.add(n)
                    stack.append(n)
        return seen

    r = {p: reach(p) for p in paths}
    cycles = {tuple(sorted(q for q in paths if q in r[p] and p in r[q] or q == p))
              for p in paths if p in r[p]}
    out["cycles"] = [list(c) for c in cycles]

    cls_all = [(f, d) for f in real for d in f["class_details"]]
    out["patterns"] = {
        "repository": sorted(d["name"] for _, d in cls_all if d["name"].endswith("Repository")),
        "dao": sorted(d["name"] for _, d in cls_all if d["name"].lower().endswith("dao")),
        "di": sorted(d["name"] for f, d in cls_all if not d["ctor_calls"] and any(
            fn["name"] in ("__init__", "constructor") and fn["param_count"] >= 1
            for fn in f["functions"] if fn["name"] in d["methods"])),
    }
    return out


def norm(value):
    if isinstance(value, dict):
        return {k: norm(v) for k, v in value.items()}
    if value and isinstance(value[0], list):
        return sorted(sorted(g) for g in value)
    return sorted(value)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=str(HERE.parent / "parsed_files"))
    ap.add_argument("--repo", help="Repo-DNA root, to also check the Phase 1 loader")
    args = ap.parse_args()
    expected = json.loads((HERE / "expected_v2.json").read_text(encoding="utf-8"))
    parsed_file = None
    if args.repo:
        sys.path.insert(0, str(pathlib.Path(args.repo) / "backend" / "analysis-worker"))
        from repodna_worker.parsing.models import ParsedFile as parsed_file

    failures = 0
    for name, want in expected.items():
        files = json.loads((pathlib.Path(args.dir) / name).read_text(encoding="utf-8"))
        problems = structure_errors(files)
        got = compute(files)
        for key in sorted(set(got) - {"patterns"}):
            if norm(got[key]) != norm(want.get(key, [])):
                problems.append(f"{key}: expected {norm(want.get(key, []))}, got {norm(got[key])}")
        if "patterns" in want and norm(got["patterns"]) != norm(want["patterns"]):
            problems.append(f"patterns: expected {want['patterns']}, got {got['patterns']}")
        if parsed_file:
            try:
                for f in files:
                    parsed_file.from_dict(f)
            except Exception as exc:  # noqa: BLE001
                problems.append(f"Phase 1 loader failed: {exc!r}")
        status = "OK  " if not problems else "FAIL"
        print(f"{status} {name}")
        for p in problems:
            print("     -", p)
        failures += bool(problems)

    print("\nPhase 1 loader check:", "ran" if parsed_file else "skipped (pass --repo to run it)")
    print("ALL FIXTURES PASS" if not failures else f"{failures} fixture(s) failed")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
