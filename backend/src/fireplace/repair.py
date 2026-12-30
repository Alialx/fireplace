"""Repairs a GitHub repository after an API change, and opens a pull request if one works.

uv run python -m fireplace.repair OWNER/NAME OLD_SPEC NEW_SPEC [--provider NAME] [--dry-run]
uv run python -m fireplace.repair FOLDER OLD_SPEC NEW_SPEC --local
"""

import argparse
import asyncio
import io
import json
import tarfile
import tempfile
import time
import uuid
from collections.abc import Awaitable, Callable, Collection, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

import anthropic
import httpx
import psycopg
from anthropic.types import Usage
from psycopg.types.json import Jsonb

from fireplace.config import Settings
from fireplace.detect import Detection, detect, fingerprint
from fireplace.export import Run, snapshot
from fireplace.github.app import Repository
from fireplace.github.connector import NotAllowed
from fireplace.graph import store
from fireplace.memory import MemoryRecord
from fireplace.memory.code import related as find_related
from fireplace.orchestrator import repairer, researcher
from fireplace.orchestrator.model import BudgetExceeded, Model
from fireplace.orchestrator.researcher import Strategy
from fireplace.orchestrator.simulate import Outcome, judge, passing_linters, prepare, run_tests
from fireplace.orchestrator.verifier import Files, verify
from fireplace.runtime import Runtime
from fireplace.runtime.archive import pack
from fireplace.runtime.sprites import SpritesError, SpritesRuntime
from fireplace.services import NotConfigured, Services, require
from fireplace_agent.contracts import CandidateVerdict, RepairCandidate
from fireplace_agent.roles.cartographer import function_sources

LESSONS = "lessons"
Attempt = Callable[[Runtime, str, Strategy, str, Collection[str]], Awaitable[RepairCandidate]]


class BranchMoved(Exception):
    """The default branch changed during the repair, so the result may no longer fit."""


class NothingTried(Exception):
    """Every attempt was stopped by a service, so nothing was learned about the repairs."""


@dataclass(frozen=True)
class Report:
    status: Literal["no_change", "no_impact", "reported", "printed", "pull_request", "unresolved"]
    affected: list[str] = field(default_factory=list)
    pull_request: str | None = None


@dataclass(frozen=True)
class Tried:
    candidate: RepairCandidate
    verdict: CandidateVerdict
    files: Files
    works_with_old: bool  # so it can be merged before the provider switches
    builds_on: int | None = None  # number of the recalled lesson behind the strategy


@dataclass(frozen=True)
class Simulation:
    outcome: Outcome = "inconclusive"
    output: str = ""


def unpack(archive: bytes, target: Path) -> Path:
    """Extract GitHub's archive, which holds a single folder, and return that folder."""
    with tarfile.open(fileobj=io.BytesIO(archive)) as opened:
        opened.extractall(target, filter="data")
    return next(path for path in target.iterdir() if path.is_dir())


def affected_keys(found: Detection, related: Sequence[str]) -> list[str]:
    return list(dict.fromkeys([*(node.key for _, node, _ in found.affected), *related]))


def describe(root: Path, found: Detection, related: Sequence[str]) -> str:
    """Everything the agents need to know, so they spend fewer steps looking around."""
    changes = "\n".join(f"- {c.operation}: {c.description}" for c in found.changes)
    functions = "\n".join(f"- {key}" for key in affected_keys(found, related))
    paths = sorted({key.split("::")[0] for key in affected_keys(found, related)})
    tests = sorted(p.relative_to(root).as_posix() for p in root.rglob("test_*.py"))
    files = "\n\n".join(
        f"File {path}:\n{(root / path).read_text(encoding='utf-8')[:12000]}"
        for path in [*paths, *tests[:5]]
    )
    contract = json.dumps(found.contract)[:8000]
    return (
        f"API changes:\n{changes}\n\nAffected functions:\n{functions}\n\n"
        f"Old and new response schemas:\n{contract}\n\n{files}"
    )


