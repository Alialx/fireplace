"""Verifier: checks candidate patches in clean workspaces and selects a passing one."""

from typing import Any

from fireplace_agent.contracts import JobRequest


def handle(request: JobRequest) -> dict[str, Any]:
    raise NotImplementedError("the verifier role is not implemented yet")
