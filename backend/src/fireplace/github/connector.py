"""Uses GitHub through a Sprites connector, in place of the GitHub App.

A connector acts as the person who set it up, and can reach everything they can. GitHub does not
narrow that down, so this class does: listed repositories only, and only the writes that opening a
pull request takes.
"""

import re
from collections.abc import Collection
from typing import Any

import httpx
import httpx2

ARCHIVE_HOST = "codeload.github.com"
BRANCHES = "refs/heads/fireplace/"
WRITES = {
    "POST": re.compile(r"/(git/trees|git/commits|git/refs|pulls)"),
    "PATCH": re.compile(r"/git/refs/heads/fireplace/[\w-]+"),
}


class NotAllowed(Exception):
    pass


class GitHubConnector:
    def __init__(
        self,
        client: httpx2.Client,
        address: str,
        allowed: Collection[str],
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._client = client
        self._address = address
        self._allowed = {name.lower(): name for name in allowed}
        self._transport = transport

    def _check(self, method: str, path: str, body: Any) -> None:
        found = re.fullmatch(r"/repos/([\w.-]+/[\w.-]+)(/[^?#]*)?(\?[^#]*)?", path)
        if not found or found[1].lower() not in self._allowed or ".." in path or "%" in path:
            raise NotAllowed("this repository is not in FIREPLACE_GITHUB_REPOSITORIES")
        if method == "GET":
            return
        rest = found[2] or ""
        pattern = WRITES.get(method)
        if pattern is None or not pattern.fullmatch(rest) or found[3]:
            raise NotAllowed(f"Fireplace does not send {method} requests to this address")
        if rest == "/git/refs" and not str((body or {}).get("ref", "")).startswith(BRANCHES):
            raise NotAllowed("Fireplace only creates branches that start with fireplace/")

    def request(
        self, method: str, path: str, token: str | None = None, **kwargs: Any
    ) -> httpx.Response:
        self._check(method, path, kwargs.get("json"))
        answer = self._client.request(
            method,
            self._address + path,
            headers={
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
            **kwargs,
        )
        # The rest of Fireplace expects the older httpx, as the GitHub App uses it.
        request = httpx.Request(method, f"https://api.github.com{path}")
        if answer.status_code == 302 and method == "GET":
            return self._download(answer.headers.get("Location", ""))
        response = httpx.Response(answer.status_code, content=answer.content, request=request)
        response.raise_for_status()
        return response

    def _download(self, address: str) -> httpx.Response:
        """Fetch an archive from its temporary address, which needs no credentials."""
        url = httpx.URL(address)
        if url.scheme != "https" or url.host != ARCHIVE_HOST:
            raise NotAllowed("GitHub sent an unexpected address for the archive")
        with httpx.Client(transport=self._transport, timeout=60) as client:
            response = client.get(url)
        if response.is_error:  # the usual error would show the address, which works for anyone
            raise httpx.TransportError(f"the archive download failed: HTTP {response.status_code}")
        return response

    def repositories(self) -> list[dict[str, Any]]:
        return [{"full_name": name} for name in self._allowed.values()]

    def token_for(self, full_name: str) -> str:
        """Check that pull requests are possible. The connector holds the actual token."""
        found = self.request("GET", f"/repos/{full_name}").json()
        if not found.get("permissions", {}).get("push"):
            raise NotAllowed("the connector's account can't write to this repository")
        return "held-by-the-connector"
