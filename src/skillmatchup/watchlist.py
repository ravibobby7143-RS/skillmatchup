"""The interest watchlist: topics you want to hear about even when you have no skill for them (ACCEPTANCE P10).

The first look at a topic tells one finding, its best. After that news is a skill that is newly listed or whose content
changed, above the published threshold, and one that beats the best one told so far, also when its search hit is old
(P14.6: the backlog is read over weeks, and "you will find it in `watch list`" told nobody). What was told is remembered
by content, so another address, another topic or a comeback is never news again."""

from __future__ import annotations

import datetime as dt
import json
import re
import shlex
import sqlite3
import time
import urllib.parse
from collections.abc import Callable
from typing import Any

from . import (
    check,
    compare,
    config,
    db,
    digest,
    discovery,
    frontmatter,
    gap,
    guard,
    netguard,
    provenance,
    rubric,
    security,
    trust,
)
from .digest import Event
from .discovery import Stored
from .inventory import Installed
from .invoke import prog as _P
from .invoke import safe

MIN_STATIC = 40.0  # of the 60 static points of the rubric (docs/RUBRIC.md); below it nothing is recommended
PER_TOPIC = 3  # findings per topic and digest; the others follow in the next ones
MAX_FILES = 40  # a finding with more files is told without reading all of them first
CONFIRM = 8  # how many front runners per topic and digest are read in full before anything is told
KEEP_NAMES = 20_000
NEW_PER_LOOK = 3  # of the 6 hits a look reads: the older ones always get their turn too (audit A10-A-1)
TRIES = 3  # times a skill is read in full before it is told as "not read in full" (never counted without quota)
OLD, NEW, MAYBE_NEW = 0, 1, 2  # MAYBE_NEW: its last commit decides
PLAIN = (".md", ".txt", ".rst", ".csv", ".json", ".yaml", ".yml")
SETTLED = re.compile(r"^HTTP (404|410|451)|no longer there|only a link|invisible characters|could not be read|"
                     + discovery.PRIVATE)

Commit = Callable[[], None]


def _file() -> Any:
    return db.home() / "watchlist.json"


def load() -> dict[str, Any]:
    try:
        d = json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        d = {}
    d = d if isinstance(d, dict) else {}
    out: dict[str, Any] = {"topics": {}, "told": {}, "warned": {}, "where": {}}
    for k in out:
        v = d.get(k)
        out[k] = v if isinstance(v, dict) else {}
    out["topics"] = {k: _checked(v) for k, v in out["topics"].items() if isinstance(v, dict)}
    return out


def _number(v: Any, top: float) -> bool:
    return isinstance(v, int | float) and not isinstance(v, bool) and 0 <= v <= top


def _checked(s: dict[str, Any]) -> dict[str, Any]:
    """A damaged or hand-edited value counts as absent; it never stops a digest (audit S10-A-4)."""
    b = s.get("best")
    ok = {"first": _number(s.get("first"), 1e11), "looked": _number(s.get("looked"), 1e11),
          "unanswered": _number(s.get("unanswered"), 1e11),
          "base": isinstance(s.get("base"), dict) and all(_number(v, 1e11) for v in s["base"].values()),
          **{k: isinstance(s.get(k), dict) for k in ("failed", "alias", "held", "known")},
          "attempts": isinstance(s.get("attempts"), dict) and all(_number(v, 1e6) for v in s["attempts"].values()),
          "hits": isinstance(s.get("hits"), dict) and all(_number(v, 100) for v in s["hits"].values()),
          "repos": isinstance(s.get("repos"), dict) and all(isinstance(v, dict) for v in s["repos"].values()),
          "bar": _number(s.get("bar"), 100),
          "best": isinstance(b, dict) and _number(b.get("static"), 100) and _number(b.get("fit"), 10)
          and all(isinstance(b.get(k), str) for k in ("name", "url", "id"))}
    return {k: v for k, v in s.items() if ok.get(k, True)}


def _save(d: dict[str, Any]) -> None:
    db.write_atomic(_file(), json.dumps(d))


def same(c: Stored) -> str:
    """What makes two finds the same skill: what it says, spaces aside (as in digest.new_candidate_events)."""
    return c.norm_hash or c.content_hash or c.url


def _hit(name: str) -> str:
    p = name.split("/")
    return f"{p[0]}/{p[1]}::{p[-1] if p[-1] != '.' else p[1]}".lower() if len(p) > 2 else name.lower()


def _names(v: Any) -> set[str]:
    return {str(x) for x in v} if isinstance(v, list) else set()


def new_hits(cid: str) -> set[str]:
    """Newly listed search hits without a final result: the next look reads a few of them before the older ones."""
    tried = discovery._tried_all().get(cid) or {}
    return set(sorted(_new(load()["topics"].get(cid) or {}), key=lambda h: (tried.get(h, 0), h))[:NEW_PER_LOOK])


def _new(s: dict[str, Any]) -> set[str]:
    return {h for h, v in (s.get("hits") or {}).items() if v}


def _hits_of(s: dict[str, Any], c: Stored) -> set[str]:
    """The search hits that led to a candidate: skills.sh may list it under another name than its folder's, for one at
    the top of its repository for example (audit A10-B-1)."""
    return {_hit(c.name)} | {str(h) for h, n in (s.get("alias") or {}).items() if n == c.name}


