"""Copycat and fake warnings, and where a finding comes from (ACCEPTANCE P14.3-P14.5).

Every sign here has harmless explanations: a repository is renamed, a kit is installed as a whole, two people choose one
name. So a sign is a reason to look, never proof, and what a skill says about itself is called its own claim."""

from __future__ import annotations

import dataclasses
import datetime as dt
import functools
import heapq
import json
import re
import sqlite3
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import config, db, discovery, gap, netguard, provenance, security
from .discovery import Stored
from .inventory import Installed

MANY, KNOWN = 10, 1000  # "far more installed": at least 10 times as often, and at least 1,000 times
GROUP, SHARE, SPREAD = 5, 0.75, 1.01  # nearly equal counts: 5 or more, 75% of what is listed, within 1%
SAME_TEXT = 0.6  # as for the source of an installed skill (provenance.FUZZY_THRESHOLD)
PER_DIGEST = 5  # warnings about publishers and blocked skills; the others follow in the next digests
ASK, AGAIN = 3, 30 * 86_400  # suspicious publishers whose repository is looked up per digest, and how often each
GONE = re.compile(r"HTTP (404|410|451) .*/repos/[^/\s]+/[^/\s]+$")  # the repository itself, not a file in it
REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,38}/(?!\.{1,2}$)[A-Za-z0-9_.-]{1,100}")  # as GitHub allows them

Listing = dict[str, dict[str, int]]  # owner/repo -> skill -> installs


@dataclass(frozen=True)
class Sign:
    kind: str
    text: str
    warning: bool = True  # False: worth knowing, no reason for doubt


def _file() -> Path:
    return db.home() / "publishers.json"


def _stamp() -> tuple[int, int]:
    try:
        st = _file().stat()
    except OSError:
        return 0, 0
    return st.st_mtime_ns, st.st_size


def _load() -> dict[str, dict[str, Any]]:
    try:
        d = json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        d = {}
    d = d if isinstance(d, dict) else {}
    return {k: v if isinstance(v := d.get(k), dict) else {} for k in ("listed", "gone", "asked")}


def _save(d: dict[str, Any]) -> None:
    db.write_atomic(_file(), json.dumps(d))


def note_listing(topic: str, hits: Iterable[tuple[str, str, int | None]]) -> None:
    """What skills.sh lists for a topic now: (owner/repo, skill, installs)."""
    out: Listing = {}
    for repo, skill, n in hits:
        if REPO.fullmatch(repo):
            out.setdefault(repo.lower(), {})[skill.lower()[:100]] = int(n or 0)
    d = _load()
    d["listed"][topic] = out
    _save(d)


def forget_goals(keep: int) -> None:
    """The listings of one-time searches (`find`) do not pile up."""
    from . import gap
    d = _load()
    old = [t for t in d["listed"] if t.startswith(gap.GOAL)][:-keep]
    if old:
        d["listed"] = {t: v for t, v in d["listed"].items() if t not in old}
        _save(d)


def note_repo(repo: str, there: bool) -> None:
    """Whether a repository could be found when it was last asked for."""
    d, repo = _load(), repo.lower()
    if there == (repo not in d["gone"]) or not REPO.fullmatch(repo):
        return
    if there:
        d["gone"].pop(repo)
    else:
        d["gone"][repo] = time.time()
    _save(d)


def vanished(source: str | None) -> str:
    """The repository of this source, if it could not be found when it was last asked for."""
    m = re.match(r"https://github\.com/([^/\s]+/[^/\s]+)", source or "", re.I)
    return m[1] if m and m[1].lower().removesuffix(".git") in _load()["gone"] else ""


def _listed(topics: Iterable[str] | None = None) -> Listing:
    return _merged(str(_file()), _stamp(), None if topics is None else tuple(topics))


@functools.lru_cache(maxsize=4)
def _merged(path: str, stamp: tuple[int, int], topics: tuple[str, ...] | None) -> Listing:
    out: Listing = {}
    for t, repos in _load()["listed"].items():
        if (topics is None or t in topics) and isinstance(repos, dict):
            for r, skills in repos.items():
                if isinstance(skills, dict):
                    out.setdefault(str(r), {}).update({str(k): int(v) for k, v in skills.items()
                                                       if isinstance(v, int | float)})
    return out


def _slug(name: str) -> str:
    return re.sub(r"[\W_]+", "-", gap.words(name).lower()).strip("-")


