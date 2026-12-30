"""Reads functions, requests and field reads from source code, in any language with a parser.

The parsers name the same things alike, so one vocabulary covers all of them. To add a language,
add its file endings and parser to LANGUAGES, then a project to the tests to see what is missing.
"""

import re
from collections.abc import Callable, Collection, Iterator
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

import tree_sitter_c_sharp
import tree_sitter_go
import tree_sitter_java
import tree_sitter_javascript
import tree_sitter_php
import tree_sitter_python
import tree_sitter_ruby
import tree_sitter_typescript
from tree_sitter import Language, Node, Parser

LANGUAGES: dict[str, tuple[str, Callable[[], object]]] = {
    ".py": ("Python", tree_sitter_python.language),
    ".js": ("JavaScript", tree_sitter_javascript.language),
    ".mjs": ("JavaScript", tree_sitter_javascript.language),
    ".cjs": ("JavaScript", tree_sitter_javascript.language),
    ".jsx": ("JavaScript", tree_sitter_javascript.language),
    ".ts": ("TypeScript", tree_sitter_typescript.language_typescript),
    ".mts": ("TypeScript", tree_sitter_typescript.language_typescript),
    ".cts": ("TypeScript", tree_sitter_typescript.language_typescript),
    ".tsx": ("TypeScript", tree_sitter_typescript.language_tsx),
    ".go": ("Go", tree_sitter_go.language),
    ".java": ("Java", tree_sitter_java.language),
    ".cs": ("C#", tree_sitter_c_sharp.language),
    ".rb": ("Ruby", tree_sitter_ruby.language),
    ".php": ("PHP", tree_sitter_php.language_php),
}
SKIPPED = {
    ".git", ".venv", "venv", "node_modules", "__pycache__", "build", "dist", ".tox",
    "vendor", "target", "bin", "obj", ".next", "coverage",
}  # fmt: skip
TESTS = re.compile(
    r"(^|/)(tests?|specs?|__tests__)/|(^|/)test_[^/]*$|[._-](test|spec)\.\w+$|Tests?\.\w+$", re.I
)

FUNCTIONS = {
    "function_definition", "function_declaration", "generator_function_declaration",
    "method_definition", "method_declaration", "constructor_declaration", "method",
    "singleton_method", "local_function_statement", "arrow_function", "function_expression",
}  # fmt: skip
CALLS = {
    "call", "call_expression", "new_expression", "invocation_expression", "method_invocation",
    "object_creation_expression", "function_call_expression", "member_call_expression",
    "nullsafe_member_call_expression", "scoped_call_expression",
}  # fmt: skip
STRINGS = {
    "string", "template_string", "string_literal", "interpolated_string_expression",
    "interpreted_string_literal", "raw_string_literal", "verbatim_string_literal",
    "encapsed_string", "concatenated_string",
}  # fmt: skip
SUMS = {"binary_operator", "binary_expression", "binary"}
MEMBERS = {
    "attribute", "member_expression", "selector_expression", "field_access",
    "member_access_expression", "nullsafe_member_access_expression", "member_binding_expression",
    "class_constant_access_expression", "scope_resolution",
}  # fmt: skip
SUBSCRIPTS = {"subscript", "subscript_expression", "element_access_expression", "element_reference"}
ASSIGNED = {
    "public_field_definition",
    "field_definition",
    "variable_declarator",
    "const_spec",
    "var_spec",
    "assignment",
    "const_element",
}
NAMED_BY_PARENT = {
    "variable_declarator": "name", "public_field_definition": "name", "pair": "key",
    "field_definition": "property", "assignment_expression": "left",
}  # fmt: skip
DECLARED = {"field_declaration", "property_declaration", "parameter", "formal_parameter",
            "assignment", "property_promotion_parameter"}  # fmt: skip
WRAPPERS = {"parenthesized_expression", "argument", "interpolation", "template_substitution",
            "await_expression", "as_expression", "non_null_expression"}  # fmt: skip
