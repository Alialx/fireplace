"""Finds what an API change breaks in a repository, and saves the result.

uv run python -m fireplace.detect REPOSITORY OLD_SPEC NEW_SPEC [--provider NAME] [--simulate]
"""

import argparse
import asyncio
import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID

import psycopg
from psycopg import Connection

from fireplace.config import Settings
from fireplace.graph import store
from fireplace.orchestrator.simulate import simulate
from fireplace.runtime.sprites import SpritesRuntime
from fireplace_agent import openapi
from fireplace_agent.contracts import ApiChange, CodeLocation, GraphNode, RepositoryMap
from fireplace_agent.impact import trace
from fireplace_agent.roles.cartographer import map_repository
from fireplace_agent.roles.sentinel import compare
from fireplace_agent.roles.simulator import build_contract


def spec_identity(provider: str, path: Path) -> str:
    """The same on every computer, so a repeated run finds the earlier investigation."""
    return f"file:{provider}/{path.name}"


def fingerprint(repository: Path) -> str:
    """Stands in for a commit when the code comes from a folder."""
    digest = hashlib.sha256()
    for file in sorted(repository.rglob("*.py")):
        if ".venv" not in file.parts:
            digest.update(file.relative_to(repository).as_posix().encode() + file.read_bytes())
    return f"local-{digest.hexdigest()[:16]}"


@dataclass(frozen=True)
class Detection:
    repository_id: UUID
    investigation_id: UUID | None
    changes: list[ApiChange]
    affected: list[tuple[ApiChange, GraphNode, float]]
    contract: list[dict[str, Any]]
    graph: RepositoryMap

    @property
    def unresolved(self) -> list[CodeLocation]:
        return self.graph.unresolved


def detect(
    connection: Connection[Any],
    settings: Settings,
    *,
    name: str,
    installation_id: int,
    root: Path,
    commit: str,
    old_path: Path,
    new_path: Path,
    provider: str,
    versions: tuple[UUID, UUID] | None = None,
) -> Detection:
    """Map the code, compare the specifications, trace the impact and save all of it.

    `versions` are the stored versions the two files came from, if there are any.
    """
    old, new = openapi.load(old_path), openapi.load(new_path)
    compared = compare(old_path, new_path, provider, settings.oasdiff_path)
    changes = [change for change in compared if change.breaking]
    graph = map_repository(root, old, provider)
    affected = [
        (change, impact.node, impact.confidence)
        for change in changes
        for impact in trace(change, graph.edges)
    ]
    for change in changes:
        print(f"BREAKING  {change.operation}: {change.description}")
        for affected_change, node, confidence in affected:
            if affected_change == change:
                print(f"  affects {node.key} ({confidence:.0%})")
    for location in graph.unresolved:
        print(f"  could not resolve the URL at {location.path}:{location.line}")

    repository_id = store.save_repository(connection, name, installation_id)
    store.save_map(connection, repository_id, graph, commit, provider)
    if versions is None:
        # Both versions belong to one API, so they share the identity of the old one.
        url = spec_identity(provider, old_path)
        versions = (
            store.save_spec(connection, repository_id, provider, url, old),
            store.save_spec(connection, repository_id, provider, url, new),
        )
    investigation = None
    if changes:
        investigation = store.open_investigation(
            connection, repository_id, versions, changes, affected, commit
        )
    contract = build_contract(old, new)
    return Detection(repository_id, investigation, changes, affected, contract, graph)


def main() -> None:
    parser = argparse.ArgumentParser(prog="fireplace.detect")
    parser.add_argument("repository", type=Path)
    parser.add_argument("old", type=Path)
    parser.add_argument("new", type=Path)
    parser.add_argument("--provider", default="demo")
    parser.add_argument("--simulate", action="store_true", help="also run the tests in a Sprite")
    options = parser.parse_args()
    settings = Settings()
    if settings.database_url is None:
        raise SystemExit("FIREPLACE_DATABASE_URL is not set")
    with psycopg.connect(settings.database_url.get_secret_value()) as connection:
        found = detect(
            connection,
            settings,
            name=f"local/{options.repository.resolve().name}",
            installation_id=0,
            root=options.repository,
            commit=fingerprint(options.repository),
            old_path=options.old,
            new_path=options.new,
            provider=options.provider,
        )
    print(f"saved     investigation {found.investigation_id}")

    if options.simulate and found.affected:
        if settings.sprites_token is None:
            raise SystemExit("SPRITES_TOKEN is not set")
        token = settings.sprites_token.get_secret_value()

        async def run() -> None:
            async with SpritesRuntime(token) as runtime:
                outcome, result = await simulate(runtime, options.repository, found.contract)
                print(f"simulated {outcome}")
                print("\n".join(f"  {line}" for line in result.stdout.splitlines()[-4:]))

        asyncio.run(run())


if __name__ == "__main__":
    main()
