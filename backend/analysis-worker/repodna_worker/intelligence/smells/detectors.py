"""Code-smell analyzer (Phase 2, task 3).

detect_smells(ctx) is the section entry point the runner calls. It works on
Python, JavaScript and TypeScript files, skips tests and fixtures, and returns
a SectionResult. Every limit comes from thresholds.SMELL_THRESHOLDS. Findings
carry no code, only names, line numbers and counts.

Notes for the integration step:
* severity and confidence strings come from contract/rules_catalog.json.
* The Finding model has a single `line`, so the end line goes in
  evidence["line_end"] for the converter to move into line_end.
* Orphan files need the dependency graph edges in
  ctx.core_result["graph"]["edges"] ({"from": path, "to": path}).
* High complexity reads ctx.core_result["files"] (per-file cyclomatic and
  cognitive values), because functions carry no complexity of their own.
"""

from __future__ import annotations

import json
import posixpath
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from ..fingerprint import assign_occurrences
from ..models import AnalysisContext, Finding, SectionResult, SectionStatus
from ..thresholds import SMELL_THRESHOLDS, is_entry_point, is_test_or_fixture

SUPPORTED_LANGUAGES = frozenset({"python", "javascript", "typescript"})
_OWN_RECEIVERS = (None, "self", "cls", "this")

# rule_id -> (title, severity, confidence), copied from contract/rules_catalog.json.
RULES: dict[str, tuple[str, str, str]] = {
    "SMELL_LONG_METHOD": ("Long method", "medium", "high"),
    "SMELL_GOD_CLASS": ("God class", "medium", "high"),
    "SMELL_LONG_PARAM_LIST": ("Long parameter list", "low", "high"),
    "SMELL_DEEP_NESTING": ("Deep nesting", "medium", "high"),
    "SMELL_HIGH_COMPLEXITY": ("High complexity", "medium", "high"),
    "SMELL_GOD_MODULE": ("God module", "medium", "medium"),
    "SMELL_ORPHAN_FILE": ("Possibly unused file", "low", "medium"),
    "SMELL_FEATURE_ENVY": ("Possible feature envy", "low", "low"),
}


def _finding(rule_id: str, path: str, symbol: str | None, line: int | None,
             evidence: dict[str, Any]) -> Finding:
    title, severity, confidence = RULES[rule_id]
    return Finding(
        rule_id=rule_id,
        file=path,
        symbol=symbol or "",
        line=line,
        message=title,
        severity=severity,
        category="smell",
        confidence=confidence,  # "low" / "medium" / "high", as the contract wants
        evidence=evidence,
    )


def find_long_methods(files: Iterable[Any], limits: Mapping[str, int] | None = None) -> list[Finding]:
    limit = (limits or SMELL_THRESHOLDS["long_method"])["loc"]
    return [
        _finding("SMELL_LONG_METHOD", f.path, fn.name, fn.start_line,
                 {"loc": fn.loc, "threshold": limit, "line_end": fn.end_line})
        for f in files for fn in f.functions if fn.loc >= limit
    ]


def find_god_classes(files: Iterable[Any], limits: Mapping[str, int] | None = None) -> list[Finding]:
    cfg = limits or SMELL_THRESHOLDS["god_class"]
    out = []
    for f in files:
        for c in f.class_details:
            methods, attributes = len(c.methods), len(c.attributes)
            if methods >= cfg["methods"] or attributes >= cfg["attributes"]:
                out.append(_finding("SMELL_GOD_CLASS", f.path, c.name, c.start_line, {
                    "methods": methods, "attributes": attributes,
                    "threshold_methods": cfg["methods"], "threshold_attributes": cfg["attributes"],
                    "line_end": c.end_line}))
    return out


def find_long_param_lists(files: Iterable[Any], limits: Mapping[str, int] | None = None) -> list[Finding]:
    limit = (limits or SMELL_THRESHOLDS["long_param_list"])["params"]
    return [
        _finding("SMELL_LONG_PARAM_LIST", f.path, fn.name, fn.start_line,
                 {"params": fn.param_count, "threshold": limit, "line_end": fn.end_line})
        for f in files for fn in f.functions if fn.param_count >= limit
    ]


def find_deep_nesting(files: Iterable[Any], limits: Mapping[str, int] | None = None) -> list[Finding]:
    limit = (limits or SMELL_THRESHOLDS["deep_nesting"])["max_nesting"]
    return [
        _finding("SMELL_DEEP_NESTING", f.path, fn.name, fn.start_line,
                 {"max_nesting": fn.max_nesting, "threshold": limit, "line_end": fn.end_line})
        for f in files for fn in f.functions if fn.max_nesting >= limit
    ]


