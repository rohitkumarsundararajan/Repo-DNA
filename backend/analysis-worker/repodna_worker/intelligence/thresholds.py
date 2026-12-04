"""Shared analyzer thresholds and file classification rules."""

from __future__ import annotations

import fnmatch
import re
from pathlib import PurePosixPath

ANALYZER_VERSION = "1.0.0"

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

# Filled by the owning analyzer workstreams.
DOC_THRESHOLDS: dict[str, int | float] = {}
TEST_THRESHOLDS: dict[str, int | float] = {}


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
