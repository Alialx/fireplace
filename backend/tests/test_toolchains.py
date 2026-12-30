"""How each language is set up, tested and judged, without starting a workspace."""

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from fireplace.export import failed_tests
from fireplace.orchestrator.toolchains import PYTHON, NotRepairable, choose, node
from fireplace.orchestrator.verifier import review
from fireplace.runtime import ExecResult
from fireplace_agent import openapi
from fireplace_agent.contract_shim import conform
from fireplace_agent.instrument import SHIM, instrument
from fireplace_agent.roles.simulator import build_contract
from fireplace_agent.source import parse

EXAMPLES = Path(__file__).parents[2] / "examples"
TS = EXAMPLES / "orders_consumer_ts"
CONTRACT = build_contract(
    *(openapi.load(EXAMPLES / f"demo_api/orders.v{version}.yaml") for version in (1, 2))
)
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")


def package(root: Path, lock: str = "package-lock.json", **settings: Any) -> Path:
    (root / "package.json").write_text(json.dumps(settings))
    if lock:
        (root / lock).write_text("")
    return root


def test_the_language_of_the_affected_code_decides(tmp_path: Path) -> None:
    package(tmp_path, devDependencies={"vitest": "5"})
    assert choose(tmp_path, ["a.py::f"]) is PYTHON
    assert choose(tmp_path, ["a.ts::f", "b.js::g"]).runner == "vitest"
    with pytest.raises(NotRepairable, match="Go can't"):
        choose(tmp_path, ["a.ts::f", "d.go::H"])
    with pytest.raises(NotRepairable, match="Python and JavaScript"):
        choose(tmp_path, ["a.ts::f", "a.py::f"])


def test_node_commands_follow_the_repository(tmp_path: Path) -> None:
    package(tmp_path, "pnpm-lock.yaml", packageManager="pnpm@11.2.0", dependencies={"jest": "30"})
    chosen = node(tmp_path)
    assert chosen.install[0][-1] == "pnpm@11.2.0"
    assert (chosen.runner, dict(chosen.linters)) == ("jest", {})
    assert set(node(TS).linters) == {"TypeScript"}


@pytest.mark.parametrize(
    ("lock", "settings", "reason"),
    [
        ("package-lock.json", {"workspaces": ["a"], "dependencies": {"jest": "1"}}, "several"),
        ("", {"dependencies": {"jest": "1"}}, "lock file"),
        ("yarn.lock", {"dependencies": {"jest": "1"}}, "lock file"),
        ("package-lock.json", {"dependencies": {"mocha": "1"}}, "Vitest or Jest"),
    ],
)
def test_other_node_projects_are_only_reported(
    tmp_path: Path, lock: str, settings: dict[str, Any], reason: str
) -> None:
    with pytest.raises(NotRepairable, match=reason):
        node(package(tmp_path, lock, **settings))


def test_only_failing_tests_count_as_a_failure() -> None:
    chosen = node(TS)
    failing = "      Tests  2 failed | 3 passed (5)\n"
    assert chosen.settle(ExecResult(1, failing, "")).exit_code == 1
    assert chosen.settle(ExecResult(1, "Error: no config\n", "")).exit_code == 2
    assert chosen.passed_count(ExecResult(1, failing, "")) == 3
    assert chosen.passed_count(ExecResult(0, "Tests:       4 passed, 4 total\n", "")) == 4


def test_failed_test_names() -> None:
    assert failed_tests("FAILED tests/test_a.py::test_a - x\n") == ["tests/test_a.py::test_a"]
    assert failed_tests(" FAIL  a.test.ts > total\n FAIL  a.test.ts > total\n") == [
        "a.test.ts > total"
    ]
    assert failed_tests("  ● orders › total\n") == ["orders › total"]


OLD = 'test("a", () => { expect(f()).toBe(1); });\ntest("b", () => { expect(g()).toBe(2); });\n'


@pytest.mark.parametrize(
    ("path", "content", "problem"),
    [
        ("a.test.ts", OLD.replace("toBe(1)", "toBe(3)"), None),
        ("a.test.ts", OLD.replace('test("b"', 'test("c"'), "all of its tests"),
        ("a.test.ts", OLD.replace("expect(g()).toBe(2);", ""), "fewer assertions"),
        ("a.test.ts", OLD.replace('test("a"', 'test.only("a"'), "skips tests"),
        ("a.test.ts", OLD.replace('test("a"', 'xtest("a"'), "all of its tests"),
        ("vitest.config.ts", "", "may change"),
        ("package.json", "{}", "may change"),
        ("src/other.ts", "x", "not affected"),
        ("src/a.ts", "x", None),
    ],
)
def test_a_repair_cannot_weaken_javascript_tests(
    path: str, content: str, problem: str | None
) -> None:
    problems = review({path: OLD}, {path: content}, ["src/a.ts"], node(TS))
    assert problem in problems[0] if problem else problems == []


def test_requests_are_wrapped_and_lines_kept(tmp_path: Path) -> None:
    source = (
        "class A {\n  #get() {}\n  async f(api, m) {\n    this.#get();\n    m?.get('/x');\n"
        "    const r = await api\n      .get<T>(\n        '/orders/7',\n      );\n"
        "    return other(r);\n  }\n}\n"
    )
    (tmp_path / "a.ts").write_text(source)
    (tmp_path / "a.test.ts").write_text("fetch('/orders/7');\n")
    (tmp_path / "b.py").write_text("fetch('/orders/7')\n")
    changed = instrument(tmp_path, "/shim.cjs")
    assert list(changed) == ["a.ts"]
    result = changed["a.ts"].decode()
    assert result.count("__fireplace(") == 2  # the request and the loader
    assert (
        "return other(r)" in result.splitlines()[source.splitlines().index("    return other(r);")]
    )
    assert not parse(".ts", changed["a.ts"]).has_error


@needs_node
def test_both_simulators_change_data_alike() -> None:
    order = {"id": 7, "total": 20.5, "customer": {"email": "a@b.c"}}
    rule = CONTRACT[0]
    schemas = [
        (rule["old"], rule["new"]),
        ({"type": "array", "items": rule["old"]}, {"type": "array", "items": rule["new"]}),
    ]
    text, number = {"type": "string"}, {"type": "integer"}
    for before, after in ((text, number), (number, text), (number, {"type": "object"})):
        fields = ({"properties": {"a": before}}, {"properties": {"a": after}, "required": ["a"]})
        schemas.append(fields)
    values = [order, [order], {}, None, {"a": "12"}, {"a": "x"}, {"a": 3}, {"a": None, "z": 1}]
    cases = [[value, *pair] for value in values for pair in schemas]
    script = (
        f"const {{conform}} = require({json.dumps(str(SHIM))});"
        "const cases = JSON.parse(require('fs').readFileSync(0));"
        "console.log(JSON.stringify(cases.map((c) => conform(...c) ?? null)));"
    )
    done = subprocess.run(
        ["node", "-e", script], input=json.dumps(cases), capture_output=True, text=True, check=True
    )
    assert json.loads(done.stdout) == [conform(*case) for case in cases]
