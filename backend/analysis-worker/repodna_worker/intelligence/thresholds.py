"""Shared analyzer thresholds and file classification rules."""

from __future__ import annotations

import fnmatch
import re
from pathlib import PurePosixPath

ANALYZER_VERSION = "1.1.0"

# Smells, SOLID, duplicate, and orphan analyzers skip these files.
SKIP_PATTERNS = (
    "test/",
    "tests/",
    "__tests__/",
    "*.test.*",
    "*.spec.*",
    "test_*.py",
    "*_test.py",
    "fixtures/",
    "mocks/",
    "__mocks__/",
    "examples/",
    "docs/",
)

# Only these patterns identify a file as a test for test mapping.
TEST_FILE_PATTERNS = (
    "test/",
    "tests/",
    "__tests__/",
    "*.test.*",
    "*.spec.*",
    "test_*.py",
    "*_test.py",
)

# Documentation check numbers.
DOC_THRESHOLDS: dict[str, int | float] = {
    # Under 300 characters a README cannot explain both purpose and setup.
    "min_readme_chars": 300,
    # Fewer than 5% comment lines means intent is rarely explained.
    "min_comment_density": 0.05,
    # Bigger text files are skipped, so a hostile repo cannot exhaust memory.
    "max_text_file_bytes": 512_000,
    # Enough for any real docs/ folder.
    "max_doc_files": 200,
}

# Test mapping numbers (an estimate, never coverage).
TEST_THRESHOLDS: dict[str, int | float] = {
    # Findings for untested critical files; more than this is noise.
    "max_critical_findings": 50,
    # Matches the summary limit in section.schema.json.
    "max_untested_listed": 100,
    # Stops the walk on very large repositories.
    "max_walked_files": 20_000,
}

# Smell, SOLID and critical-file numbers (Venky). Every number says why it was chosen.
# Tune after the real-repo validation (task 10).
SMELL_THRESHOLDS = {
    "long_method": {
        # 60 lines is more than one screen of logic; a common "split this function" limit.
        "loc": 60,
        # A shorter function is also flagged when it is complex: 30+ lines AND cyclomatic >= 10.
        "loc_with_complexity": 30,
        "complexity_with_loc": 10,
    },
    "god_class": {
        # 20+ methods means the class does several jobs; flagged when EITHER limit is hit.
        "methods": 20,
        # 12+ attributes means it holds too much state.
        "attributes": 12,
    },
    "long_param_list": {
        # 6+ parameters (self/cls not counted) is hard to call correctly; 5 is the usual lint limit.
        "params": 6,
    },
    "deep_nesting": {
        # 5 levels of nesting is hard to follow; 4 was too noisy on normal code.
        "max_nesting": 5,
    },
    "high_complexity": {
        # Cyclomatic 15+ is high risk.
        "cyclomatic": 15,
        # Cognitive 15 is the widely used default limit for readability.
        "cognitive": 15,
    },
    "god_module": {
        # 800+ lines in one file is too much to hold in your head.
        "loc": 800,
        # 40+ functions in one file means it mixes unrelated work.
        "functions": 40,
    },
    "duplicates": {
        # Ignore tiny functions: at least 40 body tokens ...
        "min_tokens": 40,
        # ... and at least 6 lines, or every getter would look like a duplicate.
        "min_loc": 6,
    },
    "feature_envy": {
        # 5+ calls on another object's methods, and more than on its own, means envy.
        "min_foreign_calls": 5,
    },
}

SOLID_THRESHOLDS = {
    "srp": {
        # A God class that also touches 2+ layers (for example controller and data access).
        "min_layers_mixed": 2,
    },
    "dip": {
        # One class built inside the constructor is already a hard-wired dependency.
        "min_ctor_calls": 1,
    },
    "ocp": {
        # An if/elif type-check chain of 4+ branches means new types need edits here.
        "min_typecheck_chain": 4,
    },
}

PATTERN_THRESHOLDS = {
    # A repository or DAO needs a matching class name AND at least 2 data-access methods
    # (find/get/save/...); a single method is just a helper, not a pattern.
    "min_crud_methods": 2,
}