def _owner(repo: str) -> str:
    return repo.split("/")[0].lower()


def namesake(listed: Listing, repo: str, name: str, installs: int | None) -> tuple[str, int] | None:
    """The most installed skill of that name of ANOTHER owner, if it is far more installed: (owner/repo, installs)."""
    found = [(n, r) for r, skills in listed.items() if _owner(r) != _owner(repo)
             for k, n in skills.items() if _slug(k) == _slug(name)]
    n, r = max(found, default=(0, ""))
    return (r, n) if n >= KNOWN and n >= MANY * max(1, installs or 0) else None


def even_counts(skills: dict[str, int]) -> tuple[int, int, int] | None:
    """(how many, lowest, highest) when most of a publisher's skills have nearly the same number of installs. In the
    713 publishers of the first real digest this held for one: the one whose repository does not exist."""
    v = sorted(n for n in skills.values() if n >= 100)
    best = max(((sum(b <= a * SPREAD for b in v[i:]), a, i) for i, a in enumerate(v)), default=(0, 0, 0))
    n, low, i = best
    return (n, low, v[i + n - 1]) if n >= GROUP and n >= SHARE * len(skills) else None


def _about(conn: sqlite3.Connection, url: str) -> dict[str, Any]:
    r = conn.execute("SELECT rubric_json FROM candidates WHERE source_url=?", (url,)).fetchone()
    a = (json.loads(r[0] or "{}") if r else {}).get("about")
    return a if isinstance(a, dict) else {}


_FROM = re.compile(r"\b(?:adapted|derived|forked|ported|copied|taken|modified) (?:version )?(?:from|of)\b|"
                   r"\b(?:based|built) (?:up)?on\b|\bfork of\b|\bcredits?:?\s", re.I)
_DENIED = re.compile(r"\b(?:not|never|no|none|nothing|nobody|nor|neither|without|cannot|isn|wasn|aren|unlike|"
                     r"instead)\b", re.I)


def adapted(original: str, *texts: str, whole: bool = False) -> str:
    """The sentence in which a skill names `original` (owner/repo) as what it comes from, or ''. Its own claim.
    `whole`: only with the name of the repository; an owner's name can be a common word or a tool (audit S14-13)."""
    owner = _owner(original)
    names = {owner, owner.rstrip("s")} if len(owner) > 4 else {owner}  # "Anthropic" is github.com/anthropics
    names = {original.lower()} if whole else names
    for t in texts:
        for m in _FROM.finditer(t[:20_000]):
            before = re.split(r"[\n.;:!?]", t[max(0, m.start() - 160):m.start()])[-1]
            if _DENIED.search(before):  # "this is not adapted from ..." (audit S14-4)
                continue
            part = re.split(r"[\n.;](?:\s|$)", t[m.start():m.start() + 160])[0]
            if any((hit := re.search(rf"(?<![\w]){re.escape(n)}(?![\w])", part, re.I)) and not _DENIED.search(
                    part[:hit.start()]) for n in names):
                return " ".join(part.split())[:80]
    return ""


def _folder(name: str) -> str:
    return name.rsplit("/", 1)[-1] if not name.endswith("/.") else name.split("/")[1]


def _installs(conn: sqlite3.Connection, url: str) -> int | None:
    r = conn.execute("SELECT installs FROM candidates WHERE source_url=?", (url,)).fetchone()
    return None if r is None or r[0] is None else int(r[0])


KEPT = 128  # how much of a text is kept to compare it with thousands of others (audit A14-8)


def _parts(text: str) -> frozenset[int]:
    return frozenset(hash(x) for x in provenance.shingles(text))


@functools.lru_cache(maxsize=1000)
def _own(text: str) -> tuple[frozenset[int], frozenset[int]]:
    """An installed skill is compared with every candidate: (sketch, all parts), kept."""
    parts = _parts(text)
    return frozenset(heapq.nsmallest(KEPT, parts)), parts


@functools.lru_cache(maxsize=20_000)
def _sketch(path: str, stamp: tuple[int, int]) -> frozenset[int]:
    """The smallest hashes of a stored SKILL.md: two texts that are 60% alike share about as many of them."""
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return frozenset()
    return frozenset(heapq.nsmallest(KEPT, _parts(text)))


def _likely(mine: frozenset[int], name: str) -> bool:
    p = discovery.folder_of(name) / "SKILL.md"
    try:
        st = p.stat()
    except OSError:
        return False
    return _near(mine, _sketch(str(p), (st.st_mtime_ns, st.st_size)))


