"""Sentinel: fetches API specifications and classifies changes with oasdiff."""

from typing import Any

from fireplace_agent.contracts import JobRequest


def handle(request: JobRequest) -> dict[str, Any]:
    raise NotImplementedError("the sentinel role is not implemented yet")
