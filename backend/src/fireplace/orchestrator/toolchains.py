"""How to install, test and judge a repository, for each language Fireplace can repair.

Everything else about a repair is the same for all of them.
"""

import json
import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath

from fireplace.runtime import ExecResult
from fireplace_agent.source import LANGUAGES, TESTS

LINTERS = {"Ruff", "mypy", "TypeScript", "ESLint"}
PNPM = "10"  # when the repository does not name a version


class NotRepairable(Exception):
    """Why Fireplace can report on this code, but not repair it."""


@dataclass(frozen=True)
class Toolchain:
    name: str
    hosts: tuple[str, ...]  # where packages come from
    install: tuple[tuple[str, ...], ...]
    test: tuple[str, ...]
    runner: str  # what a person calls the test command
    # Each uses the repository's own settings. One that is missing fails, and is then left out.
    linters: Mapping[str, tuple[str, ...]]
    ignored: tuple[str, ...]  # made by installing and testing
    suffixes: frozenset[str]  # files a repair may change
    protected: re.Pattern[str]  # files that decide how tests run
    tests: re.Pattern[str]
    test_file: re.Pattern[str]  # holds tests itself, unlike a helper beside them
    test_name: re.Pattern[str]
    assertion: re.Pattern[str]
    skipped: re.Pattern[str]
    summary: re.Pattern[str]  # the number of passed tests, in the output
    failure: re.Pattern[str] | None = None  # shows that a test failed, and not the test runner
    instrumented: bool = False  # the new API format is written into a copy of the code

    def is_test(self, path: str) -> bool:
        return bool(self.tests.search(path))

    def may_change(self, path: str) -> bool:
        pure = PurePosixPath(path)
        hidden = pure.parts[0].startswith(".")
        return pure.suffix in self.suffixes and not hidden and not self.protected.search(pure.name)

    def test_names(self, source: str) -> set[str]:
        return {match[match.lastindex or 0] for match in self.test_name.finditer(source)}

    def passed_count(self, result: ExecResult) -> int:
        found = self.summary.search(result.stdout)
        return int(found.group(1)) if found else 0

    def settle(self, result: ExecResult) -> ExecResult:
        """0 when all tests pass and 1 when some fail, as pytest does. The rest is no evidence."""
        if result.exit_code == 1 and self.failure and not self.failure.search(result.stdout):
            return replace(result, exit_code=2)
        return result


PYTHON = Toolchain(
    name="Python",
    hosts=("pypi.org", "files.pythonhosted.org"),
    install=(("uv", "sync", "--frozen"),),
    test=("uv", "run", "--frozen", "--offline", "pytest", "-q"),
    runner="pytest",
    # `mypy` without a path needs `files` to be set in the repository's settings.
    linters={
        "Ruff": ("uv", "run", "--frozen", "--offline", "ruff", "check", "."),
        "mypy": ("uv", "run", "--frozen", "--offline", "mypy"),
    },
    ignored=(".venv/", "__pycache__/", ".pytest_cache/", ".ruff_cache/", ".mypy_cache/"),
    suffixes=frozenset({".py"}),
    protected=re.compile(r"^(conftest|setup|noxfile|sitecustomize)\.py$"),
    tests=re.compile(r"(^|/)tests/|(^|/)test_[^/]*$"),
    test_file=re.compile(r"(^|/)(test_[^/]*|[^/]*_test)\.py$"),
    test_name=re.compile(r"def (test_\w+)"),
    assertion=re.compile(r"assert"),
    skipped=re.compile(r"\bskip|xfail|importorskip"),
    summary=re.compile(r"(\d+) passed"),
)

_NODE = Toolchain(
    name="TypeScript and JavaScript",
    hosts=("registry.npmjs.org",),
    install=(),
    test=(),
    runner="",
    linters={},
    ignored=("node_modules/", "coverage/"),
    suffixes=frozenset(
        end for end, (name, _) in LANGUAGES.items() if name in ("JavaScript", "TypeScript")
    ),
    protected=re.compile(r"\.(config|setup)\.|^(setup|jest|vitest)\b.*|\.d\.\w+$", re.I),
    tests=TESTS,
    test_file=re.compile(r"([._-](test|spec)|(^|/)__tests__/[^/]+)\.[cm]?[jt]sx?$"),
    test_name=re.compile(r"\b(?:it|test)(?:\.\w+)*\s*\(\s*([\"'`])(.+?)\1"),
    assertion=re.compile(r"\bexpect\s*[(.]|\bassert\b"),
    # `only` is here because it silences every other test in the file.
    skipped=re.compile(
        r"\.(?:skip|todo|only|fails|failing|skipIf|runIf)\b|\bx(?:it|test|describe)\b"
    ),
    summary=re.compile(r"^ *Tests:? .*?(\d+) passed", re.M),
    failure=re.compile(r"^ *Tests:? .*?\d+ failed", re.M),
    instrumented=True,
)


def _run(*command: str) -> tuple[str, ...]:
    """A command from the repository's own packages, with all of its output in one place."""
    line = " ".join(("npx", "--no-install", *command))
    return ("sh", "-c", f"CI=1 NO_COLOR=1 {line} 2>&1")


def node(root: Path) -> Toolchain:
    """The toolchain of a JavaScript or TypeScript package."""
    try:
        package = json.loads((root / "package.json").read_text(encoding="utf-8"))
        used = {**package.get("dependencies", {}), **package.get("devDependencies", {})}
    except (OSError, ValueError, AttributeError, TypeError):
        raise NotRepairable("there is no readable package.json at the top") from None
    settings = root / "pnpm-workspace.yaml"
    if package.get("workspaces") or (
        settings.is_file() and re.search(r"^packages:", settings.read_text("utf-8"), re.M)
    ):
        raise NotRepairable("a repository with several packages is not supported yet")

    install: tuple[tuple[str, ...], ...]
    if (root / "pnpm-lock.yaml").is_file():
        named = re.match(r"pnpm@(\d+(?:\.\d+)*)", str(package.get("packageManager", "")))
        install = (
            ("npm", "install", "--global", f"pnpm@{named[1] if named else PNPM}"),
            ("pnpm", "install", "--frozen-lockfile", "--ignore-scripts"),
        )
    elif (root / "package-lock.json").is_file():
        install = (("npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"),)
    else:
        raise NotRepairable("it needs a lock file of npm or pnpm")

    if "vitest" in used:
        runner, test = "vitest", _run("vitest", "run")
    elif "jest" in used:
        runner, test = "jest", _run("jest")
    else:
        raise NotRepairable("it needs tests that run with Vitest or Jest")
    linters = {}
    if "typescript" in used and (root / "tsconfig.json").is_file():
        linters["TypeScript"] = _run("tsc", "--noEmit")
    if "eslint" in used:
        linters["ESLint"] = _run("eslint", ".")
    return replace(_NODE, install=install, test=test, runner=runner, linters=linters)


def choose(root: Path, keys: Collection[str]) -> Toolchain:
    """The toolchain for these affected functions, or `NotRepairable` with the reason."""
    languages = {LANGUAGES[PurePosixPath(key.split("::")[0]).suffix][0] for key in keys}
    if languages <= {"Python"}:
        return PYTHON
    if languages <= {"JavaScript", "TypeScript"}:
        return node(root)
    if others := languages - {"Python", "JavaScript", "TypeScript"}:
        raise NotRepairable(f"{', '.join(sorted(others))} can't be repaired yet")
    raise NotRepairable("the change affects Python and JavaScript code at once")
