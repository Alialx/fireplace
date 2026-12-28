import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fireplace import check
from fireplace.api.app import app
from fireplace.config import Settings
from fireplace.graph.models import EdgeKind, NodeKind
from fireplace.memory import MemoryHit, MemoryRecord
from fireplace.memory.fusion import reciprocal_rank_fusion

ROOT = Path(__file__).parents[2]


def test_health() -> None:
    assert TestClient(app).get("/health").json() == {"status": "ok"}


def test_example_environment_is_valid(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("FIREPLACE_RUNTIME", "FIREPLACE_MEMORY", "SPRITES_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    settings = Settings(_env_file=ROOT / ".env.example")
    assert (settings.runtime, settings.memory) == ("sprites", "pinecone")
    assert settings.sprites_token is None


def test_migration_allows_every_graph_kind() -> None:
    sql = (ROOT / "backend/migrations/0001_initial.sql").read_text(encoding="utf-8")
    allowed = [set(re.findall(r"'(\w+)'", m)) for m in re.findall(r"kind in \((.*?)\)", sql, re.S)]
    assert allowed == [set(NodeKind), set(EdgeKind)]


def test_fusion_prefers_records_found_by_both_searches() -> None:
    a, b, c = (MemoryHit(MemoryRecord(i, "lesson", i), 1.0) for i in "abc")
    fused = reciprocal_rank_fusion([[a, b], [c, b]])
    assert [hit.record.record_id for hit in fused] == ["b", "a", "c"]


def test_connection_check_never_prints_secrets(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def leaky(settings: Settings) -> str:
        raise RuntimeError("password=hunter2")

    monkeypatch.setattr(check, "CHECKS", {"database": leaky})
    assert check.main() == 1
    assert capsys.readouterr().out == "FAIL  database: RuntimeError\n"