def known_best(cid: str) -> set[str]:
    """The best one you know of (as search hits): read again at every look, so that a change of it is noticed."""
    s = load()["topics"].get(cid) or {}
    name = (s.get("best") or {}).get("name")
    return {_hit(name)} | {str(h) for h, n in (s.get("alias") or {}).items() if n == name} if name else set()


def fit(c: Stored) -> float:
    """0-10: how much of the topic its SKILL.md covers. The rubric alone says how well a skill is made, not whether it
    is about your topic (seen live: a security skill was the "best" one for trading)."""
    text = discovery._stored_text(c.name)
    rows = gap.check(c.category, text) if text else []
    part = {gap.COVERED: 1.0, gap.PARTIAL: 0.5}
    return round(10 * sum(part.get(r.status, 0.0) for r in rows) / len(rows), 1) if rows else 0.0


def rank(c: Stored) -> float:
    """What the watchlist orders by: static score (60) + topic fit (10)."""
    return round(c.static + fit(c), 2)


def pool(conn: sqlite3.Connection, cid: str, own: set[str], items: list[Installed],
         decisions: list[dict[str, Any]]) -> list[Stored]:
    """Usable candidates for the topic that you neither have nor evaluated, best `rank` first."""
    return sorted((c for c in discovery.usable(conn, cid)
                   if provenance.canonical(c.url) not in own and f"nh:{c.norm_hash}" not in own
                   and not digest.evaluated(conn, decisions, c.category, c.url, c.content_hash, items)),
                  key=lambda c: (-rank(c), c.url))


def _raw(conn: sqlite3.Connection, url: str) -> dict[str, Any]:
    r = conn.execute("SELECT rubric_json FROM candidates WHERE source_url=?", (url,)).fetchone()
    d = json.loads(r[0] or "{}") if r else {}
    return d if isinstance(d, dict) else {}


def _committed(conn: sqlite3.Connection, c: Stored) -> str:
    r = conn.execute("SELECT pushed_at FROM candidates WHERE source_url=?", (c.url,)).fetchone()
    return str(r[0] or "") if r else ""


def missed(c: Stored) -> list[str]:
    """Files of the skill that were not read, as recorded next to the copy; those that can run come first."""
    try:
        t = discovery.sidecar(c.folder, "skipped.txt").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return [f"its files (the copy on this computer is gone){discovery.NOT_READ}"]  # read again first (S10-C-2)
    return sorted((x for x in t.split("\n") if x.strip()),
                  key=lambda x: x.split("  (")[0].lower().endswith((*security.INERT_BINARY, *PLAIN)))


def open_(conn: sqlite3.Connection, s: dict[str, Any], c: Stored) -> bool:
    """Could not be read in full YET (no quota): its score and its comparison with yours are not final, and it is not
    told before (audits A10-B-2, S10-B-2, S10-B-3). What can never be read is final, and named as a risk."""
    return int((s.get("attempts") or {}).get(c.url) or 0) < TRIES and (
        not _committed(conn, c) or (c.files[1] <= MAX_FILES and any(x.endswith(discovery.NOT_READ) for x in missed(c))))


def _could_be(conn: sqlite3.Connection, s: dict[str, Any], c: Stored) -> float:
    """The highest static score it can still get once everything about it could be read."""
    if not open_(conn, s, c):
        return c.static
    read, total = c.files
    out = c.static + (0 if _committed(conn, c) else 12)
    if total > MAX_FILES:  # only its date is still to come (audit A10-C-2)
        return out
    pts = float(((_raw(conn, c.url).get("components") or {}).get("security") or {}).get("points") or 0)
    return out - pts + min(15.0, pts * total / read) if read else out


def _front(conn: sqlite3.Connection, good: list[Stored], items: list[Installed]) -> list[Stored]:
    """The one to recommend: of those that score higher than what you have, if there are any (audit P10-B-2); one with a
    warning about its origin only if the next ones have one too (P14.3)."""
    top = [c for c in good if c.higher] or good
    return next(([c] for c in top[:10] if not guard.doubtful(conn, c, items)), top[:1])


def _bar(conn: sqlite3.Connection, s: dict[str, Any], cands: list[Stored], told: set[str],
         items: list[Installed]) -> float | None:
    """The rank of the best that was ever told for this topic; what beats it is news. Only the rank: whether a skill is
    higher than yours changes with what you install (audits A14-1, A14-2). Before 0.1.2 it was not kept: then it is
    the best of those that were told and are still there, or the best one shown so far."""
    # as it ranks today: it may have gained points since it was told (audit A14-9)
    ranks = [rank(c) for c in cands if same(c) in told and rank(c) > float(s.get("bar") or 0)
             and not guard.doubtful(conn, c, items)]
    if "bar" in s:
        return max([float(s["bar"]), *ranks])
    if ranks:
        return max(ranks)
    b = s.get("best")
    return float(b["static"]) + float(b["fit"]) if b else None


def _better(conn: sqlite3.Connection, s: dict[str, Any], good: list[Stored], items: list[Installed],
            told: set[str], bar: float | None) -> list[Stored]:
    """The best one that beats the bar, was not told and was not judged before: more stars alone do not make it news
    later (P10.2), and one that was judged hides no other (audit A14-3)."""
    if bar is None:
        return []
    passed = _names(s.get("passed")) | told
    up = [c for c in good if c.higher is not False and same(c) not in passed and (
        rank(c) if not open_(conn, s, c) else _could_be(conn, s, c) + fit(c)) > bar]
    up.sort(key=lambda c: (not c.higher, -rank(c), c.url))
    return next(([c] for c in up[:10] if not guard.doubtful(conn, c, items)), [])


