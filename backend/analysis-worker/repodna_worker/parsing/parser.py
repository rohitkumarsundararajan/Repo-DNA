"""Tree-sitter parser: source files -> ParsedFile.

Supports Python, JavaScript (incl. JSX) and TypeScript (incl. TSX). Other
languages come in later phases. Files are only read and parsed, never executed.
"""

from __future__ import annotations

import logging
import hashlib
import os
import re
from bisect import bisect_left
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import tree_sitter_javascript
import tree_sitter_python
import tree_sitter_typescript
from tree_sitter import Language, Node, Parser, Query, QueryCursor

from ..consumer import config
from .models import (
    CallInfo,
    ClassDetail,
    ClassInfo,
    FunctionInfo,
    ImportInfo,
    ParsedFile,
)

logger = logging.getLogger(__name__)

MAX_FILE_BYTES = config.MAX_FILE_SIZE_MB * 1024 * 1024
BINARY_SNIFF_BYTES = 8192
_MAX_DOTTED_CALLEE_BYTES = 200

# extension -> grammar key
EXTENSION_GRAMMARS = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".mts": "typescript",
    ".cts": "typescript",
    ".tsx": "tsx",
}

_PY_QUERY = """
(import_statement) @import
(import_from_statement) @import_from
(function_definition) @function
(class_definition) @class
(call) @call
(comment) @comment
"""

_JS_COMMON_QUERY = """
(import_statement) @import
(export_statement source: (string)) @reexport
(function_declaration) @function
(generator_function_declaration) @function
(method_definition) @function
(variable_declarator
  name: (identifier)
  value: [(arrow_function) (function_expression)]) @varfunc
(class_declaration) @class
(call_expression) @call
(new_expression) @new
(comment) @comment
"""

_JS_QUERY = _JS_COMMON_QUERY + "(field_definition) @field\n"
_TS_QUERY = (
    _JS_COMMON_QUERY
    + "(public_field_definition) @field\n(abstract_class_declaration) @class\n"
)

_DOTTED = re.compile(r"^[A-Za-z_$][\w$]*(\.[A-Za-z_$][\w$]*)*$")


# --------------------------------------------------------------------------
# Model adapters: the only place that touches parsing/models.py constructors.
# --------------------------------------------------------------------------


def _make_import(module: str, names: list[str], level: int) -> ImportInfo:
    """`level` is the number of leading dots of a Python relative import (0 otherwise).

    JS/TS specifiers keep their raw text ("./utils", "../lib/x") as `module`
    with level 0; `is_relative` is True for anything starting with ".".
    """
    return ImportInfo(
        module=module,
        names=names,
        is_relative=level > 0 or module.startswith("."),
        level=level,
    )


def _make_class(name: str, start_line: int, end_line: int, loc: int) -> ClassInfo:
    return ClassInfo(name=name, start_line=start_line, end_line=end_line, loc=loc)


def _make_call(
    name: str, start_line: int, caller: str | None, receiver: str | None = None
) -> CallInfo:
    return CallInfo(name=name, start_line=start_line, caller=caller, receiver=receiver)


def _make_parsed_file(
    path: str,
    language: str,
    loc: int,
    imports: list[ImportInfo],
    functions: list[FunctionInfo],
    classes: list[ClassInfo],
    calls: list[CallInfo],
    comment_lines: int = 0,
    class_details: list[ClassDetail] | None = None,
) -> ParsedFile:
    return ParsedFile(
        path=path,
        language=language,
        loc=loc,
        imports=imports,
        functions=functions,
        classes=classes,
        calls=calls,
        comment_lines=comment_lines,
        class_details=class_details or [],
    )


# --------------------------------------------------------------------------
# Grammars and queries
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class _Grammar:
    name: str  # ParsedFile.language
    language: Language
    query: Query