async def try_strategies(
    runtime: Runtime,
    root: Path,
    found: Detection,
    related: Sequence[str],
    strategies: Callable[[], list[Strategy]],
    attempt: Attempt,
) -> tuple[Simulation, list[Tried]]:
    """Try each strategy in its own copy of the repository, and verify it in another."""
    base = f"fireplace-{uuid.uuid4().hex[:8]}"
    affected = {key.split("::")[0] for key in affected_keys(found, related)}
    material = describe(root, found, related)
    tried: list[Tried] = []
    simulation = Simulation()
    stopped = None
    try:
        print(f"workspace {base} (Fly.io Sprite)")
        await prepare(runtime, base, root, found.contract)
        baseline = await run_tests(runtime, base, new_contract=False)
        broken = await run_tests(runtime, base, new_contract=True)
        outcome = judge(baseline, broken)
        print(f"simulated {outcome}")
        simulation = Simulation(outcome, broken.stdout)
        if outcome != "breaks":
            return simulation, tried
        linters = await passing_linters(runtime, base)
        checkpoint = await runtime.checkpoint(base)
        for number, strategy in enumerate(strategies(), start=1):
            names = (f"{base}-r{number}", f"{base}-v{number}")
            source = f" (builds on lesson {strategy.builds_on})" if strategy.builds_on else ""
            print(f"trying    {strategy.title}{source}")
            try:
                await runtime.fork(base, checkpoint, names[0])
                candidate = await attempt(runtime, names[0], strategy, material, linters)
                await runtime.destroy(names[0])
                await runtime.fork(base, checkpoint, names[1])
                verdict, files, works_with_old = await verify(
                    runtime, names[1], names[0], candidate.patch, affected, baseline, linters
                )
            except (anthropic.APIError, httpx.HTTPError, SpritesError) as error:
                # One failed attempt says nothing about the other strategies.
                # A Sprites error holds the service's own explanation, and no keys.
                stopped = str(error) if isinstance(error, SpritesError) else type(error).__name__
                print(f"  stopped: {stopped}")
                continue
            finally:
                for name in names:
                    await runtime.destroy(name)
            for check in verdict.checks:
                print(f"  {'pass' if check.passed else 'FAIL'}  {check.name}")
            for problem in verdict.regressions:
                print(f"  FAIL  {problem}")
            if verdict.passed:
                print(f"  {'also works' if works_with_old else 'does not work'} with the old API")
            tried.append(Tried(candidate, verdict, files, works_with_old, strategy.builds_on))
    except BudgetExceeded as error:
        print(f"stopped   spending limit reached ({error})")
    finally:
        await runtime.destroy(base)
    if stopped and not tried:
        raise NothingTried(f"every attempt was stopped by a service: {stopped}")
    return simulation, tried


def select(tried: Sequence[Tried]) -> Tried | None:
    """The passing patch that is safest to merge: one that also works with the old API format if
    there is any, then the smallest. The order of strategies settles a tie."""
    passing = [item for item in tried if item.verdict.passed]
    return min(
        passing,
        key=lambda item: (not item.works_with_old, len(item.candidate.patch)),
        default=None,
    )


def write_json(path: Path, data: dict[str, Any]) -> None:
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")


def _plain(text: str) -> str:
    """Model text for a pull request: no user mentions, and nothing that closes a table cell."""
    return " ".join(text.replace("@", "@\u200b").replace("|", "\\|").split())


def pull_request_body(
    found: Detection, related: Sequence[str], tried: Sequence[Tried], chosen: Tried
) -> str:
    lines = ["## API change", ""]
    lines += [f"- `{c.operation}`: {c.description}" for c in found.changes]
    lines += ["", "## Affected code", ""]
    surest: dict[str, float] = {}  # several changes can affect the same function
    for _, node, sure in found.affected:
        surest[node.key] = max(sure, surest.get(node.key, 0))
    lines += [f"- `{key}` ({sure:.0%} confidence)" for key, sure in surest.items()]
    lines += [f"- `{key}` (found by code search, its URL is built at run time)" for key in related]
    lines += ["", "## Repair", "", f"**{_plain(chosen.candidate.strategy)}**", ""]
    lines += [_plain(chosen.candidate.explanation), "", "## When to merge", ""]
    if chosen.works_with_old:
        lines.append("Any time: the tests pass with both the old and the new API format.")
    else:
        lines.append("**Only after the provider has switched.** It fails with the old API format.")
    lines += ["", "## Verification", "", "Run in a clean workspace, separate from the repair:", ""]
    lines += [f"- {check.name}: passed" for check in chosen.verdict.checks]
    lines += ["", "## Strategies tried", "", "| Strategy | Result | Old API format |"]
    lines.append("| --- | --- | --- |")
    for item in tried:
        result = "passed" if item.verdict.passed else "failed"
        if item is chosen:
            result = "**selected**"
        old = "works" if item.works_with_old else "does not work"
        old = old if item.verdict.passed else "-"
        lines.append(f"| {_plain(item.candidate.strategy)} | {result} | {old} |")
    lines += ["", "Opened by Fireplace. It never merges, so please review before you do."]
    return "\n".join(lines)


