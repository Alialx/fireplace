import asyncio
import json
from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from anthropic.types import Usage

from fireplace import repair
from fireplace.detect import Detection, spec_identity
from fireplace.export import Run, snapshot
from fireplace.memory import MemoryHit, MemoryRecord
from fireplace.memory.code import related, to_records
from fireplace.orchestrator.model import BudgetExceeded, Model, cost
from fireplace.orchestrator.repairer import ToolError, absolute
from fireplace.orchestrator.researcher import Strategy
from fireplace.orchestrator.simulate import passing_linters
from fireplace.orchestrator.verifier import review, verify
from fireplace.repair import Simulation, Tried, _plain, select
from fireplace.runtime import ExecResult
from fireplace.runtime.sprites import SpritesError
from fireplace_agent.contracts import (
    ApiChange,
    CandidateVerdict,
    CheckResult,
    CodeLocation,
    GraphEdge,
    GraphNode,
    RepairCandidate,
    RepositoryMap,
)

APP, TEST = "src/app.py", "tests/test_app.py"
OLD_TEST = "def test_a():\n    assert f() == 1\n\ndef test_b():\n    assert g()\n"


def test_a_focused_patch_is_accepted() -> None:
    before = {APP: "a", TEST: OLD_TEST}
    after = {APP: "b", TEST: OLD_TEST.replace("1", "2"), "src/adapter.py": "new"}
    assert review(before, after, {APP}) == []


@pytest.mark.parametrize(
    ("path", "old", "new"),
    [
        (TEST, OLD_TEST, "def test_a():\n    assert f() == 1 and assert_all\n"),
        (TEST, OLD_TEST, OLD_TEST.replace("assert g()", "g()")),
        (TEST, OLD_TEST, "@pytest.mark.skip\n" + OLD_TEST),
        (TEST, OLD_TEST, None),
        ("src/other.py", "a", "b"),
        ("tests/conftest.py", None, "x"),
        (".github/workflows/ci.yml", None, "x"),
        ("pyproject.toml", "a", "b"),
    ],
)
def test_risky_patches_are_rejected(path: str, old: str | None, new: str | None) -> None:
    assert review({path: old}, {path: new}, {APP})


def test_an_empty_patch_is_rejected() -> None:
    assert review({}, {}, {APP}) == ["the patch is empty"]


def tried(name: str, patch: str, exit_code: int, works_with_old: bool = False) -> Tried:
    check = CheckResult(name="Tests", command="pytest", exit_code=exit_code)
    return Tried(
        RepairCandidate(candidate_id=name, strategy=name, patch=patch, explanation=""),
        CandidateVerdict(candidate_id=name, checks=[check]),
        {},
        works_with_old,
    )


def test_smallest_passing_patch_wins_and_failures_never_do() -> None:
    small = tried("b", "short", 0)
    assert select([tried("a", "long patch", 0), small, tried("c", "x", 1, True)]) is small
    assert select([tried("a", "x", 1)]) is None
    assert select([]) is None


def test_a_patch_that_works_before_and_after_the_switch_is_preferred() -> None:
    safe = tried("b", "a longer patch", 0, True)
    assert select([tried("a", "short", 0), safe]) is safe


class FakeMemory:
    """Returns every record, as a search in a small index would."""

    def __init__(self) -> None:
        self.records: list[MemoryRecord] = []

    async def upsert(self, namespace: str, records: Sequence[MemoryRecord]) -> None:
        self.records += records

    async def search(self, namespace: str, query: str, *, limit: int = 10) -> list[MemoryHit]:
        return [MemoryHit(record, 1.0) for record in self.records]

    async def delete_namespace(self, namespace: str) -> None: ...


def test_code_search_only_reports_functions_the_map_could_not_place() -> None:
    memory = FakeMemory()
    sources = {"a.py::known": "def known(): ...", "a.py::unknown": "def unknown(): ..."}
    asyncio.run(memory.upsert("n", to_records({"a.py::deleted": "x"}, "older")))
    unresolved = {"a.py::unknown", "a.py::deleted"}
    found = asyncio.run(related(memory, "n", sources, "commit", "query", unresolved))
    assert found == ["a.py::unknown"]


@pytest.mark.parametrize("path", ["/etc/passwd", "../x", "a/../../x", ".git/config", ""])
def test_agents_cannot_leave_the_repository(path: str) -> None:
    with pytest.raises(ToolError):
        absolute(path)


def test_spending_limit_stops_a_request_before_it_is_sent() -> None:
    model = Model(None, "claude-haiku-5-5", 0.001, lambda *_: None)  # type: ignore[arg-type]
    with pytest.raises(BudgetExceeded):
        model.send("repair", system="", messages=[], tools=[], max_tokens=6000)
    with pytest.raises(ValueError, match="no price"):
        Model(None, "unknown", 1, lambda *_: None)  # type: ignore[arg-type]


