import pytest

from repodna_worker.sandbox import scan_container


class _Container:
    short_id = "scan123"

    def __init__(self, logs=b'{"findings":[]}', timeout=False):
        self._logs = logs
        self.timeout = timeout
        self.killed = False
        self.removed = False

    def wait(self, timeout=None):
        if self.timeout:
            raise TimeoutError
        return {"StatusCode": 0}

    def logs(self, **_kwargs):
        return self._logs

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
