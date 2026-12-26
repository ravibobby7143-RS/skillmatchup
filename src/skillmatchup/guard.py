"""Copycat and fake warnings, and where a finding comes from (ACCEPTANCE P14.3-P14.5).

Every sign here has harmless explanations: a repository is renamed, a kit is installed as a whole, two people choose one
name. So a sign is a reason to look, never proof, and what a skill says about itself is called its own claim."""

from __future__ import annotations

import dataclasses
import datetime as dt
import functools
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
GONE = re.compile(r"HTTP (404|410|451) .*/repos/[^/\s]+/[^/\s]+$|" + discovery.PRIVATE)  # the repository itself
REPO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")

Listing = dict[str, dict[str, int]]  # owner/repo -> skill -> installs


@dataclass(frozen=True)
class Sign:
    kind: str
    text: str
    warning: bool = True  # False: worth knowing, no reason for doubt


def _file() -> Path:
    return db.home() / "publishers.json"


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


def _listed(topics: Iterable[str] | None = None) -> Listing:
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


def adapted(original: str, *texts: str) -> str:
    """The sentence in which a skill names `original` (owner/repo) as what it comes from, or ''. Its own claim."""
    owner = _owner(original)
    names = {owner, owner.rstrip("s")} if len(owner) > 4 else {owner}  # "Anthropic" is github.com/anthropics
    for t in texts:
        for m in _FROM.finditer(t[:20_000]):
            part = re.split(r"[\n.;](?:\s|$)", t[m.start():m.start() + 160])[0]
            if any(re.search(rf"(?<![\w]){re.escape(n)}(?![\w])", part, re.I) for n in names):
                return " ".join(part.split())[:80]
    return ""


def _folder(name: str) -> str:
    return name.rsplit("/", 1)[-1] if not name.endswith("/.") else name.split("/")[1]


def _installs(conn: sqlite3.Connection, url: str) -> int | None:
    r = conn.execute("SELECT installs FROM candidates WHERE source_url=?", (url,)).fetchone()
    return None if r is None or r[0] is None else int(r[0])


def _twin(conn: sqlite3.Connection, c: Stored, items: list[Installed]) -> tuple[float, str, int | None, str] | None:
    """The other owner's skill with nearly the same text: (likeness, name, installs, link)."""
    text, repo = discovery._stored_text(c.name), "/".join(c.name.split("/")[:2])
    if not text:
        return None
    found: list[tuple[float, int, str, int | None, str]] = []
    for name, url, n in conn.execute("SELECT name, source_url, installs FROM candidates").fetchall():
        if _owner(name) != _owner(repo) and (like := _like(text, discovery._stored_text(name))) >= SAME_TEXT:
            found.append((like, n or 0, name, n, url))
    if found:
        like, _, name, n, url = max(found, key=lambda x: (x[1], x[0]))
        return like, name, n, url
    like, s = max(((_like(text, f"---\nname: {s.doc.name}\n---\n{s.doc.body}"), s) for s in items),
                  key=lambda x: x[0], default=(0.0, None))
    return (like, f"your installed {s.name}", None, "") if s and like >= SAME_TEXT else None


@functools.lru_cache(maxsize=4096)
def _parts(text: str) -> frozenset[tuple[str, ...]]:
    return frozenset(provenance.shingles(text))


def _like(a: str, b: str) -> float:
    """provenance.similarity, with the parts of each text kept: one skill is compared with all the others."""
    x, y = _parts(a), _parts(b)
    return len(x & y) / len(x | y) if x and y else 0.0


def doubtful(conn: sqlite3.Connection, c: Stored, items: list[Installed]) -> bool:
    return any(s.warning for s in signs(conn, c, items))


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
        what = f"its text is {like:.0%} the same as {name}" + (f" ({n:,} installs)" if n is not None else "")
        what += f" {url}" if url else ""
        if said:
            what += f"; it says so itself: \"{said}\""
        elif far:
            what += "; it does not say so: it may be a copy, so take the original"
        if not original:  # a copy of it says nothing against the original
            out.append(Sign("same-text", what, bool(far and not said)))
    if big := namesake(listed, repo, folder, mine):
        other, n = big
        said = adapted(other, *texts)
        how = f"the far more installed \"{folder}\" is from {other} ({n:,} installs) https://github.com/{other}"
        if said:
            how += f"; this one is another version and says so itself: \"{said}\". No sign of a fake"
        elif not any(s.kind == "same-text" for s in out):
            how += "; the text of this one is different. Make sure which one you want"
        out.append(Sign("same-name", how, False))
    if even := even_counts(listed.get(repo.lower(), {})):
        out.append(Sign("even-installs", _even_text(even, len(listed[repo.lower()])), False))
    if about.get("archived"):
        out.append(Sign("archived", "its repository is archived: there will be no more updates", False))
    if about.get("fork"):
        out.append(Sign("fork", "its repository is a fork of another one", False))
    if repo.lower() in _load()["gone"]:
        out.append(Sign("gone", "its repository could not be found on GitHub when it was last asked for"))
    return sorted(out, key=lambda s: not s.warning)


