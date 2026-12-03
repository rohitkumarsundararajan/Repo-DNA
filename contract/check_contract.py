#!/usr/bin/env python3
"""Phase 2 contract check.

Run from the repo root:
    python contract/check_contract.py          check everything
    python contract/check_contract.py --sync   copy contract files to the API resources, then check

Needs: pip install jsonschema
"""
import copy
import json
import pathlib
import shutil
import sys

from jsonschema import Draft7Validator

ROOT = pathlib.Path(__file__).resolve().parent.parent
CONTRACT = ROOT / "contract"
API_RES = ROOT / "backend" / "api-service" / "src" / "main" / "resources" / "contract"
COPIED = ["section.schema.json", "rules_catalog.json"]
PREFIX = {"SMELL": "smell", "SOLID": "solid", "PATTERN": "pattern", "SECURITY": "security", "TEST": "test",
          "DUPLICATE": "duplicate", "DOC": "doc", "STRENGTH": "strength"}
errors = []


def load(path):
    return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))


def fail(msg):
    errors.append(msg)
    print("FAIL  " + msg)


def check_catalog(cat):
    seen = set()
    for r in cat["rules"]:
        rid = r["rule_id"]
        if rid in seen:
            fail("duplicate rule_id " + rid)
        seen.add(rid)
        for k in ["title", "why", "fix", "category", "severity", "confidence", "hidden_by_default"]:
            if k not in r:
                fail(f"{rid}: missing {k}")
        if PREFIX.get(rid.split("_")[0]) != r.get("category"):
            fail(f"{rid}: category {r.get('category')} does not match the prefix")
        if r.get("severity") == "critical" and not (r.get("category") == "security" and r.get("confidence") == "high"):
            fail(f"{rid}: critical is only allowed for security with high confidence")
    return {r["rule_id"]: r for r in cat["rules"]}


def check_fixtures(schema, rules):
    validator = Draft7Validator(schema)
    files = sorted((CONTRACT / "fixtures" / "sample_sections").glob("*.json"))
    for f in files:
        doc = load(f)
        errs = sorted(validator.iter_errors(doc), key=lambda e: list(e.path))
        for e in errs[:5]:
            fail(f"{f.name}: {'/'.join(str(p) for p in e.path)}: {e.message[:150]}")
        prints = set()
        for fi in doc.get("findings", []):
            if fi["rule_id"] not in rules:
                fail(f"{f.name}: rule_id {fi['rule_id']} not in rules_catalog.json")
            elif rules[fi["rule_id"]]["category"] != doc["section"]:
                fail(f"{f.name}: {fi['rule_id']} does not belong to section {doc['section']}")
            if fi["fingerprint"] in prints:
                fail(f"{f.name}: duplicate fingerprint {fi['fingerprint'][:8]}")
            prints.add(fi["fingerprint"])
    print(f"checked {len(files)} fixtures")


def check_negative(schema):
    base = load(CONTRACT / "fixtures" / "sample_sections" / "smell.json")
    v = Draft7Validator(schema)

    def must_reject(name, mutate):
        d = copy.deepcopy(base)
        mutate(d)
        if v.is_valid(d):
            fail("schema accepted a bad payload: " + name)

    must_reject("critical on a smell", lambda d: d["findings"][0].update(severity="critical"))
    must_reject("wrong category", lambda d: d["findings"][0].update(category="security"))
    must_reject("uppercase severity", lambda d: d["findings"][0].update(severity="HIGH"))
    must_reject("bad fingerprint", lambda d: d["findings"][0].update(fingerprint="abc"))
    must_reject("SKIPPED without reason", lambda d: d.update(status="SKIPPED", summary={}, findings=[]))
    must_reject("FAILED with findings", lambda d: d.update(status="FAILED", reason="x", summary={}))
    must_reject("missing summary key", lambda d: d["summary"].pop("counts_by_rule"))
    must_reject("unknown field", lambda d: d["findings"][0].update(snippet="code"))
    sec = load(CONTRACT / "fixtures" / "sample_sections" / "security.json")
    sec["findings"][0]["evidence"]["matched_text"] = "secret"
    if v.is_valid(sec):
        fail("security evidence accepted a key outside file, line, rule_id, tool")
    marker = Draft7Validator({"$ref": "#/definitions/RunningMarker", "definitions": schema["definitions"]})
    if not marker.is_valid({"status": "RUNNING"}) or marker.is_valid({"status": "OK"}):
        fail("RunningMarker definition is wrong")
    print("checked negative cases")


def main():
    sync = "--sync" in sys.argv
    if sync:
        API_RES.mkdir(parents=True, exist_ok=True)
        for name in COPIED:
            shutil.copyfile(CONTRACT / name, API_RES / name)
            print("synced " + name)
    schema = load(CONTRACT / "section.schema.json")
    Draft7Validator.check_schema(schema)
    rules = check_catalog(load(CONTRACT / "rules_catalog.json"))
    print(f"catalog has {len(rules)} rules")
    check_fixtures(schema, rules)
    check_negative(schema)
    for name in COPIED:
        copy_path = API_RES / name
        if not copy_path.exists():
            fail(f"{copy_path} is missing (run with --sync)")
        elif load(copy_path) != load(CONTRACT / name):
            fail(f"{name}: the API resources copy differs (run with --sync)")
    print("\nALL OK" if not errors else f"\n{len(errors)} problem(s)")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
