"""Calls providers through Sprites connectors, so Fireplace needs no key for them.

Connectors only answer requests from inside a Sprite that their access policy allows. One Sprite is
set aside for this. It never runs repository code, and the connectors are its only way out.
"""

import json
import time
import uuid
from typing import Any

import httpx2

from fireplace.runtime.sprites import API_URL, API_VERSION, _error_code, network_rules

GATEWAY_URL = "http://sprite.internal/v1/gateway"
# Everything else is dropped, above all the placeholder keys that client libraries insist on.
FORWARDED = {
    "accept",
    "anthropic-beta",
    "anthropic-version",
    "content-type",
    "x-github-api-version",
    "x-pinecone-api-version",
}
SCRIPT = 'curl "$@"; code=$?; rm -f "$0"; exit $code'
CURL_TIMED_OUT = 28
BUSY = (409, 429)  # refused before anything ran, for example while another run uses the Sprite
BUSY_ATTEMPTS = 10


class GatewayTransport(httpx2.BaseTransport):
    """Lets any httpx2 client send its requests from inside the gateway Sprite."""

    def __init__(
        self, token: str, sprite: str, *, transport: httpx2.BaseTransport | None = None
    ) -> None:
        self._url = f"{API_URL}/{sprite}"
        self._client = httpx2.Client(
            headers={"Authorization": f"Bearer {token}", "Sprites-Api-Version": API_VERSION},
            timeout=httpx2.Timeout(60, connect=15),
            transport=transport,
        )

    def _call(self, method: str, path: str, **kwargs: Any) -> httpx2.Response:
        for attempt in range(1, BUSY_ATTEMPTS + 1):
            response = self._client.request(method, self._url + path, **kwargs)
            if response.status_code not in BUSY or attempt == BUSY_ATTEMPTS:
                break
            time.sleep(min(attempt * 0.5, 3))
        if response.is_error:
            try:
                code = _error_code(response.json())
            except ValueError:
                code = "unknown_error"
            # A connection error, so that client libraries wait and try again.
            raise httpx2.ConnectError(f"gateway Sprite: {code} (HTTP {response.status_code})")
        return response

    def block_other_traffic(self) -> None:
        self._call("POST", "/policy/network", json={"rules": network_rules([])})

    def handle_request(self, request: httpx2.Request) -> httpx2.Response:
        url = str(request.url)
        if not url.startswith(f"{GATEWAY_URL}/"):
            raise httpx2.UnsupportedProtocol("only connectors can be called through the gateway")
        limits = request.extensions.get("timeout", {})
        seconds = int(limits.get("read") or 60)
        body = request.read()
        file = f"/tmp/request-{uuid.uuid4().hex}"
        command = ["curl", "-sS", "-g", "-m", str(seconds), "-X", request.method, "--url", url]
        for name, value in request.headers.items():
            if name.lower() in FORWARDED:
                command += ["-H", f"{name}: {value}"]
        if body:
            self._call(
                "PUT",
                "/fs/write",
                params={"path": file},
                content=body,
                headers={"Content-Type": "application/octet-stream"},
            )
            command += ["--data-binary", f"@{file}"]
        command += ["-w", "\n%{http_code} %{content_type}\n%header{retry-after}\n%{redirect_url}"]
        response = self._call(
            "POST",
            "/exec",
            json={
                "argv": ["sh", "-c", SCRIPT, file, *command[1:]],
                "timeout_ms": (seconds + 15) * 1000,
                "stream": False,
            },
            timeout=httpx2.Timeout(seconds + 60, connect=15),
        )
        return self._read(response.text)

    @staticmethod
    def _read(text: str) -> httpx2.Response:
        for line in text.splitlines():
            event = json.loads(line) if line.strip() else {}
            if event.get("type") != "exec":
                continue
            if event["exit_status"] == CURL_TIMED_OUT:
                raise httpx2.ReadTimeout("the connector did not answer in time")
            if event["exit_status"] != 0:
                raise httpx2.ConnectError(f"curl failed with exit code {event['exit_status']}")
            content, status, retry_after, location = event["stdout"].rsplit("\n", 3)
            code, _, content_type = status.partition(" ")
            headers = {"Content-Type": content_type}
            if retry_after:
                headers["Retry-After"] = retry_after
            if location:
                headers["Location"] = location
            return httpx2.Response(int(code), headers=headers, content=content.encode())
        raise httpx2.ConnectError("the gateway Sprite gave no result")

    def close(self) -> None:
        self._client.close()


class Gateway:
    """The connectors that one Sprite may use."""

    def __init__(
        self, token: str, sprite: str, *, transport: httpx2.BaseTransport | None = None
    ) -> None:
        sender = GatewayTransport(token, sprite, transport=transport)
        sender.block_other_traffic()
        self.client = httpx2.Client(transport=sender, timeout=60)
        response = self.client.get(f"{GATEWAY_URL}/list")
        response.raise_for_status()
        self.connectors: dict[str, str] = {
            item["provider"]: item["gateway_base_url"] for item in response.json()["connections"]
        }
