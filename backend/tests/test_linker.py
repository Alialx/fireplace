import asyncio
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest

from fireplace import repair
from fireplace.config import Settings
from fireplace.detect import Detection
from fireplace.orchestrator import linker
from fireplace.orchestrator.model import BudgetExceeded
from fireplace_agent import openapi
from fireplace_agent.contracts import ApiChange, FunctionLinks, GraphNode, RepositoryMap
from fireplace_agent.source import read

PROJECTS = Path(__file__).parents[2] / "agent/tests/languages"
OPERATIONS = openapi.operations(openapi.load(PROJECTS / "spec.yaml"))


class FakeModel:
    def __init__(self, error: Exception | None = None) -> None:
        self.prompts: list[str] = []
        self.error = error

    def extract(self, purpose: str, *, prompt: str, **_: Any) -> linker.Answer:
        if self.error:
            raise self.error
        self.prompts.append(prompt)
        links = FunctionLinks(path="a.go", name="f", requests=[], reads=[])
        return linker.Answer(functions=[links])


def test_the_model_reads_only_files_that_mention_the_api(tmp_path: Path) -> None:
    (tmp_path / "a.go").write_text('package a\nfunc F() { get("/shipments") }\n')
    (tmp_path / "b.go").write_text("package a\nfunc Secret() { sum(1, 2) }\n")
    model = FakeModel()
    assert linker.find_links(model, read(tmp_path), OPERATIONS)  # type: ignore[arg-type]
    [prompt] = model.prompts
    assert "func F" in prompt and "Secret" not in prompt
    assert "GET /shipments" in prompt and "/rates/" not in prompt


@pytest.mark.parametrize("error", [BudgetExceeded("x"), RuntimeError("no usable output")])
def test_the_rules_are_used_when_the_model_cannot_answer(error: Exception) -> None:
    code = read(PROJECTS / "go")
    assert linker.find_links(FakeModel(error), code, OPERATIONS) is None  # type: ignore[arg-type]


def test_a_large_repository_is_read_in_a_few_requests(tmp_path: Path) -> None:
    for number in range(40):
        body = f'def f{number}(c):\n    return c.get("/shipments")  # {"x" * 9000}\n'
        (tmp_path / f"m{number}.py").write_text(body)
    prompts, left = linker.batches(read(tmp_path), OPERATIONS)
    assert len(prompts) == linker.MAX_BATCHES and left > 0
    assert all(len(prompt) <= linker.MAX_BATCH + 1 for prompt in prompts)


def test_only_python_can_be_repaired() -> None:
    assert linker.not_repairable(["a.py::f"]) == []
    assert linker.not_repairable(["a.py::f", "b/c.ts::g", "d.go::H"]) == ["Go", "TypeScript"]


def test_other_languages_are_reported_and_never_repaired(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    change = ApiChange(
        provider="courier", operation="GET /shipments", rule_id="x", breaking=True, description="x"
    )
    affected = [(change, GraphNode(kind="function", key="src/a.ts::load"), 0.8)]
    graph = RepositoryMap(nodes=[], edges=[])
    found = Detection(uuid4(), uuid4(), [change], affected, [], graph)

    async def nothing(*_: Any, **__: Any) -> list[Any]:
        return []

    def refuse(*_: Any, **__: Any) -> None:
        raise AssertionError("no workspace may be created")

    connection = SimpleNamespace(
        transaction=nullcontext,
        execute=lambda *_: SimpleNamespace(fetchone=lambda: (0,)),
    )
    services = SimpleNamespace(memory=lambda: SimpleNamespace(search=nothing), claude=lambda: None)
    monkeypatch.setattr(repair, "Services", lambda _: services)
    monkeypatch.setattr(repair.psycopg, "connect", lambda *_, **__: nullcontext(connection))
    monkeypatch.setattr(repair, "detect", lambda *_, **__: found)
    monkeypatch.setattr(repair, "find_related", nothing)
    monkeypatch.setattr(repair, "SpritesRuntime", refuse)
    settings = Settings(_env_file=None, FIREPLACE_DATABASE_URL="postgresql://x", SPRITES_TOKEN="x")
    spec = PROJECTS / "spec.yaml"
    (tmp_path / "a.ts").write_text("")
    report = asyncio.run(repair.repair(settings, str(tmp_path), spec, spec, "courier", local=True))
    assert (report.status, report.affected) == ("reported", ["src/a.ts::load"])