def _is_new(conn: sqlite3.Connection, s: dict[str, Any], c: Stored) -> bool:
    kind = max((int((s.get("hits") or {}).get(h) or 0) for h in _hits_of(s, c)), default=0)
    if kind != MAYBE_NEW:
        return bool(kind)
    try:  # it entered a cut-off list: that can be its popularity alone (audit A10-B-4)
        when = str(_raw(conn, c.url).get("committed") or _committed(conn, c))  # to the second (audit Q10-D-3)
        at = dt.datetime.fromisoformat(when.replace("Z", "+00:00"))
        return at.timestamp() > min((float(v) for v in (s.get("base") or {}).values() if v), default=0)
    except (ValueError, TypeError):
        return False


def _news(conn: sqlite3.Connection, s: dict[str, Any], cands: list[Stored]) -> list[tuple[Stored, str]]:
    """What is news for a topic that was looked at before, best first, and why: "new" or "changed"."""
    seen, held, out = _names(s.get("seen")), s.get("held") or {}, []
    for c in sorted(cands, key=lambda c: (-_could_be(conn, s, c) - fit(c), c.url)):
        if same(c) in seen or _could_be(conn, s, c) < MIN_STATIC or (c.higher is False and not open_(conn, s, c)):
            continue
        # one that had nothing of the topic when it was read before has changed too (audit A10-D-4)
        # since THIS topic last saw it: another topic can have read an older version long ago (audit A10-E-1)
        changed = (s.get("known") or {}).get(c.name, same(c)) != same(c) or bool(_hits_of(s, c) & _names(s.get("off")))
        kind = "changed" if changed else "new" if _is_new(conn, s, c) else str(held.get(c.url) or "")
        if kind in ("new", "changed"):
            out.append((c, kind))
    return out


News = list[tuple[Stored, str]]


def _told(conn: sqlite3.Connection, d: dict[str, Any]) -> set[str]:
    return {k.removeprefix("candidate:") for (k,) in
            conn.execute("SELECT key FROM digest_state WHERE key LIKE 'candidate:%'").fetchall()} | set(d["told"])


def _untold(conn: sqlite3.Connection, d: dict[str, Any]) -> Callable[[News], News]:
    """Leaves out what was told already; the same skill at two addresses is one (audit Q10-A-5). ONE rule for what is
    read again before it is told and for what is told (audit S10-F-1)."""
    known = _told(conn, d)
    return lambda chosen: list({same(c): (c, k) for c, k in reversed(chosen) if same(c) not in known}.values())[::-1]


def ready_first(conn: sqlite3.Connection, cid: str, cands: list[Stored]) -> list[Stored]:
    """The pool as the digest judges it: first those it would recommend, then what is below the threshold, then what is
    not read in full yet (audit P10-C-3)."""
    s = load()["topics"].get(cid) or {}
    return sorted(cands, key=lambda c: 2 if open_(conn, s, c) else int(c.static < MIN_STATIC))


def link(url: str) -> str:
    """The address as it can be clicked, also with blanks in a folder name (audits S10-A-3, S10-D-2)."""
    return urllib.parse.quote(url, safe=":/%~@+")


def read_on(conn: sqlite3.Connection, c: Stored) -> str:
    r = conn.execute("SELECT fetched_at FROM candidates WHERE source_url=?", (c.url,)).fetchone()
    return str(r[0] or "")[:10] if r else ""


def old_news(day: Any) -> str:
    """Said about what was not read for some days: it may have changed or be gone by now (audit S10-D-1)."""
    try:
        old = (dt.datetime.now(dt.UTC).date() - dt.date.fromisoformat(str(day))).days
    except ValueError:
        return ""
    return f"last read on {day}: it may have changed or be gone since" if old > 2 else ""


def confirm(conn: sqlite3.Connection, cid: str, items: list[Installed], decisions: list[dict[str, Any]],
            most: int = CONFIRM, fresh: set[str] | None = None) -> None:
    """Read in full whatever would be told or shown as the best (audits S10-A-2, S10-B-2): with github.content=api a
    look reads only SKILL.md files. `fresh`: the candidates this run read; a skill the searches no longer name is read
    here, or one that was deleted or turned dangerous would stay the best for good (audit S10-D-1)."""
    d = load()
    s, own = d["topics"].setdefault(cid, {}), digest.installed_upstreams(conn, items)
    done: set[str] = set()
    st = discovery.DiscoveryStats()
    while len(done) < most and st.resume_at is None:
        left = netguard.core_left()
        cands = pool(conn, cid, own, items, decisions)
        good = sorted((c for c in cands if _could_be(conn, s, c) >= MIN_STATIC),
                      key=lambda c: (-_could_be(conn, s, c) - fit(c), c.url))
        # one that still cannot be read in full waits, so the one after it can be told
        front = _front(conn, good, items)
        news = [c for c, _ in _untold(conn, d)(_news(conn, s, cands))
                if c.name not in done or not open_(conn, s, c)][:PER_TOPIC] if s.get("first") else []
        if s.get("first"):
            told = _told(conn, d)
            front = [*_better(conn, s, good, items, told, _bar(conn, s, cands, told, items)), *front]
        unread = {c.url for c in [*news, *front] if fresh is not None and c.name not in fresh}
        c = next((c for c in [*news, *front, *good[:1]]
                  if c.name not in done and (c.url in unread or open_(conn, s, c))
                  and (left is None or left >= (c.files[1] if c.files[1] <= MAX_FILES else 0) + 3)), None)
        if c is None:
            return
        done.add(c.name)
        r = conn.execute("SELECT installs FROM candidates WHERE source_url=?", (c.url,)).fetchone()
        discovery.reread(conn, c.name, cid, r[0] if r else None, st, only_skill_md=c.files[1] > MAX_FILES)
        compare.refresh(conn, cid, items, force=True)
        # a real try, not one without quota or connection (audit Q10-C-1): after a few that changed nothing it is final
        if not (st.resume_at or st.interrupted or st.not_fetched):
            tries = s.setdefault("attempts", {})
            tries[c.url] = int(tries.get(c.url) or 0) + 1
            if not any(x.url == c.url and open_(conn, {}, x) for x in discovery.usable(conn, cid)):
                tries.pop(c.url)
            _save(d)


