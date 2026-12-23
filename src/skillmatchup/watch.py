"""The daily/weekly watch: one per-user scheduled job that runs the change-only digest (ACCEPTANCE P9.2).

macOS: a launchd agent. launchd starts a calendar job on wake when the Mac slept through it (several missed times
become one start). A Mac that was OFF or logged out gets no such start, so the agent also starts at login
(RunAtLoad) and every start first asks `due()`: a missed run is made up once, and nothing runs twice for one slot.
Windows: a Task Scheduler task with StartWhenAvailable (the same catch-up). Other systems: a crontab line is printed.

State lives in SKILLMATCHUP_HOME: watch.json (what is installed) and watch-state.json (what happened)."""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import os
import plistlib
import re
import secrets
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from . import db, digest, discovery, inventory, watchlist
from .invoke import prog as _P
from .invoke import safe

LABEL = digest.LAUNCHD_LABEL
TASK = "SkillMatchupDigest"
REPO = "https://github.com/ravibobby7143-RS/skillmatchup"
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
FULL_DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


class WatchError(RuntimeError):
    pass


@dataclass(frozen=True)
class Spec:
    every: str = "weekly"  # daily | weekly
    at: str = "09:00"  # local time
    day: str = "mon"  # weekly only
    online: bool = False

    def __post_init__(self) -> None:
        if self.every not in ("daily", "weekly") or self.day not in DAYS or \
                not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", self.at):
            raise WatchError("the time must be HH:MM (24 hours) and the day one of: " + ", ".join(DAYS))

    @property
    def hm(self) -> tuple[int, int]:
        return int(self.at[:2]), int(self.at[3:])

    def text(self) -> str:
        when = "every day" if self.every == "daily" else f"every {FULL_DAYS[DAYS.index(self.day)]}"
        return f"{when} at {self.at}, " + ("online: services you already consented to" if self.online else
                                          "offline: cached data only")

    def last_slot(self, now: dt.datetime) -> dt.datetime:
        """The most recent scheduled local time at or before `now` (aware)."""
        d = now.date()
        for _ in range(9):
            if self.every == "daily" or d.weekday() == DAYS.index(self.day):
                t = dt.datetime(d.year, d.month, d.day, *self.hm).astimezone(now.tzinfo if now.tzinfo != dt.UTC
                                                                             else None)
                if t <= now:
                    return t
            d -= dt.timedelta(days=1)
        raise AssertionError("unreachable: a slot occurs at least weekly")

    def next_slot(self, now: dt.datetime) -> dt.datetime:
        d = now.date()
        for _ in range(9):
            if self.every == "daily" or d.weekday() == DAYS.index(self.day):
                t = dt.datetime(d.year, d.month, d.day, *self.hm).astimezone()
                if t > now:
                    return t
            d += dt.timedelta(days=1)
        raise AssertionError("unreachable: a slot occurs at least weekly")


