"""Typed messages exchanged between the Orchestrator and specialist agents."""

from enum import StrEnum
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Role(StrEnum):
    CARTOGRAPHER = "cartographer"
    SENTINEL = "sentinel"
    SIMULATOR = "simulator"
    RESEARCHER = "researcher"
    REPAIR = "repair"
    VERIFIER = "verifier"


class JobRequest(Contract):
    job_id: str
    role: Role
    commit_sha: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


class JobResult(Contract):
    job_id: str
    role: Role
    status: Literal["succeeded", "failed"]
    output: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None


class CodeLocation(Contract):
    path: str
    line: int = Field(ge=1)
    symbol: str | None = None


class ApiChange(Contract):
    provider: str
    operation: str
    rule_id: str
    breaking: bool
    description: str
    field: str | None = None


class GraphNode(Contract):
    kind: str
    key: str


class GraphEdge(Contract):
    source: GraphNode
    target: GraphNode
    kind: str
    confidence: float = Field(default=1, ge=0, le=1)
    location: CodeLocation | None = None


class RepositoryMap(Contract):
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    unresolved: list[CodeLocation] = Field(default_factory=list)


class Impact(Contract):
    node: GraphNode
    confidence: float
    direct: bool


class CheckResult(Contract):
    """The outcome of one command, such as a test suite, linter or type checker."""

    name: str
    command: str
    exit_code: int

    @property
    def passed(self) -> bool:
        return self.exit_code == 0


class RepairCandidate(Contract):
    candidate_id: str
    strategy: str
    patch: str
    explanation: str


class CandidateVerdict(Contract):
    candidate_id: str
    checks: list[CheckResult]
    regressions: list[str] = Field(default_factory=list)

    @property
    def passed(self) -> bool:
        return bool(self.checks) and not self.regressions and all(c.passed for c in self.checks)


class Verdict(Contract):
    """The Verifier's decision. `selected` is None when no candidate passed."""

    candidates: list[CandidateVerdict]
    selected: str | None = None

    @model_validator(mode="after")
    def selected_candidate_must_have_passed(self) -> Self:
        passing = {c.candidate_id for c in self.candidates if c.passed}
        if self.selected is not None and self.selected not in passing:
            raise ValueError("the selected candidate did not pass verification")
        return self
