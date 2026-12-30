"""Prepares workspaces and runs a repository's tests before and after an API change."""

import base64
import io
import json
import tarfile
import tempfile
import uuid
from pathlib import Path
from typing import Any, Literal

from fireplace.orchestrator.toolchains import PYTHON, Toolchain
from fireplace.runtime import ExecResult, Runtime
from fireplace.runtime.archive import pack
from fireplace_agent import contract_shim, instrument

REPOSITORY = "/home/sprite/repo"
COPY = "/home/sprite/repo-new-api"
TOOLS = "/home/sprite/fireplace"
SHIM = f"{TOOLS}/{instrument.SHIM.name}"
MAX_SOURCE = 50_000_000  # bytes of a repository's own code

Outcome = Literal["breaks", "still_works", "already_failing", "inconclusive"]


class WorkspaceError(Exception):
    """The repository could not be set up, so nothing was learned about the API change."""


def _setup(toolchain: Toolchain) -> str:
    ignored = " ".join(toolchain.ignored)
    return f"""set -e
mkdir -p {REPOSITORY}
tar xzf /tmp/repo.tgz -C {REPOSITORY}
cd {REPOSITORY}
git init -q
printf '%s\\n' {ignored} > .git/info/exclude
git add -A
git -c user.name=fireplace -c user.email=fireplace@localhost commit -qm base"""


def judge(before: ExecResult, after: ExecResult) -> Outcome:
    """Tests exit with 0 when all pass and 1 when some fail. Anything else is no evidence."""
    if before.exit_code == 1:
        return "already_failing"
    if before.exit_code != 0 or after.exit_code not in (0, 1):
        return "inconclusive"
    return "breaks" if after.exit_code == 1 else "still_works"


async def prepare(
    runtime: Runtime,
    name: str,
    repository: Path,
    contract: list[dict[str, Any]],
    toolchain: Toolchain = PYTHON,
) -> None:
    """Create a workspace holding the repository, its dependencies and the new API format."""
    await runtime.create(name, allowed_hosts=toolchain.hosts)
    await runtime.write_file(name, "/tmp/repo.tgz", pack(repository))
    for shim in (Path(contract_shim.__file__), instrument.SHIM):
        await runtime.write_file(name, f"{TOOLS}/{shim.name}", shim.read_bytes())
    await runtime.write_file(name, f"{TOOLS}/contract.json", json.dumps(contract).encode())
    steps: list[tuple[tuple[str, ...], str | None]] = [(("sh", "-c", _setup(toolchain)), None)]
    steps += [(command, REPOSITORY) for command in toolchain.install]
    for command, cwd in steps:
        result = await runtime.exec(name, command, cwd=cwd)
        if result.exit_code != 0:
            details = (result.stderr or result.stdout)[-500:]
            raise WorkspaceError(f"{command[0]} failed: {details}")


async def _copy_with_new_api(runtime: Runtime, name: str) -> None:
    """Make a copy of the code, as it is now, in which every request gets the new API format."""

    async def shell(script: str) -> str:
        result = await runtime.exec(name, ["sh", "-c", f"set -e\n{script}"], cwd=REPOSITORY)
        if result.exit_code != 0:
            raise WorkspaceError(f"the code could not be copied: {result.stderr[-500:]}")
        return result.stdout

    endings = "|".join(sorted(end.lstrip(".") for end in instrument.SUFFIXES))
    packed = await shell(
        f"rm -rf {COPY} && mkdir {COPY}\n"
        f"tar cf - --exclude=./node_modules --exclude=./.git . | tar xf - -C {COPY}\n"
        f"ln -s {REPOSITORY}/node_modules {COPY}/node_modules\n"
        "git ls-files -z --cached --others --exclude-standard"
        f" | grep -zE '\\.({endings})$' | tar czf - --ignore-failed-read --null -T - | base64 -w0"
    )
    if len(packed) > MAX_SOURCE:
        raise WorkspaceError("the repository has too much code to simulate")
    with tempfile.TemporaryDirectory() as folder:
        # The code comes from a workspace, so it is only read here, and can't leave the folder.
        with tarfile.open(fileobj=io.BytesIO(base64.b64decode(packed)), mode="r:gz") as archive:
            if sum(member.size for member in archive) > MAX_SOURCE:
                raise WorkspaceError("the repository has too much code to simulate")
            archive.extractall(folder, filter="data")
        changed = instrument.instrument(Path(folder), SHIM)
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for path, content in changed.items():
            item = tarfile.TarInfo(path)
            item.size = len(content)
            archive.addfile(item, io.BytesIO(content))
    await runtime.write_file(name, "/tmp/new-api.tgz", buffer.getvalue())
    await shell(f"tar xzf /tmp/new-api.tgz -C {COPY}")


async def run_tests(
    runtime: Runtime, name: str, toolchain: Toolchain = PYTHON, *, new_contract: bool
) -> ExecResult:
    """Run the repository's tests, optionally with responses in the new API format."""
    command, cwd = list(toolchain.test), REPOSITORY
    if new_contract and toolchain.instrumented:
        await _copy_with_new_api(runtime, name)
        cwd = COPY
    elif new_contract:
        environment = [f"PYTHONPATH={TOOLS}", f"FIREPLACE_CONTRACT={TOOLS}/contract.json"]
        command = ["env", *environment, *command, "-p", "contract_shim"]
    return toolchain.settle(await runtime.exec(name, command, cwd=cwd))


async def passing_linters(runtime: Runtime, name: str, toolchain: Toolchain = PYTHON) -> list[str]:
    """Linters the unchanged code passes. One that is missing or already fails proves nothing."""
    results = {
        title: await runtime.exec(name, command, cwd=REPOSITORY)
        for title, command in toolchain.linters.items()
    }
    return [title for title, result in results.items() if result.exit_code == 0]


async def simulate(
    runtime: Runtime,
    repository: Path,
    contract: list[dict[str, Any]],
    toolchain: Toolchain = PYTHON,
) -> tuple[Outcome, ExecResult]:
    name = f"fireplace-sim-{uuid.uuid4().hex[:8]}"
    try:
        await prepare(runtime, name, repository, contract, toolchain)
        before = await run_tests(runtime, name, toolchain, new_contract=False)
        after = await run_tests(runtime, name, toolchain, new_contract=True)
        return judge(before, after), after
    except WorkspaceError as error:
        return "inconclusive", ExecResult(-1, str(error), "")
    finally:
        await runtime.destroy(name)
