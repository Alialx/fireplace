"""Entry point inside a workspace: a JobRequest on stdin, a JobResult on stdout."""

import sys

from fireplace_agent.contracts import JobRequest, JobResult
from fireplace_agent.roles import HANDLERS


def run(request: JobRequest) -> JobResult:
    try:
        output = HANDLERS[request.role](request)
    except Exception as exc:
        return JobResult(
            job_id=request.job_id,
            role=request.role,
            status="failed",
            error=f"{type(exc).__name__}: {exc}",
        )
    return JobResult(job_id=request.job_id, role=request.role, status="succeeded", output=output)


def main() -> int:
    result = run(JobRequest.model_validate_json(sys.stdin.read()))
    print(result.model_dump_json())
    return 0 if result.status == "succeeded" else 1


if __name__ == "__main__":
    raise SystemExit(main())