def _near(a: frozenset[int], b: frozenset[int]) -> bool:
    return bool(a and b) and len(a & b) >= 0.35 * min(len(a), len(b))


def _like(a: str, b: str) -> float:
    x, y = _parts(a), _parts(b)
    return len(x & y) / len(x | y) if x and y else 0.0


def _twin(conn: sqlite3.Connection, c: Stored, items: list[Installed]) -> tuple[float, str, int | None, str] | None:
    """The other owner's skill with nearly the same text: (likeness, name, installs, link)."""
    text, repo = discovery._stored_text(c.name), "/".join(c.name.split("/")[:2])
    if not text:
        return None
    mine = frozenset(heapq.nsmallest(KEPT, _parts(text)))
    found: list[tuple[int, float, str, int | None, str]] = []
    for name, url, n in conn.execute("SELECT name, source_url, installs FROM candidates").fetchall():
        if _owner(name) != _owner(repo) and _likely(mine, name) and (
                like := _like(text, discovery._stored_text(name))) >= SAME_TEXT:
            found.append((n or 0, like, name, n, url))
    if found:
        _, like, name, n, url = max(found, key=lambda x: x[:3])
        return like, name, n, url
    bodies = ((f"---\nname: {s.doc.name}\n---\n{s.doc.body}", s) for s in items)
    like, own = max(((_like(text, b), s) for b, s in bodies if _near(mine, _own(b)[0])),
                    key=lambda x: x[0], default=(0.0, None))
    return (like, f"your installed {own.name}", None, "") if own and like >= SAME_TEXT else None


def _compared(conn: sqlite3.Connection, repo: str, folder: str) -> bool:
    """Whether the skill of that name there was read, so that the texts were compared (audit P14-13)."""
    return any(name.lower().startswith(repo.lower() + "/") and _slug(_folder(name)) == _slug(folder)
               and discovery._stored_text(name) for (name,) in conn.execute("SELECT name FROM candidates").fetchall())


def doubtful(conn: sqlite3.Connection, c: Stored, items: list[Installed]) -> bool:
    return any(s.warning for s in signs(conn, c, items))


def copied(conn: sqlite3.Connection, c: Stored, items: list[Installed]) -> bool:
    return any(s.warning and s.kind == "same-text" for s in signs(conn, c, items))


Known = dict[str, list[Stored]]


def known(cs: Iterable[Stored]) -> Known:
    """Candidates by their text and by their address: made once per run, looked up per skill (audit A14-14)."""
    out: Known = {}
    for c in cs:
        for key in {f"nh:{c.norm_hash}", provenance.canonical(c.url)}:
            out.setdefault(key, []).append(c)
    return out


def came_from(conn: sqlite3.Connection, s: Installed, cs: Known) -> list[Stored]:
    """Which of these an installed skill is: those with the same text, else its source. The text first: what a skill
    says about its own source can be made up (audit S14-18)."""
    from . import digest
    return cs.get(f"nh:{s.norm_hash}") or cs.get(provenance.canonical(digest.installed_source(conn, s) or "")) or []


def copy_of(conn: sqlite3.Connection, s: Installed, items: list[Installed], cs: Known) -> tuple[str, list[str]] | None:
    """For an installed skill that may be a copy: the warning, and the addresses of the original and of the copy (audit
    P14-17). With the same text as one that has no such warning, you may as well have that one: nothing is said."""
    here = came_from(conn, s, cs)
    if not here or not all(copied(conn, c, items) for c in here):
        return None
    twin = _twin(conn, here[0], items)
    return (next(x.text for x in signs(conn, here[0], items) if x.warning and x.kind == "same-text"),
            [*([twin[3]] if twin else []), here[0].url])


