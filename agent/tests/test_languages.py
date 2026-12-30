"""The same small project in every language, with one answer key for all of them."""

import json
from pathlib import Path

import pytest

from fireplace_agent import openapi
from fireplace_agent.contracts import ApiChange, FieldRead, FunctionLinks
from fireplace_agent.impact import trace
from fireplace_agent.roles.cartographer import map_repository
from fireplace_agent.source import LANGUAGES, read

PROJECTS = Path(__file__).parent / "languages"
SPEC = openapi.load(PROJECTS / "spec.yaml")
CASES = json.loads((PROJECTS / "answers.json").read_text(encoding="utf-8"))
GET = "GET /shipments/{shipment_id}"


def affected(
    root: Path, operation: str, field: str | None, links: list[FunctionLinks] | None = None
) -> set[str]:
    change = ApiChange(
        provider="courier",
        operation=operation,
        rule_id="x",
        breaking=True,
        description="",
        field=field,
    )
    graph = map_repository(root, SPEC, "courier", links=links)
    return {i.node.key for i in trace(change, graph.edges) if i.confidence > 0.3}


@pytest.mark.parametrize(
    "case", CASES, ids=lambda c: f"{c['language']}-{c['operation']}-{c['field']}"
)
def test_affected_functions_match_the_answer_key(case: dict[str, str]) -> None:
    root = PROJECTS / case["language"]
    assert affected(root, case["operation"], case["field"]) == set(case["affected"])


def test_every_language_has_a_project() -> None:
    folders = {path.name for path in PROJECTS.iterdir() if path.is_dir()}
    names = {name.lower().replace("#", "sharp") for name, _ in LANGUAGES.values()}
    assert folders == names


def test_a_model_can_link_what_the_rules_cannot(tmp_path: Path) -> None:
    (tmp_path / "a.ts").write_text(
        'const load = (id: string) => sdk.call(["shipments", id]);\n'
        "const label = async (id: string) => (await load(id)).tracking_number;\n"
        "const other = (parcel: Parcel) => parcel.weight;\n",
        encoding="utf-8",
    )
    assert affected(tmp_path, GET, "tracking_number") == set()
    field = FieldRead(operation=GET, field="tracking_number")
    links = [
        FunctionLinks(path="a.ts", name="load", requests=[GET, "GET /made/up"], reads=[]),
        FunctionLinks(path="a.ts", name="label", requests=[], reads=[field]),
        FunctionLinks(path="a.ts", name="other", requests=[], reads=[field]),
        FunctionLinks(path="a.ts", name="invented", requests=[GET], reads=[field]),
    ]
    assert affected(tmp_path, GET, "tracking_number", links) == {"a.ts::label"}
    assert affected(tmp_path, GET, None, links) == {"a.ts::load", "a.ts::label"}


def test_tests_and_installed_packages_are_not_product_code(tmp_path: Path) -> None:
    code = 'export async function load() { return fetch("/shipments/1"); }\n'
    for name in ("src/a.ts", "src/a.test.ts", "__tests__/b.ts", "node_modules/c/c.ts"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(code, encoding="utf-8")
    assert list(read(tmp_path).files) == ["src/a.ts"]
    assert affected(tmp_path, GET, None) == {"src/a.ts::load"}


def test_broken_code_does_not_stop_the_map(tmp_path: Path) -> None:
    (tmp_path / "a.go").write_bytes(b"func ( { \xff\xfe }}} http.Get(")
    (tmp_path / "b.php").write_text("", encoding="utf-8")
    map_repository(tmp_path, SPEC, "courier")


def test_a_library_method_is_not_confused_with_the_projects_own(tmp_path: Path) -> None:
    (tmp_path / "Api.cs").write_text(
        "class Api { private readonly RestClient _client; private readonly Worker _worker;\n"
        "  void Load() { _client.Execute(); }\n"
        "  void Start() { _worker.Execute(); } }\n"
        "class Worker { public void Execute() { } }\n",
        encoding="utf-8",
    )
    calls = {f.name: "Execute" in f.calls for f in read(tmp_path).functions}
    assert (calls["Load"], calls["Start"]) == (False, True)


def test_a_function_given_to_another_counts_as_called(tmp_path: Path) -> None:
    code = (
        "function row(s) { return s.id; }\nfunction show(rows, id) { return rows.map(row, id); }\n"
    )
    (tmp_path / "a.js").write_text(code + "function id() {}\n", encoding="utf-8")
    [show] = [f for f in read(tmp_path).functions if f.name == "show"]
    assert "row" in show.calls and "id" not in show.calls
