"""Parsed-file data model (ParsedFile v2).

v2 is ADDITIVE over Phase 1: every Phase 1 field keeps its name, type and
meaning. All new fields have empty defaults, and from_dict() reads them with
.get(), so v1 fixtures/JSON still load unchanged.

Duplicate rules (Phase 2 analyzers, not computed here):
  EXACT = same non-empty `body_hash_exact`
  NEAR  = same non-empty `body_hash` but different `body_hash_exact`
Empty-string hashes mean "not computed" (e.g. v1 data) and MUST be skipped by
analyzers, otherwise every v1 function would collide as EXACT.
"""

from __future__ import annotations

from dataclasses import dataclass, field

SCHEMA_VERSION = 2


@dataclass
class ImportInfo:
    module: str
    names: list[str] = field(default_factory=list)
    is_relative: bool = False
    level: int = 0

    def to_dict(self) -> dict:
        return {
            "module": self.module,
            "names": list(self.names),
            "is_relative": self.is_relative,
            "level": self.level,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "ImportInfo":
        return cls(
            module=data["module"],
            names=list(data.get("names", [])),
            is_relative=data.get("is_relative", False),
            level=data.get("level", 0),
        )


@dataclass
class FunctionInfo:
    # --- Phase 1 (unchanged) ---
    name: str
    start_line: int
    end_line: int
    loc: int
    # --- Phase 2 (new, all defaulted) ---
    params: list[str] = field(default_factory=list)
    param_count: int = 0
    comment_lines: int = 0
    body_hash: str = ""  # hash of NORMALISED tokens (names/literals abstracted)
    body_hash_exact: str = ""  # hash of raw body text with whitespace removed
    body_token_count: int = 0
    max_typecheck_chain: int = 0  # longest if/elif chain of type checks
    max_nesting: int = 0  # reuse the Phase 1 nesting value when available

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "loc": self.loc,
            "params": list(self.params),
            "param_count": self.param_count,
            "comment_lines": self.comment_lines,
            "body_hash": self.body_hash,
            "body_hash_exact": self.body_hash_exact,
            "body_token_count": self.body_token_count,
            "max_typecheck_chain": self.max_typecheck_chain,
            "max_nesting": self.max_nesting,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "FunctionInfo":
        params = list(data.get("params", []))
        return cls(
            name=data["name"],
            start_line=data["start_line"],
            end_line=data["end_line"],
            loc=data["loc"],
            params=params,
            param_count=data.get("param_count", len(params)),
            comment_lines=data.get("comment_lines", 0),
            body_hash=data.get("body_hash", ""),
            body_hash_exact=data.get("body_hash_exact", ""),
            body_token_count=data.get("body_token_count", 0),
            max_typecheck_chain=data.get("max_typecheck_chain", 0),
            max_nesting=data.get("max_nesting", 0),
        )


@dataclass
class ClassInfo:
    """Phase 1 class record (unchanged). Richer data lives in ClassDetail."""

    name: str
    start_line: int
    end_line: int
    loc: int

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "loc": self.loc,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "ClassInfo":
        return cls(
            name=data["name"],
            start_line=data["start_line"],
            end_line=data["end_line"],
            loc=data["loc"],
        )


@dataclass
class ClassDetail:
    """Phase 2 class record (new list `class_details[]`; `classes[]` unchanged)."""

    name: str
    start_line: int
    end_line: int
    bases: list[str] = field(default_factory=list)
    methods: list[str] = field(default_factory=list)
    attributes: list[str] = field(default_factory=list)
    ctor_calls: list[str] = field(default_factory=list)  # calls made inside the constructor

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "bases": list(self.bases),
            "methods": list(self.methods),
            "attributes": list(self.attributes),
            "ctor_calls": list(self.ctor_calls),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "ClassDetail":
        return cls(
            name=data["name"],
            start_line=data["start_line"],
            end_line=data["end_line"],
            bases=list(data.get("bases", [])),
            methods=list(data.get("methods", [])),
            attributes=list(data.get("attributes", [])),
            ctor_calls=list(data.get("ctor_calls", [])),
        )


@dataclass
class CallInfo:
    name: str
    start_line: int
    caller: str | None = None
    receiver: str | None = None  # Phase 2: "obj" in obj.method(); None for bare calls

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "start_line": self.start_line,
            "caller": self.caller,
            "receiver": self.receiver,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "CallInfo":
        return cls(
            name=data["name"],
            start_line=data["start_line"],
            caller=data.get("caller"),
            receiver=data.get("receiver"),
        )


@dataclass
class ParsedFile:
    path: str
    language: str
    loc: int
    imports: list[ImportInfo] = field(default_factory=list)
    functions: list[FunctionInfo] = field(default_factory=list)
    classes: list[ClassInfo] = field(default_factory=list)
    calls: list[CallInfo] = field(default_factory=list)
    # Phase 2 (new)
    comment_lines: int = 0
    class_details: list[ClassDetail] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "language": self.language,
            "loc": self.loc,
            "imports": [i.to_dict() for i in self.imports],
            "functions": [f.to_dict() for f in self.functions],
            "classes": [c.to_dict() for c in self.classes],
            "calls": [c.to_dict() for c in self.calls],
            "comment_lines": self.comment_lines,
            "class_details": [c.to_dict() for c in self.class_details],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "ParsedFile":
        return cls(
            path=data["path"],
            language=data["language"],
            loc=data["loc"],
            imports=[ImportInfo.from_dict(i) for i in data.get("imports", [])],
            functions=[FunctionInfo.from_dict(f) for f in data.get("functions", [])],
            classes=[ClassInfo.from_dict(c) for c in data.get("classes", [])],
            calls=[CallInfo.from_dict(c) for c in data.get("calls", [])],
            comment_lines=data.get("comment_lines", 0),
            class_details=[ClassDetail.from_dict(c) for c in data.get("class_details", [])],
        )