@lru_cache(maxsize=None)
def _grammar(key: str) -> _Grammar:
    if key == "python":
        lang, src, name = Language(tree_sitter_python.language()), _PY_QUERY, "python"
    elif key == "javascript":
        lang = Language(tree_sitter_javascript.language())
        src, name = _JS_QUERY, "javascript"
    elif key == "typescript":
        lang = Language(tree_sitter_typescript.language_typescript())
        src, name = _TS_QUERY, "typescript"
    elif key == "tsx":
        lang = Language(tree_sitter_typescript.language_tsx())
        src, name = _TS_QUERY, "typescript"
    else:
        raise ValueError(f"unsupported grammar: {key}")
    return _Grammar(name=name, language=lang, query=Query(lang, src))


# --------------------------------------------------------------------------
# Node helpers
# --------------------------------------------------------------------------


def _text(node: Node | None) -> str:
    if node is None or node.text is None:
        return ""
    return node.text.decode("utf-8", errors="replace")


class _LineIndex:
    """Byte offset -> 1-based line number.

    Deliberately avoids Node.start_point / Node.end_point: reading `.row` from
    them segfaulted for me on py-tree-sitter 0.26.0 (Python 3.12).
    """

    def __init__(self, source: bytes) -> None:
        self._newlines = [m.start() for m in re.finditer(b"\n", source)]
        # _nonblank[k] = number of non-blank lines among the first k lines
        self._nonblank = [0]
        for piece in source.split(b"\n"):
            self._nonblank.append(self._nonblank[-1] + (1 if piece.strip() else 0))

    @property
    def total_loc(self) -> int:
        """Non-blank lines in the file (same definition as detect/language.py)."""
        return self._nonblank[-1]

    def loc(self, start_line: int, end_line: int) -> int:
        """Non-blank lines in [start_line, end_line]."""
        last = len(self._nonblank) - 1
        return self._nonblank[min(end_line, last)] - self._nonblank[start_line - 1]

    def start(self, node: Node) -> int:
        return bisect_left(self._newlines, node.start_byte) + 1

    def end(self, node: Node) -> int:
        last = max(node.end_byte - 1, node.start_byte)
        return bisect_left(self._newlines, last) + 1


def _field(node: Node, *names: str) -> Node | None:
    for name in names:
        child = node.child_by_field_name(name)
        if child is not None:
            return child
    return None


def _string_value(node: Node | None) -> str | None:
    """Contents of a plain string literal; None for anything else."""
    text = _text(node)
    if len(text) >= 2 and text[0] in "'\"" and text[-1] == text[0]:
        return text[1:-1]
    return None


def _callee_name(fn: Node | None) -> str | None:
    """`foo`, `a.b.c` as-is; `x().y` -> `y`; anything else -> None."""
    if fn is None:
        return None
    if fn.end_byte - fn.start_byte <= _MAX_DOTTED_CALLEE_BYTES:
        text = _text(fn)
        if _DOTTED.match(text):
            return text
    if fn.type in ("attribute", "member_expression"):
        last = _field(fn, "attribute", "property")
        return _text(last) or None
    return None


def _receiver_name(fn: Node | None) -> str | None:
    if fn is None or fn.type not in ("attribute", "member_expression"):
        return None
    receiver = _field(fn, "object")
    if receiver is None:
        receiver = next((c for c in fn.named_children[:-1]), None)
    return _text(receiver) or None


def _enclosing_function(node: Node, func_names: dict[int, str]) -> str | None:
    parent = node.parent
    while parent is not None:
        name = func_names.get(parent.id)
        if name is not None:
            return name
        parent = parent.parent
    return None


_NAME_NODES = {
    "identifier",
    "property_identifier",
    "private_property_identifier",
    "shorthand_property_identifier_pattern",
    "type_identifier",
}
_LITERAL_NODES = {
    "character",
    "escape_sequence",
    "float",
    "integer",
    "number",
    "regex",
    "string",
    "string_fragment",
    "template_string",
    "true",
    "false",
    "null",
    "undefined",
}
_BRANCH_NODES = {
    "if_statement",
    "for_statement",
    "for_in_statement",
    "while_statement",
    "do_statement",
    "switch_statement",
    "catch_clause",
    "ternary_expression",
}
_FUNCTION_NODES = {
    "function_definition",
    "function_declaration",
    "generator_function_declaration",
    "method_definition",
    "arrow_function",
    "function_expression",
    "generator_function",
}


