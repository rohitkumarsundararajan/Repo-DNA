# Image for the disposable scanner containers (Semgrep and Gitleaks).
# Build context is infra/. The worker copies the repository into /repo and runs the
# container with no network; all run limits are set in sandbox/scan_container.py.
FROM python:3.12-slim AS gitleaks

ARG GITLEAKS_VERSION=8.30.1
# Set by BuildKit for the machine being built.
ARG TARGETARCH

RUN python - <<'PY'
import hashlib, os, tarfile, urllib.request
version = os.environ["GITLEAKS_VERSION"]
arch, expected = {
    "amd64": ("x64", "551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb"),
    "arm64": ("arm64", "e4a487ee7ccd7d3a7f7ec08657610aa3606637dab924210b3aee62570fb4b080"),
}[os.environ.get("TARGETARCH") or "amd64"]
url = f"https://github.com/gitleaks/gitleaks/releases/download/v{version}/gitleaks_{version}_linux_{arch}.tar.gz"
urllib.request.urlretrieve(url, "/tmp/gitleaks.tar.gz")
with open("/tmp/gitleaks.tar.gz", "rb") as handle:
    actual = hashlib.sha256(handle.read()).hexdigest()
if actual != expected:
    raise SystemExit(f"gitleaks checksum mismatch: {actual}")
with tarfile.open("/tmp/gitleaks.tar.gz") as tar:
    tar.extract("gitleaks", "/out", filter="data")
PY

FROM python:3.12-slim

RUN pip install --no-cache-dir semgrep==1.188.0

COPY --from=gitleaks /out/gitleaks /usr/local/bin/gitleaks
COPY semgrep-rules /rules/semgrep-rules
COPY gitleaks.toml /rules/gitleaks.toml

# /repo stays owned by root, so the scanner user can read the code but not change it.
RUN useradd --create-home --uid 10001 scanner \
    && mkdir -p /repo \
    && chmod -R a+rX /rules

USER scanner
# /tmp is the only writable place (tmpfs) when the worker runs a scan.
ENV HOME=/tmp \
    PYTHONDONTWRITEBYTECODE=1
WORKDIR /repo
