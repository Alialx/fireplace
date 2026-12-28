"""Repair: applies one migration strategy and produces a patch."""

from typing import Any

from fireplace_agent.contracts import JobRequest


def handle(request: JobRequest) -> dict[str, Any]:
    raise NotImplementedError("the repair role is not implemented yet")
