"""A pytest plugin that makes a repository's own tests see responses in the new API format.

Runs inside a workspace with the repository's Python, so it uses only the standard library.
"""

import json
import os
import re
from typing import Any

SAMPLES = {"string": "sample", "integer": 1, "number": 1.0, "boolean": True, "array": []}


def _sample(schema: dict[str, Any]) -> Any:
    if schema.get("type") == "object" or schema.get("properties"):
        properties = schema.get("properties", {})
        return {name: _sample(properties.get(name, {})) for name in schema.get("required", [])}
    return SAMPLES.get(schema.get("type", ""))


def _carry(value: Any, kind: str | None, schema: dict[str, Any]) -> Any:
    """Data in the new shape, keeping the old value where exactly one place fits its type."""
    if schema.get("type") == kind:
        return value
    result = _sample(schema)
    if isinstance(result, dict):
        fits = [name for name in result if schema["properties"][name].get("type") == kind]
        if len(fits) == 1:
            result[fits[0]] = value
    return result


def _convert(value: Any, old: dict[str, Any], new: dict[str, Any]) -> Any:
    """The same value as the new type, for example 7 as "7"."""
    before, after = old.get("type"), new.get("type")
    if value is None or before is None or after is None or before == after:
        return value
    if after == "string":
        return value if isinstance(value, str) else json.dumps(value)
    if after in ("integer", "number") and not isinstance(value, (list, dict)):
        try:
            return int(value) if after == "integer" else float(value)
        except ValueError:
            return SAMPLES[after]
    return _carry(value, before, new) if after == "object" else value


def conform(value: Any, old: dict[str, Any], new: dict[str, Any]) -> Any:
    """Change data from the old schema to the new one. Data already in the new format is kept."""
    if isinstance(value, list):
        return [conform(item, old.get("items", {}), new.get("items", {})) for item in value]
    if not isinstance(value, dict):
        return _convert(value, old, new)
    if not new.get("properties"):
        return value
    before, after = old.get("properties", {}), new["properties"]
    removed = [name for name in value if name in before and name not in after]
    added = [name for name in new.get("required", []) if name not in before and name not in value]
    result = {
        name: conform(item, before.get(name, {}), after.get(name, {}))
        for name, item in value.items()
        if name not in removed
    }
    for name in added:
        # One field out and one in looks like a rename or a move, so keep the value.
        if len(removed) == len(added) == 1:
            old_field = before[removed[0]]
            result[name] = _carry(value[removed[0]], old_field.get("type"), after[name])
        else:
            result[name] = _sample(after[name])
    return result


def _adapt(method: str, url: str, content: bytes, rules: list[dict[str, Any]]) -> bytes | None:
    path = re.sub(r"^https?://[^/]+", "", url).split("?")[0]
    for rule in rules:
        if rule["method"] == method and re.search(rule["pattern"], path):
            try:
                return json.dumps(conform(json.loads(content), rule["old"], rule["new"])).encode()
            except ValueError:
                return None
    return None


def pytest_configure() -> None:
    with open(os.environ["FIREPLACE_CONTRACT"], encoding="utf-8") as file:
        rules = json.load(file)
    try:
        import httpx
    except ImportError:
        pass
    else:
        original = httpx.Response.json

        def httpx_json(self: Any, **kwargs: Any) -> Any:
            request = self._request
            if request is not None and self.is_success:
                body = _adapt(request.method, str(request.url), self.content, rules)
                if body is not None:
                    return json.loads(body, **kwargs)
            return original(self, **kwargs)

        httpx.Response.json = httpx_json  # type: ignore[method-assign]
    try:
        import requests  # type: ignore[import-untyped]
    except ImportError:
        return
    original_json = requests.Response.json

    def requests_json(self: Any, **kwargs: Any) -> Any:
        if self.request is not None and self.ok:
            body = _adapt(self.request.method, self.request.url, self.content, rules)
            if body is not None:
                return json.loads(body, **kwargs)
        return original_json(self, **kwargs)

    requests.Response.json = requests_json
