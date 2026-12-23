"""Build the clean public export of HEAD and run the export's OWN tests in it (ACCEPTANCE P11.5). No network.

  python scripts/prove_export.py <new empty folder outside any repository> <out.json> [processes]"""

import datetime as dt
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def git(where: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=where, capture_output=True, text=True, check=True).stdout.strip()


def main() -> int:
    to, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    ex = subprocess.run(["bash", str(ROOT / "scripts" / "export_public.sh"), str(to)], capture_output=True, text=True)
    print(ex.stdout + ex.stderr)
    if ex.returncode:
        return 1
    env = {**os.environ, "PYTHONPATH": str(to / "src")}
    cp = subprocess.run([sys.executable, "scripts/test_parts.py", *sys.argv[3:4]], cwd=to, env=env, capture_output=True,
                        text=True)
    said = cp.stdout.strip().splitlines()[-1]
    d = {"what": "the public export's own tests, run inside the export", "passed": cp.returncode == 0, "tests": said,
         "at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"), "commit": git(ROOT, "rev-parse", "HEAD"),
         "src": git(ROOT, "rev-parse", "HEAD:src"), "commits": int(git(to, "rev-list", "--count", "HEAD")),
         "remotes": len(git(to, "remote").split()), "files": len(git(to, "ls-files").splitlines())}
    out.write_text(json.dumps(d, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(d, indent=1) if d["passed"] else cp.stdout[-3000:])
    return cp.returncode


if __name__ == "__main__":
    sys.exit(main())