FOLDED = STRINGS | SUMS | CALLS | MEMBERS | {"identifier", "constant"}
STATEMENTS = re.compile(
    r"statement|declaration|declarator|block|body|^assignment|clause$|^program$"
)

TOP_LEVEL = "(top level)"  # code outside functions, in languages that often have it
COMPARED = re.compile(r"^(comparison_operator|[=!]==?|in)$")
VERBS = ("get", "post", "put", "patch", "delete", "head", "options")
FORMATS = {"format", "sprintf", "Sprintf", "Format", "formatted"}
PLACEHOLDER = re.compile(r"%[-+0-9.]*[a-zA-Z]|\{[^{}]*\}")
GETS = {"fetch", "urlopen", "curl_init", "file_get_contents", "newBuilder", "uri", "URI", "open"}
HTTP_NAMES = re.compile(r"client|session|requests|httpx|http|api|axios|faraday|conn", re.I)
RESPONSE = re.compile(r"^\W*(res|resp|response)$", re.I)
SERVER = re.compile(r"^(app|router|server|mux|r|route|Route|\$app|\$router)$")
LOGS = re.compile(r"\b(log|logger|logging|console|print\w*|puts|echo|warn|error)\b", re.I)


@dataclass
class Function:
    path: str
    name: str
    line: int
    is_test: bool
    source: str
    # (method or None when unclear, URL with unknown parts as {}, line)
    requests: list[tuple[str | None, str, int]] = field(default_factory=list)
    unresolved: list[int] = field(default_factory=list)
    calls: dict[str, int] = field(default_factory=dict)
    exact: dict[str, int] = field(default_factory=dict)  # names read as text, such as x["name"]
    members: dict[str, int] = field(default_factory=dict)  # names read as x.name

    @property
    def key(self) -> str:
        return f"{self.path}::{self.name}"


@dataclass
class Code:
    functions: list[Function]
    files: dict[str, str]  # the source of every file outside the tests
    aliases: dict[str, set[str]]  # a property's name to the JSON names it is declared with

    def names(self, field: str) -> set[str]:
        """How code may write a JSON field, in canonical spelling."""
        own = canonical(field)
        found = {name for name, wires in self.aliases.items() if field in wires}
        # A property of the same name that is declared with another JSON name is not this field.
        return found if own in self.aliases else found | {own}


def canonical(name: str) -> str:
    """One spelling for full_name, fullName and FullName."""
    return re.sub(r"[_\-?!]", "", name).lower()


@cache
def _parser(suffix: str) -> Parser:
    return Parser(Language(LANGUAGES[suffix][1]()))


def parse(suffix: str, source: bytes) -> Node:
    return _parser(suffix).parse(source).root_node


def text(node: Node | None) -> str:
    return node.text.decode("utf-8", "replace") if node and node.text else ""


def _last(node: Node | None) -> str:
    """The last name in an expression: `get` for `self.client.get`."""
    if node is None:
        return ""
    if node.type in ("generic_name", "generic_type"):
        return text(node.named_children[0])
    names = re.findall(r"[A-Za-z_]\w*[?!]?", text(node).split("(")[-1].split("<")[0])
    return names[-1] if names else ""


def _callee(node: Node) -> tuple[str, Node | None]:
    """The name being called, and what it is called on."""
    for part in ("method", "name", "function", "constructor", "type"):
        if (target := node.child_by_field_name(part)) is not None:
            break
    else:
        target = next((c for c in node.named_children if "argument" not in c.type), None)
    if target is not None and target.type == "await_expression":
        target = target.named_children[0]  # how `await client.get<Order>(url)` is parsed
    on = next(
        (n for p in ("object", "receiver", "scope") if (n := node.child_by_field_name(p))), None
    )
    if target is not None and target.type in MEMBERS:
        on = on or target.named_children[0]
        name = target.child_by_field_name
        inner = name("attribute") or name("property") or name("field") or name("name")
        return _last(inner or target), on
    return _last(target), on


def _arguments(node: Node) -> list[Node]:
    found = node.child_by_field_name("arguments") or next(
        (c for c in node.children if "argument" in c.type), None
    )
    if found is None:
        return []
    return [
        c.named_children[-1] if c.type == "argument" and c.named_children else c
        for c in found.named_children
        if "comment" not in c.type
    ]


