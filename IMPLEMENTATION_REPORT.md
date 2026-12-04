# Team update: scanner, section contract, and parser fixes

Implemented on branch `fix/section-contract-scanner-parser`.

- Section results now use the contract’s section names and payload shape, including `OK`, `reason`, schema-shaped summaries, normalized finding fields, and fingerprints. Internal `error` and `metrics` are not sent.
- Test-file findings receive low confidence. Critical findings are downgraded unless they are security findings with high confidence, keeping payloads valid against the section schema.
- Duplicate findings use their body hash for fingerprints. Rule metadata now loads from the shared contract; legacy Gitleaks IDs map to `SECURITY_HARDCODED_SECRET`.
- Split the Python and JavaScript/TypeScript insecure-configuration rules, narrowed debug matching, added the Python eval pattern, and excluded PyYAML’s safe loader.
- Updated scanner flags and separated stderr from JSON output; non-zero scanner exits now fail explicitly.
- Fixed parser parameter counts, single-parameter JS arrows, class attribute filtering/deduplication, and TypeScript base names. The four-level `else if` nesting behavior is covered by a regression test.

**Validation:** `python -m pytest -q` — 260 passed. Semgrep YAML parsed successfully with 10 unique rule IDs. Containerized scanner execution could not be verified because the Docker daemon was unavailable.
