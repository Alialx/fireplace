import json
import os
import shutil
from pathlib import Path

import pytest

from fireplace_agent import openapi
from fireplace_agent.contract_shim import conform
from fireplace_agent.contracts import ApiChange
from fireplace_agent.impact import trace
from fireplace_agent.roles import cartographer, sentinel, simulator

EXAMPLES = Path(__file__).parents[2] / "examples"
OLD, NEW = (EXAMPLES / f"demo_api/openapi.v{version}.yaml" for version in (1, 2))
CUSTOMERS = "src/demo_consumer/customers.py"
OPERATION = "GET /customers/{customer_id}"


def change(field: str | None) -> ApiChange:
    return ApiChange(
        provider="demo",
        operation=OPERATION,
        rule_id="x",
        breaking=True,
        description="",
        field=field,
    )


def test_demo_graph_matches_the_answer_key() -> None:
    result = cartographer.map_repository(EXAMPLES / "demo_consumer", openapi.load(OLD), "demo")
    edges = {(e.source.key, e.kind, e.target.key) for e in result.edges if e.kind != "contains"}
    tests = "tests/test_customers.py"
    assert edges == {
        (f"{CUSTOMERS}::greeting", "calls", OPERATION),
        (f"{CUSTOMERS}::greeting", "depends_on", f"{OPERATION}#full_name"),
        (f"{CUSTOMERS}::is_known", "calls", OPERATION),
        (f"{CUSTOMERS}::is_known", "depends_on", f"{OPERATION}#id"),
        ("src/demo_consumer/emails.py::welcome_email", "calls", f"{CUSTOMERS}::greeting"),
        (f"{tests}::test_greeting_uses_the_customer_name", "validates", f"{CUSTOMERS}::greeting"),
        (f"{tests}::test_greeting_uses_the_customer_name", "validates", f"{tests}::client"),
        (f"{tests}::test_known_customer", "validates", f"{CUSTOMERS}::is_known"),
        (f"{tests}::test_known_customer", "validates", f"{tests}::client"),
    }
    assert result.unresolved == []


def test_removed_field_flags_exactly_the_affected_functions() -> None:
    result = cartographer.map_repository(EXAMPLES / "demo_consumer", openapi.load(OLD), "demo")
    impacts = trace(change("full_name"), result.edges)
    assert [(i.node.key, i.direct) for i in impacts] == [
        (f"{CUSTOMERS}::greeting", True),
        ("src/demo_consumer/emails.py::welcome_email", False),
    ]


def test_field_nobody_reads_is_reported_with_low_confidence() -> None:
    result = cartographer.map_repository(EXAMPLES / "demo_consumer", openapi.load(OLD), "demo")
    assert {i.confidence for i in trace(change("unseen"), result.edges)} == {0.3}


def test_dynamic_url_is_reported_as_unresolved(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("def f(client, url):\n    return client.get(url)\n")
    result = cartographer.map_repository(tmp_path, openapi.load(OLD), "demo")
    assert [(u.symbol, u.line) for u in result.unresolved] == [("f", 2)]


def test_calls_to_other_apis_are_left_out(tmp_path: Path) -> None:
    lines = [
        "def other(client): client.get(f'/shipments/{1}')",
        "def other_host(client): client.get(f'{BASE}/shipments/{1}')",
        "def unknown(client, kind): client.get(f'{BASE}/{kind}/{1}')",
    ]
    (tmp_path / "a.py").write_text("\n".join(lines), encoding="utf-8")
    result = cartographer.map_repository(tmp_path, openapi.load(OLD), "demo")
    assert [place.symbol for place in result.unresolved] == ["unknown"]


@pytest.mark.skipif(
    not (os.getenv("OASDIFF_PATH") or shutil.which("oasdiff")), reason="needs oasdiff"
)
def test_oasdiff_finds_the_removed_field() -> None:
    breaking = [c for c in sentinel.compare(OLD, NEW, "demo") if c.breaking]
    assert [(c.operation, c.field) for c in breaking] == [(OPERATION, "full_name")]


def test_contract_renames_the_field_and_keeps_its_value() -> None:
    contract = simulator.build_contract(openapi.load(OLD), openapi.load(NEW))
    assert len(json.loads(json.dumps(contract))) == 1
    adapted = conform({"id": "c1", "full_name": "Sam"}, contract[0]["old"], contract[0]["new"])
    assert adapted == {"id": "c1", "display_name": "Sam"}


def test_conform_handles_moved_fields_and_changed_types() -> None:
    specs = [openapi.load(EXAMPLES / f"demo_api/orders.v{version}.yaml") for version in (1, 2)]
    rule = simulator.build_contract(*specs)[0]
    old_order = {"id": 7, "total": 20.0, "customer": {"email": "a@example.com"}}
    new_order = {
        "id": "7",
        "amount": {"value": 20.0, "currency": "sample"},
        "customer": {"contact_email": "a@example.com"},
    }
    assert conform(old_order, rule["old"], rule["new"]) == new_order
    assert conform(new_order, rule["old"], rule["new"]) == new_order
