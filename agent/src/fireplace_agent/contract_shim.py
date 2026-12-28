"""A pytest plugin that makes a repository's own tests see responses in the new API format.

Runs inside a workspace with the repository's Python, so it uses only the standard library.
"""

import json
import os
import re
from typing import Any

SAMPLES = {"string": "sample", "integer": 1, "number": 1.0, "boolean": True, "array": []}


def conform(value: Any, old: dict[str, Any], new: dict[str, Any]) -> Any:
    """Drop fields the new schema removed and add the required ones it introduced."""
    if isinstance(value, list):
        return [conform(item, old.get("items", {}), new.get("items", {})) for item in value]
    if not isinstance(value, dict) or not new.get("properties"):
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
        kind = after[name].get("type")
        # One field out and one of the same type in looks like a rename, so keep the value.
        if len(removed) == len(added) == 1 and before[removed[0]].get("type") == kind:
            result[name] = value[removed[0]]
        else:
            result[name] = {} if kind == "object" else SAMPLES.get(kind)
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
