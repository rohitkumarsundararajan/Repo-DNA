import pytest

from repodna_worker.sandbox import scan_container


class _Container:
    short_id = "scan123"

    def __init__(self, logs=b'{"findings":[]}', timeout=False, exit_code=0):
        self._logs = logs
        self.timeout = timeout
        self.exit_code = exit_code
        self.killed = False
        self.removed = False

    def wait(self, timeout=None):
        if self.timeout:
            raise TimeoutError
        return {"StatusCode": self.exit_code}

    def logs(self, stdout=True, stderr=True):
        if stdout:
            return self._logs
        if stderr:
            return b"scanner diagnostic"
        return b""

    def kill(self):
        self.killed = True

    def remove(self, force=False):
        self.removed = force


class _Client:
    def __init__(self, container):
        self.container = container
        self.kwargs = None
        self.containers = self

    def run(self, _image, **kwargs):
        self.kwargs = kwargs
        return self.container


def test_scanner_mounts_repo_read_only_and_disables_network(tmp_path, monkeypatch):
    container = _Container()
    client = _Client(container)
    monkeypatch.setattr(scan_container.docker, "from_env", lambda: client)

    output = scan_container.run_scanner(tmp_path, "semgrep")

    assert output == '{"findings":[]}'
    assert client.kwargs["network_mode"] == "none"
    assert client.kwargs["user"] == "10001:10001"
    assert client.kwargs["volumes"] == {
        str(tmp_path.resolve()): {"bind": "/repo", "mode": "ro"}
    }
    assert client.kwargs["command"][0] == "semgrep"
    assert "--metrics=off" in client.kwargs["command"]
    assert "--disable-version-check" in client.kwargs["command"]
    assert container.removed is True


def test_gitleaks_options_and_nonzero_exit_are_reported(tmp_path, monkeypatch):
    container = _Container(exit_code=2)
    client = _Client(container)
    monkeypatch.setattr(scan_container.docker, "from_env", lambda: client)

    with pytest.raises(RuntimeError, match="exited with status 2"):
        scan_container.run_scanner(tmp_path, "gitleaks")

    command = client.kwargs["command"]
    for option in ("--no-git", "--report-path", "/dev/stdout", "--redact"):
        assert option in command
    assert container.removed is True


def test_scanner_timeout_returns_partial_and_removes_container(tmp_path, monkeypatch):
    container = _Container(logs=b"partial output", timeout=True)
    client = _Client(container)
    monkeypatch.setattr(scan_container.docker, "from_env", lambda: client)

    output = scan_container.run_scanner(tmp_path, "gitleaks", timeout=1)

    assert output.startswith("[PARTIAL] scanner timed out")
    assert "partial output" in output
    assert container.killed is True
    assert container.removed is True


def test_scanner_rejects_unknown_tool_and_non_directory(tmp_path):
    with pytest.raises(ValueError, match="unsupported scanner"):
        scan_container.run_scanner(tmp_path, "other")
    with pytest.raises(ValueError, match="not a directory"):
        scan_container.run_scanner(tmp_path / "missing", "gitleaks")
