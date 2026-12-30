"""Repairs a GitHub repository after an API change, and opens a pull request if one works.

uv run python -m fireplace.repair OWNER/NAME OLD_SPEC NEW_SPEC [--provider NAME] [--dry-run]
uv run python -m fireplace.repair FOLDER OLD_SPEC NEW_SPEC --local
"""

import argparse
import asyncio
import io
import json
import re
import tarfile
import tempfile
import time
import uuid
from collections.abc import Awaitable, Callable, Collection, Sequence
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

import anthropic
import httpx
import psycopg
from psycopg.types.json import Jsonb

from fireplace.config import Settings
from fireplace.detect import Detection, detect, fingerprint, open_model
from fireplace.export import Run, snapshot
from fireplace.github.app import Repository
from fireplace.github.connector import NotAllowed
from fireplace.graph import store
from fireplace.memory import MemoryRecord
from fireplace.memory.code import related as find_related
from fireplace.orchestrator import repairer, researcher
from fireplace.orchestrator.linker import find_links
from fireplace.orchestrator.model import BudgetExceeded
from fireplace.orchestrator.researcher import Strategy
from fireplace.orchestrator.simulate import (
    Outcome,
    judge,
    passing_linters,
    prepare,
    run_tests,
)
from fireplace.orchestrator.toolchains import (
    LINTERS,
    PYTHON,
    NotRepairable,
    Toolchain,
    choose,
)
from fireplace.orchestrator.verifier import Files, verify
from fireplace.runtime import Runtime
from fireplace.runtime.archive import pack
from fireplace.runtime.sprites import SpritesError, SpritesRuntime
from fireplace.services import NotConfigured, Services, require
from fireplace_agent.contracts import CandidateVerdict, RepairCandidate
from fireplace_agent.roles.cartographer import function_sources
from fireplace_agent.source import source_files

LESSONS = "lessons"
Attempt = Callable[[Runtime, str, Strategy, str, Collection[str]], Awaitable[RepairCandidate]]


_IMPORT = re.compile(r"""\bfrom\s+["']((?:\.{1,2}|[@~])/[^"']+)["']""")
_TYPE = re.compile(r"^\s*(export\s+)?(declare\s+)?(interface|type)\s+\w", re.M)
_CODE = re.compile(r"=>\s*\{|\bfunction\b|\bclass\b|^\s*(export\s+)?(let|var)\b", re.M)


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
    tests: int = 0  # how many the repository has


def unpack(archive: bytes, target: Path) -> Path:
    """Extract GitHub's archive, which holds a single folder, and return that folder."""
    with tarfile.open(fileobj=io.BytesIO(archive)) as opened:
        opened.extractall(target, filter="data")
    return next(path for path in target.iterdir() if path.is_dir())


def affected_keys(found: Detection, related: Sequence[str]) -> list[str]:
    return list(dict.fromkeys([*(node.key for _, node, _ in found.affected), *related]))


def editable_files(root: Path, found: Detection, related: Sequence[str]) -> set[str]:
    """Files a repair may change: those with affected functions, those that make the changed
    requests, and those that only hold types which the others import."""
    changed = {change.operation for change in found.changes}
    paths = {key.split("::")[0] for key in affected_keys(found, related)}
    paths |= {
        edge.source.key.split("::")[0]
        for edge in found.graph.edges
        if edge.source.kind == "function"
        and edge.target.kind == "endpoint"
        and edge.target.key in changed
    }
    imported = {
        re.sub(r"^(\.{0,2}/|[@~]/)+|\.[cm]?[jt]s$", "", name)
        for path in paths
        for name in _IMPORT.findall((root / path).read_text(encoding="utf-8", errors="replace"))
    }
    for path, file in source_files(root):
        stem = re.sub(r"(/index)?(\.d)?\.[cm]?tsx?$", "", path)
        if stem != path and any(f"/{stem}".endswith(f"/{name}") for name in imported if name):
            text = file.read_text(encoding="utf-8", errors="replace")
            if _TYPE.search(text) and not _CODE.search(text):
                paths.add(path)
    return paths