# Technical debt score (task 7). Every number says why it was chosen; tune after the real-repo validation.
DEBT_THRESHOLDS = {
    # Penalty points per finding severity; confidence then scales them (low confidence counts for nothing).
    "severity_points": {"info": 0, "low": 1, "medium": 3, "high": 6, "critical": 10},
    "confidence_weight": {"high": 1.0, "medium": 0.5, "low": 0.0},
    # A category reaches 0 at this many penalty points per source file ...
    "zero_at_points_per_file": 2.0,
    # ... and repos with fewer files than this are treated as this size, so tiny repos do not collapse.
    "min_files": 10,
    # Share of the overall score per category (adds up to 100).
    "category_weights": {
        "architecture": 25, "complexity": 20, "duplication": 15,
        "testing": 15, "dependencies": 15, "documentation": 10,
    },
    # Phase 1 structure problems count as penalty points in the architecture category.
    "cycle_points": 6,
    "violation_points": 3,
    "dependencies": {
        # No lockfile for an ecosystem that has a manifest (at most 2 ecosystems count).
        "missing_lockfile": 10,
        "max_missing_lockfile": 20,
        # Deduction when every dependency is unpinned (scaled by the unpinned share).
        "unpinned_max": 20,
        # 1 point per 10 direct dependencies above 50, up to 10.
        "count_free": 50,
        "count_per_point": 10,
        "count_max": 10,
    },
    "top_files": {
        "limit": 10,
        # A file's findings reach full weight at 12 points (about four medium findings),
        # its cyclomatic complexity at 30 and its fan-in at 10.
        "points_cap": 12,
        "cyclomatic_cap": 30,
        "fan_in_cap": 10,
        "weights": {"findings": 0.5, "complexity": 0.3, "fan_in": 0.2},
        # A file with no findings is still listed from these levels.
        "min_cyclomatic": 15,
        "min_fan_in": 5,
    },
}

CRITICAL_FILE_RULES = {
    # Imported by 5+ files: a change here ripples widely.
    "min_fan_in": 5,
    # Any function with cyclomatic 15+ makes the file a complexity hotspot.
    "hotspot_cyclomatic": 15,
    # Layers that always count as critical. Must match the Phase 1 layer classifier names.
    "critical_layers": ["service", "controller"],
}

# Files that nothing imports on purpose; the orphan check never reports them.
# Files named in package.json "main" or "bin" are added in code, not listed here.
ENTRY_POINT_PATTERNS: tuple[str, ...] = (
    "main.py", "__main__.py", "app.py", "manage.py", "wsgi.py", "asgi.py", "setup.py",
    "__init__.py",
    "index.js", "index.ts", "main.js", "main.ts", "server.js", "server.ts", "app.js", "app.ts",
    "*.config.js", "*.config.ts",
    "cli.py", "bin/*", "scripts/*",
)


def _normalized(path: str) -> str:
    return PurePosixPath(str(path).replace("\\", "/")).as_posix().lstrip("./")


def _matches(path: str, patterns: tuple[str, ...]) -> bool:
    normalized = _normalized(path)
    parts = normalized.split("/")
    name = parts[-1]
    for pattern in patterns:
        pattern = pattern.replace("\\", "/")
        if pattern.endswith("/"):
            directory = pattern[:-1]
            if directory in parts[:-1]:
                return True
        elif fnmatch.fnmatchcase(name, pattern) or fnmatch.fnmatchcase(normalized, pattern):
            return True
    return False


def is_test_or_fixture(path: str) -> bool:
    """Return whether analyzers that skip test-like code should ignore *path*."""

    return _matches(path, SKIP_PATTERNS)


def is_test_file(path: str) -> bool:
    """Return whether *path* is a test file for test mapping."""

    return _matches(path, TEST_FILE_PATTERNS)


def is_entry_point(path: str) -> bool:
    """Return whether *path* is an intentional entry point (never reported as an orphan)."""

    return _matches(path, ENTRY_POINT_PATTERNS)
