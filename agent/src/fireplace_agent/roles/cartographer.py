"""Cartographer: maps a repository's external API usage to modules and functions."""

from typing import Any

from fireplace_agent.contracts import JobRequest


def handle(request: JobRequest) -> dict[str, Any]:
    raise NotImplementedError("the cartographer role is not implemented yet")