class _File:
    def __init__(
        self,
        constants: dict[str, str],
        helpers: dict[str, str],
        libraries: Collection[str] = (),
    ) -> None:
        self.constants = constants
        self.libraries = libraries  # variables that hold an object of an installed package
        self.helpers = helpers

    def fold(self, node: Node | None, depth: int = 0) -> str | None:
        """The text an expression builds, with unknown parts as {}. None if it isn't text."""
        if node is None or depth > 30:
            return None
        kind = node.type
        if kind in STRINGS:
            result = ""
            for child in node.children:
                if re.search(r"(content|fragment|escape_sequence)$", child.type):
                    result += text(child)
                elif child.is_named and not re.search(r"start|end|brace", child.type):
                    result += self.fold(child, depth + 1) or "{}"
            return result
        if kind in WRAPPERS:
            inner = [c for c in node.named_children if "brace" not in c.type]
            return self.fold(inner[0], depth + 1) if inner else None
        if kind in SUMS:
            left, right = node.child_by_field_name("left"), node.child_by_field_name("right")
            operator = text(node.child_by_field_name("operator"))
            first, second = self.fold(left, depth + 1), self.fold(right, depth + 1)
            if operator in ("+", ".") and (first is not None or second is not None):
                return ("{}" if first is None else first) + ("{}" if second is None else second)
            if operator == "%" and first is not None:
                return PLACEHOLDER.sub("{}", first)
            return None
        if kind in CALLS:
            name, on = _callee(node)
            if name in FORMATS:
                values = _arguments(node)
                pattern = self.fold(on, depth + 1) if on else None
                if pattern is None and values:
                    pattern, values = self.fold(values[0], depth + 1), values[1:]
                if pattern is None:
                    return None
                parts = iter([self.fold(v, depth + 1) or "{}" for v in values])
                return PLACEHOLDER.sub(lambda _: next(parts, "{}"), pattern)
            if name == "concat" and (start := self.fold(on, depth + 1)) is not None:
                return start + "".join(self.fold(v, depth + 1) or "{}" for v in _arguments(node))
            if name in ("join", "Join", "implode"):
                return self._joined(on, _arguments(node), depth)
            return self.helpers.get(name)
        if kind in MEMBERS or kind in ("identifier", "constant", "name"):
            return self.constants.get(_last(node))
        return None

    def _joined(self, on: Node | None, values: list[Node], depth: int) -> str | None:
        """["a", b].join("/") and "/".join(["a", b])."""
        listed = [n for n in (on, *values) if n is not None and n.type in ("array", "list")]
        others = [n for n in (on, *values) if n is not None and n not in listed]
        texts = [found for n in others if (found := self.fold(n, depth + 1)) is not None]
        if len(listed) != 1 or len(texts) != 1:
            return None
        return texts[0].join(self.fold(n, depth + 1) or "{}" for n in listed[0].named_children)


def _name_of(node: Node) -> str:
    if (own := node.child_by_field_name("name")) is not None:
        return text(own)
    parent = node.parent
    if parent is not None and (part := NAMED_BY_PARENT.get(parent.type)):
        return _last(parent.child_by_field_name(part))
    return ""


def _is_function(node: Node) -> bool:
    return node.type in FUNCTIONS and bool(_name_of(node))


def _walk(node: Node) -> Iterator[Node]:
    """Everything inside a function, leaving out named functions nested in it."""
    for child in node.children:
        if not _is_function(child):
            yield child
            yield from _walk(child)


def _is_url(value: str | None) -> bool:
    return value is not None and "/" in value and not re.search(r"\s|/:", value.strip())


def _verb(name: str) -> str | None:
    """The HTTP method in a name such as get, GetFromJsonAsync, MethodPost or DELETE."""
    words = re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+", name)
    return next((w.upper() for w in words if w.lower() in VERBS), None)


