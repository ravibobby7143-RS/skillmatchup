"""LIVE proof of the interest watchlist on this Mac (ACCEPTANCE P10.6): trading and crypto, no skill for either.
Installs a REAL launchd agent, lets launchd start it, and removes it again. Evidence comes from macOS's own log (banners
`usernoted` presented), launchctl, and SkillMatchup's request log.

  python scripts/prove_watchlist.py <installed skillmatchup> <new empty state folder> <out.json>

Takes up to 1 hour 15 minutes: GitHub allows 60 requests an hour without a login, and the later look must be a real one.
Recorded: public skill names and links, counts and times; no paths of this machine, no names of installed skills."""

import datetime as dt
import json
import re
import sqlite3
import sys
import time
import urllib.parse
import urllib.request

import prove_watch as pw

HOME, OUT, TOPICS = pw.HOME, pw.OUT, ("trading", "crypto")
SECTIONS = ("why", "pros", "cons", "risks", "install")


def watchlist() -> dict:
    return {r["topic"]: r for r in json.loads(pw.sr("--json", "watch", "list")[1])}


def requests(since: float = 0) -> list[str]:
    try:
        lines = (HOME / "network.log").read_text().splitlines()
    except OSError:
        return []
    rows = [json.loads(x) for x in lines]
    return [r["url"] for r in rows if dt.datetime.fromisoformat(r["at"]).timestamp() >= int(since)]


def searches(topic: str, since: float) -> int:
    """Search requests with the topic's word; another topic can read a repository that has it in its name."""
    words = [w for x in requests(since) if "/search" in x
             for w in urllib.parse.unquote_plus(urllib.parse.urlsplit(x).query).split() if "repo:" not in w]
    return sum(topic in w for w in words)


def core() -> tuple[float, float]:
    q = json.loads((HOME / "github_quota.json").read_text()).get("core") or {}
    return float(q.get("remaining", 60)), float(q.get("reset", 0))


def full_quota() -> None:
    """Wait until nearly the whole hour is there: what was asked before from this address counts too. GitHub's answers
    can disagree within minutes (seen live: 60 left, then refused), so the lowest of five over 80 seconds decides. The
    sure way is to start this an hour after the last request to GitHub. Asking /rate_limit costs nothing."""
    while True:
        seen = []
        for i in range(5):
            time.sleep(20 if i else 0)
            with urllib.request.urlopen("https://api.github.com/rate_limit", timeout=30) as r:
                seen.append(json.load(r)["resources"]["core"])
        print("GitHub's quota before the start:", [q["remaining"] for q in seen], flush=True)
        if min(q["remaining"] for q in seen) >= 55:
            return
        reset = max(q["reset"] for q in seen)
        print(f"waiting for GitHub's quota until {dt.datetime.fromtimestamp(reset):%H:%M}", flush=True)
        while time.time() < reset + 20:  # by the clock: the Mac may sleep meanwhile
            time.sleep(5)


def forget(topic: str) -> None:
    """Make the best finding of a topic untold again: for the next digest it is a real, new finding."""
    f = HOME / "watchlist.json"
    d = json.loads(f.read_text())
    s = d["topics"][topic]
    key = s["best"]["id"]
    d["told"].pop(key, None)
    for k in ("first", "seen"):
        s.pop(k, None)
    f.write_text(json.dumps(d))
    c = sqlite3.connect(HOME / "skillmatchup.db")
    c.execute("DELETE FROM digest_state WHERE key=?", (f"candidate:{key}",))
    c.commit()
    c.close()


def forced() -> tuple[int, int, dict, bool]:
    """A forced run: (exit code, banners, state, was the digest file changed)."""
    before, t = pw.digest_sha(), time.time()
    rc, _ = pw.sr("schedule", "--run-now")
    return rc, pw.banners(t), pw.state(), pw.digest_sha() != before


