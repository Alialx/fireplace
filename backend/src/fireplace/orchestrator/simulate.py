"""Prepares workspaces and runs a repository's tests before and after an API change."""

import json
import uuid
from pathlib import Path
from typing import Any, Literal

from fireplace.runtime import ExecResult, Runtime
from fireplace.runtime.archive import pack
from fireplace_agent import contract_shim

REPOSITORY = "/home/sprite/repo"
TOOLS = "/home/sprite/fireplace"
INSTALL = ["uv", "sync", "--frozen"]
TEST = ["uv", "run", "--frozen", "--offline", "pytest", "-q"]
# Each uses the repository's own settings. `mypy` without a path needs `files` to be set there.
LINTERS = {
    "Ruff": ["uv", "run", "--frozen", "--offline", "ruff", "check", "."],
    "mypy": ["uv", "run", "--frozen", "--offline", "mypy"],
}
PACKAGE_HOSTS = ["pypi.org", "files.pythonhosted.org"]
SETUP = f"""set -e
mkdir -p {REPOSITORY}
tar xzf /tmp/repo.tgz -C {REPOSITORY}
cd {REPOSITORY}
git init -q
printf '%s\\n' .venv/ __pycache__/ .pytest_cache/ .ruff_cache/ .mypy_cache/ \\
  > .git/info/exclude
git add -A
git -c user.name=fireplace -c user.email=fireplace@localhost commit -qm base"""

Outcome = Literal["breaks", "still_works", "already_failing", "inconclusive"]


class WorkspaceError(Exception):
    """The repository could not be set up, so nothing was learned about the API change."""


def judge(before: ExecResult, after: ExecResult) -> Outcome:
    """pytest exits with 0 when all pass and 1 when some fail. Anything else is no evidence."""
    if before.exit_code == 1:
        return "already_failing"
    if before.exit_code != 0 or after.exit_code not in (0, 1):
        return "inconclusive"
    return "breaks" if after.exit_code == 1 else "still_works"


async def prepare(
    runtime: Runtime, name: str, repository: Path, contract: list[dict[str, Any]]
) -> None:
    """Create a workspace holding the repository, its dependencies and the contract plugin."""
    await runtime.create(name, allowed_hosts=PACKAGE_HOSTS)
    await runtime.write_file(name, "/tmp/repo.tgz", pack(repository))
    shim = Path(contract_shim.__file__).read_bytes()
    await runtime.write_file(name, f"{TOOLS}/contract_shim.py", shim)
    await runtime.write_file(name, f"{TOOLS}/contract.json", json.dumps(contract).encode())
    for command, cwd in ((["sh", "-c", SETUP], None), (INSTALL, REPOSITORY)):
        result = await runtime.exec(name, command, cwd=cwd)
        if result.exit_code != 0:
            raise WorkspaceError(f"{command[0]} failed: {result.stderr[-500:]}")


async def run_tests(runtime: Runtime, name: str, *, new_contract: bool) -> ExecResult:
    """Run the repository's tests, optionally with responses in the new API format."""
    if not new_contract:
        return await runtime.exec(name, TEST, cwd=REPOSITORY)
    environment = [f"PYTHONPATH={TOOLS}", f"FIREPLACE_CONTRACT={TOOLS}/contract.json"]
    command = ["env", *environment, *TEST, "-p", "contract_shim"]
    return await runtime.exec(name, command, cwd=REPOSITORY)


async def passing_linters(runtime: Runtime, name: str) -> list[str]:
    """Linters the unchanged code passes. One that is missing or already fails proves nothing."""
    results = {title: await runtime.exec(name, LINTERS[title], cwd=REPOSITORY) for title in LINTERS}
    return [title for title, result in results.items() if result.exit_code == 0]


async def simulate(
    runtime: Runtime, repository: Path, contract: list[dict[str, Any]]
) -> tuple[Outcome, ExecResult]:
    name = f"fireplace-sim-{uuid.uuid4().hex[:8]}"
    try:
        await prepare(runtime, name, repository, contract)
        before = await run_tests(runtime, name, new_contract=False)
        after = await run_tests(runtime, name, new_contract=True)
        return judge(before, after), after
    except WorkspaceError as error:
        return "inconclusive", ExecResult(-1, str(error), "")
    finally:
        await runtime.destroy(name)