def _named_verb(call: Node) -> str | None:
    """The HTTP method given as a value: "POST", http.MethodPost, HttpMethod.Post, :post."""
    pending = _arguments(call)
    while pending:
        value = pending.pop(0)
        word = text(value).strip("\"'`:")
        if value.type in STRINGS | {"simple_symbol"} and word.lower() in VERBS:
            return word.upper()
        if value.type in MEMBERS and re.search(r"method", text(value), re.I):
            if verb := _verb(_last(value)):
                return verb
        if value.type in ("object", "dictionary", "array", "hash", "pair", "keyword_argument"):
            key = value.child_by_field_name("key") or value.child_by_field_name("name")
            if key is None or _last(key).lower() == "method":
                pending = [*value.named_children, *pending]
    return None


class _Reader(_File):
    def read(self, function: Function, node: Node) -> None:
        places: list[tuple[str, Node]] = []
        verbs: set[str] = set()
        self.passed: dict[str, int] = {}  # names given to a call, such as show in rows.map(show)
        self._visit(function, node, places, verbs, False)
        for name in _bound(node):
            self.passed.pop(name, None)
        for name, line in self.passed.items():
            function.calls.setdefault(name, line)
        for url, place in places:
            line = place.start_point[0] + 1
            method, certain = self._method(place, node)
            if method is None and len(verbs) == 1:
                method = next(iter(verbs))
            elif method is None and certain:
                method = "GET"
            function.requests.append((method, url, line))

    def _method(self, place: Node, top: Node) -> tuple[str | None, bool]:
        """The HTTP method of the request a URL is used in, or whether its absence means GET."""
        node: Node | None = place
        reads = False
        while node is not None and node != top and not STATEMENTS.search(node.type):
            if node.type in CALLS:
                name, _ = _callee(node)
                if verb := _named_verb(node) or _verb(name):
                    return verb, True
                reads = reads or name in GETS
            node = node.parent
        return None, reads

    def _visit(
        self,
        function: Function,
        node: Node,
        places: list[tuple[str, Node]],
        verbs: set[str],
        inside: bool,
    ) -> None:
        for child in node.children:
            if _is_function(child) or "comment" in child.type:
                continue
            covered = inside
            if not inside and child.type in FOLDED:
                value = self.fold(child)
                if value is not None and self._used_as_url(function, child, value):
                    places.append((value.strip(), child))
                covered = value is not None and child.type not in CALLS
            self._note(function, child, verbs)
            self._visit(function, child, places, verbs, covered)

    def _used_as_url(self, function: Function, node: Node, value: str) -> bool:
        if not _is_url(value):
            return False
        parent = node.parent
        if parent is None or (node.type not in STRINGS | SUMS | CALLS and "arg" not in parent.type):
            return False
        called = False
        while parent is not None and not STATEMENTS.search(parent.type):
            if COMPARED.search(parent.type) or COMPARED.search(
                text(parent.child_by_field_name("operator"))
            ):
                return False
            if parent.type in CALLS:
                called = True
                name, on = _callee(parent)
                if LOGS.search(name) or (on and (LOGS.search(text(on)[:80]))):
                    return False
                if on is not None and SERVER.match(text(on)):
                    return False
            parent = parent.parent
        # Outside functions, a URL that is not passed to anything is only a constant.
        return called or function.name != TOP_LEVEL

    def _note(self, function: Function, node: Node, verbs: set[str]) -> None:
        line = node.start_point[0] + 1
        if node.type in CALLS:
            name, on = _callee(node)
            values = _arguments(node)
            if on is None or _last(on) not in self.libraries:
                function.calls.setdefault(name, line)
            for value in values:
                if value.type == "identifier":
                    self.passed.setdefault(text(value), line)
                elif value.type == "method_reference":
                    self.passed.setdefault(_last(value), line)
            if verb := _named_verb(node):
                verbs.add(verb)
            elif name.lower() in VERBS[1:]:
                verbs.add(name.upper())
            for value in values:
                if value.type in STRINGS:
                    function.exact.setdefault(self.fold(value) or "", line)
                elif value.type == "simple_symbol":
                    function.exact.setdefault(text(value)[1:], line)
            if not values and on is not None:  # getName() and name() read a property
                function.members.setdefault(canonical(re.sub(r"^get(?=[A-Z_])", "", name)), line)
            first = self.fold(values[0]) if values else None
            verb = _verb(name)
            asks = name == "fetch" or (on is not None and HTTP_NAMES.search(text(on)) and verb)
            if values and asks and not _is_url(first) and values[0].type not in STRINGS:
                function.unresolved.append(line)
        elif node.type in SUBSCRIPTS:
            for key in node.named_children[1:]:
                key = key.named_children[0] if key.type == "bracketed_argument_list" else key
                key = key.named_children[-1] if key.type == "argument" else key
                read_name = text(key)[1:] if key.type == "simple_symbol" else self.fold(key)
                if read_name and not self._is_written(node):
                    function.exact.setdefault(read_name, key.start_point[0] + 1)
        elif node.type in MEMBERS:
            parent = node.parent
            if parent is not None and parent.type in CALLS and _callee(parent)[1] != node:
                target = parent.child_by_field_name("function")
                if target == node:
                    return
            if RESPONSE.match(text(node.named_children[0])) or self._is_written(node):
                return
            function.members.setdefault(canonical(_last(node)), line)
        elif node.type in ("shorthand_property_identifier_pattern", "pair_pattern"):
            key = node.child_by_field_name("key") or node
            function.exact.setdefault(text(key).strip("\"'"), line)

    @staticmethod
    def _is_written(node: Node) -> bool:
        parent = node.parent
        return (
            parent is not None
            and parent.type.startswith("assignment")
            and parent.child_by_field_name("left") == node
        )


