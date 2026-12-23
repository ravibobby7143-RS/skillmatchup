"""LIVE proof of the watch and its notifications on this Mac (ACCEPTANCE P9.2 / P9.4). Installs a REAL launchd agent,
lets launchd start it, and removes it again. Independent evidence comes from launchctl and from macOS's own log (the
number of banners `usernoted` presented), not from SkillMatchup's say-so.

  python scripts/prove_watch.py <installed skillmatchup> <state folder with discovery data> <out.json>

Only counts, kinds and times are recorded: no skill names, no paths of this machine."""

import datetime as dt
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

EXE, HOME, OUT = Path(sys.argv[1]).absolute(), Path(sys.argv[2]).absolute(), Path(sys.argv[3])
LABEL = "com.skillmatchup.digest"
PLIST = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
DOMAIN = f"gui/{os.getuid()}"
STEPS: list[dict[str, object]] = []


def run(*cmd: str, timeout: float = 700) -> tuple[int, str]:
    env = {**os.environ, "SKILLMATCHUP_HOME": str(HOME)}
    env.pop("SKILLMATCHUP_USER_HOME", None)
    cp = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=timeout)
    return cp.returncode, (cp.stdout + cp.stderr).strip()


def sr(*args: str) -> tuple[int, str]:
    return run(str(EXE), *args)


def state() -> dict:
    return json.loads((HOME / "watch-state.json").read_text())


def loaded() -> bool:
    return run("launchctl", "print", f"{DOMAIN}/{LABEL}")[0] == 0


def digest_sha() -> str | None:
    f = HOME / "digest.txt"
    return hashlib.sha256(f.read_bytes()).hexdigest()[:16] if f.exists() else None


def banners(since: float) -> int:
    """How many osascript notifications macOS presented since then, from the unified log."""
    time.sleep(3)
    start = dt.datetime.fromtimestamp(since).strftime("%Y-%m-%d %H:%M:%S")
    _, txt = run("/usr/bin/log", "show", "--start", start, "--style", "compact", "--info", "--predicate",
                 'process == "usernoted" AND eventMessage BEGINSWITH "Presenting" AND '
                 'eventMessage CONTAINS "com.apple.ScriptEditor2"')
    return len(set(re.findall(r'uuid:"([0-9A-F]+)"', txt)))


def step(name: str, ok: bool, **facts: object) -> None:
    STEPS.append({"step": name, "ok": bool(ok), "at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
                  **facts})
    print(("ok   " if ok else "FAIL ") + name, facts, flush=True)


def wait_run(since: float, seconds: float) -> bool:
    end = time.time() + seconds
    while time.time() < end:
        if float(state().get("last_digest") or 0) >= since:
            return True
        time.sleep(1)
    return False


def forget_one() -> None:
    """Make one known finding unseen again, i.e. a real change for the next digest."""
    c = sqlite3.connect(HOME / "skillmatchup.db")
    k = c.execute("SELECT key FROM digest_state ORDER BY key LIMIT 1").fetchone()[0]
    c.execute("DELETE FROM digest_state WHERE key=?", (k,))
    c.commit()
    c.close()


