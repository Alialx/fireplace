"""Runs a repository's tests in a workspace, before and after an API change."""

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
PACKAGE_HOSTS = ["pypi.org", "files.pythonhosted.org"]

Outcome = Literal["breaks", "still_works", "already_failing", "inconclusive"]


def judge(before: ExecResult, after: ExecResult) -> Outcome:
    """pytest exits with 0 when all pass and 1 when some fail. Anything else is no evidence."""
    if before.exit_code == 1:
        return "already_failing"
    if before.exit_code != 0 or after.exit_code not in (0, 1):
        return "inconclusive"
    return "breaks" if after.exit_code == 1 else "still_works"


async def simulate(
    runtime: Runtime, repository: Path, contract: list[dict[str, Any]]
) -> tuple[Outcome, ExecResult]:
    name = f"fireplace-sim-{uuid.uuid4().hex[:8]}"
    await runtime.create(name, allowed_hosts=PACKAGE_HOSTS)
    try:
        await runtime.write_file(name, "/tmp/repo.tgz", pack(repository))
        shim = Path(contract_shim.__file__).read_bytes()
        await runtime.write_file(name, f"{TOOLS}/contract_shim.py", shim)
        await runtime.write_file(name, f"{TOOLS}/contract.json", json.dumps(contract).encode())
        unpack = f"mkdir -p {REPOSITORY} && tar xzf /tmp/repo.tgz -C {REPOSITORY}"
        for command, cwd in ((["sh", "-c", unpack], None), (INSTALL, REPOSITORY)):
            result = await runtime.exec(name, command, cwd=cwd)
            if result.exit_code != 0:
                return "inconclusive", result
        before = await runtime.exec(name, TEST, cwd=REPOSITORY)
        environment = [f"PYTHONPATH={TOOLS}", f"FIREPLACE_CONTRACT={TOOLS}/contract.json"]
        after = await runtime.exec(
            name, ["env", *environment, *TEST, "-p", "contract_shim"], cwd=REPOSITORY
        )
        return judge(before, after), after
    finally:
        await runtime.destroy(name)
