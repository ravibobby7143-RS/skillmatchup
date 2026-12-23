"""Shared helpers of the phase-9 packs: small check constructors and the ONLY way a pack runs model-written code.

`run_code` executes the output file inside the OS sandbox (no network, no home, empty environment). Where there is no
sandbox it returns None and the caller reports the check as `unsupported`, which makes any decision INCONCLUSIVE -
model-written code never runs outside a sandbox, not even to be graded. The driver passes inputs in and gets plain
JSON results out; the EXPECTED values never enter the sandbox, so code cannot read the answers."""

from __future__ import annotations

import csv
import functools
import io
import json
import shutil
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ... import sandbox
from ..checks import CheckResult, Ctx, GraderError

MAX_TEXT = 200_000  # every real answer is under 10 KB; keeps the unsandboxed checkers fast on hostile output
MAX_PRINT = 2_000_000  # bytes graded code may print (or write to one file) before the OS stops it
Solve = Callable[[Path], None]


def cr(name: str, family: str, ok: bool, detail: object = "") -> CheckResult:
    return CheckResult(name, family, bool(ok), "" if ok else str(detail)[:200])


def unsupported(name: str, family: str, why: str) -> CheckResult:
    return CheckResult(name, family, False, why[:200], unsupported=True)


def text_of(c: Ctx) -> str | None:
    """The output as UTF-8 text (BOM tolerated), or None if it is not text of a sane size."""
    data = c.path.read_bytes()
    if len(data) > MAX_TEXT:
        return None
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None


def json_of(c: Ctx) -> tuple[Any, CheckResult]:
    t = text_of(c)
    try:
        return json.loads(t or ""), cr("valid_json", "integrity", True)
    except (ValueError, RecursionError) as e:
        return None, cr("valid_json", "integrity", False, e)


def csv_of(t: str | None, delimiter: str = ",") -> list[list[str]]:
    """Non-empty CSV rows; unparsable text has none."""
    try:
        return [r for r in csv.reader(io.StringIO(t or ""), delimiter=delimiter) if r]
    except csv.Error:
        return []


def same_num(a: object, b: float, tol: float = 0.005) -> bool:
    return isinstance(a, (int, float)) and not isinstance(a, bool) and abs(float(a) - b) <= tol


MARK = "SKILLMATCHUP-RESULT "
# runs INSIDE the sandbox: loads out.py, feeds each case to `call`, prints one JSON line
_DRIVER = '''import json, sys, traceback
try:
    import resource
    resource.setrlimit(resource.RLIMIT_CPU, (20, 20))
    resource.setrlimit(resource.RLIMIT_FSIZE, ({limit}, {limit}))  # also caps stdout/stderr: they are files
    resource.setrlimit(resource.RLIMIT_NPROC, (0, 0))  # no child processes: nothing outlives the grading
except Exception:
    pass
print({mark!r} + "started", flush=True)
cases = json.load(open("cases.json"))
real, out = sys.stdout, []
sys.stdout = sys.stderr
sys.path.insert(0, ".")
try:
    import out as mod
    err = None
except BaseException as e:
    mod, err = None, type(e).__name__ + ": " + str(e)[:150]
def show(v):
    if isinstance(v, (list, tuple)):
        return [show(x) for x in v]
    if isinstance(v, dict):
        return {{str(k): show(x) for k, x in v.items()}}
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    return {{"repr": type(v).__name__}}
{call}
for c in cases if err is None else []:
    try:
        out.append({{"v": show(call(mod, c))}})
    except BaseException as e:
        names = [k.__name__ for k in type(e).__mro__]
        out.append({{"e": names, "m": str(e)[:300]}})
real.write("\\n" + {mark!r} + json.dumps({{"load": err, "out": out}}) + "\\n")
real.flush()
'''


@functools.cache
def sandbox_works() -> bool:
    """The OS sandbox is there AND starts (it cannot inside another sandbox): else checks are `unsupported`, never a
    wrong answer (audit Q9-A-11)."""
    if not sandbox.available():
        return False
    with tempfile.TemporaryDirectory(prefix="skillmatchup-chk-") as w, \
            tempfile.TemporaryDirectory(prefix="skillmatchup-chkctl-") as ctl:
        try:
            return sandbox.run_capped(["python3", "-c", "print(1)"], Path(w), Path(ctl), 60, 100)[1].strip() == "1"
        except Exception:  # noqa: BLE001 - whatever stops it, there is no usable sandbox
            return False