def main() -> int:
    if PLIST.exists() or loaded():
        sys.exit("refused: a SkillMatchup schedule is already installed on this Mac; not touching it")
    step("nothing installed before", True, plist=False, loaded=False)
    at = dt.datetime.now() + dt.timedelta(seconds=300)  # after the two forced runs, however slow
    at = at.replace(second=0, microsecond=0)
    t = time.time()
    rc, out = sr("schedule", "--install", "--daily", "--at", at.strftime("%H:%M"))
    step("install (daily)", rc == 0 and PLIST.exists() and loaded() and "launchd started the job" in out, rc=rc,
         plist=PLIST.exists(), loaded=loaded(), calendar=f"daily {at:%H:%M}",
         digest_ran_at_install=bool(state().get("last_digest")))
    if rc:
        print(out)
        return 1
    try:
        t = time.time()
        rc, out = sr("schedule", "--run-now")
        first, s = digest_sha(), state()
        n = banners(t)
        kinds = sorted(set(re.findall(r"^- \[(\w+)\]", (HOME / "digest.txt").read_text(), re.M))) if first else []
        step("forced run writes a change digest, one notification", rc == 0 and s["changes"] > 0 and n == 1 and
             bool(first), rc=rc, changes=s["changes"], kinds=kinds, reported=s["notification"], macos_banners=n)
        t = time.time()
        rc, _ = sr("schedule", "--run-now")
        n, s = banners(t), state()
        step("second forced run is silent", rc == 0 and s["changes"] == 0 and n == 0 and digest_sha() == first, rc=rc,
             changes=s["changes"], macos_banners=n, digest_file_unchanged=digest_sha() == first)
        t = at.timestamp()
        ok = wait_run(t, max(5.0, t - time.time()) + 90)
        s = state()
        step("launchd starts the run at the calendar time by itself", ok and s["reason"] == "scheduled",
             reason=s.get("reason"), seconds_after_the_time=round(float(s["last_digest"]) - t, 1), changes=s["changes"])
        # missed while the Mac was off / logged out: unload, pretend the last run was 3 days ago, load again
        # (today's time is moved to 2 hours ago, so the run at load can only be a late one)
        sr("schedule", "--install", "--daily", "--at", f"{dt.datetime.now() - dt.timedelta(hours=2):%H:%M}")
        run("launchctl", "bootout", f"{DOMAIN}/{LABEL}")
        time.sleep(2)
        (HOME / "watch-state.json").write_text(json.dumps({**state(), "last_run": time.time() - 3 * 86400}))
        t = time.time()
        run("launchctl", "bootstrap", DOMAIN, str(PLIST))
        ok = wait_run(t, 90)
        s = state()
        step("missed runs are made up once at load", ok and s["reason"] == "catch-up", reason=s.get("reason"),
             missed_days=3)
        run("launchctl", "bootout", f"{DOMAIN}/{LABEL}")
        time.sleep(2)
        t = time.time()
        run("launchctl", "bootstrap", DOMAIN, str(PLIST))
        time.sleep(8)
        s = state()
        step("loading again does not run twice", float(s["last_start"]) >= t and float(s["last_digest"]) < t,
             job_started=float(s["last_start"]) >= t, digest_ran=float(s["last_digest"]) >= t)
        now = dt.datetime.now()
        window = f"{now - dt.timedelta(minutes=30):%H:%M}-{now + dt.timedelta(minutes=30):%H:%M}"
        sr("config", "set", "notify.quiet_hours", window)
        forget_one()
        before, t = digest_sha(), time.time()
        sr("schedule", "--run-now")
        n, s = banners(t), state()
        step("quiet hours: the change is written, no notification", s["changes"] == 1 and n == 0 and
             s["notification"] == "quiet hours" and digest_sha() != before, changes=s["changes"], macos_banners=n,
             reported=s["notification"], digest_written=digest_sha() != before)
        sr("config", "unset", "notify.quiet_hours")
        sr("config", "set", "notify.enabled", "off")
        forget_one()
        t = time.time()
        sr("schedule", "--run-now")
        n, s = banners(t), state()
        step("notifications off: the change is written, no notification", s["changes"] == 1 and n == 0 and
             s["notification"] == "off", changes=s["changes"], macos_banners=n, reported=s["notification"])
        sr("config", "unset", "notify.enabled")
        rc, out = sr("schedule", "--install", "--weekly", "--day", "fri", "--at", "18:30")
        step("change to weekly in place", rc == 0 and loaded() and "every Friday at 18:30" in out, rc=rc)
        rc, out = sr("schedule", "--status")
        step("status", rc == 0 and "every Friday at 18:30" in out and "next run: Fri" in out, rc=rc)
    finally:
        rc, out = sr("schedule", "--uninstall")
        _, lst = run("launchctl", "list")
        step("uninstall leaves nothing", rc == 0 and not PLIST.exists() and not loaded() and LABEL not in lst, rc=rc,
             plist=PLIST.exists(), loaded=loaded(), in_launchctl_list=LABEL in lst)
        rc, out = sr("schedule", "--uninstall")
        step("uninstall again is harmless", rc == 0 and "nothing changed" in out, rc=rc)
        ok = all(s["ok"] for s in STEPS)
        ver = run("sw_vers", "-productVersion")[1]
        OUT.write_text(json.dumps({"what": "launchd watch + notifications, live", "macos": ver, "passed": ok,
                                   "steps": STEPS}, indent=1) + "\n")
        print("PASSED" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
