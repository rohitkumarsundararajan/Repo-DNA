"""Documentation checks.

check_docs(ctx) looks at the README, setup instructions, API documentation,
comment density and obvious README-versus-configuration contradictions.
Files are only read as text, never executed, and symlinks are ignored.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from ...architecture.layers import classify_layer
from ...detect.language import skip_noise
from ..catalog import get_rule
from ..fingerprint import assign_occurrences
from ..models import AnalysisContext, Finding, SectionResult, SectionStatus
from ..thresholds import DOC_THRESHOLDS, is_test_or_fixture

COMMENT_LANGUAGES = frozenset({"python", "javascript", "typescript", "tsx"})

# rule_id -> (severity, confidence), as in contract/rules_catalog.json.
RULES: dict[str, tuple[str, str]] = {
    "DOC_README_MISSING": ("medium", "high"),
    "DOC_README_TOO_SHORT": ("low", "high"),
    "DOC_NO_SETUP_INSTRUCTIONS": ("low", "medium"),
    "DOC_NO_API_DOCS": ("low", "medium"),
    "DOC_LOW_COMMENT_DENSITY": ("low", "medium"),
    "DOC_README_CONFIG_MISMATCH": ("low", "medium"),
}

README_NAMES = ("readme.md", "readme.rst", "readme.txt", "readme")
DOC_SUFFIXES = (".md", ".mdx", ".rst", ".txt")

_SETUP_HEADING = re.compile(
    r"^\s*(?:#{1,6}\s*)?.{0,40}\b(install\w*|setup|set up|getting started|quick ?start|"
    r"how to run|running)\b",
    re.IGNORECASE | re.MULTILINE,
)
_SETUP_COMMAND = re.compile(
    r"\b(pip3? install|npm (install|ci|run|start)|yarn (install|add|start|dev)|pnpm (install|i|dev)|"
    r"docker[ -]compose up|docker (build|run)|poetry install|mvnw? |gradlew? |make (install|run|build))",
    re.IGNORECASE,
)
_ROUTE_TEXT = re.compile(r"\b(GET|POST|PUT|PATCH|DELETE)\s+`?/[\w{}:/.\-]*")
_API_HEADING = re.compile(r"^\s*#{1,6}\s*.{0,30}\b(api|endpoints?|routes)\b", re.IGNORECASE | re.MULTILINE)
_OPENAPI_FILE = re.compile(r"^(openapi|swagger)[\w.\-]*\.(ya?ml|json)$", re.IGNORECASE)

WEB_FRAMEWORKS = frozenset({
    "flask", "django", "fastapi", "express", "nestjs", "koa", "hapi", "fastify",
    "spring", "spring boot",
})
# Frameworks that publish an OpenAPI page by themselves.
SELF_DOCUMENTING = frozenset({"fastapi"})

# The fixed keyword dictionary for the README-versus-configuration check:
# name -> (pattern in the README, pattern in configuration files).
DATABASES: dict[str, tuple[str, str]] = {
    "postgresql": (r"\bpostgres(ql)?\b", r"postgres|psycopg|asyncpg|\"pg\"\s*:"),
    "mysql": (r"\bmysql\b", r"mysql"),
    "mongodb": (r"\bmongo(db)?\b", r"mongo"),
}
PACKAGE_MANAGERS: dict[str, tuple[str, str]] = {
    "npm": (r"\bnpm (install|ci)\b", "package-lock.json"),
    "yarn": (r"\byarn( install)?\s*$", "yarn.lock"),
    "pnpm": (r"\bpnpm (install|i)\b", "pnpm-lock.yaml"),
}
CONFIG_NAMES = (
    "docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml",
    "requirements.txt", "pyproject.toml", "package.json", "pom.xml", "build.gradle",
    ".env.example",
)
CONFIG_DIRS = ("", "infra", "docker", "backend", "server", "api")


def _read(root: Path, path: Path) -> str | None:
    """Text of a regular file inside the repository, or None."""
    try:
        if path.is_symlink() or not path.is_file():
            return None
        if not path.resolve().is_relative_to(root):
            return None
        if path.stat().st_size > DOC_THRESHOLDS["max_text_file_bytes"]:
            return None
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _entries(directory: Path) -> list[Path]:
    try:
        return sorted(directory.iterdir())
    except OSError:
        return []


def find_readme(root: Path) -> tuple[str, str] | None:
    """(name, text) of the root README, preferring Markdown."""
    by_name = {p.name.lower(): p for p in _entries(root)}
    for name in README_NAMES:
        if name in by_name:
            text = _read(root, by_name[name])
            if text is not None:
                return by_name[name].name, text
    return None


def read_doc_folder(root: Path) -> tuple[list[str], str]:
    """File names and joined text of docs/ (or doc/)."""
    names: list[str] = []
    texts: list[str] = []
    for folder in ("docs", "doc"):
        top = root / folder
        if top.is_symlink() or not top.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(top):
            dirnames[:] = sorted(d for d in dirnames if not skip_noise(f"{d}/x"))
            for filename in sorted(filenames):
                if len(names) >= DOC_THRESHOLDS["max_doc_files"]:
                    return names, "\n".join(texts)
                names.append(filename)
                if filename.lower().endswith(DOC_SUFFIXES):
                    texts.append(_read(root, Path(dirpath) / filename) or "")
    return names, "\n".join(texts)


def has_setup_instructions(text: str) -> bool:
    return bool(_SETUP_HEADING.search(text) or _SETUP_COMMAND.search(text))


def comment_density(ctx: AnalysisContext) -> float | None:
    """Comment lines / lines for Python and JS/TS source files, else None."""
    files = [
        f for f in ctx.parsed_files
        if f.language.lower() in COMMENT_LANGUAGES and not is_test_or_fixture(f.path)
    ]
    total = sum(f.loc for f in files)
    if total <= 0:
        return None
    return round(min(1.0, sum(f.comment_lines for f in files) / total), 3)


def _framework_names(ctx: AnalysisContext) -> set[str]:
    return {str(item.get("name", "")).lower() for item in ctx.core_result.get("frameworks", [])}


def _has_api(ctx: AnalysisContext) -> bool:
    if _framework_names(ctx) & WEB_FRAMEWORKS:
        return True
    return any(
        classify_layer(f.path) == "controller" and not is_test_or_fixture(f.path)
        for f in ctx.parsed_files
    )


def _has_openapi_file(root: Path, doc_names: list[str]) -> bool:
    names = list(doc_names)
    for folder in ("", "api", "contract", "spec"):
        names += [p.name for p in _entries(root / folder)]
    return any(_OPENAPI_FILE.match(name) for name in names)


def _config_files(root: Path) -> dict[str, str]:
    found: dict[str, str] = {}
    for folder in CONFIG_DIRS:
        for name in CONFIG_NAMES:
            text = _read(root, root / folder / name)
            if text is not None:
                found[f"{folder}/{name}" if folder else name] = text
    return found


def find_readme_config_mismatches(root: Path, readme: str) -> list[dict[str, str]]:
    """Contradictions only: README names one thing and configuration names another."""
    configs = _config_files(root)
    mismatches: list[dict[str, str]] = []

    said = [n for n, (doc, _) in DATABASES.items() if re.search(doc, readme, re.IGNORECASE)]
    used: dict[str, str] = {}
    for path, text in configs.items():
        for name, (_, conf) in DATABASES.items():
            if name not in used and re.search(conf, text, re.IGNORECASE):
                used[name] = path
    if used:
        for name in said:
            if name not in used:
                other = next(iter(used))
                mismatches.append(
                    {"readme_says": name, "config_says": other, "config_file": used[other]}
                )

    locks = {m: lock for m, (_, lock) in PACKAGE_MANAGERS.items() if (root / lock).is_file()}
    if locks:
        for name, (doc, _) in PACKAGE_MANAGERS.items():
            if name not in locks and re.search(doc, readme, re.IGNORECASE | re.MULTILINE):
                other = next(iter(locks))
                mismatches.append(
                    {"readme_says": name, "config_says": other, "config_file": locks[other]}
                )
    return mismatches


def _finding(rule_id: str, file: str = "", evidence: dict | None = None) -> Finding:
    severity, confidence = RULES[rule_id]
    return Finding(
        rule_id=rule_id,
        file=file,
        symbol="",
        message=get_rule(rule_id).title,
        severity=severity,
        category="doc",
        confidence=confidence,
        evidence=evidence or {},
    )


def _check(check_id: str, label: str, status: str, detail: str) -> dict[str, str]:
    return {"id": check_id, "label": label, "status": status, "detail": detail[:300]}


def check_docs(ctx: AnalysisContext) -> SectionResult:
    root = ctx.repo_path
    findings: list[Finding] = []
    checks: list[dict[str, str]] = []
    readme = find_readme(root)
    doc_names, doc_text = read_doc_folder(root)
    name, text = readme if readme else ("", "")
    all_text = f"{text}\n{doc_text}"

    # README present and long enough
    if readme is None:
        findings.append(_finding("DOC_README_MISSING"))
        checks.append(_check("readme_present", "README present", "fail", "No README at the repository root"))
    elif len(text.strip()) < DOC_THRESHOLDS["min_readme_chars"]:
        findings.append(_finding("DOC_README_TOO_SHORT", name, {
            "characters": len(text.strip()), "threshold": DOC_THRESHOLDS["min_readme_chars"],
        }))
        checks.append(_check("readme_present", "README present", "fail", f"{name} is very short"))
    else:
        checks.append(_check("readme_present", "README present", "pass", f"{name} found"))

    # Setup instructions (README or docs/)
    if has_setup_instructions(all_text):
        checks.append(_check("setup_instructions", "Setup instructions", "pass", "Install or run steps found"))
    else:
        findings.append(_finding("DOC_NO_SETUP_INSTRUCTIONS", name))
        checks.append(_check("setup_instructions", "Setup instructions", "fail", "No install or run steps found"))

    # API documentation, only for repositories that expose an API
    if _has_openapi_file(root, doc_names):
        checks.append(_check("api_docs", "API documentation", "pass", "OpenAPI or Swagger file found"))
    elif not _has_api(ctx):
        checks.append(_check("api_docs", "API documentation", "na", "No web API detected"))
    elif _framework_names(ctx) & SELF_DOCUMENTING:
        checks.append(_check("api_docs", "API documentation", "pass", "The framework generates API docs"))
    elif _ROUTE_TEXT.search(all_text) or _API_HEADING.search(all_text):
        checks.append(_check("api_docs", "API documentation", "pass", "Routes are described in the docs"))
    else:
        findings.append(_finding("DOC_NO_API_DOCS"))
        checks.append(_check("api_docs", "API documentation", "fail", "No OpenAPI file and no documented routes"))

    # Comment density
    density = comment_density(ctx)
    if density is None:
        checks.append(_check("comment_density", "Comment density", "na", "Measured for Python and JS/TS only"))
    else:
        low = density < DOC_THRESHOLDS["min_comment_density"]
        if low:
            findings.append(_finding("DOC_LOW_COMMENT_DENSITY", evidence={
                "comment_density": density, "threshold": DOC_THRESHOLDS["min_comment_density"],
            }))
        checks.append(_check(
            "comment_density", "Comment density", "fail" if low else "pass",
            f"{density * 100:.1f}% of lines are comments",
        ))

    # README versus configuration
    if readme is None:
        checks.append(_check("readme_config_match", "README matches configuration", "na", "No README"))
    else:
        mismatches = find_readme_config_mismatches(root, text)
        findings += [_finding("DOC_README_CONFIG_MISMATCH", name, item) for item in mismatches]
        if mismatches:
            first = mismatches[0]
            detail = f"README mentions {first['readme_says']}, {first['config_file']} uses {first['config_says']}"
            checks.append(_check("readme_config_match", "README matches configuration", "fail", detail))
        else:
            checks.append(_check("readme_config_match", "README matches configuration", "pass", "No contradiction found"))

    return SectionResult(
        status=SectionStatus.COMPLETE,
        findings=assign_occurrences(findings),
        metrics={"comment_density": density, "checks": checks},
    )
