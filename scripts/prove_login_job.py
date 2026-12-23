"""LIVE proof that a job started by launchd can use the login of `gh` (ACCEPTANCE P11.1). Installs a REAL launchd agent
for one topic, starts it, and removes it again. No notification is shown (switched off for this state folder).

  python scripts/prove_login_job.py <installed skillmatchup> <new empty state folder> <out.json>

The job is stopped once GitHub answered twice as many requests as it does in an hour without a login.
Recorded: GitHub's limit as the job saw it, counts and times; no token, no account name, no path of this machine."""

import datetime as dt
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import prove_watch as pw

ENOUGH = 120  # GitHub gives 60 an hour without a login


def answers() -> int:
    """Requests that GitHub's API answered with content, except searches (they have a limit of their own)."""
    try:
        rows = [json.loads(x) for x in (pw.HOME / "network.log").read_text().splitlines()]
    except (OSError, ValueError):
        return 0
    return sum(r["url"].startswith("https://api.github.com/") and "/search/" not in r["url"] and
               r["result"].endswith(" bytes") for r in rows)


def main() -> int:
    if pw.PLIST.exists() or pw.loaded():
        sys.exit("refused: a SkillMatchup schedule is already installed on this Mac; not touching it")
    token = subprocess.run(["gh", "auth", "token", "--hostname", "github.com"], capture_output=True, text=True,
                           check=False).stdout.strip()
    if len(token) < 20:
        sys.exit("gh is not signed in: sign in yourself with `gh auth login`, then run this again")
    said = [pw.sr("config", "set", *kv) for kv in (("github.login", "gh"), ("notify.enabled", "off"),
                                                     ("github.content", "api"))]
    said.append(pw.sr("watch", "add", "kubernetes helm", "--allow-network"))
    try:
        said.append(pw.sr("schedule", "--install", "--daily", "--online", "--at", "09:00"))
        forced = subprocess.Popen([str(pw.EXE), "schedule", "--run-now"], stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL, env={**os.environ, "SKILLMATCHUP_HOME": str(pw.HOME)})
        end, in_job = time.time() + 300, ""
        while time.time() < end and answers() < ENOUGH:
            time.sleep(1)
            in_job = pw.run("launchctl", "print", f"{pw.DOMAIN}/{pw.LABEL}")[1]
        running = "state = running" in in_job
        forced.terminate()
    finally:
        said.append(pw.sr("schedule", "--uninstall"))
    quota = json.loads((pw.HOME / "github_quota.json").read_text())
    signed = {k: v for k, v in quota.items() if k.startswith("core#")}
    log = (pw.HOME / "network.log").read_text()
    kept = [f.name for f in pw.HOME.rglob("*") if f.is_file() and token.encode() in f.read_bytes()]
    left = max((float(v["remaining"]) for v in signed.values()), default=0)
    out = {"what": "a launchd job with the login of gh, live",
           "at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
           "code": subprocess.run(["git", "hash-object", "src/skillmatchup/login.py", "src/skillmatchup/netguard.py"],
                                  cwd=Path(__file__).parents[1], check=True, capture_output=True,
                                  text=True).stdout.split(),
           "started_by_launchd_and_running": running, "github_answers": answers(), "without_a_login_at_most": 60,
           "exit_codes": [rc for rc, _ in said],
           "token_in_job_environment": "GITHUB_TOKEN" in in_job or "GH_TOKEN" in in_job,
           "requests": len(log.splitlines()),
           "requests_left_as_the_job_saw_it": left,
           "token_in_output": token in "".join(t for _, t in said) + in_job, "token_in_files": kept,
           "job_left_behind": pw.PLIST.exists() or pw.loaded()}
    out["passed"] = bool(running and answers() > 60 and not any(out["exit_codes"]) and left > 60 and not kept
                         and not out["token_in_output"]
                         and not out["token_in_job_environment"] and not out["job_left_behind"])
    pw.OUT.write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out, indent=1))
    if not out["passed"]:
        print("\n".join(t for _, t in said).replace(str(pw.HOME), "<state>")[-3000:])
    return 0 if out["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
