"""Finds what an API change breaks in a repository, and saves the result.

uv run python -m fireplace.detect REPOSITORY OLD_SPEC NEW_SPEC [--provider NAME] [--simulate]
"""

import argparse
import asyncio
import hashlib
from pathlib import Path

import psycopg

from fireplace.config import Settings
from fireplace.graph import store
from fireplace.orchestrator.simulate import simulate
from fireplace.runtime.sprites import SpritesRuntime
from fireplace_agent import openapi
from fireplace_agent.impact import trace
from fireplace_agent.roles.cartographer import map_repository
from fireplace_agent.roles.sentinel import compare
from fireplace_agent.roles.simulator import build_contract


def fingerprint(repository: Path) -> str:
    """Stands in for a commit when the code comes from a folder."""
    digest = hashlib.sha256()
    for file in sorted(repository.rglob("*.py")):
        if ".venv" not in file.parts:
            digest.update(file.relative_to(repository).as_posix().encode() + file.read_bytes())
    return f"local-{digest.hexdigest()[:16]}"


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

    old, new = openapi.load(options.old), openapi.load(options.new)
    changes = [
        change
        for change in compare(options.old, options.new, options.provider, settings.oasdiff_path)
        if change.breaking
    ]
    graph = map_repository(options.repository, old, options.provider)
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

    commit = fingerprint(options.repository)
    with psycopg.connect(settings.database_url.get_secret_value()) as connection:
        name = f"local/{options.repository.resolve().name}"
        repository_id = store.save_repository(connection, name, 0)
        store.save_map(connection, repository_id, graph, commit)
        # Both versions belong to one API, so they share the address of the old one.
        url = options.old.resolve().as_uri()
        versions = (
            store.save_spec(connection, repository_id, options.provider, url, old),
            store.save_spec(connection, repository_id, options.provider, url, new),
        )
        if changes:
            investigation = store.open_investigation(
                connection, repository_id, versions, changes, affected, commit
            )
            print(f"saved     investigation {investigation}")

    if options.simulate and affected:
        if settings.sprites_token is None:
            raise SystemExit("SPRITES_TOKEN is not set")
        token = settings.sprites_token.get_secret_value()

        async def run() -> None:
            async with SpritesRuntime(token) as runtime:
                outcome, result = await simulate(
                    runtime, options.repository, build_contract(old, new)
                )
                print(f"simulated {outcome}")
                print("\n".join(f"  {line}" for line in result.stdout.splitlines()[-4:]))

        asyncio.run(run())


if __name__ == "__main__":
    main()