def _even_text(even: tuple[int, int, int], total: int) -> str:
    return (f"{even[0]} of its {total} skills seen on skills.sh have nearly the same number of installs ({even[1]:,} "
            f"to {even[2]:,}): usual when a kit is installed as a whole, and also what made-up numbers look like")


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
        try:
            found = netguard.get_json(conn, f"https://api.github.com/repos/{repo}", ask=None, ttl=0)
            note_repo(repo, isinstance(found, dict) and not found.get("private"))
        except netguard.RateLimited:
            return
        except netguard.NetError as e:
            if not GONE.search(str(e)):
                continue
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


def events(conn: sqlite3.Connection, items: list[Installed]) -> list[Any]:
    """Publishers that do not exist any more, and skills blocked for installing from elsewhere, for the topics you
    watch. At most a few per digest: the others were not told, so they follow."""
    from .digest import Event
    topics = config.active_interests()
    listed, gone, out = _listed(topics), _load()["gone"], []
    ranked = []
    for repo in sorted(set(listed) & set(gone)):
        skills, taken, even = listed[repo], _taken(listed, repo), even_counts(listed[repo])
        mine = _from_there(conn, repo, items)
        why = [f"its repository cannot be found on GitHub (deleted, renamed or private), but skills.sh still lists "
               f"{len(skills)} of its skills"]
        if taken:
            some = ", ".join(f"{_slug(k)[:40]} ({o})" for k, o in taken[:4])
            why.append(f"{len(taken)} have the name of a far more installed skill of someone else: {some}"
                       + (f" and {len(taken) - 4} more" if len(taken) > 4 else ""))
        if even:
            why.append(_even_text(even, len(skills)))
        doubt = bool(taken or even)
        head = f"{'possible fake' if doubt else 'vanished'} publisher {repo}"
        if mine:
            head += f"; YOU HAVE {len(mine)} skill(s) from it: {', '.join(mine[:3])}"
        ranked.append((not mine, not doubt, repo, Event(
            "publisher_warning", f"publisher:{repo}", head, f"https://skills.sh/{repo}",
            "mine" if mine else "gone", f"{head.split(';')[0]}: its repository cannot be found",
            detail=(*(f"why: {w}" for w in why),
                    "what to do: do not install from it; these are reasons to look, not proof of a fake"),
            origin=f"skills.sh listing; https://github.com/{repo} answers \"not found\", last asked for on "
                   f"{dt.datetime.fromtimestamp(float(gone[repo]), dt.UTC).date()}")))
    out = [e for *_, e in sorted(ranked, key=lambda x: x[:3])]
    for name, url, cat, rj, nh in conn.execute("SELECT name, source_url, category, rubric_json, norm_hash FROM "
                                               "candidates WHERE blocked=1 ORDER BY source_url").fetchall():
        about = discovery._by_category(cat, rj)
        fits = {t for t, v in about.items() if not v.get("missing_required")}  # one that is not about it is no news
        if not fits & set(topics) or json.loads(rj or "{}").get("gone"):
            continue
        if f := foreign(discovery.folder_of(name)):
            out.append(Event(
                "blocked_skill", f"blocked:{nh or url}", f"blocked, not recommended: {name} tells your agent to "
                "install from outside GitHub and the package registries", provenance_link(url), "foreign",
                "blocked: a skill that installs from outside GitHub",
                detail=(f"why: {f.file}:{f.line} `{f.excerpt}`", "what to do: nothing; it is never offered to you"),
                origin=origin(conn, url)))
    fresh = {k for (k,) in conn.execute("SELECT key FROM digest_state").fetchall()}
    new = [e for e in out if e.key not in fresh]
    return [e for e in out if e.key in fresh] + new[:PER_DIGEST]


def provenance_link(url: str) -> str:
    from . import watchlist
    return watchlist.link(url)


def foreign(folder: Path) -> security.Finding | None:
    """The first instruction in a downloaded skill to install from elsewhere (it is read, never run)."""
    rules = [r for r in security.RULES if r.id == "foreign-install"]
    found = security.scan_dir(folder, rules) if folder.is_dir() else []  # it also names programs and archives
    return next((f for f in found if f.rule == rules[0].id), None)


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


def with_origin(conn: sqlite3.Connection, events: list[Any], items: list[Installed]) -> list[Any]:
    """Every finding says where it comes from (P14.5)."""
    from . import digest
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
            hit = next((s for p, s in by_path if p in f"{e.evidence} {e.key}"), None) or next(
                (s for s in items if s.tree_hash and s.tree_hash in e.key), None) if not text else None
            if hit is not None:
                src = digest.installed_source(conn, hit)
                text = f"installed on this computer ({hit.root}); " + (
                    f"source {src} ({_how(conn, hit, src)})" if src else "its source is unknown")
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
