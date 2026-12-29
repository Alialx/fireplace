import pytest

from fireplace_agent.contracts import JobRequest, Role
from fireplace_agent.roles import HANDLERS
from fireplace_agent.runner import run


def test_roles_that_only_parse_have_a_handler() -> None:
    assert set(HANDLERS) == {Role.CARTOGRAPHER, Role.SENTINEL, Role.SIMULATOR}


def test_success_returns_handler_output(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(HANDLERS, Role.SENTINEL, lambda request: {"changes": []})
    result = run(JobRequest(job_id="1", role=Role.SENTINEL))
    assert (result.status, result.output) == ("succeeded", {"changes": []})


def test_handler_error_becomes_a_failed_result(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(request: JobRequest) -> dict[str, object]:
        raise RuntimeError("boom")

    monkeypatch.setitem(HANDLERS, Role.SENTINEL, broken)
    result = run(JobRequest(job_id="1", role=Role.SENTINEL))
    assert (result.status, result.error) == ("failed", "RuntimeError: boom")
