"""Verifier: judges a patch in a clean workspace, using commands and fixed rules only."""

from collections.abc import Collection

from fireplace.orchestrator.simulate import REPOSITORY, run_tests
from fireplace.orchestrator.toolchains import PYTHON, Toolchain
from fireplace.runtime import ExecResult, Runtime
from fireplace_agent.contracts import CandidateVerdict, CheckResult

Files = dict[str, str | None]


def review(
    before: Files, after: Files, affected: Collection[str], toolchain: Toolchain = PYTHON
) -> list[str]:
    """Reasons to reject a patch that don't depend on running it."""
    if not after:
        return ["the patch is empty"]
    problems = []
    for path, content in after.items():
        old = before.get(path)
        if not toolchain.may_change(path):
            problems.append(f"{path} is not a file a repair may change")
        elif content is None:
            problems.append(f"{path} was deleted")
        elif toolchain.is_test(path):
            if toolchain.test_names(old or "") - toolchain.test_names(content):
                problems.append(f"{path} no longer has all of its tests")
            asserted, skipped = toolchain.assertion.findall, toolchain.skipped.findall
            if len(asserted(content)) < len(asserted(old or "")):
                problems.append(f"{path} has fewer assertions")
            if len(skipped(content)) > len(skipped(old or "")):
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
    toolchain: Toolchain = PYTHON,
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
    problems = review(before, after, affected, toolchain)

    passed_count = toolchain.passed_count
    minimum = passed_count(baseline)
    checks = []

    async def run_check(title: str, new_contract: bool) -> None:
        result = await run_tests(runtime, name, toolchain, new_contract=new_contract)
        if result.exit_code == 0 and passed_count(result) < minimum:
            problems.append(f"{title}: fewer tests ran than before the change")
        command = toolchain.runner + (" with new API responses" if new_contract else "")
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
            result = await runtime.exec(name, toolchain.linters[title], cwd=REPOSITORY)
            command = title.lower()
            checks.append(CheckResult(name=title, command=command, exit_code=result.exit_code))
        await run_check("Tests", False)
        await run_check("Tests against the new API", True)
        changed_tests = [
            path for path in paths if toolchain.is_test(path) and before[path] is not None
        ]
        if changed_tests:
            restore = ["git", "checkout", "HEAD", "--", *changed_tests]
            await runtime.exec(name, restore, cwd=REPOSITORY)
            await run_check("Original tests against the new API", True)
        # Not a condition: a repair may need the new API. It decides which one is safer to merge.
        old_format = await run_tests(runtime, name, toolchain, new_contract=False)
        works_with_old = old_format.exit_code == 0 and passed_count(old_format) >= minimum
    verdict = CandidateVerdict(candidate_id=candidate_id, checks=checks, regressions=problems)
    return verdict, after, works_with_old