def describe(
    root: Path, found: Detection, related: Sequence[str], toolchain: Toolchain = PYTHON
) -> str:
    """Everything the agents need to know, so they spend fewer steps looking around."""
    changes = "\n".join(f"- {c.operation}: {c.description}" for c in found.changes)
    functions = "\n".join(f"- {key}" for key in affected_keys(found, related))
    paths = sorted(editable_files(root, found, related))
    tests = [path for path in find_tests(root, {}, toolchain) if path not in paths]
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
    toolchain: Toolchain = PYTHON,
) -> tuple[Simulation, list[Tried]]:
    """Try each strategy in its own copy of the repository, and verify it in another."""
    base = f"fireplace-{uuid.uuid4().hex[:8]}"
    affected = editable_files(root, found, related)
    material = describe(root, found, related, toolchain)
    tried: list[Tried] = []
    simulation = Simulation()
    stopped = None
    try:
        print(f"workspace {base} (Fly.io Sprite)")
        await prepare(runtime, base, root, found.contract, toolchain)
        baseline = await run_tests(runtime, base, toolchain, new_contract=False)
        broken = await run_tests(runtime, base, toolchain, new_contract=True)
        outcome = judge(baseline, broken)
        print(f"simulated {outcome}")
        simulation = Simulation(outcome, broken.stdout, toolchain.passed_count(baseline))
        if outcome != "breaks":
            return simulation, tried
        linters = await passing_linters(runtime, base, toolchain)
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
                    runtime,
                    names[1],
                    names[0],
                    candidate.patch,
                    affected,
                    baseline,
                    linters,
                    toolchain,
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


def changed_lines(patch: str) -> int:
    lines = patch.splitlines()
    return sum(x.startswith(("+", "-")) and not x.startswith(("+++ ", "--- ")) for x in lines)


def select(tried: Sequence[Tried]) -> Tried | None:
    """The passing patch that is safest to merge: one that also works with the old API format if
    there is any, then the one that changes the fewest lines, then the shortest."""
    passing = [item for item in tried if item.verdict.passed]
    return min(
        passing,
        key=lambda item: (
            not item.works_with_old,
            changed_lines(item.candidate.patch),
            len(item.candidate.patch),
        ),
        default=None,
    )


def write_json(path: Path, data: dict[str, Any]) -> None:
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")


def _plain(text: str) -> str:
    """Model text for a pull request: no user mentions, and nothing that closes a table cell."""
    return " ".join(text.replace("@", "@\u200b").replace("|", "\\|").split())


# The pull request has its own lines for these, or a reviewer has no use for them.
_NOT_ABOUT_CODE = re.compile(
    r"\b(I|we|you|your|tests?|linters?|run_tests|strategy|unchanged|repair is)\b"
)


