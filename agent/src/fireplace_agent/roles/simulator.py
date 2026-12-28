"""Simulator: prepares a run of the repository's tests against an updated contract.

It only builds the scenario. The Orchestrator runs it in a workspace, because the tests are
repository code.
"""

from typing import Any

from fireplace_agent import openapi
from fireplace_agent.contracts import JobRequest


def build_contract(old: dict[str, Any], new: dict[str, Any]) -> list[dict[str, Any]]:
    """The operations whose response changed, in the form contract_shim reads."""
    before, after = openapi.operations(old), openapi.operations(new)
    return [
        {
            "method": operation.split(" ", 1)[0],
            "pattern": openapi.path_pattern(operation.split(" ", 1)[1]),
            "old": before[operation],
            "new": after[operation],
        }
        for operation in before
        if operation in after and before[operation] != after[operation]
    ]


def handle(request: JobRequest) -> dict[str, Any]:
    old, new = openapi.load(request.payload["old"]), openapi.load(request.payload["new"])
    return {"contract": build_contract(old, new)}