def signs(conn: sqlite3.Connection, c: Stored, items: list[Installed]) -> list[Sign]:
    """What to know about a skill before trusting its name, warnings first."""
    repo, about, mine = "/".join(c.name.split("/")[:2]), _about(conn, c.url), _installs(conn, c.url)
    listed = _listed()
    folder = _folder(c.name)
    mine = listed.get(repo.lower(), {}).get(folder.lower()) if mine is None else mine
    texts = (str(about.get("description") or ""), discovery._stored_text(c.name))
    out: list[Sign] = []
    if t := _twin(conn, c, items):
        like, name, n, url = t
        far = url and (n or 0) >= MANY * max(1, mine or 0) and (n or 0) >= KNOWN
        original = url and (mine or 0) >= MANY * max(1, n or 0) and (mine or 0) >= KNOWN
        said = adapted(name, *texts) if url else ""
        theirs = adapted(repo, str(_about(conn, url).get("description") or ""), discovery._stored_text(name),
                         whole=True) if url else ""  # the other one names this as what it comes from (audit P14-3)
        what = f"its text is {like:.0%} the same as {name}" + (f" ({n:,} installs)" if n is not None else "")
        what += f" {url}" if url else ""
        if theirs:
            what += f"; that one says it comes from here: \"{theirs}\""
        elif said:
            what += f"; it says so itself: \"{said}\""
        elif far:
            what += "; it does not say so: it may be a copy, so take the original"
        if not original:  # a copy of it says nothing against the original
            out.append(Sign("same-text", what, bool(far and not said and not theirs)))
    if big := namesake(listed, repo, folder, mine):
        other, n = big
        said = adapted(other, *texts)
        how = f"the far more installed \"{folder}\" is from {other} ({n:,} installs) https://github.com/{other}"
        if said:
            how += f"; this one says itself: \"{said}\" (its own claim, not checked)"
        elif not any(s.kind == "same-text" for s in out):
            how += ("; the text of this one is different" if _compared(conn, other, folder) else
                    "; its text was not read yet, so this one can still be a copy") + ". Make sure which one you want"
        out.append(Sign("same-name", how, False))
    if even := even_counts(listed.get(repo.lower(), {})):
        out.append(Sign("even-installs", _even_text(even, len(listed[repo.lower()])) + ": usual when a kit is "
                        "installed as a whole", False))
    if about.get("archived"):
        out.append(Sign("archived", "its repository is archived: there will be no more updates", False))
    if about.get("fork"):
        out.append(Sign("fork", "its repository is a fork of another one", False))
    if repo.lower() in _load()["gone"]:
        out.append(Sign("gone", "its repository could not be found on GitHub when it was last asked for"))
    return sorted(out, key=lambda s: not s.warning)


def _even_text(even: tuple[int, int, int], total: int) -> str:
    return (f"{even[0]} of its {total} skills seen on skills.sh have nearly the same number of installs ({even[1]:,} "
            f"to {even[2]:,})")


def lines(found: list[Sign]) -> list[str]:
    return [f"{'WARNING' if s.warning else 'note'}: {s.text}" for s in found]


def suspects(topics: Iterable[str]) -> list[str]:
    """Publishers with nearly equal install counts and the names of far more installed skills, not looked up lately."""
    listed, d = _listed(topics), _load()
    return [r for r, skills in sorted(listed.items()) if even_counts(skills) and _taken(listed, r)
            and time.time() - float(d["asked"].get(r) or 0) > AGAIN][:ASK]


def look_up(conn: sqlite3.Connection, topics: Iterable[str]) -> None:
    """Ask GitHub whether the repositories of suspicious publishers exist. Their names come from the public index, not
    from your computer; only with your consent for GitHub, and not from the last requests of the hour."""
    if not netguard.has_consent(conn, "github"):
        return
    for repo in suspects(topics):
        left = netguard.core_left()
        if left is not None and left < 10:
            return
        url = f"https://api.github.com/repos/{repo}"
        try:
            found = netguard.get_json(conn, url, ask=None, ttl=0)
            if isinstance(found, dict) and found.get("private"):  # yours to read, nobody else's: nothing of it is kept
                netguard.forget(url)
            else:
                note_repo(repo, True)
        except netguard.RateLimited:
            return
        except netguard.NetError as e:
            if not re.match(r"HTTP \d", str(e)):
                return  # no connection: asked again next time
            if GONE.search(str(e)):
                note_repo(repo, False)
        d = _load()
        d["asked"][repo] = time.time()
        _save(d)


def _taken(listed: Listing, repo: str) -> list[tuple[str, str]]:
    """Names a publisher shares with a far more installed skill of another owner: (name, that owner/repo)."""
    return [(k, big[0]) for k, n in sorted(listed.get(repo, {}).items()) if (big := namesake(listed, repo, k, n))]


def _from_there(conn: sqlite3.Connection, repo: str, items: list[Installed]) -> list[str]:
    from . import digest
    home = f"https://github.com/{repo}/"
    return sorted({s.name for s in items if (digest.installed_source(conn, s) or "").lower().startswith(home)})


