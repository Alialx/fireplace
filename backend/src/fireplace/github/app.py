"""Signs in as the GitHub App and issues short-lived tokens limited to one repository."""

import time
from pathlib import Path
from typing import Any, Protocol

import httpx
import jwt

API_URL = "https://api.github.com"
PERMISSIONS = {"contents": "write", "pull_requests": "write"}


class GitHub(Protocol):
    """A way to reach GitHub: the GitHub App, or a connector."""

    def request(
        self, method: str, path: str, token: str | None = None, **kwargs: Any
    ) -> httpx.Response: ...

    def repositories(self) -> list[dict[str, Any]]: ...

    def token_for(self, full_name: str) -> str: ...


class GitHubApp:
    def __init__(
        self, app_id: str, private_key: str, *, transport: httpx.BaseTransport | None = None
    ) -> None:
        self._app_id = app_id
        self._private_key = private_key
        self._client = httpx.Client(
            base_url=API_URL,
            headers={
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
            timeout=30,
            transport=transport,
        )

    @classmethod
    def from_file(cls, app_id: str, path: Path) -> "GitHubApp":
        return cls(app_id, path.read_text(encoding="utf-8"))

    def request(
        self, method: str, path: str, token: str | None = None, **kwargs: Any
    ) -> httpx.Response:
        if token is None:
            now = int(time.time())
            # Issued slightly in the past, to allow for a clock that runs fast.
            claims = {"iat": now - 60, "exp": now + 540, "iss": self._app_id}
            token = jwt.encode(claims, self._private_key, algorithm="RS256")
        headers = {"Authorization": f"Bearer {token}"}
        response = self._client.request(
            method, path, headers=headers, follow_redirects=True, **kwargs
        )
        response.raise_for_status()
        return response

    def _call(self, method: str, path: str, token: str | None = None, **kwargs: Any) -> Any:
        return self.request(method, path, token, **kwargs).json()

    def repositories(self) -> list[dict[str, Any]]:
        """Every repository the App is installed on."""
        found: list[dict[str, Any]] = []
        for installation in self._call("GET", "/app/installations"):
            token = self._call("POST", f"/app/installations/{installation['id']}/access_tokens")
            page = self._call("GET", "/installation/repositories?per_page=100", token["token"])
            found += page["repositories"]
        return found

    def token_for(self, full_name: str) -> str:
        """A one-hour token that can only write contents and pull requests in one repository."""
        installation = self._call("GET", f"/repos/{full_name}/installation")
        result = self._call(
            "POST",
            f"/app/installations/{installation['id']}/access_tokens",
            json={"repositories": [full_name.split("/")[1]], "permissions": PERMISSIONS},
        )
        return str(result["token"])


class Repository:
    """Reads one repository and opens pull requests in it. It has no way to merge."""

    def __init__(self, app: GitHub, full_name: str) -> None:
        self.full_name = full_name
        self._app = app
        self._token = app.token_for(full_name)

    def _call(self, method: str, path: str, **kwargs: Any) -> Any:
        url = f"/repos/{self.full_name}{path}"
        return self._app.request(method, url, self._token, **kwargs).json()

    def default_branch(self) -> str:
        return str(self._call("GET", "")["default_branch"])

    def head(self, branch: str) -> str:
        return str(self._call("GET", f"/git/ref/heads/{branch}")["object"]["sha"])

    def download(self, sha: str) -> bytes:
        """The repository at one commit, as a .tar.gz."""
        url = f"/repos/{self.full_name}/tarball/{sha}"
        return self._app.request("GET", url, self._token).content

    def commit(self, parent: str, files: dict[str, str | None], message: str) -> str:
        """Create a commit on top of `parent`. A file whose content is None is deleted."""
        base_tree = self._call("GET", f"/git/commits/{parent}")["tree"]["sha"]
        entries = [
            {"path": path, "mode": "100644", "type": "blob"}
            | ({"sha": None} if content is None else {"content": content})
            for path, content in files.items()
        ]
        tree = self._call("POST", "/git/trees", json={"base_tree": base_tree, "tree": entries})
        body = {"message": message, "tree": tree["sha"], "parents": [parent]}
        return str(self._call("POST", "/git/commits", json=body)["sha"])

    def find_pull_request(self, branch: str) -> dict[str, Any] | None:
        head = f"{self.full_name.split('/')[0]}:{branch}"
        found = self._call("GET", "/pulls", params={"head": head, "state": "all"})
        return found[0] if found else None

    def open_pull_request(
        self, *, branch: str, base: str, commit: str, title: str, body: str
    ) -> dict[str, Any]:
        """Open a pull request, or return the one this branch already has."""
        existing = self.find_pull_request(branch)
        if existing:
            return existing
        try:
            ref = {"ref": f"refs/heads/{branch}", "sha": commit}
            self._call("POST", "/git/refs", json=ref)
        except httpx.HTTPStatusError as error:
            if error.response.status_code != 422:  # 422: left by an attempt that stopped here
                raise
            update = {"sha": commit, "force": True}
            self._call("PATCH", f"/git/refs/heads/{branch}", json=update)
        pull = {"title": title, "head": branch, "base": base, "body": body}
        result: dict[str, Any] = self._call("POST", "/pulls", json=pull)
        return result
