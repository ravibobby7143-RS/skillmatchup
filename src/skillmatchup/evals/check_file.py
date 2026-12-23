"""Grade one output file in a process of its own: `python -m skillmatchup.evals.check_file <task id> <file>`.

The file checkers (HTML, CSS, CSV, JSON, .docx) only read a file, but a hostile file can make any parser use gigabytes
or run for minutes (audits S9-A-3, S9-B-1). Here such a file costs its own run, never the computer's memory."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from .checks import CheckResult, Ctx, GraderError
from .tasks import Task

MAX_RSS = 1_000_000_000
TIMEOUT = 60.0
SMALL = 2_000  # bytes: below this no checker can get expensive, so it runs in this process (audit S9-C-2)
FORMATS = (".html", ".css", ".csv", ".json", ".docx")


def check(task: Task, out: Path, timeout: float = TIMEOUT) -> list[CheckResult]:
    from .suites import all_tasks
    if out.suffix not in FORMATS or (out.suffix != ".docx" and out.stat().st_size <= SMALL) or not any(
            t is task for t in all_tasks()):
        return task.check(Ctx(out))
    try:
        # -P and an empty folder: a json.py in the folder the user stands in is never imported (audit S9-C-1)
        with tempfile.TemporaryDirectory(prefix="skillmatchup-check-") as empty:
            cp = subprocess.run([sys.executable, "-P", "-m", "skillmatchup.evals.check_file", task.id,
                                 os.path.abspath(out)], text=True, capture_output=True, timeout=timeout, check=False,
                                stdin=subprocess.DEVNULL, cwd=empty, env=_env())
        if cp.returncode not in (0, 9):  # not the limits: the grader itself failed (audits Q9-D-1, Q9-E-2)
            raise GraderError((cp.stderr.strip().splitlines() or [f"exit {cp.returncode}"])[-1][:200])
        got = json.loads(cp.stdout)
        if isinstance(got, dict):  # a checker crash on this file, as it would happen in this process
            raise RuntimeError(str(got.get("crash")))
        return [CheckResult(**d) for d in got]
    except subprocess.TimeoutExpired as e:
        raise GraderError(f"no result within {timeout:g} s") from e
    except (ValueError, TypeError):
        return [CheckResult("readable_within_limits", "integrity", False,
                            "the file could not be read within the time and memory limits")]


def _env() -> dict[str, str]:
    """No keys or tokens for the grader, and no relative import path."""
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "USERPROFILE", "SYSTEMROOT", "TMPDIR", "TEMP",
                                                        "TMP", "SKILLMATCHUP_HOME", "LANG", "LC_ALL")}
    if p := [os.path.abspath(x) for x in os.environ.get("PYTHONPATH", "").split(os.pathsep) if x]:
        env["PYTHONPATH"] = os.pathsep.join(p)
    return env


def _watch_memory() -> None:
    try:
        import resource
    except ImportError:  # Windows: the time limit still holds
        return
    unit = 1 if sys.platform == "darwin" else 1024
    while resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * unit < MAX_RSS:
        time.sleep(0.02)
    os._exit(9)


def main() -> None:
    from .suites import all_tasks
    threading.Thread(target=_watch_memory, daemon=True).start()
    task = next(t for t in all_tasks() if t.id == sys.argv[1])
    try:
        print(json.dumps([r.as_dict() for r in task.check(Ctx(Path(sys.argv[2])))]))
    except (OSError, GraderError):
        raise
    except Exception as e:  # noqa: BLE001 - reported as data: the exit code is for the grader's own failures
        print(json.dumps({"crash": f"{type(e).__name__}: {e}"[:200]}))


if __name__ == "__main__":
    main()
