"""Technical debt score (Phase 2, task 7).

compute_debt(ctx, results) rolls every analyzer's findings into one 0-100 score
(higher is healthier), six category scores and a top-10 riskiest-files list.
It runs last: `results` is the mapping of finished sections. Every number below
lives in thresholds.DEBT_THRESHOLDS, so tuning never touches this file.

FORMULAS (agreed with the team, see the task 7 proposal)

1. Penalty points. Only findings of category smell, solid, security, test,
   duplicate and doc count; pattern and strength findings never do.
       points = severity_points[severity] * confidence_weight[confidence]
   severity_points: info 0, low 1, medium 3, high 6, critical 10
   confidence_weight: high 1.0, medium 0.5, low 0 (low confidence is not counted,
   which also keeps the hidden-by-default findings out of the score).
   A numeric confidence maps to high (>= 0.8), medium (>= 0.5) or low.

2. Category. Each counted finding goes to exactly one of six categories:
       architecture  SMELL_GOD_CLASS, SMELL_GOD_MODULE, SMELL_FEATURE_ENVY,
                     SMELL_ORPHAN_FILE, every solid finding, plus Phase 1 import
                     cycles (6 points each) and layer violations (3 points each)
       complexity    SMELL_LONG_METHOD, SMELL_DEEP_NESTING, SMELL_HIGH_COMPLEXITY,
                     SMELL_LONG_PARAM_LIST
       duplication   duplicate findings
       testing       test findings
       documentation doc findings
       dependencies  security findings (see 4 for the offline dependency signals)

3. Category score (0-100), N = non-test source files:
       score = 100 * max(0, 1 - points / (max(N, 10) * 2.0))
   i.e. a category reaches 0 at 2 penalty points per file; max(N, 10) keeps tiny
   repos from collapsing. Rounded to one decimal.
   Overall score = sum(weight * category score) / 100 with weights architecture 25,
   complexity 20, duplication 15, testing 15, dependencies 15, documentation 10.

4. Dependencies = max(0, score from security points - deductions), deductions <= 50:
       missing lockfile for an ecosystem that has a manifest: 10 each, max 20
       unpinned versions: 20 * unpinned / total direct dependencies
       dependency count: 1 point per 10 direct dependencies above 50, max 10
   Unpinned: a pip-style requirement without "==", or "*", "latest" or an empty
   version in package.json / Poetry ("^" and "~" ranges are not penalized). A
   lockfile anywhere in the repo counts for its ecosystem, and a requirements file
   where every entry is pinned with "==" counts as locked. Read-only, offline.

5. Top 10 files, risk = 100 * (0.5 * F + 0.3 * C + 0.2 * I):
       F = min(1, file penalty points / 12)  (findings; each import cycle the file
           is in adds 6 and each layer violation it starts adds 3)
       C = min(1, cyclomatic / 30)           (Phase 1 metrics)
       I = min(1, fan-in / 10)               (Phase 1 graph)
   A file is listed only if it has penalty points, cyclomatic >= 15 or fan-in >= 5.
   Test and fixture files are never listed.

6. If any input section is partial or failed, the score is still computed from what
   finished and the result is PARTIAL with the section names in the reason.

Like the other analyzers, this follows the current models: COMPLETE, and the
contract summary {score, breakdown, top_files} is returned in metrics.
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
import tomllib
from collections import Counter
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from ..models import AnalysisContext, Finding, SectionResult, SectionStatus
from ..thresholds import DEBT_THRESHOLDS, is_test_or_fixture

CATEGORIES = ("architecture", "complexity", "duplication", "testing", "dependencies", "documentation")
COUNTED_CATEGORIES = frozenset({"smell", "solid", "security", "test", "duplicate", "doc"})
_ARCHITECTURE_RULES = frozenset({"SMELL_GOD_CLASS", "SMELL_GOD_MODULE", "SMELL_FEATURE_ENVY", "SMELL_ORPHAN_FILE"})
_COMPLEXITY_RULES = frozenset({"SMELL_LONG_METHOD", "SMELL_DEEP_NESTING", "SMELL_HIGH_COMPLEXITY", "SMELL_LONG_PARAM_LIST"})
_FINDING_CATEGORY = {"duplicate": "duplication", "test": "testing", "doc": "documentation", "security": "dependencies"}

_REASONS = {
    "SMELL_LONG_METHOD": "long method", "SMELL_GOD_CLASS": "god class",
    "SMELL_LONG_PARAM_LIST": "long parameter list", "SMELL_DEEP_NESTING": "deep nesting",
    "SMELL_HIGH_COMPLEXITY": "high complexity", "SMELL_GOD_MODULE": "god module",
    "SMELL_ORPHAN_FILE": "possibly unused", "SMELL_FEATURE_ENVY": "feature envy",
    "SOLID_SRP": "mixed responsibilities", "SOLID_DIP": "builds its own dependencies",
    "SOLID_OCP": "long type-check chain",
    "DUPLICATE_FUNCTION_EXACT": "duplicate function", "DUPLICATE_FUNCTION_NEAR": "near duplicate",
    "SECURITY_HARDCODED_SECRET": "hardcoded secret", "SECURITY_SQL_INJECTION": "sql injection pattern",
    "TEST_UNTESTED_CRITICAL_FILE": "no linked test",
}


# ---- reading findings -----------------------------------------------------
def _confidence_level(value: Any) -> str:
    if isinstance(value, str):
        return value.lower() if value.lower() in ("low", "medium", "high") else "medium"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return "high" if value >= 0.8 else "medium" if value >= 0.5 else "low"
    return "medium"


def _points(finding: Finding) -> float:
    cfg = DEBT_THRESHOLDS
    severity = cfg["severity_points"].get(str(finding.severity).lower(), 0)
    return severity * cfg["confidence_weight"][_confidence_level(finding.confidence)]


def _category_of(finding: Finding) -> str | None:
    if finding.category not in COUNTED_CATEGORIES:
        return None
    if finding.category == "solid" or finding.rule_id in _ARCHITECTURE_RULES:
        return "architecture"
    if finding.rule_id in _COMPLEXITY_RULES:
        return "complexity"
    return _FINDING_CATEGORY.get(finding.category)


def _reason(finding: Finding) -> str:
    if finding.rule_id in _REASONS:
        return _REASONS[finding.rule_id]
    return finding.rule_id.split("_", 1)[-1].replace("_", " ").lower()


def counted_findings(results: Mapping[str, SectionResult]) -> list[tuple[Finding, str, float]]:
    """(finding, category, points) for every finding that counts toward the score."""
    out = []
    for result in results.values():
        for finding in result.findings:
            category, points = _category_of(finding), _points(finding)
            if category and points > 0:
                out.append((finding, category, points))
    return out


# ---- reading the Phase 1 result -------------------------------------------
def _cycles(core: Mapping[str, Any]) -> list[list[str]]:
    cycles = core.get("cycles")
    return [list(c) for c in cycles if c] if isinstance(cycles, list) else []


def _violations(core: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    architecture = core.get("architecture")
    items = architecture.get("violations") if isinstance(architecture, Mapping) else None
    return [v for v in items if isinstance(v, Mapping)] if isinstance(items, list) else []


def _cyclomatic(core: Mapping[str, Any]) -> dict[str, float]:
    files = core.get("files")
    return {r["path"]: r.get("cyclomatic") or 0 for r in files
            if isinstance(r, Mapping) and "path" in r} if isinstance(files, list) else {}


def _fan_in(core: Mapping[str, Any]) -> dict[str, int]:
    graph = core.get("graph") if isinstance(core.get("graph"), Mapping) else {}
    nodes = graph.get("nodes") or []
    fan = {n["path"]: n["fan_in"] for n in nodes
           if isinstance(n, Mapping) and "path" in n and isinstance(n.get("fan_in"), int)}
    if fan:
        return fan
    counts: Counter = Counter()
    for edge in graph.get("edges") or []:
        if isinstance(edge, Mapping) and edge.get("to"):
            counts[edge["to"]] += 1
    return dict(counts)


def _source_file_count(ctx: AnalysisContext) -> int:
    parsed = [f for f in ctx.parsed_files if not is_test_or_fixture(f.path)]
    if parsed:
        return len(parsed)
    return len([p for p in _cyclomatic(ctx.core_result) if not is_test_or_fixture(p)])


# ---- offline dependency signals -------------------------------------------
_SKIP_DIRS = frozenset({".git", "node_modules", ".venv", "venv", "env", "__pycache__", "dist", "build",
                        "site-packages", ".tox"})
_PY_LOCKS = frozenset({"poetry.lock", "pipfile.lock", "uv.lock", "pdm.lock"})
_JS_LOCKS = frozenset({"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "bun.lockb"})
_MAX_DEPTH = 4
_MAX_BYTES = 1_000_000


def _read(path: Path) -> str | None:
    try:
        if path.stat().st_size > _MAX_BYTES:
            return None
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None


def _pip_requirement(line: str) -> tuple[str, bool] | None:
    line = line.split("#", 1)[0].strip()
    if not line or line.startswith(("-", ".", "/")) or "://" in line:
        return None
    name = re.split(r"[=<>!~;\[\s@(]", line, maxsplit=1)[0].strip().lower()
    return (name, "==" in line) if name else None


def scan_dependencies(repo_path: Path) -> dict[str, Any]:
    """Manifest and lockfile facts for the dependencies score (read-only, offline)."""
    root = Path(repo_path)
    found: dict[str, Any] = {"python": False, "javascript": False, "py_locked": False, "js_locked": False,
                             "py_requirements": False, "deps": {}}
    if not root.is_dir():
        return found
    for dirpath, dirnames, filenames in os.walk(root):
        depth = len(Path(dirpath).relative_to(root).parts)
        dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS] if depth < _MAX_DEPTH else []
        for name in filenames:
            lower, path = name.lower(), Path(dirpath) / name
            if lower in _PY_LOCKS:
                found["py_locked"] = True
            elif lower in _JS_LOCKS:
                found["js_locked"] = True
            elif fnmatch.fnmatch(lower, "requirements*.txt"):
                text = _read(path)
                found["python"] = found["py_requirements"] = True
                for line in (text or "").splitlines():
                    parsed = _pip_requirement(line)
                    if parsed:
                        found["deps"][f"py:{parsed[0]}"] = parsed[1]
            elif lower == "pyproject.toml":
                _scan_pyproject(path, found)
            elif lower == "package.json":
                _scan_package_json(path, found)
    return found


def _scan_pyproject(path: Path, found: dict[str, Any]) -> None:
    try:
        data = tomllib.loads(_read(path) or "")
    except tomllib.TOMLDecodeError:
        return
    found["python"] = True
    for spec in (data.get("project") or {}).get("dependencies") or []:
        parsed = _pip_requirement(str(spec))
        if parsed:
            found["deps"][f"py:{parsed[0]}"] = parsed[1]
    poetry = ((data.get("tool") or {}).get("poetry") or {}).get("dependencies") or {}
    for name, spec in poetry.items():
        if name.lower() == "python":
            continue
        version = spec if isinstance(spec, str) else (spec.get("version", "") if isinstance(spec, dict) else "")
        found["deps"][f"py:{name.lower()}"] = version not in ("", "*")


def _scan_package_json(path: Path, found: dict[str, Any]) -> None:
    try:
        data = json.loads(_read(path) or "")
    except ValueError:
        return
    if not isinstance(data, dict):
        return
    found["javascript"] = True
    for table in ("dependencies", "devDependencies"):
        deps = data.get(table)
        for name, version in (deps.items() if isinstance(deps, dict) else []):
            found["deps"][f"js:{name}"] = str(version).strip().lower() not in ("", "*", "latest", "x")


def dependency_deductions(repo_path: Path) -> float:
    cfg = DEBT_THRESHOLDS["dependencies"]
    found = scan_dependencies(repo_path)
    py_pins = [pinned for key, pinned in found["deps"].items() if key.startswith("py:")]
    py_locked = found["py_locked"] or (found["py_requirements"] and bool(py_pins) and all(py_pins))
    missing = int(found["python"] and not py_locked) + int(found["javascript"] and not found["js_locked"])
    total = len(found["deps"])
    unpinned = sum(1 for pinned in found["deps"].values() if not pinned)
    return (min(cfg["max_missing_lockfile"], missing * cfg["missing_lockfile"])
            + (cfg["unpinned_max"] * unpinned / total if total else 0.0)
            + min(cfg["count_max"], max(0, total - cfg["count_free"]) / cfg["count_per_point"]))


# ---- the six category scorers ---------------------------------------------
def _density_score(points: float, n_files: int) -> float:
    cfg = DEBT_THRESHOLDS
    limit = max(n_files, cfg["min_files"]) * cfg["zero_at_points_per_file"]
    return round(100 * max(0.0, 1 - points / limit), 1)


def score_architecture(points: float, n_files: int, cycles: int = 0, violations: int = 0) -> float:
    cfg = DEBT_THRESHOLDS
    return _density_score(points + cfg["cycle_points"] * cycles + cfg["violation_points"] * violations, n_files)


def score_complexity(points: float, n_files: int) -> float:
    return _density_score(points, n_files)


def score_duplication(points: float, n_files: int) -> float:
    return _density_score(points, n_files)


def score_testing(points: float, n_files: int) -> float:
    return _density_score(points, n_files)


def score_documentation(points: float, n_files: int) -> float:
    return _density_score(points, n_files)


def score_dependencies(points: float, n_files: int, deductions: float = 0.0) -> float:
    return round(max(0.0, _density_score(points, n_files) - deductions), 1)


# ---- top risky files ------------------------------------------------------
def top_risky_files(counted: Iterable[tuple[Finding, str, float]], core: Mapping[str, Any],
                    limit: int | None = None) -> list[dict[str, Any]]:
    cfg = DEBT_THRESHOLDS["top_files"]
    points: Counter = Counter()
    reasons: dict[str, Counter] = {}

    def add(path: str, reason: str, amount: float) -> None:
        if path and not is_test_or_fixture(path):
            points[path] += amount
            reasons.setdefault(path, Counter())[reason] += amount

    for finding, _, pts in counted:
        add(finding.file, _reason(finding), pts)
    for cycle in _cycles(core):
        for path in cycle:
            add(path, "in an import cycle", DEBT_THRESHOLDS["cycle_points"])
    for violation in _violations(core):
        add(str(violation.get("from") or ""), "layer violation", DEBT_THRESHOLDS["violation_points"])

    cyclomatic, fan_in = _cyclomatic(core), _fan_in(core)
    paths = set(points)
    paths |= {p for p, c in cyclomatic.items() if c >= cfg["min_cyclomatic"]}
    paths |= {p for p, n in fan_in.items() if n >= cfg["min_fan_in"]}
    weights = cfg["weights"]
    rows = []
    for path in paths:
        if is_test_or_fixture(path):
            continue
        cyc, fan = cyclomatic.get(path, 0), fan_in.get(path, 0)
        risk = 100 * (weights["findings"] * min(1, points[path] / cfg["points_cap"])
                      + weights["complexity"] * min(1, cyc / cfg["cyclomatic_cap"])
                      + weights["fan_in"] * min(1, fan / cfg["fan_in_cap"]))
        why = [r for r, _ in sorted(reasons.get(path, {}).items(), key=lambda kv: (-kv[1], kv[0]))]
        if cyc >= cfg["min_cyclomatic"] and "high complexity" not in why:
            why.append(f"high complexity (cyclomatic {cyc:g})")
        if fan >= cfg["min_fan_in"]:
            why.append(f"high fan-in ({fan} files import it)")
        rows.append({"file": path[:1024], "risk_score": round(risk, 1), "reasons": [w[:200] for w in why[:10]]})
    rows.sort(key=lambda r: (-r["risk_score"], r["file"]))
    return rows[: (limit or cfg["limit"])]


# ---- the section entry point ----------------------------------------------
def compute_debt(ctx: AnalysisContext, results: Mapping[str, SectionResult]) -> SectionResult:
    """Compute the debt score from the finished analyzer sections."""
    cfg = DEBT_THRESHOLDS
    core = ctx.core_result
    n_files = _source_file_count(ctx)
    counted = counted_findings(results)
    points = {c: 0.0 for c in CATEGORIES}
    for _, category, pts in counted:
        points[category] += pts

    breakdown = {
        "architecture": score_architecture(points["architecture"], n_files, len(_cycles(core)), len(_violations(core))),
        "duplication": score_duplication(points["duplication"], n_files),
        "complexity": score_complexity(points["complexity"], n_files),
        "testing": score_testing(points["testing"], n_files),
        "dependencies": score_dependencies(points["dependencies"], n_files, dependency_deductions(ctx.repo_path)),
        "documentation": score_documentation(points["documentation"], n_files),
    }
    weights = cfg["category_weights"]
    score = round(sum(weights[c] * breakdown[c] for c in CATEGORIES) / sum(weights.values()), 1)

    incomplete = sorted(name for name, r in results.items()
                        if r.status in (SectionStatus.PARTIAL, SectionStatus.FAILED))
    return SectionResult(
        status=SectionStatus.PARTIAL if incomplete else SectionStatus.COMPLETE,
        findings=[],
        metrics={"score": score, "breakdown": breakdown, "top_files": top_risky_files(counted, core)},
        error=f"input section(s) incomplete: {', '.join(incomplete)}" if incomplete else None,
    )
