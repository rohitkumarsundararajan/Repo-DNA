"""Run one security scanner in a disposable, isolated Docker container."""

from __future__ import annotations

import logging
import tarfile
import tempfile
from pathlib import Path
from typing import Any

import docker
import requests
from docker.errors import DockerException

from ..consumer import config

log = logging.getLogger("repodna.sandbox.scanner")

PARTIAL_MARKER = "[PARTIAL] scanner timed out"
_REPO_DIR = "/repo"
_RULES_DIR = "/rules"

_COMMANDS: dict[str, list[str]] = {
    "semgrep": [
        "semgrep",
        "--metrics=off",
        "--disable-version-check",
        "--config",
        f"{_RULES_DIR}/semgrep-rules",
        "--json",
        _REPO_DIR,
    ],
    "gitleaks": [
        "gitleaks",
        "detect",
        "--source",
        _REPO_DIR,
        "--no-git",
        "--config",
        f"{_RULES_DIR}/gitleaks.toml",
        "--report-format",
        "json",
        "--report-path",
        "/dev/stdout",
        "--redact",
        "--no-banner",
        "--exit-code",
        "0",
    ],
}


def run_scanner(repo_path: str | Path, tool: str, timeout: int | None = None) -> str:
    """Run one scanner and return capped output, or a PARTIAL marker on timeout."""

    command = _COMMANDS.get(tool)
    if command is None:
        raise ValueError(f"unsupported scanner tool: {tool}")

    repository = Path(repo_path).resolve()
    if not repository.is_dir():
        raise ValueError(f"repository path is not a directory: {repository}")

    client = docker.from_env()
    container: Any = None
    try:
        # The repository is copied in, not mounted: a path inside the worker container
        # means nothing to the Docker engine that starts the scanner.
        container = client.containers.create(
            config.SCANNER_IMAGE,
            command=command,
            working_dir=_REPO_DIR,
            network_mode="none",
            user="10001:10001",
            mem_limit=config.SCANNER_MEMORY,
            memswap_limit=config.SCANNER_MEMORY,
            nano_cpus=int(config.SCANNER_CPUS * 1_000_000_000),
            pids_limit=config.SCANNER_PIDS_LIMIT,
            cap_drop=["ALL"],
            security_opt=["no-new-privileges"],
            tmpfs={"/tmp": "rw,noexec,nosuid,size=64m"},
            labels={"repodna.role": "scanner", "repodna.tool": tool},
        )

        _copy_repository(container, repository)
        container.start()

        try:
            result = container.wait(
                timeout=timeout if timeout is not None else config.SCAN_TIMEOUT_SECONDS
            )
        except (TimeoutError, requests.exceptions.ReadTimeout, requests.exceptions.ConnectionError):
            _kill(container, tool)
            _log_stderr(container, tool)
            output = _logs(container, stdout=True, stderr=False)
            return _cap_output(f"{PARTIAL_MARKER}\n{output}")

        exit_code = result.get("StatusCode") if isinstance(result, dict) else None
        if exit_code != 0:
            _log_stderr(container, tool)
            raise RuntimeError(f"{tool} scanner exited with status {exit_code}")
        return _cap_output(_logs(container, stdout=True, stderr=False))
    finally:
        if container is not None:
            try:
                container.remove(force=True)
            except DockerException:
                log.warning("could not remove scanner container %s", getattr(container, "short_id", "<unknown>"))


def _copy_repository(container: Any, repository: Path) -> None:
    """Copy regular files into the container as root-owned, read-only entries.

    The scanner runs as another user, so it cannot change them. Git metadata and
    links are left out.
    """

    with tempfile.TemporaryFile(dir=config.WORK_DIR) as archive:
        with tarfile.open(fileobj=archive, mode="w", dereference=False) as tar:
            for entry in sorted(repository.iterdir()):
                tar.add(entry, arcname=entry.name, filter=_read_only_entry)
        archive.seek(0)
        if not container.put_archive(_REPO_DIR, archive):
            raise RuntimeError("could not copy the repository into the scanner container")


def _read_only_entry(info: tarfile.TarInfo) -> tarfile.TarInfo | None:
    if Path(info.name).name == ".git" or not (info.isfile() or info.isdir()):
        return None
    info.uid = info.gid = 0
    info.uname = info.gname = "root"
    info.mode = 0o555 if info.isdir() else 0o444
    return info


def _logs(container: Any, *, stdout: bool, stderr: bool) -> str:
    raw = container.logs(stdout=stdout, stderr=stderr)
    if isinstance(raw, bytes):
        return raw.decode("utf-8", errors="replace")
    return str(raw)


def _log_stderr(container: Any, tool: str) -> None:
    stderr = _logs(container, stdout=False, stderr=True).strip()
    if stderr:
        log.error("%s scanner stderr: %s", tool, stderr)


def _cap_output(output: str) -> str:
    limit = config.MAX_SCAN_OUTPUT_CHARS
    if len(output) <= limit:
        return output
    return output[:limit] + "\n[TRUNCATED]"


def _kill(container: Any, tool: str) -> None:
    try:
        container.kill()
    except DockerException:
        log.warning("could not kill timed-out %s scanner container", tool)
