"""One module per specialist role."""

from collections.abc import Callable
from typing import Any

from fireplace_agent.contracts import JobRequest, Role
from fireplace_agent.roles import (
    cartographer,
    repair,
    researcher,
    sentinel,
    simulator,
    verifier,
)

Handler = Callable[[JobRequest], dict[str, Any]]

HANDLERS: dict[Role, Handler] = {
    Role.CARTOGRAPHER: cartographer.handle,
    Role.SENTINEL: sentinel.handle,
    Role.SIMULATOR: simulator.handle,
    Role.RESEARCHER: researcher.handle,
    Role.REPAIR: repair.handle,
    Role.VERIFIER: verifier.handle,
}