def source_files(root: Path) -> Iterator[tuple[str, Path]]:
    for file in sorted(root.rglob("*")):
        relative = file.relative_to(root)
        if file.suffix not in LANGUAGES or SKIPPED & set(relative.parts):
            continue
        if (
            file.is_file()
            and not file.is_symlink()
            and not file.name.endswith((".min.js", ".d.ts"))
        ):
            yield relative.as_posix(), file


def _nodes(node: Node, stop: bool = False) -> Iterator[Node]:
    pending = [node]
    while pending:
        item = pending.pop()
        yield item
        if not (stop and item is not node and item.type in FUNCTIONS):
            pending.extend(reversed(item.children))


def _bound(node: Node) -> Iterator[str]:
    """Names of a function's own parameters, variables and inner functions."""
    for item in _nodes(node):
        if item is not node and _is_function(item):
            yield _name_of(item)
        if "parameter" in item.type:
            yield from (text(n) for n in _nodes(item) if n.type == "identifier")
        elif item.type in ASSIGNED | {"assignment_expression", "short_var_declaration"}:
            target = item.child_by_field_name("name") or item.child_by_field_name("left")
            if target is not None:
                yield from (text(n) for n in _nodes(target) if "identifier" in n.type)
        elif item.type.startswith(("for", "enhanced_for")):
            left = item.child_by_field_name("left") or item.child_by_field_name("name")
            if left is not None:
                yield from (text(n) for n in _nodes(left) if "identifier" in n.type)


def _typed(tree: Node) -> Iterator[tuple[str, str]]:
    """Variables, parameters and fields with the name of their declared type."""
    for node in _nodes(tree):
        kind = node.child_by_field_name("type")
        if kind is None or "function" in node.type or "method" in node.type:
            continue
        named = re.findall(r"[A-Z]\w+", text(kind))
        if not named:
            continue
        for part in [node, *node.named_children]:
            for field_name in ("name", "pattern", "declarator"):
                if (name := part.child_by_field_name(field_name)) is not None:
                    yield _last(name), named[0]


