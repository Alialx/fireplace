from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class ExecResult:
    exit_code: int
    stdout: str
    stderr: str


class Runtime(Protocol):
    """An isolated workspace provider. Implementations: Fly.io Sprites and Docker."""

    async def create(self, name: str, *, allowed_hosts: Sequence[str]) -> None:
        """Create a workspace whose outbound traffic is limited to `allowed_hosts`."""

    async def exec(
        self,
        name: str,
        argv: Sequence[str],
        *,
        cwd: str | None = None,
        timeout_seconds: float = 300,
    ) -> ExecResult:
        """Run a command and return its result, including a non-zero exit code."""
        ...

    async def write_file(self, name: str, path: str, data: bytes) -> None:
        """Write a file at an absolute path, creating missing directories."""

    async def checkpoint(self, name: str) -> str:
        """Save the workspace's files and return a checkpoint ID."""
        ...

    async def fork(self, name: str, checkpoint_id: str, new_name: str) -> None:
        """Create an independent workspace from a checkpoint."""

    async def destroy(self, name: str) -> None:
        """Delete a workspace. Deleting a missing workspace is not an error."""