def _after(iso: str, t: float) -> bool:
    try:
        return dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp() > t
    except ValueError:
        return False


def note_look(cid: str, st: discovery.DiscoveryStats) -> None:
    """Remember what the searches named. Every hit and repository is judged ONCE, when it is first listed: new, or there
    since the first complete search of that service. Results that fluctuate, a failed search or a backlog that is read
    later never change that (audits A10-A-2, A10-A-3). Both services answer with the top of a longer list: what enters
    such a cut-off list is new only if its date says so, not because its stars changed (audit A10-B-4)."""
    d = load()
    s = d["topics"].setdefault(cid, {})
    base, hits, repos = s.setdefault("base", {}), s.setdefault("hits", {}), s.setdefault("repos", {})
    since = float(base.get("github") or 0)
    s["cut"] = sorted(_names(s.get("cut")) | st.cut)  # a list that was ever cut off: the next ones move up (A10-E-3)
    for r in sorted(st.repos - set(repos)):
        repos[r] = {"new": bool(since) and ("github" not in s["cut"] or _after(st.created.get(r, ""), since)),
                    "opened": False}
    for h in sorted(st.hits - set(hits)):
        repo = repos.get(h.split("::")[0]) or {}
        if h in st.direct:  # also in a repository opened before: a folder without the topic in its name (A10-C-1)
            hits[h] = (MAYBE_NEW if "skills.sh" in s["cut"] else NEW) if base.get("skills.sh") else OLD
        elif repo.get("opened"):  # added to a repository that was opened before
            hits[h] = NEW
        else:  # as new as its repository; in an old one that is opened only now its last commit decides (A10-D-2)
            hits[h] = NEW if repo.get("new") else MAYBE_NEW if since else OLD
    for r in st.opened & set(repos):
        repos[r]["opened"] = True
    # what could not be read: for good (it is gone), or for now (no quota, no connection)
    failed = {k: v for k, v in (s.get("failed") or {}).items() if k not in st.done | st.opened}
    failed.update({k: bool(SETTLED.search(why)) for k, why in st.failed.items()})
    s["failed"] = dict(list(failed.items())[-KEEP_NAMES:])  # until it was really read (audit Q10-B-1)
    listed = {k: v for k, v in failed.items() if k in st.hits | st.repos}
    s["got"] = sorted(_names(s.get("got")) | st.done)  # really read by a look: a manual `discover` can fail (C-3)
    s["off"] = sorted(_names(s.get("off")) | st.off)[-KEEP_NAMES:]
    s["alias"] = dict(list({**(s.get("alias") or {}), **st.alias}.items())[-KEEP_NAMES:])
    for x in ("skills.sh", "github"):
        if not base.get(x) and x not in st.errors:
            base[x] = time.time()
    s["hits"], s["repos"] = dict(list(hits.items())[-KEEP_NAMES:]), dict(list(repos.items())[-KEEP_NAMES:])
    was_all = bool(s.get("all"))
    s["all"] = not (st.errors or st.resume_at is not None or st.waiting or st.unopened
                    or not all(listed.values()))  # audits P10-A-1, P10-B-1
    s.pop("unanswered", None)
    if {"skills.sh", "github"} <= set(st.errors):  # no connection: that was no look (audit P10-F-2)
        s["unanswered"] = time.time()
        s["all"] = was_all
        return _save(d)
    s["looked"] = time.time()
    read = (st.hits & (st.done | set(discovery._tried_all().get(cid) or {}))) - set(listed)
    s["read"], s["found"], s["gone"] = len(read), len(st.hits), sum(listed.values())
    s["waiting"] = len(st.hits - read) - sum(listed.get(h, False) for h in st.hits)  # each hit once (audit P10-F-1)
    _save(d)


# ---- what a finding says

NAMES = {"security": "scan", "maintenance": "maintenance", "token_efficiency": "short text", "spec_quality":
         "well-formed SKILL.md", "popularity": "popularity", "license": "license"}


def _part(k: str, c: dict[str, Any]) -> str:
    note = str(c.get("note") or "")
    more = {"maintenance": note, "token_efficiency": note, "license": note.replace("None", "none found"),
            "popularity": note.replace("None", "unknown")}.get(k, "")
    return f"{NAMES[k]} {float(c['points']):g}/{c['max']}" + (f" ({more})" if more else "")