def find_high_complexity(core_files: Iterable[Mapping[str, Any]], allowed_paths: set[str],
                         limits: Mapping[str, int] | None = None) -> list[Finding]:
    cfg = limits or SMELL_THRESHOLDS["high_complexity"]
    out = []
    for rec in core_files:
        path = rec.get("path")
        if path not in allowed_paths:
            continue
        cyclomatic, cognitive = rec.get("cyclomatic") or 0, rec.get("cognitive") or 0
        if cyclomatic >= cfg["cyclomatic"] or cognitive >= cfg["cognitive"]:
            out.append(_finding("SMELL_HIGH_COMPLEXITY", path, "", None, {
                "cyclomatic": cyclomatic, "cognitive": cognitive,
                "threshold_cyclomatic": cfg["cyclomatic"], "threshold_cognitive": cfg["cognitive"]}))
    return out


def find_god_modules(files: Iterable[Any], limits: Mapping[str, int] | None = None) -> list[Finding]:
    cfg = limits or SMELL_THRESHOLDS["god_module"]
    out = []
    for f in files:
        if f.loc >= cfg["loc"] or len(f.functions) >= cfg["functions"]:
            out.append(_finding("SMELL_GOD_MODULE", f.path, "", None, {
                "loc": f.loc, "functions": len(f.functions),
                "threshold_loc": cfg["loc"], "threshold_functions": cfg["functions"]}))
    return out


def find_feature_envy(files: Iterable[Any], limits: Mapping[str, int] | None = None) -> list[Finding]:
    minimum = (limits or SMELL_THRESHOLDS["feature_envy"])["min_foreign_calls"]
    out = []
    for f in files:
        by_caller: dict[str, Counter] = {}
        for call in f.calls:
            if call.caller:
                owner = None if call.receiver in _OWN_RECEIVERS else call.receiver
                by_caller.setdefault(call.caller, Counter())[owner] += 1
        for caller, counts in by_caller.items():
            own = counts.get(None, 0)
            foreign = [(n, r) for r, n in counts.items() if r is not None]
            if not foreign:
                continue
            top, receiver = max(foreign)
            if top >= minimum and top > own:
                fn = next((x for x in f.functions if x.name == caller), None)
                evidence = {"foreign_accesses": top, "own_accesses": own,
                            "receiver": receiver, "threshold": minimum}
                if fn:
                    evidence["line_end"] = fn.end_line
                out.append(_finding("SMELL_FEATURE_ENVY", f.path, caller,
                                    fn.start_line if fn else None, evidence))
    return out


def find_orphan_files(files: Iterable[Any], edges: Sequence[Mapping[str, Any]],
                      extra_entry_points: Iterable[str] = ()) -> list[Finding]:
    imported = {e.get("to") for e in edges if isinstance(e, Mapping)}
    extra = set(extra_entry_points)
    return [
        _finding("SMELL_ORPHAN_FILE", f.path, "", None, {"imported_by": 0})
        for f in files
        if f.path not in imported and f.path not in extra and not is_entry_point(f.path)
    ]


def _edges(core: Mapping[str, Any]) -> list[Mapping[str, Any]] | None:
    graph = core.get("graph")
    if isinstance(graph, Mapping) and isinstance(graph.get("edges"), list):
        return graph["edges"]
    return None


def _package_entry_points(repo_path: Path) -> set[str]:
    """Files named by package.json "main" or "bin" are entry points, not orphans."""
    try:
        data = json.loads((Path(repo_path) / "package.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    if not isinstance(data, dict):
        return set()
    values: list[Any] = [data.get("main")]
    bin_field = data.get("bin")
    values += list(bin_field.values()) if isinstance(bin_field, dict) else [bin_field]
    return {posixpath.normpath(v.replace("\\", "/")) for v in values if isinstance(v, str) and v}


def detect_smells(ctx: AnalysisContext) -> SectionResult:
    """Run every smell check and return one SectionResult."""
    parsed = list(ctx.parsed_files)
    supported = [f for f in parsed if f.language.lower() in SUPPORTED_LANGUAGES]
    if parsed and not supported:
        return SectionResult(
            status=SectionStatus.SKIPPED,
            error="unsupported language; smells support python, javascript and typescript",
        )
    files = [f for f in supported if not is_test_or_fixture(f.path)]
    core = ctx.core_result

    findings: list[Finding] = []
    findings += find_long_methods(files)
    findings += find_god_classes(files)
    findings += find_long_param_lists(files)
    findings += find_deep_nesting(files)
    findings += find_high_complexity(core.get("files") or [], {f.path for f in files})
    findings += find_god_modules(files)
    findings += find_feature_envy(files)

    status, error = SectionStatus.COMPLETE, None
    edges = _edges(core)
    if edges is None:
        status, error = SectionStatus.PARTIAL, "dependency graph not available; orphan check skipped"
    else:
        findings += find_orphan_files(files, edges, _package_entry_points(ctx.repo_path))

    findings.sort(key=lambda f: (f.file, f.line is None, f.line or 0, f.rule_id, f.symbol or ""))
    findings = assign_occurrences(findings)
    counts = Counter(f.rule_id for f in findings)
    return SectionResult(
        status=status,
        findings=findings,
        metrics={"counts_by_rule": dict(sorted(counts.items()))},
        error=error,
    )