def why_gone(listed: Listing, repo: str) -> tuple[bool, list[str]]:
    """(does it look like a fake?, the reasons) for a listed publisher whose repository cannot be found."""
    skills, taken, even = listed[repo], _taken(listed, repo), even_counts(listed[repo])
    why = [f"its repository cannot be found on GitHub (deleted, renamed or private), but skills.sh still lists "
           f"{len(skills)} of its skills"]
    if taken:
        some = ", ".join(f"{_slug(k)[:40]} ({o})" for k, o in taken[:4])
        why.append(f"{len(taken)} {'has' if len(taken) == 1 else 'have'} the name of a far more installed skill of "
                   f"someone else: {some}" + (f" and {len(taken) - 4} more" if len(taken) > 4 else ""))
    if even:
        why.append(_even_text(even, len(skills)) + ": usual when a kit is installed as a whole, and also what "
                   "made-up numbers look like")
    return bool(taken and even) or len(taken) >= 3, why  # one common name is no sign (audit P14-6)


def events(conn: sqlite3.Connection, items: list[Installed]) -> list[Any]:
    """Publishers that do not exist any more, and skills blocked for installing from elsewhere, for the topics you
    watch. At most a few per digest: the others were not told, so they follow."""
    from .digest import Event
    topics = config.active_interests()
    listed, gone, out = _listed(topics), _load()["gone"], []
    told = {k for (k,) in conn.execute("SELECT key FROM digest_state").fetchall()}
    ranked = []
    for repo in sorted(set(listed) & set(gone)):
        mine = _from_there(conn, repo, items)
        doubt, why = why_gone(listed, repo)
        head = f"{'possible fake' if doubt else 'vanished'} publisher {repo}"
        # the caveat first: a notification cuts the end (audit P14-14)
        short = f"{'possible fake (a hint, no proof)' if doubt else 'vanished publisher'}: {repo[:50]} is not on GitHub"
        if mine:
            short = f"you have a skill from a {short}"
            head += f"; YOU HAVE {len(mine)} skill(s) from it: {', '.join(mine[:3])}"
        key = f"publisher:{repo}"  # told once, and once more when it is about a skill you have (audit A14-5)
        if f"{key}:mine" in told and not mine:
            continue
        ranked.append((not mine, not doubt, repo, Event(
            "publisher_warning", f"{key}:mine" if mine else key, head, f"https://skills.sh/{repo}", "gone", short,
            detail=(*(f"why: {w}" for w in why), "what to do: " + (
                "read the files of what you have from it, and do not expect updates; " if mine else
                "do not install from it; ") + "these are reasons to look, not proof of a fake"),
            origin=f"skills.sh listing; https://github.com/{repo} answers \"not found\", last asked for on "
                   f"{dt.datetime.fromtimestamp(float(gone[repo]), dt.UTC).date()}")))
    out = [e for *_, e in sorted(ranked, key=lambda x: x[:3])]
    for name, url, cat, rj in conn.execute("SELECT name, source_url, category, rubric_json FROM "
                                           "candidates WHERE blocked=1 ORDER BY source_url").fetchall():
        about = discovery._by_category(cat, rj)
        if not set(about) & set(topics) or json.loads(rj or "{}").get("gone"):
            continue
        if f := foreign(discovery.folder_of(name)):
            out.append(Event(
                "blocked_skill", f"blocked:{url}#{f.excerpt.split(' (')[0]}",
                f"blocked, not recommended: {name} tells your agent to install from "
                "outside GitHub and the package registries", provenance_link(url), "foreign",
                "blocked: a skill that installs from outside GitHub",
                detail=(f"why: {f.file}:{f.line} installs from {f.excerpt}",
                        "what to do: nothing; it is never offered to you"),
                origin=origin(conn, url)))
    return [e for e in out if e.key in told] + [e for e in out if e.key not in told][:PER_DIGEST]


def provenance_link(url: str) -> str:
    from . import watchlist
    return watchlist.link(url)


def foreign(folder: Path) -> security.Finding | None:
    """The first instruction in a downloaded skill to install from elsewhere (it is read, never run)."""
    rule = security.FOREIGN_INSTALL
    found = security.scan_dir(folder, [rule]) if folder.is_dir() else []  # it also names programs and archives
    return next((f for f in found if f.rule == rule.id), None)


# ---- provenance

