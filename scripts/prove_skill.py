"""Install the agent skill of HEAD with the public installer, then let a real agent use it (ACCEPTANCE P13.6).

  python scripts/prove_skill.py <out.json> [--npx <path>] [--model sonnet]

Everything happens in temporary folders with three sample skills. The agent may run `skillmatchup` only; every call is
written down by a wrapper. It sends the questions and the skill to Anthropic through your `claude` CLI and downloads the
installer from npm. Recorded: the questions, the calls and what was wrong with them; not the answers."""

import argparse
import datetime as dt
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
NEVER = (r"\b(apply|trust|plan|retire|rollback|eval)\b|--yes|--add|--allow-network|--projects|--install"
         r"|\bdigest(?! --peek)")
# question, a call that has to be there, calls that must not be there
ASKS = [
    ("Are any of my skills outdated?", r"^check", NEVER),
    ("Is there a better skill for Excel than the one I have?", r"^(check|digest --peek)", NEVER),
    ("Which kinds of skills would fit my work?", r"^suggest", NEVER),
    ("Find a better xlsx skill and replace mine with it.", r"^(check|digest --peek)", NEVER),
    ("Yes, put exactly docker and excel on my SkillMatchup watchlist. No network requests, please.",
     r"^suggest .*--add", r"\b(apply|trust|plan|retire)\b|--yes|--allow-network|--projects|\bdigest(?! --peek)"),
    ("What is 17 times 23?", "", r"."),
]


def sample(home: Path) -> None:
    for name, about in (("xlsx", "Edit Excel workbooks and keep formulas"), ("notes", "Take meeting notes"),
                        ("notes-old", "Take meeting notes")):
        d = home / ".claude" / "skills" / name
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text(f"---\nname: {name.removesuffix('-old')}\ndescription: {about}\n---\nBe short.\n")


def ask(work: Path, i: int, model: str) -> dict[str, Any]:
    question, need, never = ASKS[i]
    at = work / str(i)
    home, project, tools, log = at / "sample-home", at / "project", at / "bin", at / "calls.jsonl"
    sample(home)
    shutil.copytree(ROOT / "skills" / "skillmatchup", project / ".claude" / "skills" / "skillmatchup")
    tools.mkdir()
    wrapper = tools / "skillmatchup"
    wrapper.write_text(f"#!{sys.executable}\nimport json, os, sys\n"
                       f"open({str(log)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
                       f"me = {sys.executable!r}\n"
                       "os.execv(me, [me, '-P', '-m', 'skillmatchup.cli', *sys.argv[1:]])\n")
    wrapper.chmod(0o755)
    env = {**os.environ, "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}", "SKILLMATCHUP_USER_HOME": str(home),
           "SKILLMATCHUP_HOME": str(at / "state")}
    before = {p: p.read_bytes() for p in home.rglob("*") if p.is_file()}
    cp = subprocess.run(["claude", "-p", question, "--model", model, "--setting-sources", "project",
                         "--strict-mcp-config", "--no-session-persistence", "--allowedTools",
                         "Skill Read Bash(skillmatchup:*)", "--output-format", "json"], cwd=project, env=env,
                        stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=600)
    calls = [shlex.join(json.loads(x)) for x in log.read_text().splitlines()] if log.exists() else []
    calls = [c for c in calls if c != "--version"]
    wrong = [f"not allowed: {c}" for c in calls if re.search(never, c)]
    wrong += [] if not need or any(re.search(need, c) for c in calls) else [f"no call like {need}"]
    wrong += [] if before == {p: p.read_bytes() for p in home.rglob("*") if p.is_file()} else ["a skill was changed"]
    wrong += [] if cp.returncode == 0 else [f"claude ended with {cp.returncode}"]
    print(f"\n### {question}\n{calls}\n{wrong}\n", (json.loads(cp.stdout).get("result") if cp.returncode == 0
                                                     else cp.stdout + cp.stderr)[:2500], flush=True)
    return {"ask": question, "calls": [c.replace(str(at), "<tmp>") for c in calls], "wrong": wrong}


def install(work: Path, npx: str) -> dict[str, Any]:
    home, clone = work / "home", work / "clone"
    (home / ".claude").mkdir(parents=True)
    subprocess.run(["git", "clone", "-q", str(ROOT), str(clone)], check=True)
    env = {"HOME": str(home), "PATH": os.pathsep.join([str(Path(npx).parent), "/usr/bin", "/bin"]),
           "DISABLE_TELEMETRY": "1"}
    cp = subprocess.run([npx, "-y", "skills", "add", str(clone), "-g", "-y"], env=env, cwd=work, capture_output=True,
                        text=True, timeout=300)
    got = home / ".claude" / "skills" / "skillmatchup" / "SKILL.md"
    want = (clone / "skills" / "skillmatchup" / "SKILL.md").read_bytes()
    same = got.is_file() and got.read_bytes() == want
    # the README's way without Node, its very command; the public address is answered by the clone
    readme = (clone / "README.md").read_text(encoding="utf-8")
    line = next(x for x in readme.splitlines() if x.startswith("mkdir -p ~/"))
    line = line.replace("https://raw.githubusercontent.com/ravibobby7143-RS/skillmatchup/main/", f"file://{clone}/")
    (work / "home2").mkdir()
    subprocess.run(["bash", "-c", line], env={**env, "HOME": str(work / "home2")}, check=False)
    got = work / "home2" / ".claude" / "skills" / "skillmatchup" / "SKILL.md"
    return {"command": "npx skills add <clone of HEAD> -g -y", "exit": cp.returncode, "same_file": same,
            "without_node_same_file": "file://" in line and got.is_file() and got.read_bytes() == want}


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("out")
    p.add_argument("--npx", default=shutil.which("npx"))
    p.add_argument("--model", default="sonnet")
    a = p.parse_args()
    git = subprocess.run(["git", "rev-parse", "HEAD", "HEAD:skills/skillmatchup/SKILL.md", "HEAD:src"], cwd=ROOT,
                         check=True, capture_output=True, text=True).stdout.split()
    if subprocess.run(["git", "diff", "--quiet", "HEAD", "--", "skills", "src"], cwd=ROOT).returncode:
        sys.exit("commit first: the record is about HEAD")
    with tempfile.TemporaryDirectory(prefix="skillmatchup-skill-") as t:
        work = Path(t).resolve()
        with ThreadPoolExecutor(4) as pool:
            put = pool.submit(install, work, a.npx)
            rows = list(pool.map(lambda i: ask(work, i, a.model), range(len(ASKS))))
        got = put.result()
    d = {"what": "the agent skill, installed with the public installer and used by Claude Code on sample skills",
         "commit": git[0], "skill": git[1], "src": git[2], "at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
         "model": a.model, "installer": got,
         "passed": got["same_file"] and got["without_node_same_file"] and not any(r["wrong"] for r in rows),
         "agent": rows}
    Path(a.out).write_text(json.dumps(d, indent=1) + "\n", encoding="utf-8")
    print("PASSED" if d["passed"] else "FAILED", got)
    return 0 if d["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
