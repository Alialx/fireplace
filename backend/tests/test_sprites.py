import asyncio
import json
import os
import uuid
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from fireplace.config import Settings
from fireplace.runtime import ExecResult
from fireplace.runtime.archive import pack
from fireplace.runtime.sprites import SpritesError, SpritesRuntime, network_rules

DEMO = Path(__file__).parents[2] / "examples" / "demo_consumer"
Handler = Callable[[httpx.Request], httpx.Response]


def runtime(handler: Handler) -> SpritesRuntime:
    return SpritesRuntime("token", transport=httpx.MockTransport(handler))


def test_no_allowed_hosts_blocks_everything() -> None:
    assert network_rules([]) == [{"domain": "*", "action": "deny"}]


def test_policy_is_set_before_the_sprite_starts() -> None:
    requests: list[tuple[str, dict[str, object]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={})

    asyncio.run(runtime(handler).create("fireplace-a", allowed_hosts=["pypi.org"]))
    assert requests[0][1]["start"] is False
    assert requests[1] == (
        "/v1/sprites/fireplace-a/policy/network",
        {"rules": [{"domain": "pypi.org", "action": "allow"}]},
    )


def test_sprite_is_deleted_when_its_policy_is_refused() -> None:
    methods: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        methods.append(request.method)
        if request.url.path.endswith("/policy/network"):
            return httpx.Response(400, json={"error": "unknown_policy_key"})
        return httpx.Response(200, json={})

    with pytest.raises(SpritesError, match="unknown_policy_key"):
        asyncio.run(runtime(handler).create("fireplace-a", allowed_hosts=["x"]))
    assert methods[-1] == "DELETE"


def test_failing_command_is_a_result_not_an_error() -> None:
    event = {"type": "exec", "exit_status": 1, "stdout": "1 failed", "stderr": ""}
    result = asyncio.run(
        runtime(lambda _: httpx.Response(200, text=json.dumps(event))).exec("a", ["pytest"])
    )
    assert result == ExecResult(1, "1 failed", "")


def test_error_inside_a_successful_stream_is_raised() -> None:
    line = json.dumps({"error": {"code": "exec_timeout", "message": "", "details": {}}})
    with pytest.raises(SpritesError, match="exec_timeout"):
        asyncio.run(runtime(lambda _: httpx.Response(200, text=line)).exec("a", ["sleep"]))


def test_deleting_a_missing_sprite_is_not_an_error() -> None:
    asyncio.run(runtime(lambda _: httpx.Response(404, json={"error": "not_found"})).destroy("a"))


@pytest.mark.parametrize("deleted_before", [True, False])
def test_the_place_of_a_deleted_sprite_is_waited_for(
    deleted_before: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def no_wait(_: float) -> None: ...

    def respond(request: httpx.Request) -> httpx.Response:
        if request.method == "DELETE":
            return httpx.Response(204)
        forks.append(1)
        full = len(forks) < 3
        body = {"error": "Your plan is limited.", "code": "free_plan_limit"}
        return httpx.Response(402, json=body) if full else httpx.Response(200, text="{}")

    async def scenario() -> None:
        sprites = runtime(respond)
        if deleted_before:
            await sprites.destroy("old")
        await sprites.fork("base", "checkpoint", "new")

    forks: list[int] = []
    monkeypatch.setattr(asyncio, "sleep", no_wait)
    if deleted_before:
        asyncio.run(scenario())
        assert len(forks) == 3
    else:
        with pytest.raises(SpritesError, match="free_plan_limit"):
            asyncio.run(scenario())
        assert len(forks) == 1


@pytest.mark.skipif(not os.getenv("FIREPLACE_LIVE_TESTS"), reason="uses real Sprites")
def test_live_forks_run_the_demo_tests_in_isolation() -> None:
    token = Settings().sprites_token
    assert token is not None
    prefix = f"fireplace-test-{uuid.uuid4().hex[:8]}"
    base, clean, broken = f"{prefix}-base", f"{prefix}-clean", f"{prefix}-broken"
    repo = "/home/sprite/repo"
    run_tests = ["uv", "run", "--frozen", "--offline", "pytest", "-q"]

    async def scenario() -> tuple[ExecResult, ExecResult]:
        async with SpritesRuntime(token.get_secret_value()) as sprites:
            try:
                await sprites.create(base, allowed_hosts=["pypi.org", "files.pythonhosted.org"])
                await sprites.write_file(base, "/tmp/repo.tgz", pack(DEMO))
                setup = f"mkdir -p {repo} && tar xzf /tmp/repo.tgz -C {repo}"
                assert (await sprites.exec(base, ["sh", "-c", setup])).exit_code == 0
                install = await sprites.exec(base, ["uv", "sync", "--frozen"], cwd=repo)
                assert install.exit_code == 0, install.stderr
                checkpoint = await sprites.checkpoint(base)
                # One after the other, because small plans only allow a few Sprites at a time.
                await sprites.fork(base, checkpoint, clean)
                clean_result = await sprites.exec(clean, run_tests, cwd=repo)
                await sprites.destroy(clean)
                await sprites.fork(base, checkpoint, broken)
                edit = "sed -i s/full_name/display_name/ src/demo_consumer/customers.py"
                assert (await sprites.exec(broken, ["sh", "-c", edit], cwd=repo)).exit_code == 0
                return await sprites.exec(broken, run_tests, cwd=repo), clean_result
            finally:
                for name in (broken, clean, base):
                    await sprites.destroy(name)

    broken_result, clean_result = asyncio.run(scenario())
    assert broken_result.exit_code == 1, broken_result
    assert "KeyError" in broken_result.stdout
    assert clean_result.exit_code == 0, clean_result