def _yours(cid: str, items: list[Installed]) -> str:
    cat = gap.category(cid)
    return ", ".join(sorted({s.name for s in items if compare.same_job(cid, cat, s)})[:3])


def _short_name(c: Stored) -> str:
    p = c.name.split("/")
    return f'"{p[-1][:40]}" from {"/".join(x[:30] for x in p[:2])}'


def judged(conn: sqlite3.Connection, c: Stored, items: list[Installed], score: rubric.Score | None = None
           ) -> tuple[dict[str, Any], list[str], list[str], list[str]]:
    """(rubric components, pros, cons, risks) of a skill that was read. `score`: of one search (`find`), which says
    itself what is covered; else the stored one, with what it covers of its topic."""
    d = _raw(conn, c.url)
    parts = (score.as_dict() if score else d).get("components") or {}
    comps = {k: v for k, v in parts.items() if k in NAMES and isinstance(v, dict)}
    good = [k for k, v in comps.items() if float(v["points"]) >= 0.75 * float(v["max"])]
    skill = discovery._stored_text(c.name) if score is None else ""
    rows = gap.check(c.category, skill) if skill else []
    covered = [r.capability for r in rows if r.status == gap.COVERED]
    thin = [f"{r.capability} {r.status}" + ("" if r.required else " (optional)") for r in rows
            if r.status != gap.COVERED]
    pros = ([f"covers {', '.join(covered)}"] if covered else []) + [_part(k, comps[k]) for k in good if k != "security"]
    cons = thin + [_part(k, v) for k, v in comps.items() if k not in good and k != "security"]
    if c.higher is False:
        cons.append(f"what you have ({_yours(c.category, items)}) scores as high or higher: no reason to switch")
    sec = comps.get("security") or {}
    note = str(sec.get("note") or "")
    found = ", ".join(f"{n} {k}" for k, n in re.findall(r"'(\w+)': (\d+)", note) if n != "0")
    miss = missed(c)
    risks = [f"the scan found {found} severity finding(s) (advisory: `scan` lists them)" if found else
             "the scan found nothing " + ("in what was read" if miss else "") + ", which does not mean it is safe"]
    risks[0] = risks[0].replace("nothing ,", "nothing,")
    if miss:  # also files that are never downloaded: programs, archives, links (audit S10-A-1)
        risks.insert(0, f"NOT read and not scanned: {', '.join(miss[:6])}" + (
            f" and {len(miss) - 6} more" if len(miss) > 6 else ""))
    if aged := old_news(read_on(conn, c)):
        risks.append(aged)
    if not float((comps.get("license") or {}).get("points") or 0):
        risks.append("no known open-source license")
    if not _yours(c.category, items):
        risks.append(compare.unmatched(c.category))
    risks.append("never evaluated: the score is about the files, not proof that it works")
    return comps, pros, cons, risks


def details(conn: sqlite3.Connection, c: Stored, why: str, items: list[Installed]) -> tuple[str, ...]:
    comps, pros, cons, risks = judged(conn, c, items)
    miss = missed(c)
    cmds, hint = check.install_steps(c, "from my watchlist")
    return (*guard.lines(guard.signs(conn, c, items)), f"why: {why}; topic fit {fit(c):g}/10, "
            + ", ".join(f"{NAMES[k]} {float(v['points']):g}/{v['max']}"
                        + (" (not all files)" if k == "security" and miss else "") for k, v in comps.items()),
            "pros: " + ("; ".join(pros) or "none stands out"), "cons: " + ("; ".join(cons) or "none found in its text"),
            "risks: " + "; ".join(risks), f"install ({hint}):", *(f"  {x}" for x in cmds))


def _why(kind: str, s: dict[str, Any], good: list[Stored], yours: str, topic: str, promising: int = 0,
         warned: bool = False) -> str:
    if kind == "best":  # says which ones were compared (audit P10-C-1)
        n = sum(bool(c.higher) for c in good)
        return (f"highest static score + topic fit of the {n or len(good)} usable {topic} skill(s) read so far that "
                f"reach {MIN_STATIC:g}/60" + (f" and score higher than what you have ({yours})" if n else "")
                + (f" ({s['waiting']} more search hits not read yet)" if s.get("waiting") else "")
                + (f"; {promising} promising one(s) could not be read in full yet: if one is better, a digest will "
                   "tell you" if promising else ""))  # audit A10-D-3
    return {"new": "newly listed or published since you first looked at this topic",
            "changed": "its content changed since it was last read",
            "better": "an older search hit that was not told before; " + (
                "the one told so far has a warning about its origin, this one has none" if warned else
                "it ranks higher than the best one told so far")
            }[kind]


