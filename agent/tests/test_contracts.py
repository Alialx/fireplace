import pytest
from pydantic import ValidationError

from fireplace_agent.contracts import CandidateVerdict, CheckResult, Verdict


def candidate(
    candidate_id: str, exit_code: int, regressions: list[str] | None = None
) -> CandidateVerdict:
    check = CheckResult(name="tests", command="pytest", exit_code=exit_code)
    return CandidateVerdict(
        candidate_id=candidate_id, checks=[check], regressions=regressions or []
    )


def test_passing_candidate_can_be_selected() -> None:
    assert Verdict(candidates=[candidate("a", 0)], selected="a").selected == "a"


@pytest.mark.parametrize(
    "rejected",
    [
        candidate("a", 1),
        candidate("a", 0, ["test removed"]),
        CandidateVerdict(candidate_id="a", checks=[]),
    ],
)
def test_unverified_candidate_cannot_be_selected(rejected: CandidateVerdict) -> None:
    with pytest.raises(ValidationError):
        Verdict(candidates=[rejected], selected="a")


def test_no_passing_candidate_is_a_valid_outcome() -> None:
    assert Verdict(candidates=[candidate("a", 1)]).selected is None
