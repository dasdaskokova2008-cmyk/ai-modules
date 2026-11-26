"""Entry point executed INSIDE the sandbox container: JSON RunnerInput on stdin → RunReport JSON on stdout."""
from __future__ import annotations

import sys


def main() -> int:
    from app.modules.base import RunContext
    from app.modules.runner.module import RunnerInput, run_locally

    data = RunnerInput.model_validate_json(sys.stdin.read())
    report = run_locally(data, RunContext(), engine_id="docker")
    sys.stdout.write(report.model_dump_json() + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