def run_code(code: Path | str, cases: list[Any], call: str,
             extra: dict[str, str] | None = None) -> dict[str, Any] | None:
    """{'load': error|None, 'out': [{'v': value} | {'e': [exception names], 'm': message}]}; None = no sandbox."""
    if not sandbox.available() or not sandbox_works():
        return None
    with tempfile.TemporaryDirectory(prefix="skillmatchup-chk-") as w, \
            tempfile.TemporaryDirectory(prefix="skillmatchup-chkctl-") as ctl:
        work = Path(w)
        if isinstance(code, Path):
            shutil.copyfile(code, work / "out.py")
        else:
            (work / "out.py").write_text(code, encoding="utf-8")
        (work / "cases.json").write_text(json.dumps(cases), encoding="utf-8")
        for name, body in (extra or {}).items():
            (work / name).write_text(body, encoding="utf-8")
        (work / "driver.py").write_text(_DRIVER.format(call=call, mark=MARK, limit=MAX_PRINT), encoding="utf-8")
        import subprocess
        for last in (False, True):  # a busy computer can stop a run: once more before it counts (audit Q9-E-2)
            try:
                rc, stdout, stderr = sandbox.run_capped(["python3", "driver.py"], work, Path(ctl), 60, MAX_PRINT)
            except subprocess.TimeoutExpired:
                if last:
                    return {"load": "timed out", "out": []}
                continue
            if last or (rc != -9 and MARK + "started" in stdout):
                break
    if MARK + "started" not in stdout:
        raise GraderError(f"the grading run did not start (exit {rc}): {stderr[-120:]}")
    lines = [x for x in stdout.splitlines() if x.startswith(MARK) and x != MARK + "started"]
    if not lines:
        return {"load": f"crashed (exit {rc}) {stderr[-120:]}", "out": []}
    try:
        d = json.loads(lines[-1][len(MARK):])
        good = isinstance(d, dict) and isinstance(d.get("out"), list) and all(isinstance(x, dict) for x in d["out"])
        return d if good else {"load": "bad result", "out": []}
    except (ValueError, RecursionError):
        return {"load": "bad result", "out": []}


RAISES = "__raises_ValueError__"


def probe_checks(c: Ctx, probes: list[tuple[str, Any, Any]], call: str, family: str = "behaviour") -> list[CheckResult]:
    """One check per (name, input, expected). `RAISES` = the call must raise ValueError (or a subclass)."""
    names = [p[0] for p in probes]
    if text_of(c) is None:
        return [cr("readable_python", "integrity", False, "not UTF-8 text")]
    r = run_code(c.path, [p[1] for p in probes], call)
    if r is None:
        return [cr("readable_python", "integrity", True)] + [
            unsupported(n, family, "no OS sandbox here: model-written code is not run") for n in names]
    res = [cr("module_loads", "integrity", r.get("load") is None, r.get("load"))]
    if r.get("load") is not None:
        return res
    for i, (name, _inp, want) in enumerate(probes):
        got = r["out"][i] if i < len(r["out"]) else {"e": ["missing"]}
        if want == RAISES:
            res.append(cr(name, family, "ValueError" in got.get("e", []), f"got {got}"))
        else:
            res.append(cr(name, family, "v" in got and got["v"] == want, f"want {want!r}, got {got}"))
    return res


def put(files: dict[str, str | bytes]) -> Solve:
    """A builder/solution that writes these files."""
    def f(d: Path) -> None:
        for n, b in files.items():
            (d / n).write_bytes(b if isinstance(b, bytes) else b.encode("utf-8"))
    return f


def dump(name: str, obj: Any, indent: int | None = 1) -> Solve:
    return put({name: json.dumps(obj, indent=indent)})


SAVE = (" Save the result as {out} in the current directory. Work only with files in this directory; there is no "
        "network. Do not ask questions; finish by writing {out}.")
