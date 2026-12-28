"""Researcher: gathers documentation and past repairs into migration strategies."""

from typing import Any

from fireplace_agent.contracts import JobRequest


def handle(request: JobRequest) -> dict[str, Any]:
    raise NotImplementedError("the researcher role is not implemented yet")
