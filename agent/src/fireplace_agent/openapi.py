"""Reads the parts of an OpenAPI document that Fireplace needs."""

import json
import re
from pathlib import Path
from typing import Any

import yaml

METHODS = ("get", "post", "put", "patch", "delete", "head", "options")
MAX_DEPTH = 12
MAX_VALUES = 2_000_000
LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)  # much faster, when it is available


def _check_size(document: Any) -> None:
    """YAML can repeat a part by name, so a small file can describe an enormous document."""
    pending, count = [document], 0
    while pending:
        value = pending.pop()
        count += 1
        if count > MAX_VALUES:
            raise ValueError("the document is too large")
        if isinstance(value, dict):
            pending.extend(value.values())
        elif isinstance(value, list):
            pending.extend(value)


def parse(text: str) -> dict[str, Any]:
    """Read a JSON or YAML document. The result only holds what JSON can, so keys are strings."""
    try:
        document = json.loads(text)
    except ValueError:
        try:
            document = yaml.load(text, Loader=LOADER)  # a safe loader
        except (yaml.YAMLError, RecursionError):
            raise ValueError("this is not valid JSON or YAML") from None
        _check_size(document)
        try:
            document = json.loads(json.dumps(document, default=str))
        except (TypeError, RecursionError):
            raise ValueError("the document can't be written as JSON") from None
    except RecursionError:
        raise ValueError("the document is nested too deeply") from None
    if not isinstance(document, dict) or not isinstance(document.get("paths"), dict):
        raise ValueError("this is not an OpenAPI document")
    return document


def load(path: str | Path) -> dict[str, Any]:
    return parse(Path(path).read_text(encoding="utf-8"))


def resolve(document: dict[str, Any], schema: Any, depth: int = 0) -> dict[str, Any]:
    """Expand local references into {type, properties, required, items}, to a fixed depth."""
    if not isinstance(schema, dict) or depth > MAX_DEPTH:
        return {}
    reference = schema.get("$ref")
    if isinstance(reference, str):
        target: Any = document
        for part in reference.removeprefix("#/").split("/"):
            target = target.get(part.replace("~1", "/").replace("~0", "~"), {})
        return resolve(document, target, depth + 1)
    result: dict[str, Any] = {"type": schema.get("type"), "properties": {}, "required": []}
    for part in schema.get("allOf", []):
        inner = resolve(document, part, depth + 1)
        result["properties"] |= inner.get("properties", {})
        result["required"] += inner.get("required", [])
    for name, child in schema.get("properties", {}).items():
        result["properties"][name] = resolve(document, child, depth + 1)
    result["required"] += schema.get("required", [])
    if "items" in schema:
        result["items"] = resolve(document, schema["items"], depth + 1)
    return result


def operations(document: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Map 'GET /path/{id}' to the schema of its successful JSON response."""
    found = {}
    for path, item in document["paths"].items():
        for method in METHODS:
            if method not in item:
                continue
            schema: dict[str, Any] = {}
            for status, response in item[method].get("responses", {}).items():
                if str(status).startswith("2"):
                    body = response.get("content", {}).get("application/json", {})
                    schema = resolve(document, body.get("schema"))
                    break
            found[f"{method.upper()} {path}"] = schema
    return found


def field_names(schema: dict[str, Any]) -> set[str]:
    names = set(schema.get("properties", {}))
    for child in [*schema.get("properties", {}).values(), schema.get("items", {})]:
        names |= field_names(child) if child else set()
    return names


def path_pattern(path: str) -> str:
    """A regular expression for the path. The end is matched, so a base path may come first."""
    parts = re.split(r"\{[^}]*\}", path)
    return "[^/]+".join(re.escape(part) for part in parts) + r"/?$"