def save_candidates(
    connection: psycopg.Connection[Any],
    investigation: UUID,
    tried: Sequence[Tried],
    chosen: Tried | None,
) -> None:
    # An earlier run may have selected one and then stopped before its pull request was opened.
    connection.execute(
        "update repair_candidates set selected = false where investigation_id = %s",
        [investigation],
    )
    for item in tried:
        candidate, verdict = item.candidate, item.verdict
        connection.execute(
            "insert into repair_candidates (investigation_id, strategy, patch, explanation,"
            " passed, checks, selected) values (%s, %s, %s, %s, %s, %s, %s)",
            [
                investigation,
                candidate.strategy,
                candidate.patch,
                candidate.explanation,
                verdict.passed,
                Jsonb(verdict.model_dump(mode="json")),
                item is chosen,
            ],
        )


def lessons_from(found: Detection, tried: Sequence[Tried]) -> list[MemoryRecord]:
    """What to remember: the kind of change and what worked, without code or repository names."""
    changes = "; ".join(change.description for change in found.changes)
    records = []
    for item in tried:
        if item.verdict.passed:
            old = "works" if item.works_with_old else "does not work"
            result = f"passed verification, and {old} with the old API format"
        else:
            failed = [check.name for check in item.verdict.checks if not check.passed]
            result = f"failed verification ({', '.join(failed) or 'patch rejected by review'})"
        text = f"Change: {changes}. Strategy: {item.candidate.strategy}. Result: {result}."
        # The same lesson always gets the same ID, so learning it twice does not add a copy.
        record_id = str(uuid.uuid5(uuid.NAMESPACE_URL, text))
        records.append(MemoryRecord(record_id=record_id, kind="lesson", text=text))
    return records