def _brief(explanation: str) -> str:
    """The first sentence that says what the code does now, or nothing if there is none."""
    for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z`])", " ".join(explanation.split())):
        sentence = re.sub(r"^I (\w)", lambda found: found[1].upper(), sentence)
        if not _NOT_ABOUT_CODE.search(sentence):
            return _plain(sentence)
    return ""


def find_tests(root: Path, changed: Files, toolchain: Toolchain = PYTHON) -> list[str]:
    """Where the tests are, including any that the repair added."""
    found = {path for path, _ in source_files(root)} | set(changed)
    return sorted(path for path in found if toolchain.test_file.search(path))


def _passed(chosen: Tried, tests: Sequence[str]) -> str:
    """How many tests passed and where they are, then the other checks."""
    count = next((check.tests for check in chosen.verdict.checks if check.name == "Tests"), 0)
    places = list(tests)
    if len(places) > 3:
        places = sorted({f"{path.rpartition('/')[0] or '.'}/" for path in places})
    text = f"{count} {'test' if count == 1 else 'tests'}"
    if places:
        text += f" in {', '.join(f'`{place}`' for place in places[:3])}"
        text += " and other folders" if len(places) > 3 else ""
    text += ", also with responses in the new API format."
    if others := [check.name for check in chosen.verdict.checks if check.name in LINTERS]:
        text += f" {' and '.join(others)} found no problems."
    return text


def _why(tried: Sequence[Tried], chosen: Tried) -> str:
    """Why `select` chose this repair, in its own order of importance."""
    others = [item for item in tried if item is not chosen]
    passing = [item for item in others if item.verdict.passed]
    rivals = [item for item in passing if item.works_with_old == chosen.works_with_old]
    lines = changed_lines(chosen.candidate.patch)
    if chosen.works_with_old:
        text = "It works with both the old and the new API"
        if passing and not rivals:
            one = len(passing) == 1
            text += f", and the {'other' if one else 'others'} that passed only"
            text += f" {'works' if one else 'work'} with the new one"
    else:
        text = "It only works with the new API, so the API has to change first"
    if rivals:
        fewer = min(changed_lines(item.candidate.patch) for item in rivals) - lines
        size = f"{lines} {'line' if lines == 1 else 'lines'}"
        size += f", {fewer} fewer than the next smallest" if fewer else ", as few as any other"
        if chosen.works_with_old:
            text += f", and changes {size} fix that does"
        else:
            text += f". It changes {size} fix that passed"
    if others and not passing:
        text = f"It is the only one of {len(tried)} fixes that passed. {text}"
    elif others:
        text = f"Chosen from {len(tried)} fixes. {text}"
    return f"{text}."


def pull_request_body(
    found: Detection,
    related: Sequence[str],
    tried: Sequence[Tried],
    chosen: Tried,
    tests: Sequence[str],
) -> str:
    lines = ["**API change**", ""]
    lines += [f"- `{c.operation}`: {c.description}" for c in found.changes]
    lines += ["", "**Affected code**", ""]
    surest: dict[str, float] = {}  # several changes can affect the same function
    for _, node, sure in found.affected:
        surest[node.key] = max(sure, surest.get(node.key, 0))
    lines += [f"- `{key}`{'' if sure >= 0.5 else ' (uncertain)'}" for key, sure in surest.items()]
    lines += [f"- `{key}` (found by code search)" for key in related if key not in surest]
    # The strategy is only what was planned, and the code may do something else.
    fix = _brief(chosen.candidate.explanation) or _plain(chosen.candidate.strategy)
    lines += ["", f"**Fix:** {fix.rstrip('.')}."]
    lines += ["", f"**Why this fix:** {_why(tried, chosen)}"]
    lines += ["", f"**Passed:** {_passed(chosen, tests)}"]
    lines += ["", "Opened by Fireplace. Please review before merging."]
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
        if item.verdict.regressions and all(check.passed for check in item.verdict.checks):
            continue  # rejected by a review rule, which says nothing about the strategy
        if item.verdict.passed:
            old = "works" if item.works_with_old else "does not work"
            result = f"passed verification, and {old} with the old API format"
        else:
            failed = [check.name for check in item.verdict.checks if not check.passed]
            result = f"failed verification ({', '.join(failed)})"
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
        investigation: UUID | None = None
        model = open_model(connection, settings, claude, lambda: investigation)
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
                linker=partial(find_links, model),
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
        try:
            toolchain = choose(root, affected)
        except NotRepairable as reason:
            print(f"reported  not repaired, because {reason}")
            return Report("reported", affected)

        async def with_model(
            runtime: Runtime,
            name: str,
            strategy: Strategy,
            material: str,
            linters: Collection[str],
        ) -> RepairCandidate:
            return await repairer.attempt(
                runtime, name, model, strategy, material, linters, toolchain
            )

        async with SpritesRuntime(sprites) as runtime:
            simulation, tried = await try_strategies(
                runtime,
                root,
                found,
                related,
                lambda: researcher.propose(
                    model, describe(root, found, related, toolchain), lessons
                ),
                attempt or with_model,
                toolchain,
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
                body=pull_request_body(
                    found, related, tried, chosen, find_tests(root, chosen.files, toolchain)
                ),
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