def _parameter_names(node: Node | None) -> list[str]:
    if node is None:
        return []
    if node.type in _NAME_NODES:
        return [_text(node)]
    names: list[str] = []

    def first_name(current: Node) -> str | None:
        if current.type in _NAME_NODES:
            return _text(current)
        return next(
            (name for child in current.named_children if (name := first_name(child))),
            None,
        )

    for child in node.named_children:
        name = first_name(child)
        if name:
            names.append(name)
    return names


def _comment_lines(node: Node, lines: _LineIndex) -> int:
    found: set[int] = set()

    def walk(current: Node) -> None:
        if current.type in ("comment", "line_comment", "block_comment"):
            found.update(range(lines.start(current), lines.end(current) + 1))
            return
        for child in current.named_children:
            walk(child)

    walk(node)
    return len(found)


def _function_metrics(node: Node, lines: _LineIndex) -> tuple[str, str, int, int, int]:
    body = _field(node, "body")
    if body is None:
        return "", "", 0, 0, 0

    meaningful: list[str] = []
    exact = re.sub(r"\s+", "", _text(body))
    max_nesting = 0
    max_typecheck_chain = 0

    def walk(current: Node, depth: int) -> None:
        nonlocal max_nesting, max_typecheck_chain
        for child in current.children:
            if child.type in _FUNCTION_NODES:
                continue
            if child.type in _BRANCH_NODES:
                here = depth + 1
                max_nesting = max(max_nesting, here)
                max_typecheck_chain = max(max_typecheck_chain, _typecheck_chain(child))
                walk(child, here)
            elif child.child_count == 0:
                if child.type == "comment":
                    continue
                if child.type not in _NAME_NODES and child.type not in _LITERAL_NODES:
                    meaningful.append(child.type)
            else:
                walk(child, depth)

    walk(body, 0)
    normalized = "\x1f".join(meaningful).encode("utf-8")
    return (
        hashlib.sha256(normalized).hexdigest(),
        hashlib.sha256(exact.encode("utf-8")).hexdigest(),
        len(meaningful),
        max_typecheck_chain,
        max_nesting,
    )


def _is_typecheck(node: Node) -> bool:
    text = _text(node)
    if node.type == "call":
        return _callee_name(node.child_by_field_name("function")) == "isinstance"
    return "typeof" in text or "instanceof" in text


def _typecheck_chain(node: Node) -> int:
    if node.type not in ("if_statement", "elif_clause"):
        return 0
    condition = node.child_by_field_name("condition")
    if condition is None:
        condition = next(
            (
                child
                for child in node.named_children
                if child.type not in ("block", "elif_clause", "else_clause")
            ),
            None,
        )
    count = 1 if condition is not None and _is_typecheck(condition) else 0
    for child in node.named_children:
        if child.type == "elif_clause":
            count += _typecheck_chain(child)
        elif child.type == "else_clause":
            nested = next(
                (c for c in child.named_children if c.type in ("if_statement", "elif_clause")),
                None,
            )
            if nested is not None:
                count += _typecheck_chain(nested)
    return count


def _class_bases(node: Node) -> list[str]:
    if node.type == "class_definition":
        args = node.child_by_field_name("superclasses")
        if args is None:
            args = node.child_by_field_name("arguments")
        return [
            _text(c)
            for c in (args.named_children if args else [])
            if _text(c) and c.type != "keyword_argument"
        ]
    heritage = node.child_by_field_name("heritage") or next(
        (child for child in node.named_children if child.type == "class_heritage"),
        None,
    )
    bases: list[str] = []
    for child in heritage.named_children if heritage else []:
        if child.type in ("extends_clause", "implements_clause"):
            bases.extend(_text(base) for base in child.named_children if _text(base))
        elif _text(child):
            bases.append(_text(child))
    return bases


