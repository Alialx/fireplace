"""Calls providers through Sprites connectors, so Fireplace needs no key for them.

Connectors only answer requests from inside a Sprite that their access policy allows. That is the
Sprite Fireplace runs in. It never runs repository code.
"""

from pathlib import Path

import httpx2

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


def inside_sprite() -> bool:
    return Path("/.sprite").is_dir()


class GatewayTransport(httpx2.BaseTransport):
    """Lets any httpx2 client call connectors, and nothing else."""

    def __init__(self, transport: httpx2.BaseTransport | None = None) -> None:
        self._transport = transport or httpx2.HTTPTransport()

    def handle_request(self, request: httpx2.Request) -> httpx2.Response:
        if not str(request.url).startswith(f"{GATEWAY_URL}/"):
            raise httpx2.UnsupportedProtocol("only connectors can be called through the gateway")
        kept = {name: value for name, value in request.headers.items() if name in FORWARDED}
        return self._transport.handle_request(
            httpx2.Request(
                request.method,
                request.url,
                headers=kept,
                content=request.read(),
                extensions=request.extensions,
            )
        )

    def close(self) -> None:
        self._transport.close()


class Gateway:
    """The connectors that this Sprite may use."""

    def __init__(self, *, transport: httpx2.BaseTransport | None = None) -> None:
        self.client = httpx2.Client(transport=GatewayTransport(transport), timeout=60)
        response = self.client.get(f"{GATEWAY_URL}/list")
        response.raise_for_status()
        self.connectors: dict[str, str] = {
            item["provider"]: item["gateway_base_url"] for item in response.json()["connections"]
        }
