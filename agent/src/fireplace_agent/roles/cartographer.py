"""Cartographer: maps a repository's external API usage to modules and functions.

The parser finds the functions and which of them call each other, in every language. What each one
does with the API comes from fixed rules, or from a model that read the
code. `_check_links` keeps only what the code supports.
"""

import re
from collections import defaultdict
from collections.abc import Collection, Sequence
from pathlib import Path
from typing import Any

from fireplace_agent import openapi
from fireplace_agent.contracts import (
    CodeLocation,
    FunctionLinks,
    GraphEdge,
    GraphNode,
    RepositoryMap,
)
from fireplace_agent.source import TOP_LEVEL, Code, Function, canonical, read

FIELD_CONFIDENCE = 0.95
MEMBER_CONFIDENCE = 0.85  # read as a property, which another object could have too
MODEL_CONFIDENCE = 0.8  # a model reported it, and the code names it
INDIRECT_CONFIDENCE = 0.7  # the data comes from, or goes to, another function
UNCLEAR_CONFIDENCE = 0.6  # the URL fits several operations
CALL_CONFIDENCE = 0.9  # the callee is matched by name

Requests = dict[str, dict[str, tuple[float, int]]]  # function to operation to (confidence, line)
Reads = dict[str, dict[tuple[str, str], tuple[float, int]]]  # function to (operation, field)


def function_sources(root: Path) -> dict[str, str]:
    """The source of every function outside the tests, by graph key."""
    return {f.key: f.source for f in read(root).functions if not f.is_test and f.source}


def _match(method: str | None, url: str, operations: Collection[str]) -> list[str]:
    """The operations a URL fits best. It may start with an unknown address."""
    path = re.sub(r"^(\w+://[^/]*|\{\}(?=/|$))", "", url).split("?")[0].split("#")[0]
    path = path if path.startswith("/") else f"/{path}"
    # An unknown end that is not a path segment is most likely a query.
    for candidate in (path, re.sub(r"(?<=[^/])\{\}$", "", path)):
        found = []
        for operation in operations:
            operation_method, template = operation.split(" ", 1)
            hit = re.search(openapi.path_pattern(template), candidate)
            if hit and method in (None, operation_method) and "{}" not in candidate[: hit.start()]:
                found.append(operation)
        if method is None and len(found) > 1:
            found = [operation for operation in found if operation.startswith("GET ")] or found
        if found:
            # Prefer the longest template, and one without parameters over one with them.
            rank = {operation: (operation.count("/"), -operation.count("{")) for operation in found}
            return [operation for operation in found if rank[operation] == max(rank.values())]
    return []


def _at(function: Function, line: int) -> CodeLocation:
    return CodeLocation(path=function.path, line=line, symbol=function.name)


def _names_its_path(url: str) -> bool:
    """Whether the code itself says which resource is called, such as f"{base}/orders/{number}"."""
    path = re.sub(r"^(\w+://[^/]+|\{\})", "", url).lstrip("/")
    return bool(path) and "{}" not in path.split("/")[0]


class _Calls:
    """Which functions call each other, matched by name."""

    def __init__(self, functions: Sequence[Function]) -> None:
        by_name: dict[str, list[Function]] = defaultdict(list)
        for function in functions:
            by_name[function.name].append(function)
        # (callee, line, how many functions have its name). Methods of two classes in one file can
        # share a key, and so share their calls.
        self.of: dict[str, list[tuple[Function, int, int]]] = {f.key: [] for f in functions}
        for function in functions:
            self.of[function.key] += [
                (callee, line, len(by_name[name]))
                for name, line in function.calls.items()
                for callee in by_name.get(name, [])
                if callee is not function and not callee.is_test and callee.name != TOP_LEVEL
            ]


def _find_requests(
    functions: Sequence[Function], operations: Collection[str]
) -> tuple[Requests, dict[str, list[int]]]:
    """The operations each function requests, and the lines where the URL is not known."""
    requests: Requests = {}
    unresolved: dict[str, list[int]] = {}
    for function in functions:
        found = requests.setdefault(function.key, {})
        unknown = unresolved.setdefault(function.key, [])
        unknown += function.unresolved
        for method, url, line in function.requests:
            matches = _match(method, url, operations)
            # A path that is known but not in this document belongs to another API.
            if not matches and method and not _names_its_path(url):
                unknown.append(line)
            for operation in matches:
                confidence = 1.0 if len(matches) == 1 else UNCLEAR_CONFIDENCE
                if confidence > found.get(operation, (0, 0))[0]:
                    found[operation] = (confidence, line)
    return requests, unresolved