def _class_detail(node: Node, lines: _LineIndex) -> ClassDetail:
    methods: list[str] = []
    attributes: set[str] = set()
    ctor_calls: list[str] = []
    body = _field(node, "body", "class_body")

    def walk(current: Node, in_constructor: bool = False) -> None:
        if current.type in ("function_definition", "method_definition"):
            name = _text(_field(current, "name", "property"))
            if name:
                methods.append(name)
            in_constructor = name in ("__init__", "constructor")
        if current.type in ("assignment", "assignment_expression", "field_definition"):
            target = _field(current, "left", "name", "property")
            if target is not None and target.type in ("attribute", "member_expression"):
                receiver = _field(target, "object")
                attribute = _field(target, "attribute", "property")
                if (
                    receiver is not None
                    and _text(receiver) in ("self", "this")
                    and attribute is not None
                    and _text(attribute)
                ):
                    attributes.add(_text(attribute))
        if current.type in ("call", "call_expression", "new_expression") and in_constructor:
            callee = _callee_name(_field(current, "function", "constructor"))
            if callee:
                ctor_calls.append(callee)
        for child in current.named_children:
            walk(child, in_constructor)

    if body is not None:
        walk(body)
    return ClassDetail(
        name=_text(node.child_by_field_name("name")),
        start_line=lines.start(node),
        end_line=lines.end(node),
        bases=_class_bases(node),
        methods=methods,
        attributes=sorted(attributes),
        ctor_calls=ctor_calls,
    )


def _captures(grammar: _Grammar, root: Node) -> dict[str, list[Node]]:
    return QueryCursor(grammar.query).captures(root)


# --------------------------------------------------------------------------
# Python
# --------------------------------------------------------------------------


def _python_import_target(child: Node) -> str:
    target = child.child_by_field_name("name") if child.type == "aliased_import" else child
    return _text(target)


def _python_imports(node: Node) -> list[tuple[str, list[str], int]]:
    """(module, names, level) per imported module. Relative dots go to `level`."""
    if node.type == "import_statement":
        modules = [_python_import_target(c) for c in node.children_by_field_name("name")]
        return [(m, [], 0) for m in modules if m]

    raw = re.sub(r"\s+", "", _text(node.child_by_field_name("module_name")))
    if not raw:
        return []
    module = raw.lstrip(".")
    level = len(raw) - len(module)
    names = [_python_import_target(c) for c in node.children_by_field_name("name")]
    names = [n for n in names if n]
    if any(c.type == "wildcard_import" for c in node.children):
        names.append("*")
    return [(module, names, level)]


def _extract_python(caps: dict[str, list[Node]], lines: _LineIndex):
    imports = []
    for node in sorted(
        caps.get("import", []) + caps.get("import_from", []), key=lambda n: n.start_byte
    ):
        for module, names, level in _python_imports(node):
            imports.append((lines.start(node), module, names, level))

    func_names: dict[int, str] = {}
    functions = []
    for node in caps.get("function", []):
        name = _text(node.child_by_field_name("name"))
        if name:
            func_names[node.id] = name
            functions.append((lines.start(node), lines.end(node), name))

    classes = []
    for node in caps.get("class", []):
        name = _text(node.child_by_field_name("name"))
        if name:
            classes.append((lines.start(node), lines.end(node), name))

    calls = []
    for node in caps.get("call", []):
        callee = _callee_name(node.child_by_field_name("function"))
        if callee:
            fn = node.child_by_field_name("function")
            calls.append((
                lines.start(node),
                callee,
                _enclosing_function(node, func_names),
                _receiver_name(fn),
            ))

    return imports, functions, classes, calls


# --------------------------------------------------------------------------
# JavaScript / TypeScript
# --------------------------------------------------------------------------


def _js_import_names(node: Node) -> list[str]:
    names: list[str] = []
    clause = next((c for c in node.children if c.type == "import_clause"), None)
    if clause is None:
        return names
    for child in clause.named_children:
        if child.type == "identifier":
            names.append("default")
        elif child.type == "namespace_import":
            names.append("*")
        elif child.type == "named_imports":
            for spec in child.named_children:
                if spec.type == "import_specifier":
                    name = _text(spec.child_by_field_name("name"))
                    if name:
                        names.append(name)
    return names


