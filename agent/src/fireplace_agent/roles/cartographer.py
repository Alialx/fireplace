"""Cartographer: maps a repository's external API usage to modules and functions."""

import re
from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path, PurePosixPath
from typing import Any

import tree_sitter_python
from tree_sitter import Language, Node, Parser

from fireplace_agent import openapi
from fireplace_agent.contracts import (
    CodeLocation,
    GraphEdge,
    GraphNode,
    RepositoryMap,
)

PARSER = Parser(Language(tree_sitter_python.language()))
SKIPPED = {".git", ".venv", "venv", "node_modules", "__pycache__", "build", "dist", ".tox"}
HTTP_NAMES = re.compile(r"client|session|requests|httpx|http|api", re.I)
FIELD_CONFIDENCE = 0.95
INDIRECT_CONFIDENCE = 0.7  # the field is read from another function's result
CALL_CONFIDENCE = 0.9  # the callee is matched by name


def _walk(node: Node) -> Iterator[Node]:
    """Everything inside a function, leaving out functions nested in it."""
    for child in node.children:
        yield child
        if child.type != "function_definition":
            yield from _walk(child)


def _text(node: Node | None) -> str:
    return node.text.decode("utf-8", "replace") if node and node.text else ""


def _string(node: Node) -> str | None:
    """The value of a string literal, with each interpolated part written as {}."""
    if node.type != "string":
        return None
    return "".join(
        "{}" if child.type == "interpolation" else _text(child)
        for child in node.children
        if child.type in ("string_content", "interpolation")
    )


class _Function:
    def __init__(self, path: str, node: Node, is_test: bool) -> None:
        self.name = _text(node.child_by_field_name("name"))
        self.path = path
        self.source = _text(node)
        self.node = GraphNode(kind="test" if is_test else "function", key=f"{path}::{self.name}")
        self.requests: list[tuple[str, str, int]] = []
        self.unresolved: list[int] = []
        self.calls: dict[str, int] = {}
        self.strings_read: dict[str, int] = {}
        for item in _walk(node):
            self._visit(item)

    def _visit(self, item: Node) -> None:
        line = item.start_point[0] + 1
        if item.type == "subscript":
            for key in item.children_by_field_name("subscript"):
                if (name := _string(key)) is not None:
                    self.strings_read.setdefault(name, key.start_point[0] + 1)
        if item.type != "call":
            return
        function = item.child_by_field_name("function")
        arguments = item.child_by_field_name("arguments")
        if function is None or arguments is None:
            return
        first = arguments.named_children[0] if arguments.named_children else None
        if function.type == "identifier":
            self.calls.setdefault(_text(function), line)
            return
        attribute = _text(function.child_by_field_name("attribute"))
        self.calls.setdefault(attribute, line)
        if attribute not in openapi.METHODS or first is None:
            return
        value = _string(first)
        if value is not None and ("/" in value):
            self.requests.append((attribute.upper(), value, line))
        elif value is not None and attribute == "get":
            self.strings_read.setdefault(value, line)
        elif value is None and HTTP_NAMES.search(_text(function.child_by_field_name("object"))):
            self.unresolved.append(line)

    def at(self, line: int) -> CodeLocation:
        return CodeLocation(path=self.path, line=line, symbol=self.name)


def _functions(root: Path) -> Iterator[_Function]:
    for file in sorted(root.rglob("*.py")):
        relative = PurePosixPath(file.relative_to(root).as_posix())
        if SKIPPED & set(relative.parts) or file.is_symlink():
            continue
        in_tests = "tests" in relative.parts or relative.name.startswith("test_")
        pending = [PARSER.parse(file.read_bytes()).root_node]
        while pending:
            node = pending.pop()
            pending.extend(node.children)
            if node.type == "function_definition":
                name = _text(node.child_by_field_name("name"))
                yield _Function(str(relative), node, in_tests and name.startswith("test"))


def function_sources(root: Path) -> dict[str, str]:
    """The source of every function outside the tests, by graph key."""
    return {f.node.key: f.source for f in _functions(root) if f.node.kind == "function"}


def _match(method: str, url: str, operations: dict[str, Any]) -> str | None:
    path = re.sub(r"^https?://[^/]+", "", url).split("?")[0]
    matches = []
    for operation in operations:
        operation_method, template = operation.split(" ", 1)
        if operation_method == method and re.search(openapi.path_pattern(template), path):
            matches.append(operation)
    # Prefer the longest template, and one without parameters over one with them.
    return max(matches, key=lambda m: (m.count("/"), -m.count("{")), default=None)


def _names_its_path(url: str) -> bool:
    """Whether the code itself says which resource is called, such as f"{base}/orders/{number}"."""
    path = re.sub(r"^(https?://[^/]+|\{\})", "", url).lstrip("/")
    return bool(path) and "{}" not in path.split("/")[0]


def map_repository(root: Path, document: dict[str, Any], provider: str) -> RepositoryMap:
    operations = openapi.operations(document)
    functions = list(_functions(root))
    by_name: dict[str, list[_Function]] = defaultdict(list)
    for function in functions:
        by_name[function.name].append(function)

    edges: list[GraphEdge] = []
    unresolved: list[CodeLocation] = []
    endpoints: dict[str, set[str]] = {}
    provider_node = GraphNode(kind="provider", key=provider)
    for function in functions:
        module = GraphNode(kind="module", key=function.path)
        edges.append(GraphEdge(source=module, target=function.node, kind="contains"))
        unresolved += [function.at(line) for line in function.unresolved]
        found = endpoints.setdefault(function.node.key, set())
        for method, url, line in function.requests:
            operation = _match(method, url, operations)
            if operation is None:
                # A path that is known but not in this document belongs to another API.
                if not _names_its_path(url):
                    unresolved.append(function.at(line))
                continue
            found.add(operation)
            endpoint = GraphNode(kind="endpoint", key=operation)
            edges.append(GraphEdge(source=provider_node, target=endpoint, kind="contains"))
            edges.append(
                GraphEdge(
                    source=function.node, target=endpoint, kind="calls", location=function.at(line)
                )
            )

    for function in functions:
        reachable = {op: FIELD_CONFIDENCE for op in endpoints[function.node.key]}
        for name, line in function.calls.items():
            for callee in by_name[name]:
                if callee is function or callee.node.kind == "test":
                    continue
                for operation in endpoints[callee.node.key]:
                    reachable.setdefault(operation, INDIRECT_CONFIDENCE)
                edges.append(
                    GraphEdge(
                        source=function.node,
                        target=callee.node,
                        kind="validates" if function.node.kind == "test" else "calls",
                        confidence=CALL_CONFIDENCE / len(by_name[name]),
                        location=function.at(line),
                    )
                )
        for operation, confidence in reachable.items():
            for field in openapi.field_names(operations[operation]) & set(function.strings_read):
                target = GraphNode(kind="field", key=f"{operation}#{field}")
                edges.append(
                    GraphEdge(
                        source=GraphNode(kind="endpoint", key=operation),
                        target=target,
                        kind="contains",
                    )
                )
                edges.append(
                    GraphEdge(
                        source=function.node,
                        target=target,
                        kind="depends_on",
                        confidence=confidence,
                        location=function.at(function.strings_read[field]),
                    )
                )

    unique = {(e.source, e.target, e.kind): e for e in reversed(edges)}
    nodes = {node for edge in unique.values() for node in (edge.source, edge.target)}
    return RepositoryMap(
        nodes=sorted(nodes, key=lambda n: (n.kind, n.key)),
        edges=list(reversed(unique.values())),
        unresolved=unresolved,
    )
