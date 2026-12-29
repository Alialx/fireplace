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
from fireplace.runtime.gateway import GATEWAY_URL, Gateway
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


class FakeSprite:
    """Plays the Sprites API and the connectors behind it."""

    def __init__(self) -> None:
        self.answers: list[tuple[int, Any]] = [(200, {"connections": CONNECTORS})]
        self.exit_status = 0
        self.busy = 0
        self.location = ""
        self.requests: list[tuple[str, bytes]] = []
        self.commands: list[list[str]] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append((request.url.path, request.content))
        if self.busy:
            self.busy -= 1
            return httpx2.Response(409, json={"error": "sprite_operation_in_progress"})
        if not request.url.path.endswith("/exec"):
            return httpx2.Response(200, json={})
        self.commands.append(json.loads(request.content)["argv"])
        code, body = self.answers.pop(0)
        content = json.dumps(body, indent=1, ensure_ascii=False)
        stdout = f"{content}\n{code} application/json\n\n{self.location}"
        event = {"type": "exec", "exit_status": self.exit_status, "stdout": stdout}
        return httpx2.Response(200, text=json.dumps(event))


@pytest.fixture
def sprite() -> FakeSprite:
    return FakeSprite()


@pytest.fixture
def services(sprite: FakeSprite) -> Services:
    made = Services(Settings(_env_file=None))
    made.__dict__["gateway"] = Gateway(
        "sprites-secret", "gate", transport=httpx2.MockTransport(sprite)
    )
    return made


def test_other_traffic_is_blocked_before_anything_is_sent(
    sprite: FakeSprite, services: Services
) -> None:
    path, body = sprite.requests[0]
    assert path.endswith("/gate/policy/network")
    assert json.loads(body) == {"rules": [{"domain": "*", "action": "deny"}]}


def test_claude_is_called_without_any_key(sprite: FakeSprite, services: Services) -> None:
    sprite.answers.append((200, MESSAGE))
    reply = services.claude().messages.create(
        model="claude-haiku-5-5", max_tokens=9, messages=[{"role": "user", "content": "héllo"}]
    )
    assert reply.content[0].text == "OK\n\nstill é"  # type: ignore[union-attr]
    command = " ".join(sprite.commands[-1]).lower()
    assert f"{GATEWAY_URL}/anthropic/id/v1/messages" in command
    assert "anthropic-version" in command
    assert not any(word in command for word in ("held-by", "x-api-key", "authorization", "secret"))
    assert "héllo" in json.loads(sprite.requests[-2][1])["messages"][0]["content"]


def test_memory_reads_what_the_connector_returns(sprite: FakeSprite, services: Services) -> None:
    match = {"_id": "1", "_score": 0.5, "kind": "lesson", "text": "t", "meta_key": "k"}
    sprite.answers.append((200, {"matches": [match]}))
    hits = asyncio.run(services.memory().search("a/b", "query"))
    assert hits[0].record == MemoryRecord("1", "lesson", "t", {"key": "k"})
    assert "/namespaces/a%2Fb/documents/search" in " ".join(sprite.commands[-1])


def test_a_busy_gateway_is_tried_again(
    sprite: FakeSprite, services: Services, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(time, "sleep", lambda _: None)
    sprite.busy = 2
    sprite.answers.append((200, {}))
    assert services.index_exists()
    sprite.busy = 99
    with pytest.raises(httpx2.ConnectError, match="in_progress"):
        services.index_exists()


def test_brief_failures_of_the_memory_are_retried(
    sprite: FakeSprite, services: Services, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(time, "sleep", lambda _: None)
    memory = services.memory()
    sprite.answers += [(503, {}), (429, {}), (200, {"matches": []})]
    assert asyncio.run(memory.search("n", "q")) == []
    sprite.answers += [(502, {})] * 4
    with pytest.raises(httpx2.HTTPStatusError) as caught:
        asyncio.run(memory.search("n", "q"))
    text = describe(caught.value)
    assert text == "HTTPStatusError (HTTP 502 from sprite.internal, pinecone connector)"


def test_errors_reach_the_caller(sprite: FakeSprite, services: Services) -> None:
    gateway = services.gateway
    assert gateway is not None
    sprite.answers += [(403, {"error": "denied"}), (404, {})]
    with pytest.raises(httpx2.HTTPStatusError, match="403"):
        asyncio.run(services.memory().search("n", "q"))
    assert services.index_exists() is False
    with pytest.raises(httpx2.UnsupportedProtocol):
        gateway.client.get("https://example.com/")
    sprite.exit_status = 28
    sprite.answers.append((0, {}))
    with pytest.raises(httpx2.ReadTimeout):
        gateway.client.get(f"{GATEWAY_URL}/list")


@pytest.fixture
def github(services: Services) -> GitHubConnector:
    gateway = services.gateway
    assert gateway is not None
    archive = httpx.MockTransport(lambda request: httpx.Response(200, content=b"archive"))
    address = gateway.connectors["github"]
    return GitHubConnector(gateway.client, address, ["Me/App"], transport=archive)


def test_a_pull_request_is_opened_through_the_connector(
    sprite: FakeSprite, github: GitHubConnector
) -> None:
    sprite.answers += [(200, {"permissions": {"push": True}}), (200, [])]
    sprite.answers += [(422, {}), (200, {}), (201, {"number": 2})]
    pull = Repository(github, "me/app").open_pull_request(
        branch="fireplace/abc", base="main", commit="c", title="t", body="b"
    )
    assert pull == {"number": 2}
    methods = [command[command.index("-X") + 1] for command in sprite.commands[-3:]]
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
    sprite: FakeSprite, github: GitHubConnector, method: str, path: str, body: Any
) -> None:
    sent = len(sprite.commands)
    with pytest.raises(NotAllowed):
        github.request(method, path, json=body)
    assert len(sprite.commands) == sent


def test_archives_only_come_from_github(sprite: FakeSprite, github: GitHubConnector) -> None:
    for host, fine in (("codeload.github.com", True), ("example.com", False)):
        sprite.location = f"https://{host}/a.tar.gz?token=x"
        sprite.answers.append((302, {}))
        if fine:
            assert github.request("GET", "/repos/me/app/tarball/c").content == b"archive"
        else:
            with pytest.raises(NotAllowed):
                github.request("GET", "/repos/me/app/tarball/c")


def test_a_key_is_used_when_there_is_no_connector() -> None:
    services = Services(Settings(_env_file=None, ANTHROPIC_API_KEY="key"))
    assert services.route("anthropic") == "key"
    assert services.claude().api_key == "key"


@pytest.mark.skipif(not os.getenv("FIREPLACE_LIVE_TESTS"), reason="uses a real gateway Sprite")
def test_live_memory_through_a_connector() -> None:
    settings = Settings()
    if not settings.gateway_sprite:
        pytest.skip("no gateway Sprite is set")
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