def news(conn: sqlite3.Connection, items: list[Installed], own: set[str],
         decisions: list[dict[str, Any]]) -> tuple[list[Event], Commit]:
    """(what to tell, how to remember it). Nothing is remembered until the caller has written the digest."""
    d = load()
    told: dict[str, Any] = d["told"]
    untold = _untold(conn, d)
    picks: dict[str, tuple[Stored, str, str, list[str]]] = {}
    for cid in config.active_interests():
        s = d["topics"].setdefault(cid, {})
        label = cid.removeprefix(gap.CUSTOM)
        cands = pool(conn, cid, own, items, decisions)
        wait = {c.url for c in cands if open_(conn, s, c) and _could_be(conn, s, c) >= MIN_STATIC}
        good = [c for c in cands if c.static >= MIN_STATIC and c.url not in wait]
        best = _front(conn, good, items)
        before = _told(conn, d)
        bar = _bar(conn, s, cands, before, items)
        s.pop("best", None)
        s.pop("none", None)
        if best:
            s["best"] = {"name": best[0].name, "url": best[0].url, "static": best[0].static, "fit": fit(best[0]),
                         "id": same(best[0]), "unread": len(missed(best[0])), "read": read_on(conn, best[0]),
                         "yours": _yours(cid, items) if best[0].higher is False else "",
                         "signs": guard.lines(guard.signs(conn, best[0], items))}
        else:
            s["none"] = f"{len(wait)} promising one(s) still have to be read in full" if wait else \
                _no_reason(conn, cid, cands)
        s["all"] = bool(s.get("all")) and not wait  # a score that is low only for now settles nothing (A10-A-4)
        if not s.get("first") and not good and not s["all"]:
            continue  # only partly looked at: not "none good enough", and the first finding is still to come
        first = not s.get("first")
        s["first"] = s.get("first") or time.time()
        warned = bool(best) and guard.doubtful(conn, best[0], items)
        found = _news(conn, s, cands) if not first else []
        beats = [] if first else [(c, "better") for c in _better(conn, s, good, items, before, bar)
                                  if c.url not in {x.url for x, _ in found}]
        chosen = untold([(c, "best") for c in best] if first else [*beats, *found])
        # one with a warning sets no bar: the next good one without is news (P14.3)
        ranks = [rank(c) for c, _ in chosen if not (first and warned)] if first or beats else []
        ranks += [rank(c) for c, _ in found if c.higher is not False and c.url not in wait
                  and not guard.doubtful(conn, c, items)]
        s.pop("bar", None)
        if bar is not None or first and best:
            s["bar"] = max([bar or 0.0, *ranks])
        now = [(c, k) for c, k in chosen if c.url not in wait]
        for c, kind in now[:PER_TOPIC]:
            if same(c) in picks:
                picks[same(c)][3].append(label)
            else:
                more = sum(_could_be(conn, s, x) + fit(x) > rank(c) for x in cands if x.url in wait)
                picks[same(c)] = (c, kind, _why(kind, s, good, _yours(cid, items), label, more, not bar), [label])
        if len(now) > PER_TOPIC:
            c, kind, why, labels = picks[same(now[PER_TOPIC - 1][0])]
            picks[same(c)] = (c, kind, f"{why}; {len(now) - PER_TOPIC} more new or changed {label} skill(s) follow in "
                              "the next digest", labels)
        # news that is not told yet, because it is not read in full or there was too much of it (audit P10-B-4)
        later = {c.url: k for c, k in chosen if c.url in wait} | {c.url: k for c, k in now[PER_TOPIC:]}
        waits = {same(c): k for c, k in chosen if c.url in later}  # with its copies at other addresses (audit Q10-E-1)
        later |= {c.url: waits[same(c)] for c in cands if same(c) in waits}
        s["held"] = {u: k for u, k in (s.get("held") or {}).items() if u not in {c.url for c in cands}} | later
        # everything else is settled, also what you have or evaluated (audit A10-B-7)
        settled = [c for c in {x.url: x for x in [*discovery.usable(conn, cid), *cands]}.values()
                   if c.url not in wait and c.url not in later]
        # judged once, also what you had when it was read: neither more stars nor an uninstall makes it "better" later
        s["passed"] = sorted(_names(s.get("passed")) | {same(c) for c in settled})[-KEEP_NAMES:]
        # what no look has listed yet, only a manual `discover`, is still to be judged (audit A10-E-2)
        s["seen"] = sorted(_names(s.get("seen")) | {
            same(c) for c in settled if first or any(h in (s.get("hits") or {}) for h in _hits_of(s, c))})
        s["off"] = sorted(_names(s.get("off")).difference(*(_hits_of(s, c) for c in settled)))
        # read, usable or not: settled (audit A10-A-1); not yet read in full or not reachable: still new (A10-A-5)
        done = _names(s.pop("got", None)) - set(s.get("failed") or {})
        # the version this topic knows of each skill it read, usable or not, in full or not (audit A10-F-1): only news
        # that still waits stays undecided
        led = {str(n): str(h) for h, n in (s.get("alias") or {}).items()}
        open_names = {c.name for c in cands if c.url in later}
        known_now = {n: nh or ch or u for n, nh, ch, u in conn.execute(
            "SELECT name, norm_hash, content_hash, source_url FROM candidates").fetchall()
            if n not in open_names and (_hit(n) in done or led.get(n) in done)} | {
                c.name: same(c) for c in [*settled, *cands] if c.name not in open_names}
        # an old hit that is not read in full yet is no news either, nor is a copy of it elsewhere (audit Q10-F-2)
        listed = s.get("hits") or {}
        s["seen"] = sorted(set(s["seen"]) | {
            same(c) for c in cands if c.url in wait and c.name not in open_names
            and {listed.get(h, OLD) for h in _hits_of(s, c)} == {OLD} and any(h in listed for h in _hits_of(s, c))})
        s["known"] = dict(list({**(s.get("known") or {}), **known_now}.items())[-KEEP_NAMES:])
        for c in cands:
            done -= _hits_of(s, c) if c.url in wait else set()
        s["hits"] = {h: OLD if h in done else v for h, v in (s.get("hits") or {}).items()}
    out = []
    for key, (c, kind, why, labels) in picks.items():
        topic = " and ".join(labels)
        head = {"best": f"best {topic} skill found", "new": f"new {topic} skill", "changed": f"changed {topic} skill",
                "better": f"better {topic} skill found"}[kind]
        marks = guard.signs(conn, c, items)
        rows_ = details(conn, c, why, items)
        if any(x.warning for x in marks):
            d["warned"][key] = time.time()  # named as what it is, without the steps to install it (audit P14-4)
            head = f"possible copy or fake, look first: {head}"
            rows_ = (*[x for x in rows_ if x.startswith(("WARNING", "note", "why", "pros", "cons", "risks"))],
                     "what to do: do not install it before you looked at the original")
        text = f"{head}: {c.name} (static {c.static:g}/60, topic fit {fit(c):g}/10, not evaluated)"
        # the fixed part first: a long or crafted folder name cannot push it out of a notification (audit S10-A-3)
        short = f"{head} (static {c.static:g}/60, not evaluated): {_short_name(c)}"
        out.append(Event("new_candidate", f"candidate:{key}", text, link(c.url), key,
                         short, c.category,
                         rows_, tuple(labels), guard.origin(conn, c.url)))
        told[key] = time.time()
    return out, lambda: _save(d)


