"""Verifier: judges a patch in a clean workspace, using commands and fixed rules only."""

import re
from collections.abc import Collection
from pathlib import PurePosixPath

from fireplace.orchestrator.simulate import LINTERS, REPOSITORY, run_tests
from fireplace.runtime import ExecResult, Runtime
from fireplace_agent.contracts import CandidateVerdict, CheckResult

PROTECTED = {"conftest.py", "setup.py", "noxfile.py", "sitecustomize.py"}
Files = dict[str, str | None]


def is_test(path: str) -> bool:
    pure = PurePosixPath(path)
    return "tests" in pure.parts or pure.name.startswith("test_")


def passed_count(result: ExecResult) -> int:
    found = re.search(r"(\d+) passed", result.stdout)
    return int(found.group(1)) if found else 0


def review(before: Files, after: Files, affected: Collection[str]) -> list[str]:
    """Reasons to reject a patch that don't depend on running it."""
    if not after:
        return ["the patch is empty"]
    problems = []
    for path, content in after.items():
        old = before.get(path)
        pure = PurePosixPath(path)
        if pure.suffix != ".py" or pure.name in PROTECTED or pure.parts[0].startswith("."):
            problems.append(f"{path} is not a file a repair may change")
        elif content is None:
            problems.append(f"{path} was deleted")
        elif is_test(path):
            names = [set(re.findall(r"def (test_\w+)", text or "")) for text in (old, content)]
            if names[0] - names[1]:
                problems.append(f"{path} no longer has all of its tests")
            if content.count("assert") < (old or "").count("assert"):
                problems.append(f"{path} has fewer assertions")
            markers = r"\bskip|xfail|importorskip"
            if len(re.findall(markers, content)) > len(re.findall(markers, old or "")):
                problems.append(f"{path} skips tests")
        elif old is not None and path not in affected:
            problems.append(f"{path} is not affected by the change")
    return problems


async def _show(runtime: Runtime, name: str, revision: str, path: str) -> str | None:
    command = ["git", "show", f"{revision}:{path}"]
    result = await runtime.exec(name, command, cwd=REPOSITORY)
    return result.stdout if result.exit_code == 0 else None


async def verify(
    runtime: Runtime,
    name: str,
    candidate_id: str,
    patch: str,
    affected: Collection[str],
    baseline: ExecResult,
    linters: Collection[str] = (),
) -> tuple[CandidateVerdict, Files, bool]:
    """Judge a patch in workspace `name`, which must be a fresh copy of the original code.

    `linters` are the ones the original code passes, so the patched code must pass them too.
    Also returns the patched files, and whether the patch still works with the old API format.
    """
    await runtime.write_file(name, "/tmp/candidate.patch", patch.encode())
    applied = await runtime.exec(
        name, ["git", "apply", "--index", "/tmp/candidate.patch"], cwd=REPOSITORY
    )
    if applied.exit_code != 0:
        check = CheckResult(name="Patch applies", command="git apply", exit_code=1)
        return CandidateVerdict(candidate_id=candidate_id, checks=[check]), {}, False
    listed = await runtime.exec(
        name, ["git", "diff", "--cached", "--name-only", "--no-renames"], cwd=REPOSITORY
    )
    # Read from Git's index before any test runs, so running code can't alter what is published.
    paths = listed.stdout.splitlines()
    before = {path: await _show(runtime, name, "HEAD", path) for path in paths}
    after = {path: await _show(runtime, name, "", path) for path in paths}
    problems = review(before, after, affected)

    minimum = passed_count(baseline)
    checks = []

    async def run_check(title: str, new_contract: bool) -> None:
        result = await run_tests(runtime, name, new_contract=new_contract)
        if result.exit_code == 0 and passed_count(result) < minimum:
            problems.append(f"{title}: fewer tests ran than before the change")
        command = "pytest with new API responses" if new_contract else "pytest"
        checks.append(
            CheckResult(
                name=title,
                command=command,
                exit_code=result.exit_code,
                tests=passed_count(result),
            )
        )

    works_with_old = False
    if not problems:
        for title in linters:
            result = await runtime.exec(name, LINTERS[title], cwd=REPOSITORY)
            command = " ".join(LINTERS[title][4:])
            checks.append(CheckResult(name=title, command=command, exit_code=result.exit_code))
        await run_check("Tests", False)
        await run_check("Tests against the new API", True)
        changed_tests = [path for path in paths if is_test(path) and before[path] is not None]
        if changed_tests:
            restore = ["git", "checkout", "HEAD", "--", *changed_tests]
            await runtime.exec(name, restore, cwd=REPOSITORY)
            await run_check("Original tests against the new API", True)
        # Not a condition: a repair may need the new API. It decides which one is safer to merge.
        old_format = await run_tests(runtime, name, new_contract=False)
        works_with_old = old_format.exit_code == 0 and passed_count(old_format) >= minimum
    verdict = CandidateVerdict(candidate_id=candidate_id, checks=checks, regressions=problems)
    return verdict, after, works_with_old
