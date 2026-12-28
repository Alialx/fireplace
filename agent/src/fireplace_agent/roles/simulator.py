"""Simulator: tests existing integration behaviour against an updated contract."""

from typing import Any

from fireplace_agent.contracts import JobRequest


def handle(request: JobRequest) -> dict[str, Any]:
    raise NotImplementedError("the simulator role is not implemented yet")
