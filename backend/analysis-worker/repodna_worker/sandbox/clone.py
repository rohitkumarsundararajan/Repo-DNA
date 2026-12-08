"""Clone a public repository inside the sandbox and hand the files to the worker."""

from __future__ import annotations

import hashlib
import logging
import re
import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Iterator
from urllib.parse import urlparse

from ..consumer import config
from .container import Sandbox, SandboxError, SandboxTimeoutError

log = logging.getLogger("repodna.sandbox")

REPO_DIR_IN_SANDBOX = "/work/repository"

# The URL is passed as an argument ($1), never spliced into the shell string, and
# "--" stops it from being read as a git option. .git is dropped before copying out.
_CLONE_SCRIPT = (
    "set -e; "
    f'git clone --depth {config.CLONE_DEPTH} --single-branch --no-tags -- "$1" {REPO_DIR_IN_SANDBOX}; '
    f"git -C {REPO_DIR_IN_SANDBOX} rev-parse HEAD; "
    f"rm -rf {REPO_DIR_IN_SANDBOX}/.git"
)

_CLONE_ENV = {
    "HOME": "/home/sandbox",
    "GIT_TERMINAL_PROMPT": "0",  # never wait for a password
    "GIT_ASKPASS": "/bin/true",
}

PUBLIC_ONLY_MESSAGE = "Only public https GitHub and GitLab repository URLs can be analyzed"


def validate_repo_url(url: str, allowed_hosts: frozenset[str] | None = None) -> str:
    """Return the URL if it is a plain public https URL on an allowed host."""
    allowed = allowed_hosts if allowed_hosts is not None else config.ALLOWED_GIT_HOSTS
    if not isinstance(url, str) or not url or url.startswith("-") or any(c.isspace() for c in url):
        raise ValueError(PUBLIC_ONLY_MESSAGE)
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if (
        parsed.scheme != "https"
        or host not in allowed
        or parsed.username
        or parsed.password
        or parsed.port not in (None, 443)
    ):
        raise ValueError(PUBLIC_ONLY_MESSAGE)
    return url


def _friendly_clone_error(error: SandboxError) -> str:
    if isinstance(error, SandboxTimeoutError):
        return (
            f"Cloning took longer than {config.SANDBOX_TIMEOUT_SECONDS} seconds; "
            "the repository may be too large"
        )
    text = str(error).lower()
    if any(
        marker in text
        for marker in (
            "terminal prompts disabled",
            "could not read username",
            "repository not found",
            "authentication failed",
            "not found",
        )
    ):
        return "Repository not found, or it is private. Only public repositories can be analyzed"
    if "could not resolve host" in text or "unable to access" in text:
        return "The repository host could not be reached; try again later"
    return str(error)


_LS_REMOTE_SCRIPT = 'set -e; git ls-remote -- "$1" HEAD'
_SHA_PATTERN = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


def get_commit_sha(repository_url: str, *, sandbox: Sandbox | None = None) -> str | None:
    """Newest commit of the default branch, asked with `git ls-remote` inside the sandbox.

    Never runs on the host and never raises for a missing answer: None means "unknown".
    """
    url = validate_repo_url(repository_url)
    sandbox = sandbox or Sandbox()
    with sandbox.run(["sh", "-c", _LS_REMOTE_SCRIPT, "sh", url], environment=_CLONE_ENV) as container:
        raw = container.logs(stdout=True, stderr=False)
    text = raw.decode("ascii", "replace") if isinstance(raw, bytes) else str(raw)
    first = text.split()[0] if text.split() else ""
    return first if _SHA_PATTERN.fullmatch(first) else None


def zip_sha256(path: str | Path) -> str:
    """SHA-256 of an uploaded ZIP, read in chunks."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_commit_sha(container) -> str | None:
    """The SHA printed by the clone script, or None if it cannot be read."""
    try:
        lines = container.logs(stdout=True, stderr=False).decode("ascii", "replace").split()
    except Exception:
        log.warning("could not read the cloned commit SHA")
        return None
    sha = lines[-1] if lines else ""
    return sha if re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", sha) else None


@contextmanager
def clone_repo(
    repository_url: str,
    *,
    docker_client=None,
    dockerfile=None,  # accepted for backward compatibility; the image is prebuilt now
    sandbox: Sandbox | None = None,
    on_commit: Callable[[str], None] | None = None,
) -> Iterator[Path]:
    """Yield a shallow single-branch checkout and remove it when the job ends."""
    url = validate_repo_url(repository_url)
    sandbox = sandbox or Sandbox(docker_client=docker_client)
    workspace = Path(tempfile.mkdtemp(prefix="repodna-clone-", dir=config.WORK_DIR))
    try:
        try:
            with sandbox.run(
                ["sh", "-c", _CLONE_SCRIPT, "sh", url], environment=_CLONE_ENV
            ) as container:
                sandbox.copy_out(container, REPO_DIR_IN_SANDBOX, workspace / "repository")
                sha = _read_commit_sha(container)
                if sha and on_commit:
                    on_commit(sha)
        except SandboxError as error:
            raise SandboxError(_friendly_clone_error(error)) from error
        yield workspace / "repository"
    finally:
        shutil.rmtree(workspace, ignore_errors=True)


clone_repository = clone_repo
