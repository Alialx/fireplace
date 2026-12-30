"""Turns one finished run into a file that the public demo can show without any service.

The file holds source code, so only publish an export of code that is already public.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from fireplace.detect import Detection
from fireplace.memory import MemoryHit
from fireplace_agent.contracts import GraphEdge

if TYPE_CHECKING:
    from fireplace.repair import Simulation, Tried

FORMAT = 1


@dataclass(frozen=True)
class Run:
    repository: str
    provider: str
    commit: str
    model: str
    cost_usd: float
    seconds: float


def failed_tests(output: str) -> list[str]:
    """The tests that pytest, Vitest or Jest lists as failed."""
    found = re.findall(r"^FAILED (\S+)|^ FAIL +(\S+ > .+)|^ +● (.+ › .+|.+)$", output, re.M)
    return list(dict.fromkeys(next(filter(None, names)).strip() for names in found))


def _edge(edge: GraphEdge) -> dict[str, Any]:
    return {
        "source": f"{edge.source.kind}:{edge.source.key}",
        "target": f"{edge.target.kind}:{edge.target.key}",
        "kind": edge.kind,
        "confidence": edge.confidence,
        "path": edge.location.path if edge.location else None,
        "line": edge.location.line if edge.location else None,
    }


def snapshot(
    run: Run,
    found: Detection,
    related: Sequence[str],
    sources: Mapping[str, str],
    lessons: Sequence[MemoryHit],
    simulation: "Simulation",
    tried: Sequence["Tried"],
    chosen: "Tried | None",
    pull_request: str | None = None,
) -> dict[str, Any]:
    """Everything the dashboard shows about a run, as JSON values."""
    return {
        "format": FORMAT,
        "recorded_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "repository": run.repository,
        "provider": run.provider,
        "commit": run.commit,
        "model": run.model,
        "cost_usd": round(run.cost_usd, 6),
        "seconds": round(run.seconds),
        "pull_request": pull_request,
        "graph": {
            "nodes": [
                {"id": f"{node.kind}:{node.key}", "kind": node.kind, "key": node.key}
                for node in found.graph.nodes
            ],
            "edges": [_edge(edge) for edge in found.graph.edges],
        },
        "sources": dict(sources),
        "changes": [
            {
                "operation": change.operation,
                "field": change.field,
                "rule": change.rule_id,
                "description": change.description,
                "affected": [
                    {"function": node.key, "confidence": confidence}
                    for affected_change, node, confidence in found.affected
                    if affected_change == change
                ],
            }
            for change in found.changes
        ],
        "contract": [
            {key: operation[key] for key in ("method", "pattern", "old", "new")}
            for operation in found.contract
        ],
        "found_by_search": list(related),
        "simulation": {
            "outcome": simulation.outcome,
            "failed_tests": failed_tests(simulation.output),
            "total_tests": simulation.tests,
        },
        "lessons": [hit.record.text for hit in lessons],
        "repairs": [
            {
                "strategy": item.candidate.strategy,
                "explanation": item.candidate.explanation,
                "patch": item.candidate.patch,
                "builds_on_lesson": item.builds_on,
                "passed": item.verdict.passed,
                "checks": [
                    {"name": check.name, "command": check.command, "passed": check.passed}
                    for check in item.verdict.checks
                ],
                "problems": item.verdict.regressions,
                "works_with_old_format": item.works_with_old,
                "selected": item is chosen,
            }
            for item in tried
        ],
    }