def _js_reexport_names(node: Node) -> list[str]:
    clause = next((c for c in node.children if c.type == "export_clause"), None)
    if clause is None:
        return ["*"]
    names = [
        _text(spec.child_by_field_name("name"))
        for spec in clause.named_children
        if spec.type == "export_specifier"
    ]
    return [n for n in names if n]


def _js_import(node: Node) -> tuple[str, list[str]] | None:
    if node.type == "export_statement":
        module = _string_value(node.child_by_field_name("source"))
        return (module, _js_reexport_names(node)) if module else None

    source = node.child_by_field_name("source")
    if source is None:  # TS: import x = require("y")
        req = next((c for c in node.children if c.type == "import_require_clause"), None)
        if req is not None:
            source = next((c for c in req.children if c.type == "string"), None)
    module = _string_value(source)
    return (module, _js_import_names(node)) if module else None


def _first_string_arg(call: Node) -> str | None:
    args = call.child_by_field_name("arguments")
    if args is None or not args.named_children:
        return None
    return _string_value(args.named_children[0])


def _extract_js(caps: dict[str, list[Node]], lines: _LineIndex):
    imports = []
    for node in caps.get("import", []) + caps.get("reexport", []):
        parsed = _js_import(node)
        if parsed:
            imports.append((lines.start(node), parsed[0], parsed[1], 0))

    func_names: dict[int, str] = {}
    functions = []

    def add_function(fn: Node, name: str) -> None:
        if name:
            func_names[fn.id] = name
            functions.append((lines.start(fn), lines.end(fn), name))

    for node in caps.get("function", []):
        add_function(node, _text(node.child_by_field_name("name")))
    for node in caps.get("varfunc", []):
        fn = node.child_by_field_name("value")
        if fn is not None:
            add_function(fn, _text(node.child_by_field_name("name")))
    for node in caps.get("field", []):
        fn = node.child_by_field_name("value")
        if fn is not None and fn.type in ("arrow_function", "function_expression"):
            add_function(fn, _text(_field(node, "property", "name")))

    classes = []
    for node in caps.get("class", []):
        name = _text(node.child_by_field_name("name"))
        if name:
            classes.append((lines.start(node), lines.end(node), name))

    calls = []
    for node in caps.get("call", []):
        fn = node.child_by_field_name("function")
        if fn is not None and (
            fn.type == "import" or (fn.type == "identifier" and _text(fn) == "require")
        ):
            module = _first_string_arg(node)
            if module:
                imports.append((lines.start(node), module, [], 0))
            continue
        callee = _callee_name(fn)
        if callee:
            calls.append((
                lines.start(node),
                callee,
                _enclosing_function(node, func_names),
                _receiver_name(fn),
            ))
    for node in caps.get("new", []):
        callee = _callee_name(node.child_by_field_name("constructor"))
        if callee:
            calls.append((
                lines.start(node),
                callee,
                _enclosing_function(node, func_names),
                None,
            ))

    imports.sort(key=lambda i: i[0])
    calls.sort(key=lambda c: c[0])
    return imports, functions, classes, calls


# --------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------


def _read_source(path: Path) -> bytes | None:
    """File bytes, or None if unreadable, a symlink, too large, or binary."""
    try:
        with path.open("rb") as fh:
            data = fh.read(MAX_FILE_BYTES + 1024)
    except OSError:
        return None

    # Treat CRLF/CR and a leading UTF-8 BOM as formatting noise when enforcing the
    # file-size guard; the parser operates on logical text, not raw Windows newline bytes.
    logical = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    if logical.startswith(b"\xef\xbb\xbf"):
        logical = logical[3:]
    if len(logical) > MAX_FILE_BYTES or b"\x00" in data[:BINARY_SNIFF_BYTES]:
        return None
    if data.startswith(b"\xef\xbb\xbf"):  # UTF-8 BOM
        data = data[3:]
    return data


def _display_path(path: Path, root: str | os.PathLike | None) -> str:
    if root is not None:
        try:
            return path.relative_to(root).as_posix()
        except ValueError:
            pass
    return path.as_posix()


