"""Design pattern detection (Phase 2, task 5).

detect_patterns(ctx) is the section entry point the runner calls. It finds three
good-structure patterns on Python, JavaScript and TypeScript files (tests and
fixtures are skipped) and reports each with evidence and a confidence level:

* PATTERN_REPOSITORY: a class named ...Repository or ...Repo with at least
  PATTERN_THRESHOLDS["min_crud_methods"] data-access methods (find/get/save/...).
* PATTERN_DAO: the same rule for classes named ...DAO or ...Dao.
* PATTERN_DEPENDENCY_INJECTION: a constructor that receives dependency-like
  parameters (repo, session, client, userService, ...).

Singleton, Factory and Builder are left out on purpose (noisy, low value).
Passing dependencies into plain functions is not detected either: parameter
names alone are too weak a signal for functions, so only constructor injection
is reported.

Findings use category "pattern" and severity "info". Like detectors.py, the end
line goes in evidence["line_end"], the result uses COMPLETE, and the summary
({"patterns": [...]}, the shape the contract wants) is returned in metrics.
Update all of them together when the models change.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

from ...architecture.layers import classify_layer
from ..fingerprint import assign_occurrences
from ..models import AnalysisContext, Finding, SectionResult, SectionStatus
# Shared helpers from the SOLID module: database library names, library name parsing,
# and the "class built in the constructor" filter.
from ..solid.heuristics import _DATA_LIBS, _constructed_dependencies, _library_root
from ..thresholds import PATTERN_THRESHOLDS, is_test_or_fixture

SUPPORTED_LANGUAGES = frozenset({"python", "javascript", "typescript"})

# rule_id -> (title, pattern name in the summary). Severity is always "info".
RULES: dict[str, tuple[str, str]] = {
    "PATTERN_REPOSITORY": ("Repository pattern detected", "repository"),
    "PATTERN_DAO": ("DAO pattern detected", "dao"),
    "PATTERN_DEPENDENCY_INJECTION": ("Dependency injection detected", "dependency_injection"),
}

_CRUD = re.compile(r"(?:find|get|save|add|delete|remove|update|list|create|insert|fetch|store|load|query|select)(?![a-z])")
_CONSTRUCTORS = ("__init__", "constructor")
_SELF_NAMES = ("self", "cls", "this")
_DEP_EXACT = frozenset({
    "repo", "repository", "session", "db", "database", "conn", "connection",
    "client", "service", "gateway", "dao", "notifier", "mailer", "cache", "queue", "store",
})
_DEP_SUFFIX = ("_repo", "_repository", "_service", "_client", "_session", "_dao", "_gateway", "_store")
_DEP_CAMEL = re.compile(r"(?:Repo|Repository|Service|Client|Session|Dao|DAO|Gateway|Store)$")
_RANK = {"low": 0, "medium": 1, "high": 2}


def _finding(rule_id: str, path: str, symbol: str, line: int | None, confidence: str,
             evidence: dict[str, Any]) -> Finding:
    title, _ = RULES[rule_id]
    return Finding(
        rule_id=rule_id, file=path, symbol=symbol, line=line, message=title, severity="info",
        category="pattern", confidence=confidence, evidence=evidence,
    )


def _layer(f: Any, layer_map: Mapping[str, Any]) -> str:
    own = layer_map.get(f.path)
    return own if isinstance(own, str) else classify_layer(f.path)


def _has_data_access_import(f: Any) -> bool:
    return any(
        not (imp.is_relative or imp.module.startswith((".", "/")))
        and _library_root(imp.module) in _DATA_LIBS
        for imp in f.imports
    )


def _find_data_access(files: Iterable[Any], layer_map: Mapping[str, Any] | None, rule_id: str,
                      suffixes: tuple[str, ...], limits: Mapping[str, int] | None) -> list[Finding]:
    minimum = (limits or PATTERN_THRESHOLDS)["min_crud_methods"]
    layer_map = layer_map or {}
    out = []
    for f in files:
        for c in f.class_details:
            if not c.name.endswith(suffixes):
                continue
            crud = [m for m in c.methods if _CRUD.match(m)]
            if len(crud) < minimum:
                continue
            signals = ["name", "crud_methods"]
            if _has_data_access_import(f):
                signals.append("data_access_import")
            if _layer(f, layer_map) == "repository":
                signals.append("repository_layer")
            confidence = "high" if len(signals) > 2 else "medium"
            out.append(_finding(rule_id, f.path, c.name, c.start_line, confidence, {
                "methods": crud[:20], "signals": signals, "line_end": c.end_line}))
    return out


def find_repository(files: Iterable[Any], layer_map: Mapping[str, Any] | None = None,
                    limits: Mapping[str, int] | None = None) -> list[Finding]:
    return _find_data_access(files, layer_map, "PATTERN_REPOSITORY", ("Repository", "Repo"), limits)


def find_dao(files: Iterable[Any], layer_map: Mapping[str, Any] | None = None,
             limits: Mapping[str, int] | None = None) -> list[Finding]:
    return _find_data_access(files, layer_map, "PATTERN_DAO", ("DAO", "Dao"), limits)


def _is_dependency_name(param: str) -> bool:
    bare = param.lstrip("_")
    lower = bare.lower()
    return lower in _DEP_EXACT or lower.endswith(_DEP_SUFFIX) or bool(_DEP_CAMEL.search(bare))


def _attribute_key(attribute: str) -> str:
    for prefix in ("self.", "this."):
        if attribute.startswith(prefix):
            attribute = attribute[len(prefix):]
    return attribute.lstrip("_")


def _constructor(f: Any, c: Any) -> Any:
    # functions[] is flat (no class link), so the constructor is found by line range.
    return next((fn for fn in f.functions
                 if fn.name in _CONSTRUCTORS and c.start_line <= fn.start_line <= c.end_line), None)


def find_dependency_injection(files: Iterable[Any]) -> list[Finding]:
    out = []
    for f in files:
        for c in f.class_details:
            ctor = _constructor(f, c)
            if ctor is None:
                continue
            injected = [p for p in ctor.params
                        if p not in _SELF_NAMES and not p.startswith("*") and _is_dependency_name(p)]
            if not injected:
                continue
            stored_keys = {_attribute_key(a) for a in c.attributes}
            stored = [p for p in injected if p.lstrip("_") in stored_keys]
            builds = _constructed_dependencies(c.ctor_calls)
            if not stored:
                confidence = "low"        # received, but not kept on the object
            elif builds:
                confidence = "medium"     # partly injected, partly built inside
            else:
                confidence = "high"
            evidence: dict[str, Any] = {"injected": injected[:50], "stored": len(stored),
                                        "line_end": c.end_line}
            if builds:
                evidence["also_builds"] = builds[:50]
            out.append(_finding("PATTERN_DEPENDENCY_INJECTION", f.path, c.name, c.start_line,
                                confidence, evidence))
    return out


def _summary(findings: list[Finding]) -> list[dict[str, Any]]:
    patterns = []
    for rule_id, (_, name) in RULES.items():
        group = [f for f in findings if f.rule_id == rule_id]
        if group:
            best = max(group, key=lambda f: _RANK[f.confidence])
            patterns.append({"name": name, "confidence": best.confidence,
                             "evidence_files": sorted({f.file for f in group})[:50]})
    return patterns


def detect_patterns(ctx: AnalysisContext) -> SectionResult:
    """Detect Repository, DAO and dependency injection and return one SectionResult."""
    parsed = list(ctx.parsed_files)
    supported = [f for f in parsed if f.language.lower() in SUPPORTED_LANGUAGES]
    if parsed and not supported:
        return SectionResult(
            status=SectionStatus.SKIPPED,
            error="unsupported language; patterns support python, javascript and typescript",
        )
    files = [f for f in supported if not is_test_or_fixture(f.path)]

    findings: list[Finding] = []
    findings += find_repository(files, ctx.layers)
    findings += find_dao(files, ctx.layers)
    findings += find_dependency_injection(files)

    findings.sort(key=lambda f: (f.file, f.line is None, f.line or 0, f.rule_id, f.symbol or ""))
    findings = assign_occurrences(findings)
    return SectionResult(
        status=SectionStatus.COMPLETE,
        findings=findings,
        metrics={"patterns": _summary(findings)},
    )
