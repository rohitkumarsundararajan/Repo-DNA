"""SOLID warnings (Phase 2, task 4).

detect_solid(ctx) is the section entry point the runner calls. It reports three
estimated design problems on Python, JavaScript and TypeScript files and skips
tests and fixtures:

* SOLID_SRP: a God class whose file also mixes two or more layers.
* SOLID_DIP: a class that builds its own dependencies inside its constructor.
* SOLID_OCP: a function with a long if/elif type-check chain.

Limits come from thresholds.py (SMELL_THRESHOLDS["god_class"] and
SOLID_THRESHOLDS). Like detectors.py, findings carry no code, put the end line
in evidence["line_end"], and the result uses COMPLETE and metrics, which follow
the current models. Update all three together when those models change.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from typing import Any

from ...architecture.layers import classify_layer
from ..fingerprint import assign_occurrences
from ..models import AnalysisContext, Finding, SectionResult, SectionStatus
from ..thresholds import SMELL_THRESHOLDS, SOLID_THRESHOLDS, is_test_or_fixture

SUPPORTED_LANGUAGES = frozenset({"python", "javascript", "typescript"})

# rule_id -> (title, severity, confidence), copied from contract/rules_catalog.json.
RULES: dict[str, tuple[str, str, str]] = {
    "SOLID_SRP": ("Possible single-responsibility problem", "medium", "medium"),
    "SOLID_DIP": ("Possible dependency-inversion problem", "low", "medium"),
    "SOLID_OCP": ("Possible open-closed problem", "low", "low"),
}

# Importing a web framework means controller work; a database library means data-access work.
# Layer names match architecture.layers.classify_layer.
_WEB_LIBS = frozenset({
    "flask", "django", "fastapi", "starlette", "express", "koa", "fastify", "@nestjs/common",
})
_DATA_LIBS = frozenset({
    "sqlalchemy", "psycopg2", "psycopg", "pymysql", "sqlite3", "pymongo", "peewee", "asyncpg",
    "pg", "mysql", "mysql2", "mongoose", "sequelize", "typeorm", "knex", "mongodb", "@prisma/client",
})
# Capitalised names that are plain values, not injectable dependencies.
_VALUE_TYPES = frozenset({
    "Date", "Map", "Set", "WeakMap", "WeakSet", "Array", "Object", "Promise", "RegExp", "URL",
    "Path", "Lock", "RLock", "Event", "Counter", "Decimal",
})


def _finding(rule_id: str, path: str, symbol: str, line: int | None, evidence: dict[str, Any]) -> Finding:
    title, severity, confidence = RULES[rule_id]
    return Finding(
        rule_id=rule_id,
        file=path,
        symbol=symbol,
        line=line,
        message=title,
        severity=severity,
        category="solid",
        confidence=confidence,  # "low" / "medium" / "high", as the contract wants
        evidence=evidence,
    )


def _library_root(module: str) -> str:
    if module.startswith("@"):
        return "/".join(module.split("/")[:2])
    return module.replace("/", ".").split(".")[0]


def _file_layers(f: Any, layer_map: Mapping[str, Any]) -> set[str]:
    """Layers a file works in: its own layer plus the layers its framework imports imply."""
    own = layer_map.get(f.path)
    if not isinstance(own, str):
        own = classify_layer(f.path)
    layers = {own} if own and own != "unknown" else set()
    for imp in f.imports:
        if imp.is_relative or imp.module.startswith((".", "/")):
            continue  # project code is a dependency, not a second job
        root = _library_root(imp.module)
        if root in _WEB_LIBS:
            layers.add("controller")
        elif root in _DATA_LIBS:
            layers.add("repository")
    return layers


def _constructed_dependencies(ctor_calls: Iterable[str]) -> list[str]:
    """Class-like names built in the constructor (CapWords, not value types or errors)."""
    seen: list[str] = []
    for call in ctor_calls:
        name = call.split(".")[-1]
        if (name[:1].isupper() and name not in _VALUE_TYPES
                and not name.endswith(("Error", "Exception")) and name not in seen):
            seen.append(name)
    return seen


def find_srp(files: Iterable[Any], layer_map: Mapping[str, Any] | None = None,
                      god_limits: Mapping[str, int] | None = None,
                      srp_limits: Mapping[str, int] | None = None) -> list[Finding]:
    god = god_limits or SMELL_THRESHOLDS["god_class"]
    minimum = (srp_limits or SOLID_THRESHOLDS["srp"])["min_layers_mixed"]
    layer_map = layer_map or {}
    out = []
    for f in files:
        layers = None
        for c in f.class_details:
            methods, attributes = len(c.methods), len(c.attributes)
            if methods < god["methods"] and attributes < god["attributes"]:
                continue
            layers = _file_layers(f, layer_map) if layers is None else layers
            if len(layers) >= minimum:
                out.append(_finding("SOLID_SRP", f.path, c.name, c.start_line, {
                    "layers": sorted(layers), "methods": methods, "attributes": attributes,
                    "threshold_layers": minimum, "line_end": c.end_line}))
    return out


def find_dip(files: Iterable[Any], limits: Mapping[str, int] | None = None) -> list[Finding]:
    minimum = (limits or SOLID_THRESHOLDS["dip"])["min_ctor_calls"]
    out = []
    for f in files:
        for c in f.class_details:
            deps = _constructed_dependencies(c.ctor_calls)
            if len(deps) >= minimum:
                out.append(_finding("SOLID_DIP", f.path, c.name, c.start_line, {
                    "built_in_constructor": deps[:50], "count": len(deps),
                    "threshold": minimum, "line_end": c.end_line}))
    return out


def find_ocp(files: Iterable[Any], limits: Mapping[str, int] | None = None) -> list[Finding]:
    minimum = (limits or SOLID_THRESHOLDS["ocp"])["min_typecheck_chain"]
    return [
        _finding("SOLID_OCP", f.path, fn.name, fn.start_line, {
            "typecheck_chain": fn.max_typecheck_chain, "threshold": minimum, "line_end": fn.end_line})
        for f in files for fn in f.functions if fn.max_typecheck_chain >= minimum
    ]


def detect_solid(ctx: AnalysisContext) -> SectionResult:
    """Run the three SOLID checks and return one SectionResult."""
    parsed = list(ctx.parsed_files)
    supported = [f for f in parsed if f.language.lower() in SUPPORTED_LANGUAGES]
    if parsed and not supported:
        return SectionResult(
            status=SectionStatus.SKIPPED,
            error="unsupported language; SOLID checks support python, javascript and typescript",
        )
    files = [f for f in supported if not is_test_or_fixture(f.path)]

    findings: list[Finding] = []
    findings += find_srp(files, ctx.layers)
    findings += find_dip(files)
    findings += find_ocp(files)

    findings.sort(key=lambda f: (f.file, f.line is None, f.line or 0, f.rule_id, f.symbol or ""))
    findings = assign_occurrences(findings)
    counts = Counter(f.rule_id for f in findings)
    return SectionResult(
        status=SectionStatus.COMPLETE,
        findings=findings,
        metrics={"counts_by_rule": dict(sorted(counts.items()))},
    )