def parse_file(
    path: str | os.PathLike, root: str | os.PathLike | None = None
) -> ParsedFile | None:
    """Parse one source file into a ParsedFile.

    `ParsedFile.path` is relative to `root` when given, else the path as passed.
    `loc` counts non-blank lines (for the file and for each function/class).
    Returns None when the file is skipped: unsupported extension, symlink,
    unreadable, binary, or over 1 MB. Syntax errors never raise: tree-sitter
    recovers and whatever could be extracted is returned (logged at INFO).
    """
    path = Path(path)
    key = EXTENSION_GRAMMARS.get(path.suffix.lower())
    if key is None:
        return None
    source = _read_source(path)
    if source is None:
        return None

    grammar = _grammar(key)
    display = _display_path(path, root)
    lines = _LineIndex(source)

    try:
        tree = Parser(grammar.language).parse(source)
        caps = _captures(grammar, tree.root_node)
        extract = _extract_python if key == "python" else _extract_js
        imports, functions, classes, calls = extract(caps, lines)
        function_nodes: list[tuple[Node, str]] = []
        if key == "python":
            function_nodes = [
                (node, _text(node.child_by_field_name("name")))
                for node in caps.get("function", [])
            ]
        else:
            function_nodes = [
                (node, _text(node.child_by_field_name("name")))
                for node in caps.get("function", [])
            ]
            function_nodes.extend(
                (node.child_by_field_name("value"), _text(node.child_by_field_name("name")))
                for node in caps.get("varfunc", [])
                if node.child_by_field_name("value") is not None
            )
            function_nodes.extend(
                (node.child_by_field_name("value"), _text(_field(node, "property", "name")))
                for node in caps.get("field", [])
                if node.child_by_field_name("value") is not None
                and node.child_by_field_name("value").type in ("arrow_function", "function_expression")
            )
        function_info = []
        for node, name in function_nodes:
            if not name or node is None:
                continue
            start, end = lines.start(node), lines.end(node)
            body_hash, exact_hash, token_count, typecheck_chain, max_nesting = (
                _function_metrics(node, lines)
            )
            function_info.append(
                FunctionInfo(
                    name=name,
                    start_line=start,
                    end_line=end,
                    loc=lines.loc(start, end),
                    params=_parameter_names(
                        _field(node, "parameters", "formal_parameters", "parameter")
                    ),
                    param_count=sum(
                        1 for param in _parameter_names(
                            _field(node, "parameters", "formal_parameters", "parameter")
                        )
                        if param not in ("self", "cls")
                    ),
                    comment_lines=_comment_lines(node, lines),
                    body_hash=body_hash,
                    body_hash_exact=exact_hash,
                    body_token_count=token_count,
                    max_typecheck_chain=typecheck_chain,
                    max_nesting=max_nesting,
                )
            )
        file_comment_lines = len({
            line
            for comment in caps.get("comment", [])
            for line in range(lines.start(comment), lines.end(comment) + 1)
        })
        class_details = [
            _class_detail(node, lines)
            for node in caps.get("class", [])
            if _text(node.child_by_field_name("name"))
        ]
        if tree.root_node.has_error:
            logger.info("syntax errors in %s; extracted best-effort", display)
    except Exception:  # never let one bad file take down the analysis
        logger.warning("failed to parse %s", display, exc_info=True)
        return _make_parsed_file(display, grammar.name, lines.total_loc, [], [], [], [])

    return _make_parsed_file(
        path=display,
        language=grammar.name,
        loc=lines.total_loc,
        imports=[_make_import(m, n, lvl) for _, m, n, lvl in imports],
        functions=sorted(function_info, key=lambda f: (f.start_line, f.name)),
        classes=[
            _make_class(name, start, end, lines.loc(start, end))
            for start, end, name in sorted(classes)
        ],
        calls=[
            _make_call(callee, ln, caller, receiver)
            for ln, callee, caller, receiver in calls
        ],
        comment_lines=file_comment_lines,
        class_details=class_details,
    )