def main() -> int:
    if pw.PLIST.exists() or pw.loaded():
        sys.exit("refused: a SkillMatchup schedule is already installed on this Mac; not touching it")
    if HOME.exists() and any(HOME.iterdir()):
        sys.exit("refused: the state folder must be new and empty")
    HOME.mkdir(parents=True, exist_ok=True)
    pw.step("nothing installed before", True, plist=False, loaded=False)
    findings: dict[str, dict] = {}
    finished = False
    full_quota()
    try:
        pw.sr("config", "set", "github.content", "api")
        # topics of the skills installed here would use up the hour: they are put on the list and muted
        for t in ("automation", "coding", "data", "design", "docs", "excel", "finance", "memory", "security"):
            pw.sr("watch", "add", t)
            pw.sr("watch", "mute", t)
        pw.sr("digest", "--offline", "--out", str(HOME / "digest.txt"))  # says what it has on your own skills
        rcs = [pw.sr("watch", "add", t, "--allow-network")[0] for t in TOPICS]
        chk = json.loads(pw.sr("--json", "inventory")[1])["skills"]
        about = [s for s in chk if re.search(r"\btrad(e|ing)|\bstocks?\b|backtest|crypto|bitcoin", str(s.get("name")),
                                             re.I)]
        pw.step("topics added, nothing installed for them", rcs == [0, 0] and not about and not requests(),
                installed_for_them=len(about), requests=len(requests()))
        at = (dt.datetime.now() + dt.timedelta(seconds=100)).replace(second=0, microsecond=0)
        rc, out = pw.sr("schedule", "--install", "--daily", "--online", "--at", at.strftime("%H:%M"))
        t = at.timestamp()
        ok = rc == 0 and pw.wait_run(t, max(5.0, t - time.time()) + 400)
        n, s, w = pw.banners(t), pw.state(), watchlist()
        text = (HOME / "digest.txt").read_text() if (HOME / "digest.txt").exists() else ""
        for x in TOPICS:
            best = w[x]["best"]
            part = next((p for p in re.split(r"(?m)^- \[", text) if best and
                         urllib.parse.quote(best["url"], safe=":/%~@+") in p), "")
            findings[x] = {"name": best["name"], "url": best["url"], "static": best["static"], "fit": best["fit"],
                           "sections": {k: bool(re.search(rf"(?m)^    {k}\b", part)) for k in SECTIONS},
                           **{k: m[1] for k in ("why", "pros", "cons", "risks")
                              if (m := re.search(rf"(?m)^    {k}: (.*)$", part))}} if best else {
                                  "none": True, "complete": not w[x]["partly"], "says": w[x]["result"]}
        told = sum("url" in f for f in findings.values())
        pw.step("launchd run: best finding per topic, one notification", ok and s["reason"] == "scheduled" and
                s["changes"] == told > 0 and n == 1, reason=s.get("reason"), changes=s.get("changes"),
                macos_banners=n, reported=s.get("notification"), requests=len(requests()))
        rc, n, s, new = forced()
        pw.step("second run is silent", rc == 0 and s["changes"] == 0 and n == 0 and not new, rc=rc,
                changes=s["changes"], macos_banners=n, digest_file_unchanged=not new)
        left, reset = core()
        if left < 45 and reset > time.time():
            print(f"waiting for GitHub's quota until {dt.datetime.fromtimestamp(reset):%H:%M}", flush=True)
            while time.time() < reset + 20:  # by the clock: the Mac may sleep meanwhile
                time.sleep(5)
        was, t = watchlist(), time.time()
        time.sleep(61)  # `looked` is shown in minutes
        rc, n, s, new = forced()
        now = watchlist()
        again = all((now[x]["looked"] or "") > (was[x]["looked"] or "") for x in TOPICS)
        said = (HOME / "digest.txt").read_text()[len(text):]
        news = re.findall(r"(?m)^- \[(\w+)\] (new|changed) .*?skill", said)
        pw.step("a later real look tells nothing but what is new or changed", rc == 0 and again and
                len(requests(t)) > 0 and s["changes"] == len(news) and n == bool(news) and new == bool(news),
                looked_again=again, requests=len(requests(t)), changes=s["changes"], macos_banners=n,
                kinds=[k for _, k in news])
        topic = next(x for x in TOPICS if now[x]["best"])
        for word, name in (("mute", "muted"), ("snooze", "snoozed")):
            pw.sr("watch", "unmute", topic)
            pw.sr("watch", word, topic)
            forget(topic)
            t, before = time.time(), json.loads((HOME / "watchlist.json").read_text())["topics"][topic]["looked"]
            rc, n, s, new = forced()
            asked = searches(topic, t)
            same = json.loads((HOME / "watchlist.json").read_text())["topics"][topic]["looked"] == before
            pw.step(f"{name}: a real change stays silent", rc == 0 and s["changes"] == 0 and n == 0 and not new and
                    not asked and same, topic=topic, changes=s["changes"], macos_banners=n, searches_for_it=asked)
        pw.sr("watch", "unmute", topic)
        rc, n, s, new = forced()
        pw.step("active again: the change is told once, one notification", rc == 0 and s["changes"] == 1 and n == 1 and
                new, changes=s["changes"], macos_banners=n)
        hosts = sorted({str(urllib.parse.urlsplit(x).hostname) for x in requests()})
        pw.step("only skills.sh and api.github.com were asked", set(hosts) == {"skills.sh", "api.github.com"},
                hosts=hosts, requests=len(requests()))
        finished = True
    finally:
        rc, _ = pw.sr("schedule", "--uninstall")
        _, lst = pw.run("launchctl", "list")
        pw.step("uninstall leaves nothing", rc == 0 and not pw.PLIST.exists() and not pw.loaded() and
                pw.LABEL not in lst, rc=rc, plist=pw.PLIST.exists(), loaded=pw.loaded())
        ok = finished and all(s["ok"] for s in pw.STEPS)  # one that broke off has not passed
        OUT.write_text(json.dumps({"what": "interest watchlist with trading and crypto, live",
                                   "macos": pw.run("sw_vers", "-productVersion")[1], "passed": ok,
                                   "findings": findings, "steps": pw.STEPS}, indent=1) + "\n")
        print("PASSED" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