def test_cost_counts_cached_tokens() -> None:
    usage = Usage(
        input_tokens=1_000_000,
        output_tokens=1_000_000,
        cache_read_input_tokens=1_000_000,
        cache_creation_input_tokens=0,
    )
    assert cost("claude-haiku-5-5", usage) == pytest.approx(0.61)


def test_model_text_cannot_mention_people_in_a_pull_request() -> None:
    assert "@someone" not in _plain("thanks @someone")


class FakeRuntime:
    """Holds a one-file patch. Every command passes except the ones named in `failing`."""

    def __init__(self, *failing: str) -> None:
        self.failing = failing

    async def write_file(self, name: str, path: str, data: bytes) -> None: ...

    async def exec(self, name: str, argv: Sequence[str], **_: Any) -> ExecResult:
        if argv[:2] == ["git", "diff"]:
            return ExecResult(0, APP, "")
        return ExecResult(int(any(word in argv for word in self.failing)), "1 passed", "")


@pytest.mark.parametrize(
    ("failing", "expected"), [((), ["Ruff", "mypy"]), (("ruff",), ["mypy"]), (("mypy",), ["Ruff"])]
)
def test_only_linters_the_original_code_passes_are_used(
    failing: tuple[str, ...], expected: list[str]
) -> None:
    runtime: Any = FakeRuntime(*failing)
    assert asyncio.run(passing_linters(runtime, "base")) == expected


@pytest.mark.parametrize(("linters", "passed"), [(["Ruff"], False), ([], True)])
def test_a_patch_must_keep_passing_the_linters(linters: list[str], passed: bool) -> None:
    runtime: Any = FakeRuntime("ruff")
    baseline = ExecResult(0, "1 passed", "")
    verdict, _, _ = asyncio.run(verify(runtime, "v", "r", "patch", {APP}, baseline, linters))
    assert verdict.passed is passed


def test_a_specification_has_the_same_identity_on_every_computer() -> None:
    paths = Path("examples/api.v1.yaml"), Path("/app/examples/api.v1.yaml")
    assert len({spec_identity("demo", path) for path in paths}) == 1


def test_an_exported_run_is_complete_json() -> None:
    function = GraphNode(kind="function", key="src/app.py::f")
    field = GraphNode(kind="field", key="GET /a#name")
    location = CodeLocation(path=APP, line=3)
    edge = GraphEdge(source=function, target=field, kind="depends_on", location=location)
    change = ApiChange(
        provider="demo", operation="GET /a", rule_id="r", breaking=True, description="removed"
    )
    graph = RepositoryMap(nodes=[function, field], edges=[edge])
    found = Detection(uuid4(), None, [change], [(change, function, 0.9)], [], graph)
    good, bad = tried("good", "patch", 0, True), tried("bad", "patch", 1)
    output = "FAILED tests/test_app.py::test_a - KeyError: 'name'\n1 failed, 2 passed\n"
    run = Run("app", "demo", "abc", "claude-haiku-5-5", 0.0012345678, 61.4)
    simulation = Simulation("breaks", output)
    data = json.loads(json.dumps(snapshot(run, found, [], {}, [], simulation, [good, bad], good)))
    ids = {node["id"] for node in data["graph"]["nodes"]}
    assert {data["graph"]["edges"][0][end] for end in ("source", "target")} == ids
    assert data["changes"][0]["affected"] == [{"function": "src/app.py::f", "confidence": 0.9}]
    assert data["simulation"]["failed_tests"] == ["tests/test_app.py::test_a"]
    assert [(r["selected"], r["passed"]) for r in data["repairs"]] == [(True, True), (False, False)]


@pytest.mark.parametrize("failures", [1, 2])
def test_a_run_where_every_attempt_was_stopped_is_an_error(
    failures: int, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    async def nothing(*_: Any, **__: Any) -> str:
        return ""

    async def tests(*_: Any, new_contract: bool) -> ExecResult:
        return ExecResult(int(new_contract), "1 passed", "")

    async def verified(*_: Any) -> tuple[CandidateVerdict, dict[str, str | None], bool]:
        return tried("a", "patch", 0).verdict, {}, True

    async def attempt(*_: Any) -> RepairCandidate:
        calls.append(1)
        if len(calls) <= failures:
            raise SpritesError("limit", 429)
        return tried("a", "patch", 0).candidate

    calls: list[int] = []
    for name, fake in (("prepare", nothing), ("run_tests", tests), ("verify", verified)):
        monkeypatch.setattr(repair, name, fake)
    monkeypatch.setattr(repair, "passing_linters", nothing)
    runtime: Any = SimpleNamespace(checkpoint=nothing, fork=nothing, destroy=nothing)
    found = Detection(uuid4(), None, [], [], [], RepositoryMap(nodes=[], edges=[]))
    strategies = [Strategy(title=t, instructions="", builds_on=None) for t in "ab"]
    run = repair.try_strategies(runtime, tmp_path, found, [], lambda: strategies, attempt)
    if failures == 2:
        with pytest.raises(repair.NothingTried, match="limit"):
            asyncio.run(run)
    else:
        assert len(asyncio.run(run)[1]) == 1