def _find_reads(
    code: Code, requests: Requests, calls: _Calls, operations: dict[str, dict[str, Any]]
) -> Reads:
    """Fields read by a function that requests an operation, or that a caller or callee of one."""
    reachable = {
        key: {operation: confidence for operation, (confidence, _) in found.items()}
        for key, found in requests.items()
    }
    for function in code.functions:
        for callee, _, _ in calls.of[function.key]:
            for operation in requests[callee.key]:
                reachable[function.key].setdefault(operation, INDIRECT_CONFIDENCE)
    given = {key: list(found) for key, found in reachable.items()}
    for function in code.functions:
        for callee, _, _ in calls.of[function.key]:
            if not requests[callee.key]:
                for operation in given[function.key]:
                    reachable[callee.key].setdefault(operation, INDIRECT_CONFIDENCE)

    reads: Reads = {}
    for function in code.functions:
        found = reads.setdefault(function.key, {})
        for operation, confidence in reachable[function.key].items():
            for name in openapi.field_names(operations[operation]):
                if name in function.exact:
                    found[operation, name] = (
                        min(confidence, FIELD_CONFIDENCE),
                        function.exact[name],
                    )
                    continue
                for own in code.names(name) & function.members.keys():
                    line = function.members[own]
                    found[operation, name] = (min(confidence, MEMBER_CONFIDENCE), line)
    return reads


def _check_links(
    code: Code, links: Sequence[FunctionLinks], operations: dict[str, dict[str, Any]]
) -> tuple[Requests, Reads]:
    """What a model reported, without anything the code or the specification doesn't have."""
    functions: dict[str, list[Function]] = defaultdict(list)
    for function in code.functions:
        functions[function.key].append(function)
    fields = {operation: openapi.field_names(schema) for operation, schema in operations.items()}
    requests: Requests = {}
    reads: Reads = {}
    for item in links:
        key = f"{item.path}::{item.name}"
        if key not in functions:
            continue
        for operation in item.requests:
            if operation in operations:
                where = (MODEL_CONFIDENCE, functions[key][0].line)
                requests.setdefault(key, {})[operation] = where
        lines = [
            (function.line + number, canonical(line))
            for function in functions[key]
            for number, line in enumerate(function.source.splitlines())
        ]
        for read_field in item.reads:
            if read_field.field not in fields.get(read_field.operation, ()):
                continue
            names = code.names(read_field.field)
            seen = next((n for n, line in lines if any(name in line for name in names)), None)
            if seen is not None:
                target = (read_field.operation, read_field.field)
                reads.setdefault(key, {})[target] = (MODEL_CONFIDENCE, seen)
    return requests, reads


def map_repository(
    root: Path,
    document: dict[str, Any],
    provider: str,
    *,
    code: Code | None = None,
    links: Sequence[FunctionLinks] | None = None,
) -> RepositoryMap:
    """The graph of one API. `links` is what a model found, and replaces the less certain rules."""
    operations = openapi.operations(document)
    code = code or read(root)
    calls = _Calls(code.functions)
    requests, unresolved = _find_requests(code.functions, operations)
    if links is None:
        reads = _find_reads(code, requests, calls, operations)
    else:
        # The model also sees which API a client belongs to, so its answer replaces the rules'.
        found, reads = _check_links(code, links, operations)
        requests = {key: found.get(key, {}) for key in requests}
        # A wrapper that is given its path has nothing left to resolve once its callers are known.
        wrappers = {
            callee.key for function in code.functions if requests[function.key]
            for callee, _, _ in calls.of[function.key]
        }  # fmt: skip
        for key in unresolved:
            if key in wrappers or requests[key]:
                unresolved[key] = []

    edges: list[GraphEdge] = []
    provider_node = GraphNode(kind="provider", key=provider)
    nodes = {
        function.key: GraphNode(
            kind="test" if function.is_test else "function", key=function.key
        )
        for function in code.functions
    }  # fmt: skip

    def add(
        source: GraphNode,
        target: GraphNode,
        kind: str,
        confidence: float = 1,
        location: CodeLocation | None = None,
    ) -> None:
        edges.append(
            GraphEdge(
                source=source, target=target, kind=kind, confidence=confidence, location=location
            )
        )

    for function in code.functions:
        node = nodes[function.key]
        add(GraphNode(kind="module", key=function.path), node, "contains")
        for operation, (confidence, line) in requests[function.key].items():
            endpoint = GraphNode(kind="endpoint", key=operation)
            add(provider_node, endpoint, "contains")
            add(node, endpoint, "calls", confidence, _at(function, line))
        for callee, line, shared in calls.of[function.key]:
            kind = "validates" if function.is_test else "calls"
            add(node, nodes[callee.key], kind, CALL_CONFIDENCE / shared, _at(function, line))
        for (operation, name), (confidence, line) in reads.get(function.key, {}).items():
            endpoint = GraphNode(kind="endpoint", key=operation)
            target = GraphNode(kind="field", key=f"{operation}#{name}")
            add(provider_node, endpoint, "contains")
            add(endpoint, target, "contains")
            add(node, target, "depends_on", confidence, _at(function, line))

    unique = {(e.source, e.target, e.kind): e for e in reversed(edges)}
    used = {node for edge in unique.values() for node in (edge.source, edge.target)}
    return RepositoryMap(
        nodes=sorted(used, key=lambda n: (n.kind, n.key)),
        edges=list(reversed(unique.values())),
        unresolved=[
            _at(function, line) for function in code.functions for line in unresolved[function.key]
        ],
    )
