"""Roles that only parse text.

Researcher, Repair and Verifier need a model or a workspace, so the Orchestrator runs them.
"""

from collections.abc import Callable
from typing import Any

from fireplace_agent.contracts import JobRequest, Role
from fireplace_agent.roles import cartographer, sentinel, simulator

Handler = Callable[[JobRequest], dict[str, Any]]

HANDLERS: dict[Role, Handler] = {
    Role.CARTOGRAPHER: cartographer.handle,
    Role.SENTINEL: sentinel.handle,
    Role.SIMULATOR: simulator.handle,
}