def note_told(shown: list[Event], fresh: list[Event]) -> None:
    """Where each candidate of this digest was, and whether it was told with a warning: `late` needs both. One that was
    only counted ("5 more ...") has no address here: it was not named (audit A14-15)."""
    new = {e.key: "" for e in fresh if e.kind == "new_candidate"} | {
        e.key: link(e.evidence) for e in shown if e.kind == "new_candidate"}
    warned = {e.key for e in shown if any(x.startswith("WARNING") for x in e.detail)}
    if not new:
        return
    d = load()
    for k, url in new.items():
        if k.startswith("candidate:"):
            d["where"][k.removeprefix("candidate:")] = url
            if k in warned:
                d["warned"][k.removeprefix("candidate:")] = time.time()
    for k in ("where", "warned"):
        d[k] = dict(list(d[k].items())[-KEEP_NAMES:])
    _save(d)


def late(conn: sqlite3.Connection, items: list[Installed]) -> list[Event]:
    """Skills told before their original was read that turn out to be alike (audits P14-13, P14-17, A14-11): for every
    topic that is looked for, and whatever the topic when you have the skill by now. Once each, a few per digest."""
    d, topics = load(), digest.watched(items)
    said = {k.removeprefix("origin:") for (k,) in
            conn.execute("SELECT key FROM digest_state WHERE key LIKE 'origin:%'").fetchall()}
    told, rows_ = _told(conn, d) - set(d["warned"]) - said, {}  # type: set[str], dict[str, list[Stored]]
    for c in discovery.usable(conn):
        if same(c) in told and (d["where"].get(same(c)) or link(c.url)) == link(c.url):
            rows_.setdefault(same(c), []).append(c)
    copies = {k: cs for k, cs in rows_.items() if all(guard.copied(conn, c, items) for c in cs)}
    # told by 0.1.1, which kept no address: one of several with this text can be the original
    index = guard.known(discovery.usable(conn) if copies else [])
    urls, have = {c.url for cs in copies.values() for c in cs}, {}  # type: set[str], dict[str, Installed]
    for s in items if copies else []:
        mine_ = guard.came_from(conn, s, index)
        if all(c.url in urls for c in mine_):  # it can as well be the original with the same text (audit A14-16)
            have |= {same(c): s for c in mine_}
    out = []
    for key, cs in copies.items():
        c, mine = next((x for x in cs if x.category in topics), cs[0]), have.get(key)
        if mine is None and (c.category not in topics or d["where"].get(key) == ""):
            continue
        text = f"possible copy: a skill you {'have' if mine else 'were told about earlier'}"
        named = f" (installed as {mine.name})" if mine else ""
        out.append((mine is None, Event(
            "publisher_warning", f"origin:{key}", f"{text}, {c.name}{named}", link(c.url), key,
            f"{text}: {_short_name(c)}", c.category, (
                *guard.lines(guard.signs(conn, c, items)),
                f"what to do: look at the original before you {'keep' if mine else 'install'} it; this is no proof"),
            (c.category.removeprefix(gap.CUSTOM),), guard.origin(conn, c.url))))
    return [e for _, e in sorted(out, key=lambda x: x[0])][:guard.PER_DIGEST]  # what you have first; the rest next time


def forgotten(events: list[Event]) -> list[Event]:
    """Without the candidates the watchlist told, or saw and kept silent about, before the topic was taken off it
    (audit P10-A-2)."""
    d = load()
    silent = {t: _names(s.get("seen")) | {str(v) for v in (s.get("known") or {}).values()}
              for t, s in d["topics"].items()}
    return [e for e in events if (k := e.key.removeprefix("candidate:")) not in d["told"]
            and k not in silent.get(e.topic, ())]


def _no_reason(conn: sqlite3.Connection, cid: str, cands: list[Stored]) -> str:
    """Why nothing is recommended for a topic (audit P10-A-5)."""
    mine = [c for c in discovery.usable(conn, cid) if c.static >= MIN_STATIC and c not in cands]
    if mine:
        return f"the best one found is one you already have or evaluated ({mine[0].name})"
    bad = sum(cid in discovery._by_category(*r) for r in conn.execute(
        "SELECT category, rubric_json FROM candidates WHERE blocked=1").fetchall())
    return f"none reaches {MIN_STATIC:g}/60 with everything the topic needs" + (
        f" ({bad} blocked by the scan)" if bad else "")