def _constants(tree: Node, known: dict[str, str]) -> dict[str, str]:
    """Text given a name outside functions."""
    found = dict(known)
    reader = _File(found, {})
    for node in _nodes(tree, stop=True):
        if node.type not in ASSIGNED:
            continue
        names = node.children_by_field_name("name") or node.children_by_field_name("left")
        values = node.child_by_field_name("value") or node.child_by_field_name("right")
        parts = node.named_children
        if not names and len(parts) > 1:
            names = parts[:1]
        if values is None and len(parts) > 1:
            values = parts[-1]
        listed = values.named_children if values and values.type == "expression_list" else [values]
        for name, value in zip([n for n in names if n.is_named], listed, strict=False):
            if (folded := reader.fold(value)) is not None:
                found[_last(name)] = folded
    return found


def _aliases(tree: Node) -> Iterator[tuple[str, str]]:
    """Properties declared with a JSON name, by a tag, an attribute, an annotation or a call."""
    for node in _nodes(tree):
        if node.type not in DECLARED:
            continue
        name = node.child_by_field_name("name") or node.child_by_field_name("left")
        name = name or node.child_by_field_name("declarator")
        if name is None:
            name = next((c for c in node.named_children if c.type == "property_element"), None)
        if name is None:
            continue
        own = text(name.child_by_field_name("name") or name).lstrip("$")
        for inner in _nodes(node):
            if inner.type in STRINGS:
                value = text(inner).strip("\"'`")
                tag = re.search(r'json:"([^",]+)', value)
                value = tag.group(1) if tag else value
                if re.fullmatch(r"[\w\-]+", value):
                    yield canonical(own), value


def _returned_url(node: Node, reader: _File) -> str | None:
    """The URL a small helper builds, if that is all it does."""
    returned = [n for n in _walk(node) if n.type == "return_statement"]
    if any(n.type in CALLS and _callee(n)[0] not in FORMATS for n in _walk(node)):
        return None
    if len(returned) == 1 and returned[0].named_children:
        value = returned[0].named_children[0]
        value = value.named_children[0] if value.type == "expression_list" else value
    else:
        body = node.child_by_field_name("body")
        if body is None:
            return None
        if body.type in ("arrow_expression_clause", "body_statement"):
            if len(body.named_children) != 1:
                return None
            body = body.named_children[0]
        value = body
    result = reader.fold(value)
    return result if _is_url(result) else None


def read(root: Path) -> Code:
    trees = [(path, parse(f.suffix, f.read_bytes())) for path, f in source_files(root)]
    shared: dict[str, set[str]] = {}
    own = {}
    for path, tree in trees:
        own[path] = _constants(tree, {})
        for name, value in own[path].items():
            shared.setdefault(name, set()).add(value)
    known = {name: next(iter(values)) for name, values in shared.items() if len(values) == 1}
    aliases: dict[str, set[str]] = {}
    helpers: dict[str, str] = {}
    for path, tree in trees:
        own[path] = _constants(tree, known)
        for name, wire in _aliases(tree):
            aliases.setdefault(name, set()).add(wire)
        for node in _nodes(tree):
            if _is_function(node) and (url := _returned_url(node, _File(own[path], {}))):
                helpers[_name_of(node)] = url

    classes = {
        _last(node.child_by_field_name("name"))
        for _, tree in trees
        for node in _nodes(tree)
        if re.match(r"class|interface|struct|record|type_spec|type_alias|trait|enum", node.type)
    }
    functions = []
    for path, tree in trees:
        kinds: dict[str, set[str]] = {}
        for name, kind in _typed(tree):
            kinds.setdefault(name, set()).add(kind)
        libraries = {name for name, found in kinds.items() if not found & classes}
        python = path.endswith(".py")
        reader = _Reader(own[path], helpers, libraries)
        in_tests = bool(TESTS.search(path))
        for node in _nodes(tree):
            top = node is tree and not python
            if not top and not _is_function(node):
                continue
            name = TOP_LEVEL if top else _name_of(node)
            # In Python, a helper beside the tests is shown as a function.
            is_test = in_tests and (name.startswith("test") or not python)
            line = node.start_point[0] + 1
            function = Function(path, name, line, is_test, "" if top else text(node))
            if name not in helpers:
                reader.read(function, node)
            if not top or function.requests or function.calls:
                functions.append(function)
    files = {path: text(tree) for path, tree in trees if not TESTS.search(path)}
    return Code(functions, files, aliases)
