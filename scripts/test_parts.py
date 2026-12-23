"""Run every test exactly once, in N processes (pytest has no such option without a plugin).

  python scripts/test_parts.py [-rA] [N]      # -rA: name every test; last line: totals, like pytest's own

Exit code 0 only if every collected test ran and none failed."""

import os
import re
import subprocess
import sys
import time

PYTEST = [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-o", "addopts=", "-q"]


def main() -> int:
    args, t = sys.argv[1:], time.time()
    every = args[:1] == ["-rA"]
    n = int(args[-1]) if args[int(every):] else min(8, os.cpu_count() or 2)
    names = ("PASSED ", "SKIPPED ", "XFAIL ", "FAILED ", "ERROR ") if every else ("FAILED ", "ERROR ")
    found = subprocess.run([*PYTEST, "--collect-only"], capture_output=True, text=True)
    ids = [x for x in found.stdout.splitlines() if "::" in x]
    if found.returncode:  # a file that cannot be imported: its tests are not in the list
        print(found.stdout[-3000:] + found.stderr[-3000:])
    code = "import sys, pytest; sys.exit(pytest.main(sys.argv[1:] + sys.stdin.read().splitlines()))"
    ps = [subprocess.Popen([sys.executable, "-c", code, *PYTEST[3:], *args[:int(every)]], text=True,
                           stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
          for _ in range(min(n, len(ids)))]  # one without any id would run them all
    for i, p in enumerate(ps):
        assert p.stdin
        p.stdin.write("\n".join(ids[i::n]))
        p.stdin.close()
    outs = [p.stdout.read() for p in ps if p.stdout]
    bad = [p for p in ps if p.wait()]
    for p, o in zip(ps, outs, strict=True):
        if p.returncode not in (0, 1) or not o:
            print(f"a test process ended with code {p.returncode}: {o[-1500:]}")
    for x in (x for o in outs for x in o.splitlines() if x.startswith(names)):
        print(x)
    done = {k: sum(int(m) for o in outs for m in re.findall(rf"(\d+) {k}", (o.splitlines() or [""])[-1]))
            for k in ("failed", "passed", "skipped", "error")}
    ok = not found.returncode and not bad and bool(ids) and done["passed"] + done["skipped"] == len(ids)
    print(("" if ok else "NOT ALL PASSED: ") + ", ".join(f"{v} {k}" for k, v in done.items() if v)
          + f" of {len(ids)} in {time.time() - t:.0f}s ({n} processes)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