# ------------------------------------------------------------------ state
def _read(name: str) -> dict[str, Any]:
    try:
        d = json.loads((db.home() / name).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def state() -> dict[str, Any]:
    return _read("watch-state.json")


def note(**kw: Any) -> None:
    db.write_atomic(db.home() / "watch-state.json", json.dumps({**state(), **kw}, indent=1))


def installed_spec() -> Spec | None:
    d = _read("watch.json")
    try:
        return Spec(str(d["every"]), str(d["at"]), str(d["day"]), bool(d["online"]))
    except (KeyError, WatchError):
        return None


def due(spec: Spec, last_run: float | None, now: dt.datetime) -> bool:
    """True when the latest scheduled time has not been served yet. A `last_run` in the future (the clock was moved
    back) cannot be trusted and counts as not served."""
    return last_run is None or last_run > now.timestamp() + 60 or last_run < spec.last_slot(now).timestamp()


def finish(**kw: Any) -> None:
    """The end of a scheduled run, whatever its result; answers the `--run-now` it belongs to."""
    st = state()
    note(**{"last_end": time.time(), "served": st.get("serving") or "", "serving": "", "running": None, **kw})


def begin(now: dt.datetime | None = None) -> str:
    """Called by the scheduled job itself: '' = nothing to do now, else why it runs."""
    now = now or dt.datetime.now().astimezone()
    st = state()
    note(last_start=time.time())
    if st.get("force"):
        note(force=False, serving=st["force"], running=time.time())
        return "run-now"
    spec = installed_spec()
    if spec is None:  # started by hand or by a leftover job: behave like a plain digest
        note(running=time.time())
        return "no schedule recorded"
    last = st.get("last_run")
    if not due(spec, float(last) if isinstance(last, (int, float)) else None, now):
        return ""
    note(running=time.time())
    late = now - spec.last_slot(now)
    return "scheduled" if late < dt.timedelta(minutes=5) else "catch-up"


# ------------------------------------------------------------------ job definitions
def job_args(spec: Spec) -> list[str]:
    return [*digest.scheduled_args(spec.online), "--scheduled"]


def plist(spec: Spec, python: str | None = None) -> str:
    log = str(db.home() / "digest.launchd.log")
    cal = {"Hour": spec.hm[0], "Minute": spec.hm[1]}
    if spec.every == "weekly":
        cal = {"Weekday": (DAYS.index(spec.day) + 1) % 7, **cal}  # launchd: 0 = Sunday
    return plistlib.dumps({
        "Label": LABEL, "ProgramArguments": [python or sys.executable, *job_args(spec)],
        "StartCalendarInterval": cal, "RunAtLoad": True, "ProcessType": "Background", "LowPriorityIO": True,
        "StandardOutPath": log, "StandardErrorPath": log}).decode("utf-8")


def task_xml(spec: Spec, python: str | None = None, start: dt.date | None = None) -> str:
    """Task Scheduler definition: runs only while you are logged on (no password stored), catches up when missed."""
    exe = Path(python or sys.executable)
    quiet = exe.with_name("pythonw.exe")  # no console window flashes up
    args = " ".join(f'"{x}"' if re.search(r"[\s\\/]", x) else x for x in job_args(spec))
    by = ("<ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay>" if spec.every == "daily" else
          "<ScheduleByWeek><WeeksInterval>1</WeeksInterval><DaysOfWeek>"
          f"<{FULL_DAYS[DAYS.index(spec.day)]} /></DaysOfWeek></ScheduleByWeek>")
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>SkillMatchup change-only digest</Description></RegistrationInfo>
  <Triggers><CalendarTrigger>
    <StartBoundary>{(start or dt.date.today()).isoformat()}T{spec.at}:00</StartBoundary><Enabled>true</Enabled>
    {by}
  </CalendarTrigger></Triggers>
  <Principals><Principal id="Author"><LogonType>InteractiveToken</LogonType>
    <RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <ExecutionTimeLimit>PT1H</ExecutionTimeLimit>
  </Settings>
  <Actions Context="Author"><Exec><Command>{escape(str(quiet if quiet.is_file() else exe))}</Command>
    <Arguments>{escape(args)}</Arguments></Exec></Actions>
</Task>
"""


def cron_line(spec: Spec) -> str:
    h, m = spec.hm
    dow = "*" if spec.every == "daily" else str((DAYS.index(spec.day) + 1) % 7)
    args = " ".join(f'"{x}"' if "/" in x or " " in x else x for x in job_args(spec))
    return f"(crontab -l; echo '{m} {h} * * {dow} \"{sys.executable}\" {args}') | crontab -"


# ------------------------------------------------------------------ install / uninstall / run-now / status
def platform() -> str:
    return "launchd" if sys.platform == "darwin" else "schtasks" if sys.platform.startswith("win") else "cron"


def plist_path(folder: Path | None = None) -> Path:
    return (folder or Path.home() / "Library" / "LaunchAgents") / f"{LABEL}.plist"


def _run(*cmd: str) -> tuple[int, str]:
    try:
        cp = subprocess.run(list(cmd), capture_output=True, text=True, errors="replace", timeout=60, check=False)
    except (OSError, subprocess.SubprocessError) as e:
        return 1, type(e).__name__
    return cp.returncode, (cp.stdout + cp.stderr).strip()


def _domain() -> str:
    return f"gui/{os.getuid()}"


def loaded() -> bool:
    if platform() == "launchd":
        return _run("launchctl", "print", f"{_domain()}/{LABEL}")[0] == 0
    if platform() == "schtasks":
        return _run("schtasks", "/Query", "/TN", TASK)[0] == 0
    return False


def is_ours(p: Path) -> bool:
    """A launchd file is ours only if it parses, has our label and runs our command."""
    try:
        d = plistlib.loads(p.read_bytes())
        return d.get("Label") == LABEL and "skillmatchup.cli" in d.get("ProgramArguments", [])
    except Exception:  # noqa: BLE001 - any unreadable or foreign file is not ours
        return False


def refuse_reason(exe: str) -> str:
    """Why a job with this Python would not keep working ('' = fine)."""
    p = Path(exe).absolute()
    if any(x in p.parts for x in ("archive-v0", "builds-v0", "environments-v2")):
        return ("this copy of SkillMatchup is temporary (uvx/uv cache): install it first with "
                f"`uv tool install git+{REPO}` and run the installed `skillmatchup schedule --install`")
    if sys.platform == "darwin":
        for d in ("Desktop", "Documents", "Downloads"):
            if p.is_relative_to(Path.home() / d):
                return (f"macOS does not let background jobs read ~/{d}, and this copy of SkillMatchup lives there: "
                        "install it with `uv tool install .` (it goes to ~/.local) and run the installed "
                        "`skillmatchup schedule --install`")
    return ""


def _wait_for(key: str, since: float, seconds: float) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if float(state().get(key) or 0) >= since:
            return True
        time.sleep(0.25)
    return False


def _remember(spec: Spec) -> None:
    db.write_atomic(db.home() / "watch.json", json.dumps(asdict(spec), indent=1))
    # installing is not a missed run: the first run is the next scheduled time (or --run-now)
    note(last_run=time.time(), force=False, installed_at=db.now())


def install_command(spec: Spec) -> str:
    """The arguments that install exactly this schedule."""
    return (f"schedule --install --{spec.every} --at {spec.at}"
            + (f" --day {spec.day}" if spec.every == "weekly" else "") + (" --online" if spec.online else ""))


def install(spec: Spec) -> list[str]:
    why = refuse_reason(sys.executable)
    if why:
        raise WatchError(why)
    if platform() == "launchd":
        return _install_launchd(spec)
    if platform() == "schtasks":
        return _install_task(spec)
    raise WatchError("automatic install is supported on macOS and Windows; add this line yourself:\n"
                     + cron_line(spec))


def write_plist(spec: Spec, folder: Path | None = None) -> Path:
    dest = plist_path(folder)
    if dest.exists() and not is_ours(dest):
        q = str(dest).replace("'", "'\\''")
        raise WatchError(f"{dest} exists and was not written by SkillMatchup; look at it and remove it yourself first:"
                         f"\n  launchctl bootout gui/$(id -u) '{q}'; rm '{q}'")
    dest.parent.mkdir(parents=True, exist_ok=True)
    db.write_atomic(dest, plist(spec))
    return dest


def _install_launchd(spec: Spec) -> list[str]:
    dest = plist_path()
    if dest.exists() and not is_ours(dest):
        write_plist(spec)  # raises with the instructions
    prev = installed_spec() if loaded() else None
    was = [(f, f.read_text(encoding="utf-8")) for f in (dest, db.home() / "watch.json") if f.is_file()] if prev else []
    if loaded():
        _run("launchctl", "bootout", f"{_domain()}/{LABEL}")
    write_plist(spec)
    _remember(spec)
    t0 = time.time()
    rc, txt = 1, ""
    for _ in range(5):  # bootout finishes asynchronously: "5: Input/output error" right after it is transient
        rc, txt = _run("launchctl", "bootstrap", _domain(), str(dest))
        if rc == 0:
            break
        time.sleep(1)
    if rc != 0:
        _cleanup(dest)
        raise WatchError(f"launchd refused the job ({txt or rc}); {_restore(prev, was)}")
    if not _wait_for("last_start", t0, 30):  # launchd accepted it, but did it really start?
        tail = _log_tail()
        _run("launchctl", "bootout", f"{_domain()}/{LABEL}")
        _cleanup(dest)
        raise WatchError("launchd accepted the job but it could not start; " + _restore(prev, was)
                         + (f". Its log ends with: {tail}" if tail else ""))
    return [f"installed: {spec.text()}", f"  file: {dest}", "  checked: launchd started the job once just now "
            "(it had nothing to do yet)", f"  first digest: {_fmt(spec.next_slot(dt.datetime.now().astimezone()))}"]


def _restore(prev: Spec | None, was: list[tuple[Path, str]]) -> str:
    """Put the schedule back that worked before a change failed - its own files, which may name another Python
    (audit P9-G-5) - and say what is true now (audit P9-F-7)."""
    if prev is None:
        return "nothing is installed"
    dest = plist_path()
    for f, old in was:
        db.write_atomic(f, old)
    for _ in range(5):
        t0 = time.time()
        if _run("launchctl", "bootstrap", _domain(), str(dest))[0] == 0:
            if _wait_for("last_start", t0, 30):
                return f"your previous schedule ({prev.text()}) is active again"
            _run("launchctl", "bootout", f"{_domain()}/{LABEL}")
            break
        time.sleep(1)
    _cleanup(dest)
    return f"your previous schedule is gone too; to put it back: `{_P()} {install_command(prev)}`"


def _cleanup(dest: Path) -> None:
    for f in (dest, db.home() / "watch.json"):  # our own two files, never a user's
        f.unlink(missing_ok=True)


def _install_task(spec: Spec) -> list[str]:
    f = db.home() / "watch-task.xml"
    f.write_text(task_xml(spec), encoding="utf-16")
    rc, txt = _run("schtasks", "/Create", "/TN", TASK, "/XML", str(f), "/F")
    if rc != 0:
        old = installed_spec() if loaded() else None
        raise WatchError(f"Task Scheduler refused the task ({txt}); " + (
            f"your previous schedule ({old.text()}) is unchanged" if old else "nothing is installed"))
    _remember(spec)
    return [f"installed: {spec.text()}", f"  task: {TASK} (Task Scheduler)",
            f"  first digest: {_fmt(spec.next_slot(dt.datetime.now().astimezone()))}"]


def uninstall() -> list[str]:
    was = loaded()
    if platform() == "launchd":
        dest = plist_path()
        if dest.exists() and not is_ours(dest):
            raise WatchError(f"{dest} was not written by SkillMatchup; not touched")
        if was:
            _run("launchctl", "bootout", f"{_domain()}/{LABEL}")
            for _ in range(40):
                if not loaded():
                    break
                time.sleep(0.25)
        existed = dest.exists() or (db.home() / "watch.json").exists()
        _cleanup(dest)
    elif platform() == "schtasks":
        existed = was or (db.home() / "watch.json").exists()
        if was:
            _run("schtasks", "/Delete", "/TN", TASK, "/F")
        (db.home() / "watch.json").unlink(missing_ok=True)
        (db.home() / "watch-task.xml").unlink(missing_ok=True)
    else:
        raise WatchError("nothing was installed by SkillMatchup on this system; edit your crontab yourself")
    if loaded():
        raise WatchError("the job is still loaded; try again, or log out and in")
    if not was and not existed:
        return ["no schedule was installed; nothing changed"]
    return ["uninstalled: the job is unloaded and its file removed" if was else
            "uninstalled: the job was not active any more; what was left of it is removed",
            f"  kept: your digests and history in {db.home()}"]


def run_now(wait: float = 600) -> list[str]:
    if not loaded():
        sp = installed_spec()
        raise WatchError(f"the schedule is recorded but not active; run `{_P()} {install_command(sp)}`" if sp else
                         "no schedule is installed; use `digest` for a one-time run, or `schedule --install`")
    me = secrets.token_hex(4)
    note(force=me)

    def kick() -> tuple[int, str]:
        return _run("launchctl", "kickstart", f"{_domain()}/{LABEL}") if platform() == "launchd" else \
            _run("schtasks", "/Run", "/TN", TASK)
    seen = state().get("last_end")
    try:
        rc, txt = kick()
        if rc != 0:
            raise WatchError(f"the job could not be started ({txt or rc})")
        end = time.monotonic() + wait
        while (st := state()).get("served") != me:
            if time.monotonic() > end:
                raise WatchError(f"the job was started but did not finish within {wait:.0f} s; see `schedule --status`")
            if st.get("last_end") != seen and st.get("force") == me:  # an earlier run was in the way: start ours now
                seen = st.get("last_end")
                kick()
            time.sleep(0.25)
    finally:
        if state().get("force") == me:
            note(force=False)  # never leave a request behind that would start an extra run (audit A9-A-7)
    return ["the scheduled job ran: " + _outcome(state())]


def _fmt(t: dt.datetime) -> str:
    return t.strftime("%a %Y-%m-%d %H:%M")


def _when(ts: Any) -> str:
    return _fmt(dt.datetime.fromtimestamp(float(ts))) if isinstance(ts, (int, float)) else "never"


def _outcome(st: dict[str, Any]) -> str:
    if st.get("error"):
        return f"FAILED ({safe(str(st['error']))})"
    n = int(st.get("changes") or 0)
    told = str(st.get("notification") or "none")
    out = f"{n} change(s); notification: {told}" if n else "no change (silent)"
    if not n and told not in ("none", "not requested"):
        out += f"; an earlier change was announced now: {told}"
    miss = [str(x) for x in st.get("skipped") or []]
    if miss:  # "no change" must never hide "could not look" (audit P9-A-2)
        out += f"; BUT {len(miss)} check(s) could not run: {safe(miss[0])}" + (" ..." if len(miss) > 1 else "")
    return out


def _log_tail() -> str:
    try:
        return safe(" ".join((db.home() / "digest.launchd.log").read_text(errors="replace").split())[-300:])
    except OSError:
        return ""


def _python_gone() -> str:
    """The Python the job file points to, if it is not there any more."""
    p = plist_path()
    if platform() != "launchd" or not is_ours(p):
        return ""
    exe = str(plistlib.loads(p.read_bytes())["ProgramArguments"][0])
    return "" if Path(exe).exists() else exe


def looks_online() -> tuple[bool, str]:
    """(does a job run that looks on the internet, the command that sets one up at the time you already chose). A cron
    job cannot be seen, only that it ran (audits P10-B-3, P10-C-8, P10-D-2, P10-D-4)."""
    spec = installed_spec()
    if platform() == "cron":
        st = state()
        ran = st.get("last_digest")
        return (st.get("reason") == "no schedule recorded" and st.get("online") is True and isinstance(ran, int | float)
                and time.time() - ran < 8 * 86400), f"{_P()} schedule --daily --online"
    cmd = install_command(dataclasses.replace(spec, online=True)) if spec else "schedule --install --daily --online"
    return bool(spec and spec.online and loaded() and not _python_gone()), f"{_P()} {cmd}"


def status() -> dict[str, Any]:
    spec, st, on = installed_spec(), state(), loaded()
    again = f"`{_P()} {install_command(spec)}`" if spec else f"`{_P()} schedule --install`"  # as it was (P9-B-3)
    out: dict[str, Any] = {"installed": bool(spec) and on, "loaded": on, "schedule": spec.text() if spec else None,
                           "problem": ""}
    if platform() == "launchd":
        p = plist_path()
        out["file"] = str(p) if p.exists() else None
        if spec and not on:
            out["problem"] = f"the job file exists but is not loaded (log in again, or run {again})" \
                if p.exists() else f"the job file was removed; run {again}"
        elif on and (exe := _python_gone()):
            out["problem"] = f"the job points to a Python that is gone ({exe}); run {again}"
    elif spec and not on:
        out["problem"] = f"the scheduled task is gone; run {again}"
    if on and not spec:  # e.g. installed by an earlier version, which kept no record (audit A9-A-12)
        out["installed"], out["schedule"] = True, "active, at a time this version has no record of"
        out["problem"] = out["problem"] or "re-run schedule --install to choose the time and see it here"
    begun = st.get("running")
    if not out["problem"] and isinstance(begun, (int, float)) and time.time() - begun > 900:  # audit P9-F-6
        out["problem"] = f"the run that started {_when(begun)} did not finish; "
        last = st.get("last_run")
        out["problem"] += "the next start makes it up" if spec and due(
            spec, float(last) if isinstance(last, (int, float)) else None, dt.datetime.now().astimezone()) else \
            f"run `{_P()} schedule --run-now` again"  # audit P9-G-7
    now = dt.datetime.now().astimezone()
    out["next_run"] = _fmt(spec.next_slot(now)) if spec and on else None
    out["last_run"] = _when(st.get("last_digest"))
    out["last_result"] = _outcome(st) if st.get("last_digest") else None
    out["last_reason"] = st.get("reason")
    out["last_change"] = _when(st.get("last_change"))
    out["last_change_notification"] = st.get("last_change_notification")
    out["not_checked"] = [str(x) for x in st.get("skipped") or []]
    out["online"] = looks_online()[0]
    out["cron"] = platform() == "cron"
    mine = digest.watched(inventory.scan()) if (spec and spec.online) or out["online"] else {}
    out["waiting"] = {t.removeprefix("custom:"): {"hits": int(v.get("waiting") or 0),
                                                  "repositories": int(v.get("unopened") or 0)}
                      for t, v in discovery.topics().items() if (v.get("waiting") or v.get("unopened")) and t in mine}
    out["interests"] = watchlist.rows()
    out["details"] = str(digest.status_path()) if out["not_checked"] and digest.status_path().is_file() else None
    out["report"] = str(db.home() / "digest.txt") if (db.home() / "digest.txt").exists() else None
    return out


def status_text(s: dict[str, Any]) -> str:
    if not s["installed"] and not s["schedule"] and not s["loaded"]:
        head = ["schedule: SkillMatchup cannot see cron jobs; the last scheduled run looked on the internet"
                if s.get("cron") and s.get("online") else "schedule: not installed"]
    else:
        head = [f"schedule: {s['schedule'] or 'unknown'}" + ("" if s["installed"] else "  (NOT ACTIVE)")]
    if s["problem"]:
        head.append(f"problem: {safe(s['problem'])}")
    if s["next_run"]:
        head.append(f"next run: {s['next_run']} (or as soon as this computer is awake and you are logged in)")
    head.append(f"last run: {s['last_run']}" + (f" - {s['last_result']}" if s["last_result"] else "")
                + (f" [{s['last_reason']}]" if s["last_reason"] else ""))
    if s["details"]:
        head.append(f"what could not be checked: {safe(s['details'])}")
    if s["waiting"]:  # the job reads a few hits per run (audits P9-E-1, P9-F-1)
        head.append("not read yet" + (", the next runs take them: " if s.get("online", True) else ": ") + "; ".join(
            f"{safe(k)}: {w['hits']} search hit(s), {w['repositories']} repositories" for k, w in s["waiting"].items()))
    if s["interests"]:
        head.append("watchlist:\n  " + watchlist.text(s["interests"]).replace("\n", "\n  "))
    told = s["last_change_notification"]
    head.append(f"last change: {s['last_change']}" + (f"; notification: {safe(told)}" if told else "")
                + (f"; report: {safe(s['report'])}" if s["report"] else ""))
    return "\n".join(head)
