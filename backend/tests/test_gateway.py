import asyncio
import json
import os
import time
from typing import Any

import httpx
import httpx2
import pytest

from fireplace.check import describe
from fireplace.config import Settings
from fireplace.github.app import Repository
from fireplace.github.connector import GitHubConnector, NotAllowed
from fireplace.memory import MemoryRecord
from fireplace.memory.pinecone_store import PineconeConnector
from fireplace.runtime.gateway import GATEWAY_URL, Gateway, inside_sprite
from fireplace.services import Services

CONNECTORS = [
    {"provider": name, "gateway_base_url": f"{GATEWAY_URL}/{name}/id"}
    for name in ("anthropic", "github", "pinecone")
]
MESSAGE = {
    "id": "m",
    "type": "message",
    "role": "assistant",
    "model": "claude-haiku-5-5",
    "content": [{"type": "text", "text": "OK\n\nstill é"}],
    "stop_reason": "end_turn",
    "stop_sequence": None,
    "usage": {"input_tokens": 1, "output_tokens": 1},
}


class FakeConnectors:
    def __init__(self) -> None:
        self.answers: list[tuple[int, Any]] = [(200, {"connections": CONNECTORS})]
        self.location = ""
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        code, body = self.answers.pop(0)
        headers = {"Location": self.location} if self.location else {}
        return httpx2.Response(code, json=body, headers=headers)


@pytest.fixture
def fake() -> FakeConnectors:
    return FakeConnectors()


@pytest.fixture
def services(fake: FakeConnectors) -> Services:
    made = Services(Settings(_env_file=None))
    made.__dict__["gateway"] = Gateway(transport=httpx2.MockTransport(fake))
    return made


def test_claude_is_called_without_any_key(fake: FakeConnectors, services: Services) -> None:
    fake.answers.append((200, MESSAGE))
    reply = services.claude().messages.create(
        model="claude-haiku-5-5", max_tokens=9, messages=[{"role": "user", "content": "héllo"}]
    )
    assert reply.content[0].text == "OK\n\nstill é"  # type: ignore[union-attr]
    sent = fake.requests[-1]
    assert str(sent.url) == f"{GATEWAY_URL}/anthropic/id/v1/messages"
    assert "anthropic-version" in sent.headers
    assert not {"x-api-key", "authorization"} & set(sent.headers)
    assert "held-by" not in str(sent.headers)
    assert "héllo" in json.loads(sent.content)["messages"][0]["content"]


def test_memory_reads_what_the_connector_returns(fake: FakeConnectors, services: Services) -> None:
    match = {"_id": "1", "_score": 0.5, "kind": "lesson", "text": "t", "meta_key": "k"}
    fake.answers.append((200, {"matches": [match]}))
    hits = asyncio.run(services.memory().search("a/b", "query"))
    assert hits[0].record == MemoryRecord("1", "lesson", "t", {"key": "k"})
    assert "/namespaces/a%2Fb/documents/search" in str(fake.requests[-1].url)


