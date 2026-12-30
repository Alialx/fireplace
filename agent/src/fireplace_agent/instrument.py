"""Rewrites a copy of JavaScript and TypeScript code so that it sees API responses in a new format.

Tests fake responses in many ways: a stubbed `fetch`, a mocked axios, a client passed as an
argument. Replacing any of those would miss the others, so the code's own requests are wrapped
where they are made. Every line keeps its number, and the repository itself is never changed.
"""

import re
from collections.abc import Collection
from pathlib import Path

from tree_sitter import Node

from fireplace_agent.source import LANGUAGES, TESTS, parse, read, source_files

SHIM = Path(__file__).with_name("contract_shim.cjs")
SUFFIXES = {end for end, (name, _) in LANGUAGES.items() if name in ("JavaScript", "TypeScript")}
REQUESTS = re.compile(r"fetch|axios|request|^\$?(get|post|put|patch|delete|head|got|ky)$", re.I)
NAME = "__fireplace"
# A function declaration at the end can be used in the whole file, in every kind of module.
LOADER = (
    "\nfunction {name}(...values{rest}){any} {{ return ({root}).process.getBuiltinModule("
    '"module").createRequire("/")({shim}).call(...values); }}\n'
)


def _render(node: Node, source: bytes, own: Collection[str]) -> bytes:
    """The source of a node, with every request inside it wrapped."""

    def copy(start: int, end: int, children: list[Node]) -> bytes:
        result, at = b"", start
        for child in children:
            result += source[at : child.start_byte] + _render(child, source, own)
            at = child.end_byte
        return result + source[at:end]

    whole = copy(node.start_byte, node.end_byte, node.children)
    if node.type != "call_expression":
        return whole
    function, arguments = (node.child_by_field_name(name) for name in ("function", "arguments"))
    if function is None or arguments is None or arguments.type != "arguments":
        return whole
    waits = b""
    if function.type == "await_expression":  # how `await client.get<Order>(url)` is parsed
        waits, function = b"await ", function.named_children[0]
    values = copy(arguments.start_byte + 1, arguments.end_byte - 1, arguments.children[1:-1])
    if function.type == "identifier":
        name = function.text or b""
        target, key = name, b"null"
    elif function.type == "member_expression":
        owner = function.child_by_field_name("object")
        member = function.child_by_field_name("property")
        optional = any(child.type == "optional_chain" for child in function.children)
        if owner is None or member is None or owner.type == "super" or optional:
            return whole
        if member.type != "property_identifier":  # a private #name can't be used from outside
            return whole
        name = member.text or b""
        target, key = _render(owner, source, own), b'"' + name + b'"'
    else:
        return whole
    label = name.decode()
    if not REQUESTS.search(label):
        return whole
    is_own = b"true" if label in own else b"false"
    # Lines between the parts, as in a chain of calls, must be kept.
    lines = b"\n" * (whole.count(b"\n") - target.count(b"\n") - values.count(b"\n"))
    return (
        waits + NAME.encode() + b"(" + target + b"," + lines + key + b", [" + values + b'], "'
        + name + b'", ' + is_own + b")"
    )  # fmt: skip


def instrument(root: Path, shim: str) -> dict[str, bytes]:
    """New content for each file outside the tests that makes requests. `shim` is where it is."""
    own = {function.name for function in read(root).functions}
    changed = {}
    for path, file in source_files(root):
        if file.suffix not in SUFFIXES or TESTS.search(path) or ".config." in file.name:
            continue
        source = file.read_bytes()
        tree = parse(file.suffix, source)
        result = source[: tree.start_byte] + _render(tree, source, own) + source[tree.end_byte :]
        if result == source:
            continue
        typed = LANGUAGES[file.suffix][0] == "TypeScript"
        loader = LOADER.format(
            name=NAME,
            rest=": any[]" if typed else "",
            any=": any" if typed else "",
            root="globalThis as any" if typed else "globalThis",
            shim=f'"{shim}"',
        )
        changed[path] = result + loader.encode()
    return changed
