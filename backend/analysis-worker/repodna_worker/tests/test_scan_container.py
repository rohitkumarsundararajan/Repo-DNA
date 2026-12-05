import io
import tarfile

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
        self.started = False
        self.archive = None

    def put_archive(self, path, data):
        self.archive = (path, data.read())
        return True

    def start(self):
        self.started = True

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

    def create(self, _image, **kwargs):
        self.kwargs = kwargs
        return self.container


def test_scanner_copies_repo_read_only_and_disables_network(tmp_path, monkeypatch):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("x = 1\n")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_text("secret")
    container = _Container()
    client = _Client(container)
    monkeypatch.setattr(scan_container.docker, "from_env", lambda: client)

    output = scan_container.run_scanner(tmp_path, "semgrep")

    assert output == '{"findings":[]}'
    assert client.kwargs["network_mode"] == "none"
    assert client.kwargs["user"] == "10001:10001"
    assert "volumes" not in client.kwargs
    path, data = container.archive
    assert path == "/repo"
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        entries = {item.name: item for item in tar.getmembers()}
    assert sorted(entries) == ["src", "src/app.py"]
    assert entries["src/app.py"].mode == 0o444
    assert entries["src/app.py"].uid == 0
    assert container.started is True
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