def started(cid: str) -> bool:
    return bool((load()["topics"].get(cid) or {}).get("first"))


# ---- `watch list` and the status

def _outlook(cid: str, state: str, until: str | None, usual: str) -> str:
    """What happens next with a topic: only what is true for its state and the schedule (audit P10-B-3)."""
    from . import watch
    if state == "muted":
        return "not looked at while it is muted"
    conn, topic = db.connect(), shlex.quote(cid.removeprefix(gap.CUSTOM))
    need = [] if all(netguard.has_consent(conn, x) for x in ("skills.sh", "github")) else [
        f"`{_P()} watch add {topic} --allow-network`"]
    on, cmd = watch.looks_online()
    need += [] if on else [f"`{cmd}`"]
    return f"no scheduled digest looks for it yet; still needed: {' and '.join(need)}" if need else \
        f"looked at again after {str(until)[:10]}" if state == "snoozed" else usual


def _minute(t: Any) -> str:
    return dt.datetime.fromtimestamp(float(t)).astimezone().isoformat(timespec="minutes")[:16].replace("T", " ")


def _copy(best: dict[str, Any] | None) -> dict[str, str] | None:
    """Where the downloaded copy of the best skill lies, for `scan`, `trust add` and `plan` long after it was told."""
    if not best:
        return None
    c = next((c for c in discovery.usable(db.connect()) if c.url == best.get("url")), None)
    if c is None or not c.folder.is_dir() or trust.incomplete(c.folder):
        return None
    try:  # its SKILL.md was changed since: not what lies at that commit (audit Q13-15)
        if frontmatter.sha256_bytes((c.folder / "SKILL.md").read_bytes()) != c.content_hash:
            return None
    except OSError:
        return None
    return {"folder": str(c.folder), "commit": c.commit or "", "url": link(c.url)}


def rows(now: float | None = None) -> list[dict[str, Any]]:
    d, now = load(), time.time() if now is None else now
    out = []
    for cid in config.interests():
        s = d["topics"].get(cid) or {}
        until = config.paused().get(cid)
        state = "active" if cid in config.active_interests(now) else "muted" if until == config.MUTED else "snoozed"
        best = s.get("best") if isinstance(s.get("best"), dict) else None
        looked = s.get("looked")
        if best:
            n = int(best.get("unread") or 0) if _number(best.get("unread"), 1e9) else 0
            head = f"nothing read so far scores higher than what you have ({best['yours']}); the best other one: " \
                if best.get("yours") else "best so far: "
            aged = old_news(best.get("read"))
            text = f"{head}\"{best.get('name')}\" (not evaluated; static {float(best.get('static') or 0):g}/60, " \
                   f"topic fit {float(best.get('fit') or 0):g}/10" + (f"; {n} of its files NOT read" if n else "") + \
                   (f"; {aged}" if aged else "") + f") {link(str(best.get('url')))}"
        elif not looked:
            text = "not looked at yet; " + _outlook(cid, state, until, "the next scheduled digest does")
        elif s.get("all"):
            text = f"none good enough: all {s.get('found')} search hits read" + (
                f" ({s['gone']} of them or their repositories no longer exist or cannot be read)" if s.get("gone")
                else "") + f", {s.get('none') or 'nothing usable'}"
        elif not s.get("read"):
            text = f"none of its {s.get('found') or 0} search hits could be read yet; " + _outlook(
                cid, state, until, "the next runs go on")
        else:
            text = f"nothing good enough so far: {s.get('read')} of {s.get('found')} search hits read, " \
                   f"{s.get('none') or 'nothing usable'}; " + _outlook(cid, state, until, "the next runs go on")
        if s.get("unanswered") and state == "active":
            text += f"; the last try ({_minute(s['unanswered'])}) got no answer from the searches"
        marks = best.get("signs") if best else None
        out.append({"topic": cid.removeprefix(gap.CUSTOM), "state": state,
                    "signs": [str(x) for x in marks] if isinstance(marks, list) else [],
                    "until": until if state == "snoozed" else None,
                    "looked": dt.datetime.fromtimestamp(float(looked)).astimezone().isoformat(timespec="minutes")
                    if looked else None, "best": best, "copy": _copy(best), "partly": bool(looked) and not s.get("all"),
                    "result": text})
    return out


def text(rs: list[dict[str, Any]]) -> str:
    out = []
    for r in rs:
        state = f"snoozed until {r['until'][:16].replace('T', ' ')}" if r["until"] else r["state"]
        out.append(f"{safe(r['topic'])}  [{state}]  last looked: {(r['looked'] or 'never')[:16].replace('T', ' ')}"
                   + (" (not all of it yet)" if r["partly"] else " (the best is from data already on this computer)"
                      if r["best"] and not r["looked"] else "") + f"\n    {safe(r['result'])}")
        out += [f"    {safe(x)}" for x in r["signs"]]
        if r["copy"]:
            out.append(f"    its downloaded copy: {safe(r['copy']['folder'])}" + (
                f"  commit {r['copy']['commit']}" if r["copy"]["commit"] else ""))
    return "\n".join(out)
