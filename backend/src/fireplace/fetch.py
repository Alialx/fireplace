"""Downloads API specifications from addresses that are not trusted."""

import ipaddress
import socket
import time
from collections.abc import Callable
from urllib.parse import urljoin

import httpx

MAX_BYTES = 10_000_000
MAX_SECONDS = 60
MAX_REDIRECTS = 3
NAT64 = ipaddress.ip_network("64:ff9b::/96")  # leads to any IPv4 address, private ones included

Resolver = Callable[[str, int], list[str]]


class FetchError(Exception):
    """The message is safe to store and show."""


def resolve(host: str, port: int) -> list[str]:
    try:
        found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError:
        raise FetchError("the host name could not be resolved") from None
    return [str(entry[4][0]) for entry in found]


def is_public(address: str) -> bool:
    parsed = ipaddress.ip_address(address)
    return parsed.is_global and not parsed.is_multicast and parsed not in NAT64


def check_url(address: str) -> httpx.URL:
    try:
        url = httpx.URL(address)
    except httpx.InvalidURL:
        raise FetchError("the address is not valid") from None
    if url.scheme != "https" or not url.host or url.userinfo:
        raise FetchError("the address must start with https:// and hold no user name or password")
    return url


def fetch(
    address: str,
    *,
    resolver: Resolver = resolve,
    transport: httpx.BaseTransport | None = None,
) -> str:
    """Download a text file, refusing private addresses, large files and slow servers."""
    deadline = time.monotonic() + MAX_SECONDS
    # Proxy settings are ignored, because a proxy would look the host up again.
    with httpx.Client(transport=transport, trust_env=False, timeout=15) as client:
        for _ in range(MAX_REDIRECTS + 1):
            url = check_url(address)
            addresses = resolver(url.host, url.port or 443)
            if not addresses or not all(is_public(item) for item in addresses):
                raise FetchError("the address is not on the public internet")
            # Connect to the address that was checked, so a second lookup can't give another one.
            # The certificate is still checked against the host name.
            request = client.build_request(
                "GET",
                url.copy_with(host=addresses[0]),
                headers={"Host": url.netloc.decode("ascii"), "Accept-Encoding": "identity"},
                extensions={"sni_hostname": url.raw_host.decode("ascii")},
            )
            try:
                response = client.send(request, stream=True)
                try:
                    if response.has_redirect_location:
                        address = urljoin(str(url), response.headers["Location"])
                        continue
                    if response.status_code != 200:
                        raise FetchError(f"the server answered with HTTP {response.status_code}")
                    body = bytearray()
                    for chunk in response.iter_bytes():
                        body += chunk
                        if len(body) > MAX_BYTES:
                            raise FetchError("the file is too large")
                        if time.monotonic() > deadline:
                            raise FetchError("the download took too long")
                finally:
                    response.close()
            except httpx.HTTPError as error:
                raise FetchError(f"the download failed: {type(error).__name__}") from None
            try:
                return body.decode("utf-8")
            except UnicodeDecodeError:
                raise FetchError("the file is not text") from None
    raise FetchError("there were too many redirects")