def test_brief_failures_of_the_memory_are_retried(
    fake: FakeConnectors, services: Services, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(time, "sleep", lambda _: None)
    memory = services.memory()
    fake.answers += [(503, {}), (429, {}), (200, {"matches": []})]
    assert asyncio.run(memory.search("n", "q")) == []
    fake.answers += [(502, {})] * 4
    with pytest.raises(httpx2.HTTPStatusError) as caught:
        asyncio.run(memory.search("n", "q"))
    text = describe(caught.value)
    assert text == "HTTPStatusError (HTTP 502 from sprite.internal, pinecone connector)"


def test_errors_reach_the_caller(fake: FakeConnectors, services: Services) -> None:
    gateway = services.gateway
    assert gateway is not None
    fake.answers += [(403, {"error": "denied"}), (404, {})]
    with pytest.raises(httpx2.HTTPStatusError, match="403"):
        asyncio.run(services.memory().search("n", "q"))
    assert services.index_exists() is False
    with pytest.raises(httpx2.UnsupportedProtocol):
        gateway.client.get("https://example.com/")


def test_the_index_is_created_once_through_the_connector(
    fake: FakeConnectors, services: Services, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(time, "sleep", lambda _: None)
    waiting, ready = {"status": {"ready": False}}, {"status": {"ready": True}}
    fake.answers += [(404, {}), (201, {}), (200, waiting), (200, ready), (200, ready)]
    assert services.create_index() is True
    assert services.create_index() is False
    created = [request for request in fake.requests if request.method == "POST"]
    assert [json.loads(request.content)["name"] for request in created] == ["fireplace"]
    assert isinstance(services.memory(), PineconeConnector)


@pytest.fixture
def github(services: Services) -> GitHubConnector:
    gateway = services.gateway
    assert gateway is not None
    archive = httpx.MockTransport(lambda request: httpx.Response(200, content=b"archive"))
    address = gateway.connectors["github"]
    return GitHubConnector(gateway.client, address, ["Me/App"], transport=archive)


def test_a_pull_request_is_opened_through_the_connector(
    fake: FakeConnectors, github: GitHubConnector
) -> None:
    fake.answers += [(200, {"permissions": {"push": True}}), (200, [])]
    fake.answers += [(422, {}), (200, {}), (201, {"number": 2})]
    pull = Repository(github, "me/app").open_pull_request(
        branch="fireplace/abc", base="main", commit="c", title="t", body="b"
    )
    assert pull == {"number": 2}
    methods = [request.method for request in fake.requests[-3:]]
    assert methods == ["POST", "PATCH", "POST"]  # the branch was left by an earlier attempt


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("GET", "/repos/me/other", None),
        ("GET", "/user/repos", None),
        ("GET", "/repos/me/app/../other", None),
        ("GET", "/repos/me/app/%2e%2e/other", None),
        ("PUT", "/repos/me/app/pulls/1/merge", {}),
        ("POST", "/repos/me/app/merges", {}),
        ("DELETE", "/repos/me/app", None),
        ("PATCH", "/repos/me/app/git/refs/heads/main", {}),
        ("POST", "/repos/me/app/git/refs", {"ref": "refs/heads/main"}),
    ],
)
def test_the_connector_cannot_be_used_for_anything_else(
    fake: FakeConnectors, github: GitHubConnector, method: str, path: str, body: Any
) -> None:
    sent = len(fake.requests)
    with pytest.raises(NotAllowed):
        github.request(method, path, json=body)
    assert len(fake.requests) == sent


def test_archives_only_come_from_github(fake: FakeConnectors, github: GitHubConnector) -> None:
    for host, fine in (("codeload.github.com", True), ("example.com", False)):
        fake.location = f"https://{host}/a.tar.gz?token=x"
        fake.answers.append((302, {}))
        if fine:
            assert github.request("GET", "/repos/me/app/tarball/c").content == b"archive"
        else:
            with pytest.raises(NotAllowed):
                github.request("GET", "/repos/me/app/tarball/c")


def test_a_key_is_used_when_there_is_no_connector() -> None:
    services = Services(Settings(_env_file=None, ANTHROPIC_API_KEY="key"))
    assert services.route("anthropic") == "key"
    assert services.claude().api_key == "key"


@pytest.mark.skipif(not os.getenv("FIREPLACE_LIVE_TESTS"), reason="uses real connectors")
def test_live_memory_through_a_connector() -> None:
    settings = Settings()
    if not inside_sprite():
        pytest.skip("connectors only work inside a Sprite")
    keyless = settings.model_copy(update={"pinecone_api_key": None, "anthropic_api_key": None})
    memory = Services(keyless).memory()
    namespace = "test-connector"  # always the same, because a connector can't delete it
    record = MemoryRecord("1", "lesson", "customer.default_source was renamed", {"key": "é"})

    async def scenario() -> list[MemoryRecord]:
        await memory.upsert(namespace, [record])
        deadline = time.monotonic() + 60  # new records can take up to a minute to appear
        while time.monotonic() < deadline:
            if hits := await memory.search(namespace, "customer.default_source"):
                return [hit.record for hit in hits]
            await asyncio.sleep(2)
        return []

    assert asyncio.run(scenario()) == [record]
