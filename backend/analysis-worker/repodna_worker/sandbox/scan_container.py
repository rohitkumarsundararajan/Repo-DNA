"""Run one security scanner in a disposable, isolated Docker container."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import docker
import requests
from docker.errors import DockerException

from ..consumer import config

log = logging.getLogger("repodna.sandbox.scanner")

PARTIAL_MARKER = "[PARTIAL] scanner timed out"
_REPO_MOUNT = "/repo"
_RULES_MOUNT = "/rules"

_COMMANDS: dict[str, list[str]] = {
    "semgrep": [
        "semgrep",
        "--metrics=off",
        "--disable-version-check",
        "--config",
        f"{_RULES_MOUNT}/semgrep-rules",
        "--json",
        _REPO_MOUNT,
    ],
    "gitleaks": [
        "gitleaks",
        "detect",
        "--source",
        _REPO_MOUNT,
        "--no-git",
        "--config",
        f"{_RULES_MOUNT}/gitleaks.toml",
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
        container = client.containers.run(
            config.SCANNER_IMAGE,
            command=command,
            detach=True,
            working_dir=_REPO_MOUNT,
            network_mode="none",
            user="10001:10001",
            volumes={
                str(repository): {"bind": _REPO_MOUNT, "mode": "ro"},
            },
            mem_limit=config.SCANNER_MEMORY,
            memswap_limit=config.SCANNER_MEMORY,
            nano_cpus=int(config.SCANNER_CPUS * 1_000_000_000),
            pids_limit=config.SCANNER_PIDS_LIMIT,
            cap_drop=["ALL"],
            security_opt=["no-new-privileges"],
            tmpfs={"/tmp": "rw,noexec,nosuid,size=64m"},
            labels={"repodna.role": "scanner", "repodna.tool": tool},
        )

        try:
            result = container.wait(
                timeout=timeout if timeout is not None else config.SCAN_TIMEOUT_SECONDS
            )
        except (TimeoutError, requests.exceptions.ReadTimeout):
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