def origin(conn: sqlite3.Connection, url: str) -> str:
    """Where a skill found online comes from: only facts that were read, "unknown" for the others."""
    r = conn.execute("SELECT name, stars, installs, license, pushed_at, fetched_at, rubric_json FROM candidates WHERE "
                     "source_url=?", (url,)).fetchone()
    if r is None:
        return f"{url} (not read yet)"
    name, stars, installs, lic, pushed, read, rj = r
    if installs is None:
        installs = _listed().get("/".join(str(name).lower().split("/")[:2]), {}).get(_folder(str(name)).lower())
    d, a, repo = json.loads(rj or "{}"), _about(conn, url), "/".join(str(name).split("/")[:2])
    kind = {"Organization": "an organization", "User": "a person"}.get(str(a.get("owner")), "owner's kind unknown")
    commit = str(d.get("commit") or "")
    return "; ".join([
        f"https://github.com/{repo} ({kind}, repository since {str(a.get('created') or 'unknown')[:10]}, "
        f"{'unknown' if stars is None else f'{stars:,}'} stars)",
        f"commit {commit[:12]} of {pushed or 'an unknown day'}" if commit else f"commit unknown, last change "
        f"{pushed or 'unknown'}",
        f"license {lic or 'none found'}",
        f"{installs:,} installs on skills.sh" if installs is not None else "found by GitHub's search",
        f"read on {str(read or 'unknown')[:10]}"])


def annotate(conn: sqlite3.Connection, events: list[Any], items: list[Installed]) -> list[Any]:
    """The signs of new candidates that come from the skills you have, not from the watchlist; those with a warning go
    last (audits A14-4, P14-1)."""
    good, bad = [], []
    by_url = {c.url: c for c in discovery.usable(conn)}
    for e in events:
        found = signs(conn, c, items) if e.kind == "new_candidate" and not e.detail and (
            c := by_url.get(e.evidence)) else []
        if found:
            e = dataclasses.replace(e, detail=tuple(lines(found)))
        if any(s.warning for s in found):
            bad.append(dataclasses.replace(e, summary=f"possible copy or fake, look first: {e.summary}",
                                           short=f"possible copy or fake, look first: {e.short}"))
        else:
            good.append(e)
    return good + bad


def with_origin(conn: sqlite3.Connection, events: list[Any], items: list[Installed]) -> list[Any]:
    """Every finding says where it comes from (P14.5)."""
    from . import digest
    decisions = digest.load_decisions()
    by_path = sorted(((str(s.path), s) for s in items), key=lambda x: -len(x[0]))
    out = []
    for e in events:
        if not e.origin:
            text = ""
            if e.kind == "new_candidate" and e.evidence:
                r = conn.execute("SELECT source_url FROM candidates WHERE "
                                 "coalesce(norm_hash, content_hash, source_url)=? ORDER BY source_url=? DESC",
                                 (e.payload, e.evidence)).fetchone()
                text = origin(conn, r[0]) if r else ""
            if e.kind == "better_candidate":
                d = next((d for d in decisions if (d.get("report") or d.get("url")) == e.evidence), {})
                text = origin(conn, str(d["url"])) if d.get("url") else ""
            web = e.evidence.startswith("https://")
            hits = [] if text else [s for p, s in by_path if p in f"{e.evidence} {e.key}"][:1] or [
                s for s in items if s.tree_hash and s.tree_hash in e.key][:1] or [
                s for s in items if web and (provenance.canonical(digest.installed_source(conn, s) or "") + "/"
                                             ).startswith(provenance.canonical(e.evidence) + "/")][:3]
            if hits:
                src = digest.installed_source(conn, hits[0])
                names = f"{', '.join(s.name for s in hits)}: " if web else ""
                text = f"{names}installed on this computer ({hits[0].root}); " + (
                    f"source {src} ({_how(conn, hits[0], src)})" if src else "its source is unknown")
            text = text or (e.evidence if web else "")
            e = dataclasses.replace(e, origin=text or f"on this computer: {e.evidence or 'the recorded finds'}")
        out.append(e)
    return out


def _how(conn: sqlite3.Connection, s: Installed, src: str) -> str:
    m = provenance.current_upstream_method(conn, str(s.path), s.content_hash)
    said = {"lock": "from the installer's lock file", "metadata": "its own claim", "user": "confirmed by you",
            "exact": "same content", "fuzzy": "similar content"}
    if m and provenance.canonical(m[0]) == provenance.canonical(src):
        return said.get(m[1], m[1])
    return "its own claim" if (s.doc.meta.get("metadata.source") or "") == src else "recorded when it was installed"
