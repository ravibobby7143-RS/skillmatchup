"""Run every command of the README's code blocks and install table from a clean clone of HEAD (ACCEPTANCE P11.4).

  python scripts/check_readme.py <out.json> [--schedule]

Own home folder, own uv tool folders; uv works from its cache only (UV_OFFLINE). `--schedule` also installs the real
launchd job of the README, looks at it and removes it again. When you have a schedule of your own, the job gets another
name (`own_schedule` in the record), so that yours is never touched; it is compared before and after.
GITHUB_TOKEN is passed on when set.
PyPI and GitHub are answered by the clone in the install commands (a local package index; git's insteadOf).
Recorded: command, exit code, seconds, or why it was not run."""

import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JOB = f"gui/{os.getuid()}/com.skillmatchup.digest"
PLIST = Path.home() / "Library" / "LaunchAgents" / "com.skillmatchup.digest.plist"


# launchctl with another job name: the real one is called, with a copy of the job file that has that name
OTHER = """#!/bin/bash
args=()
for a in "$@"; do
  if [ -f "$a" ]; then
    sed 's/com\\.skillmatchup\\.digest</com.skillmatchup.digest.readme-check</' "$a" > "$0.plist"; a="$0.plist"
  else
    a="${a/%com.skillmatchup.digest/com.skillmatchup.digest.readme-check}"
  fi
  args+=("$a")
done
exec /bin/launchctl "${args[@]}"
"""


def loaded(job: str) -> bool:
    return subprocess.run(["launchctl", "print", job], capture_output=True).returncode == 0


def yours() -> tuple[bytes, bool] | None:
    """The schedule that is installed on this Mac: its file, and whether it is loaded."""
    return (PLIST.read_bytes() if PLIST.exists() else b"", loaded(JOB)) if PLIST.exists() or loaded(JOB) else None


def commands(text: str) -> list[str]:
    """In reading order: code blocks line by line, and the commands of the install table."""
    out = []
    for m in re.finditer(r"```(?:bash|sh)\n(.*?)```|^\| (?:uv|Try|pipx|From)[^|]*\| (.*?) \|$", text, re.S | re.M):
        if m[1] is not None:
            out += [x for x in m[1].splitlines() if x.strip()]
        else:
            out += re.findall(r"`([^`]+)`", m[2])
    return out


def main() -> int:
    live = "--schedule" in sys.argv
    own = yours()
    job = f"{JOB}.readme-check" if own else JOB
    if own and loaded(job):
        sys.exit(f"refused: {job} is there already; not touching it")
    rows = []
    with tempfile.TemporaryDirectory(prefix="skillmatchup-readme-") as t:
        work = Path(t).resolve()
        clone, home = work / "clone", work / "home"
        subprocess.run(["git", "clone", "-q", str(ROOT), str(clone)], check=True)
        head, readme, src = subprocess.run(["git", "rev-parse", "HEAD", "HEAD:README.md", "HEAD:src"], cwd=clone,
                                           capture_output=True, text=True, check=True).stdout.split()
        cache, python = (subprocess.run(["uv", *a, "dir"], capture_output=True, text=True).stdout.strip()
                         for a in (["cache"], ["python"]))
        home.mkdir()
        index = work / "index" / "skillmatchup"
        subprocess.run(["uv", "build", "-q", "--wheel", "--out-dir", str(index), str(clone)], check=True)
        (index / "index.html").write_text("".join(f'<a href="{w.name}">{w.name}</a>\n' for w in index.glob("*.whl")),
                                          encoding="utf-8")
        env = {"HOME": str(home), "LANG": "en_US.UTF-8", "UV_OFFLINE": "1", "UV_CACHE_DIR": cache,
               "UV_PYTHON_INSTALL_DIR": python, "UV_TOOL_DIR": str(work / "tools"),
               "UV_TOOL_BIN_DIR": str(work / "bin"),
               "UV_INDEX": f"file://{index.parent}",
               # the public address is answered by the clone: the very command, on the commit under test
               "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": f"url.file://{clone}.insteadOf",
               "GIT_CONFIG_VALUE_0": "https://github.com/ravibobby7143-RS/skillmatchup",
               "GITHUB_TOKEN": os.environ.get("GITHUB_TOKEN", ""),
               "PATH": os.pathsep.join([str(work / "bin"), str(Path(shutil.which("uv") or "uv").parent), "/usr/bin",
                                        "/bin", "/usr/sbin", "/sbin"])}
        if own:
            (work / "bin").mkdir()
            (work / "bin" / "launchctl").write_text(OTHER, encoding="utf-8")
            (work / "bin" / "launchctl").chmod(0o755)
        cmds = commands((clone / "README.md").read_text(encoding="utf-8"))
        # taking the tool away comes last, whatever its place on the page
        gone = [c for c in cmds if "uninstall" in c]
        for c in [*[c for c in cmds if c not in gone], *gone]:
            if c in [r["cmd"] for r in rows]:
                continue
            why = ""
            if c.startswith("pipx") and not shutil.which("pipx"):
                why = "pipx is not installed here; the CI workflow runs it"
            elif c.startswith(("npx", "mkdir -p ~/.claude/skills/skillmatchup")):
                why = "installs the agent skill from the internet; scripts/prove_skill.py runs it against a clone"
            elif re.search("schedule --(un)?install", c) and not live:
                why = "installs or removes a real job; run with --schedule"
            if why:
                rows.append({"cmd": c, "ran": False, "why": why})
                continue
            at = time.time()
            try:
                cp = subprocess.run(["bash", "-c", c], cwd=clone, env=env, capture_output=True, text=True, timeout=600)
            except subprocess.TimeoutExpired:
                cp = subprocess.CompletedProcess(c, 124, "", "more than 10 minutes")
            rows.append({"cmd": c, "ran": True, "exit": cp.returncode, "seconds": round(time.time() - at, 1)})
            if cp.returncode:
                print((cp.stdout + cp.stderr).replace(str(work), "<tmp>")[-1500:])
            print(("ok  " if cp.returncode == 0 else "FAIL"), rows[-1], flush=True)
        left = live and loaded(job)
        if left:  # ours: none of that name was there at the start
            subprocess.run(["launchctl", "bootout", job], capture_output=True)
    same = yours() == own
    bad = [r["cmd"] for r in rows if r["ran"] and r["exit"]]
    out = {"what": "every README command from a clean clone, which also answers for PyPI and GitHub",
           "commit": head, "readme": readme, "src": src,
           "passed": not bad and not left and same,
           "at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
           "ran": sum(bool(r["ran"]) for r in rows), "not_run": sum(not r["ran"] for r in rows), "commands": rows}
    if live:
        out["job_left_behind"] = left
        out["own_schedule"] = "none" if not own else "CHANGED" if not same else (
            "there was one and it is unchanged; the job ran under another name")
    Path(sys.argv[1]).write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print("PASSED" if out["passed"] else f"FAILED: {bad}", f"({out['ran']} ran, {out['not_run']} not run)")
    return 0 if out["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
