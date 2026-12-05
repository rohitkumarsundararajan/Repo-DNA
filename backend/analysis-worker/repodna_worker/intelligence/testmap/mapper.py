"""Estimated test mapping: which source files appear to have a test.

This is NOT coverage. Nothing is executed. A source file counts as linked when
a test file imports it (Python, JavaScript, TypeScript) or is named after it
(every language).
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Mapping
from pathlib import Path, PurePosixPath

from ...architecture.layers import classify_layer
from ...detect.language import skip_noise
from ...metrics.cyclomatic import compute_file_complexity
from ..catalog import get_rule
from ..fingerprint import assign_occurrences
from ..models import AnalysisContext, Finding, SectionResult, SectionStatus
from ..thresholds import CRITICAL_FILE_RULES, TEST_THRESHOLDS, is_test_file

# extension -> language family; a test only links to sources of its own family.
PARSED_FAMILIES = {
    ".py": "python",
    ".js": "js", ".jsx": "js", ".mjs": "js", ".cjs": "js",
    ".ts": "js", ".tsx": "js", ".mts": "js", ".cts": "js",
}
OTHER_FAMILIES = {
    ".java": "jvm", ".kt": "jvm", ".go": "go", ".rb": "ruby",
    ".cs": "dotnet", ".php": "php", ".rs": "rust", ".swift": "swift",
}
FAMILIES = {**PARSED_FAMILIES, **OTHER_FAMILIES}

# Code in these folders is neither a test nor a source file, even under tests/.
NEVER_DIRS = frozenset({"docs", "examples", "fixtures", "mocks", "__mocks__"})
# Support files that are not expected to have their own test.
NOT_SOURCES = re.compile(r"^(__init__\.py|setup\.py|conftest\.py|.*\.config\.[cm]?[jt]s|.*\.d\.ts)$")
# Test naming used by languages the shared patterns do not cover.
_OTHER_TEST_NAME = re.compile(r"(_test\.go|_spec\.rb|_test\.rb|(?<=[a-z0-9])Tests?\.(java|kt|cs|php|swift))$")
# Names too generic to link a test by name alone.
GENERIC_STEMS = frozenset({"index", "main", "__init__", "test", "tests", "spec"})


def _excluded(path: str) -> bool:
    return any(part.lower() in NEVER_DIRS for part in PurePosixPath(path).parts[:-1])


def _is_test(path: str) -> bool:
    return is_test_file(path) or bool(_OTHER_TEST_NAME.search(PurePosixPath(path).name))


def _family(path: str) -> str | None:
    return FAMILIES.get(PurePosixPath(path).suffix.lower())


def _walk_other_languages(root: Path) -> list[str]:
    found: list[str] = []
    seen = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if not skip_noise(f"{d}/x") and d != ".git")
        for filename in sorted(filenames):
            seen += 1
            if seen > TEST_THRESHOLDS["max_walked_files"]:
                return found
            path = Path(dirpath) / filename
            if path.suffix.lower() in OTHER_FAMILIES and not path.is_symlink():
                found.append(path.relative_to(root).as_posix())
    return found


def _all_paths(ctx: AnalysisContext) -> list[str]:
    paths = {f.path for f in ctx.parsed_files} | set(_walk_other_languages(ctx.repo_path))
    return sorted(p for p in paths if _family(p) and not _excluded(p))


def find_test_files(paths: Iterable[str]) -> list[str]:
    return sorted(p for p in paths if not _excluded(p) and _is_test(p))


def find_source_files(paths: Iterable[str]) -> list[str]:
    return sorted(
        p for p in paths
        if not _excluded(p) and not _is_test(p) and not NOT_SOURCES.match(PurePosixPath(p).name)
    )


def _tested_stem(path: str) -> str:
    """The source name a test file points at: test_user.py -> user, UserTest.java -> user."""
    stem = PurePosixPath(path).stem
    stem = re.sub(r"\.(test|spec)$", "", stem, flags=re.IGNORECASE)
    stem = re.sub(r"(?<=[a-z0-9])(Tests?|IT)$", "", stem)
    stem = re.sub(r"^test_|(_test|_tests|_spec)$", "", stem, flags=re.IGNORECASE)
    return stem.lower()


def _edges(ctx: AnalysisContext) -> dict[str, set[str]]:
    adjacency = getattr(ctx.graph, "adjacency", None)
    if adjacency is not None:
        return {source: set(targets) for source, targets in adjacency.items()}
    out: dict[str, set[str]] = {}
    for edge in ctx.core_result.get("graph", {}).get("edges", []):
        out.setdefault(edge["from"], set()).add(edge["to"])
    return out


def _module_targets(parsed, sources: set[str]) -> set[str]:
    """Python absolute imports under src/ style layouts, matched by path suffix."""
    found: set[str] = set()
    if parsed.language.lower() != "python":
        return found
    for item in parsed.imports:
        if item.is_relative or not item.module:
            continue
        base = item.module.replace(".", "/")
        wanted = [f"{base}.py"] + [f"{base}/{name}.py" for name in item.names]
        for candidate in wanted:
            # A single segment ("logging") is too ambiguous to match by suffix.
            if "/" in candidate:
                found |= {s for s in sources if s == candidate or s.endswith(f"/{candidate}")}
    return found


def link_tests_to_source(
    ctx: AnalysisContext, tests: Iterable[str], sources: Iterable[str]
) -> dict[str, set[str]]:
    """source file -> test files that appear to test it."""
    source_set = set(sources)
    links: dict[str, set[str]] = {}
    by_stem: dict[tuple[str | None, str], list[str]] = {}
    for source in source_set:
        by_stem.setdefault((_family(source), PurePosixPath(source).stem.lower()), []).append(source)

    edges = _edges(ctx)
    parsed = {f.path: f for f in ctx.parsed_files}
    for test in tests:
        targets = set(edges.get(test, ())) & source_set
        if test in parsed:
            targets |= _module_targets(parsed[test], source_set)
        stem = _tested_stem(test)
        if stem not in GENERIC_STEMS:
            targets |= set(by_stem.get((_family(test), stem), ()))
        for target in targets:
            links.setdefault(target, set()).add(test)
    return links


def _fan_in(ctx: AnalysisContext) -> dict[str, int]:
    counts: dict[str, int] = {}
    for source, targets in _edges(ctx).items():
        if _is_test(source):
            continue  # being imported by tests does not make a file critical
        for target in targets:
            counts[target] = counts.get(target, 0) + 1
    return counts


def _layer(ctx: AnalysisContext, path: str) -> str:
    return ctx.layers.get(path) or classify_layer(path)


def find_critical_files(ctx: AnalysisContext, sources: Iterable[str]) -> dict[str, dict]:
    """Critical sources (CRITICAL_FILE_RULES) -> evidence: layer, fan_in, max complexity."""
    fan_in = _fan_in(ctx)
    critical: dict[str, dict] = {}
    for path in sources:
        layer = _layer(ctx, path)
        used_by = fan_in.get(path, 0)
        complexity = max(
            (fn.complexity for fn in compute_file_complexity(ctx.repo_path / path, root=ctx.repo_path)),
            default=0,
        )
        if (
            layer in CRITICAL_FILE_RULES["critical_layers"]
            or used_by >= CRITICAL_FILE_RULES["min_fan_in"]
            or complexity >= CRITICAL_FILE_RULES["hotspot_cyclomatic"]
        ):
            critical[path] = {"layer": layer, "fan_in": used_by, "max_complexity": complexity}
    return critical


def find_untested_critical_files(
    critical: Mapping[str, Mapping], links: Mapping[str, set[str]]
) -> list[str]:
    """Critical files with no linked test, most depended-on first."""
    return sorted(
        (p for p in critical if p not in links),
        key=lambda p: (-critical[p]["fan_in"], -critical[p]["max_complexity"], p),
    )


def _finding(rule_id: str, file: str, severity: str, confidence: str, evidence: dict) -> Finding:
    return Finding(
        rule_id=rule_id,
        file=file,
        symbol="",
        message=get_rule(rule_id).title,
        severity=severity,
        category="test",
        confidence=confidence,
        evidence=evidence,
    )


def map_tests(ctx: AnalysisContext) -> SectionResult:
    paths = _all_paths(ctx)
    tests = find_test_files(paths)
    sources = find_source_files(paths)
    links = link_tests_to_source(ctx, tests, sources)
    critical = find_critical_files(ctx, sources)
    untested = find_untested_critical_files(critical, links)

    layers: dict[str, list[int]] = {}
    for path in sources:
        row = layers.setdefault(_layer(ctx, path), [0, 0])
        row[0] += 1
        row[1] += path in links

    findings: list[Finding] = []
    if sources and not tests:
        findings.append(_finding("TEST_NO_TESTS_FOUND", "", "high", "medium",
                                 {"source_files": len(sources)}))
    for path in untested[: int(TEST_THRESHOLDS["max_critical_findings"])]:
        # Name-only matching misses more, so it is reported with low confidence.
        confidence = "medium" if PurePosixPath(path).suffix.lower() in PARSED_FAMILIES else "low"
        findings.append(_finding("TEST_UNTESTED_CRITICAL_FILE", path, "medium", confidence,
                                 {"layer": critical[path]["layer"], "fan_in": critical[path]["fan_in"],
                                  "max_complexity": critical[path]["max_complexity"]}))

    uses_imports = any(PurePosixPath(p).suffix.lower() in PARSED_FAMILIES for p in sources)
    return SectionResult(
        status=SectionStatus.COMPLETE,
        findings=assign_occurrences(findings),
        metrics={
            "test_file_count": len(tests),
            "source_file_count": len(sources),
            "test_to_code_ratio": round(len(tests) / len(sources), 2) if sources else 0,
            "link_method": "imports" if uses_imports else "names_only",
            "by_layer": [
                {"layer": layer, "source_files": total, "linked_files": linked}
                for layer, (total, linked) in sorted(layers.items())
            ],
            "untested_critical_files": untested[: int(TEST_THRESHOLDS["max_untested_listed"])],
        },
    )
