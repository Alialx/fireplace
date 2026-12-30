"""Workspaces on Fly.io Sprites 2, through its HTTP API.

The official Python client has no fork operation, which every job here depends on.
"""

import asyncio
import json
import time
import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Any, Self

import httpx

from fireplace.runtime.base import ExecResult

API_URL = "https://api.sprites.dev/v1/sprites"
API_VERSION = "2026-12-01"
MAX_EXEC_SECONDS = 600
MAX_ATTEMPTS = 4
SLOT_SECONDS = 20  # a deleted Sprite counts toward the plan's limit for a moment longer


class SpritesError(Exception):
    def __init__(self, code: str, status: int | None = None) -> None:
        super().__init__(f"{code} (HTTP {status})" if status else code)
        self.code = code
        self.status = status


def _error_code(body: Any) -> str:
    error = body.get("error") if isinstance(body, dict) else None
    if isinstance(error, dict):
        error = error.get("code")
    elif error and isinstance(body.get("code"), str):
        error = body["code"]  # then `error` is a sentence
    return str(error or "unknown_error")


def network_rules(allowed_hosts: Sequence[str]) -> list[dict[str, str]]:
    """Any rule makes a Sprite deny everything it doesn't allow. No rules would allow it all."""
    if not allowed_hosts:
        return [{"domain": "*", "action": "deny"}]
    return [{"domain": host, "action": "allow"} for host in allowed_hosts]


class SpritesRuntime:
    def __init__(
        self,
        token: str,
        *,
        max_cpus: int = 2,
        max_ram_gb: int = 4,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._config = {"max_cpus": max_cpus, "max_ram_gb": max_ram_gb}
        self._client = httpx.AsyncClient(
            headers={"Authorization": f"Bearer {token}", "Sprites-Api-Version": API_VERSION},
            timeout=httpx.Timeout(300, connect=15),
            transport=transport,
        )
        self._destroyed_at = float("-inf")

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self._client.aclose()

    async def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            response = await self._client.request(method, API_URL + path, **kwargs)
            while response.status_code == 402 and time.monotonic() < (
                self._destroyed_at + SLOT_SECONDS
            ):
                await asyncio.sleep(1)
                response = await self._client.request(method, API_URL + path, **kwargs)
            if response.status_code != 429 or attempt == MAX_ATTEMPTS:
                break
            await asyncio.sleep(min(float(response.headers.get("Retry-After", 2)), 60))
        if response.is_error:
            try:
                body = response.json()
            except ValueError:
                body = None
            raise SpritesError(_error_code(body), response.status_code)
        return response

    async def _events(self, path: str, body: dict[str, Any], **kwargs: Any) -> list[dict[str, Any]]:
        """Read a streamed reply. A failure can arrive as an event after a 200 status."""
        response = await self._request("POST", path, json=body, **kwargs)
        events = [json.loads(line) for line in response.text.splitlines() if line.strip()]
        for event in events:
            if event.get("error"):
                raise SpritesError(_error_code(event))
        return events

    async def create(self, name: str, *, allowed_hosts: Sequence[str]) -> None:
        # Created stopped, so nothing runs before the network policy is in place.
        await self._request("POST", "", json={"name": name, "start": False, "config": self._config})
        try:
            rules = network_rules(allowed_hosts)
            await self._request("POST", f"/{name}/policy/network", json={"rules": rules})
        except BaseException:
            await self.destroy(name)
            raise

    async def exec(
        self,
        name: str,
        argv: Sequence[str],
        *,
        cwd: str | None = None,
        timeout_seconds: float = 300,
    ) -> ExecResult:
        if timeout_seconds > MAX_EXEC_SECONDS:
            raise ValueError(f"a Sprite command can run for at most {MAX_EXEC_SECONDS} seconds")
        body: dict[str, Any] = {
            "argv": list(argv),
            "timeout_ms": int(timeout_seconds * 1000),
            "stream": False,
        }
        if cwd is not None:
            body["dir"] = cwd
        timeout = httpx.Timeout(timeout_seconds + 120, connect=15)
        for event in await self._events(f"/{name}/exec", body, timeout=timeout):
            if event.get("type") == "exec":
                return ExecResult(
                    exit_code=event["exit_status"],
                    stdout=event.get("stdout", ""),
                    stderr=event.get("stderr", ""),
                )
        raise SpritesError("no_exit_status")

    async def write_file(self, name: str, path: str, data: bytes) -> None:
        await self._request(
            "PUT",
            f"/{name}/fs/write",
            params={"path": path},
            content=data,
            headers={"Content-Type": "application/octet-stream"},
        )

    async def checkpoint(self, name: str) -> str:
        checkpoint_id = f"cp-{uuid.uuid4().hex}"
        await self._events(f"/{name}/checkpoint", {"id": checkpoint_id})
        return checkpoint_id

    async def names(self) -> list[str]:
        response = await self._request("GET", "")
        return [sprite["name"] for sprite in response.json()["sprites"]]

    async def created(self, prefix: str) -> dict[str, datetime]:
        """When each Sprite whose name starts with `prefix` was created."""
        params = {"prefix": prefix, "max_results": 500}
        response = await self._request("GET", "", params=params)
        return {
            sprite["name"]: datetime.fromisoformat(sprite["created_at"])
            for sprite in response.json()["sprites"]
        }

    async def fork(self, name: str, checkpoint_id: str, new_name: str) -> None:
        await self._events(f"/{name}/fork", {"id": checkpoint_id, "new_sprite_name": new_name})

    async def destroy(self, name: str) -> None:
        try:
            await self._request("DELETE", f"/{name}")
            self._destroyed_at = time.monotonic()
        except SpritesError as error:
            if error.status != 404:
                raise