async def repair(
    settings: Settings,
    target: str,
    old: Path,
    new: Path,
    provider: str,
    attempt: Attempt | None = None,
    *,
    local: bool = False,
    dry_run: bool = False,
    versions: tuple[UUID, UUID] | None = None,
    report_only: bool = False,
    export: Path | None = None,
) -> Report:
    """Find what an API change breaks, and open a pull request with a verified repair.

    With `report_only` it stops before the repair, so no model is called and nothing is run.
    `export` names a file to write the whole run to, including the code of the repository.
    A local folder, or a dry run, gets the selected patch printed instead of a pull request.
    """
    services = Services(settings)
    try:
        database, sprites = require(settings.database_url), require(settings.sprites_token)
        memory, claude = services.memory(), services.claude()
    except NotConfigured:
        raise SystemExit("a service is not configured; run fireplace.check") from None
    started = time.monotonic()
    repository = None
    if not local:
        try:
            repository = Repository(services.github(), target)
        except NotConfigured:
            raise SystemExit("GitHub is not configured") from None

    with (
        tempfile.TemporaryDirectory() as folder,
        psycopg.connect(database, autocommit=True) as connection,
    ):
        if repository:
            name = target
            branch = repository.default_branch()
            commit = repository.head(branch)
            root = unpack(repository.download(commit), Path(folder))
        else:
            # A copy without installed packages, so only the repository's own code is read.
            root = Path(folder) / "repository"
            with tarfile.open(fileobj=io.BytesIO(pack(Path(target)))) as archive:
                archive.extractall(root, filter="data")
            name = f"local/{Path(target).resolve().name}"
            branch, commit = "", fingerprint(root)
        with connection.transaction():
            found = detect(
                connection,
                settings,
                name=name,
                installation_id=0,
                root=root,
                commit=commit,
                old_path=old,
                new_path=new,
                provider=provider,
                versions=versions,
            )
        investigation = found.investigation_id
        if investigation is None:
            print("nothing to repair")
            return Report("no_change")
        repair_branch = f"fireplace/{investigation.hex[:12]}"
        if repository and not dry_run and not report_only:
            existing = repository.find_pull_request(repair_branch)
            if existing:
                print(f"already {existing['state']}: {existing['html_url']}")
                return Report("pull_request", pull_request=str(existing["html_url"]))

        query = "; ".join(change.description for change in found.changes)
        code_query = " ".join(f"{c.operation} {c.field or ''}" for c in found.changes)
        lessons, related = await asyncio.gather(
            memory.search(LESSONS, query, limit=3),
            find_related(
                memory,
                f"repo-{found.repository_id}",
                function_sources(root),
                commit,
                code_query,
                {f"{place.path}::{place.symbol}" for place in found.unresolved},
            ),
        )
        for key in related:
            print(f"searched  {key} looks related (Pinecone)")
        for number, hit in enumerate(lessons, start=1):
            print(f"recalled  {number}. {hit.record.text} (Pinecone)")
        if not found.affected and not related:
            print("no affected code found")
            return Report("no_impact")
        affected = affected_keys(found, related)
        if related and not found.affected:
            # Saved as having no impact, because only the code search found some.
            connection.execute(
                "update investigations set status = 'open', finished_at = null"
                " where id = %s and status = 'no_impact'",
                [investigation],
            )
        if report_only:
            print("reported  repairs are not allowed for this repository yet")
            return Report("reported", affected)

        row = connection.execute("select coalesce(sum(cost_usd), 0) from model_usage").fetchone()
        remaining = settings.total_budget_usd - float(row[0] if row else 0)

        def record(purpose: str, name: str, usage: Usage, amount: float) -> None:
            tokens_in = (
                usage.input_tokens
                + (usage.cache_creation_input_tokens or 0)
                + (usage.cache_read_input_tokens or 0)
            )
            connection.execute(
                "insert into model_usage (investigation_id, purpose, model, input_tokens,"
                " output_tokens, cost_usd) values (%s, %s, %s, %s, %s, %s)",
                [investigation, purpose, name, tokens_in, usage.output_tokens, amount],
            )

        model = Model(
            claude,
            settings.anthropic_model,
            min(settings.run_budget_usd, remaining),
            record,
        )

        async def with_model(
            runtime: Runtime,
            name: str,
            strategy: Strategy,
            material: str,
            linters: Collection[str],
        ) -> RepairCandidate:
            return await repairer.attempt(runtime, name, model, strategy, material, linters)

        async with SpritesRuntime(sprites) as runtime:
            simulation, tried = await try_strategies(
                runtime,
                root,
                found,
                related,
                lambda: researcher.propose(model, describe(root, found, related), lessons),
                attempt or with_model,
            )
        print(f"model     {model.name} by {services.route('anthropic')}, about ${model.spent:.4f}")
        chosen = select(tried)
        records = lessons_from(found, tried)
        for item in records:
            connection.execute(
                "insert into memory_records (id, namespace, kind, content)"
                " values (%s, %s, %s, %s) on conflict (id) do nothing",
                [item.record_id, LESSONS, item.kind, item.text],
            )
        if records:
            await memory.upsert(LESSONS, records)
            print(f"learned   {len(records)} lessons (Pinecone)")

        run = Run(
            Path(target).resolve().name if local else target,
            provider,
            commit,
            model.name,
            model.spent,
            time.monotonic() - started,
        )
        sources = function_sources(root)
        data = snapshot(run, found, related, sources, lessons, simulation, tried, chosen)
        if export:
            write_json(export, data)
            print(f"exported  {export}, which includes source code")

        if chosen:
            print(f"selected  {chosen.candidate.strategy}")
        else:
            print("no repair passed, so there is no pull request")
        if repository is None or dry_run:
            if chosen:
                print(f"\n{chosen.candidate.patch}")
            return Report("printed" if chosen else "unresolved", affected)

        url = None
        if chosen:
            if repository.head(branch) != commit:
                raise BranchMoved(f"{branch} moved during the repair; run it again")
            title = f"Repair {provider} API integration"
            pull = repository.open_pull_request(
                branch=repair_branch,
                base=branch,
                commit=repository.commit(commit, chosen.files, title),
                title=title,
                body=pull_request_body(found, related, tried, chosen),
            )
            url = str(pull["html_url"])
            print(f"opened    {url}")
            data["pull_request"] = url
            if export:
                write_json(export, data)
        with connection.transaction():
            store.save_run(connection, found.repository_id, data)
            save_candidates(connection, investigation, tried, chosen)
            connection.execute(
                "update investigations set status = %s, branch_name = %s,"
                " pull_request_number = %s, finished_at = now() where id = %s",
                ["repaired", repair_branch, pull["number"], investigation]
                if chosen
                else ["unresolved", None, None, investigation],
            )
        return Report("pull_request" if chosen else "unresolved", affected, url)


def main() -> None:
    parser = argparse.ArgumentParser(prog="fireplace.repair")
    parser.add_argument("repository", help="OWNER/NAME on GitHub, or a folder with --local")
    parser.add_argument("old", type=Path)
    parser.add_argument("new", type=Path)
    parser.add_argument("--provider", default="demo")
    parser.add_argument("--local", action="store_true", help="repair a folder, print the patch")
    parser.add_argument("--dry-run", action="store_true", help="print the patch, open nothing")
    parser.add_argument("--export", type=Path, metavar="FILE", help="also save the run as JSON")
    options = parser.parse_args()
    try:
        asyncio.run(
            repair(
                Settings(),
                options.repository,
                options.old,
                options.new,
                options.provider,
                local=options.local,
                dry_run=options.dry_run,
                export=options.export,
            )
        )
    except (BranchMoved, NothingTried, NotAllowed) as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()
