"""Change-only digest: better candidate / deprecation / security advisory. Silence otherwise."""

from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import os
import re
import shlex
import sqlite3
import stat
import sys
import time
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import config, db, discovery, frontmatter, gap, inventory, login, netguard, security
from .inventory import Installed
from .invoke import prog as _P
from .invoke import safe, unsafe

KINDS = ("better_candidate", "deprecation", "security_advisory", "update_available")


@dataclass(frozen=True)
class Event:
    kind: str
    key: str  # stable identity, e.g. "better:excel:current_xlsx"
    summary: str
    evidence: str
    payload: str  # content that, if changed, re-emits
    short: str = ""  # the same news from names and counts only: safe for a notification, email or webhook
    topic: str = ""  # new_candidate: the category it is news for
    detail: tuple[str, ...] = ()  # an interest finding: why, pros, cons, risks, install
    topics: tuple[str, ...] = ()  # ...and every topic it is for
    origin: str = ""  # where it comes from (P14.5)

    @property
    def fingerprint(self) -> str:
        """kind + identity + content only. The summary is display text (it carries fetch times and aging static
        scores) and must never make an unchanged condition re-emit (ACCEPTANCE P7.5)."""
        return hashlib.sha256(f"{self.kind}|{self.key}|{self.payload}".encode()).hexdigest()


def _n(name: str) -> str:
    return " ".join(name.split())[:60]


def new_events(conn: sqlite3.Connection, events: list[Event], *, record: bool = True) -> list[Event]:
    """Return only events whose fingerprint differs from the last emitted one. With record=False the caller
    must call `mark_emitted` after the digest was actually written (so an unwritten alert is never lost)."""
    out: list[Event] = []
    seen: set[str] = set()
    for e in events:
        r = conn.execute("SELECT fingerprint FROM digest_state WHERE key=?", (e.key,)).fetchone()
        if (r and r[0] == e.fingerprint) or e.key in seen:
            continue
        seen.add(e.key)
        out.append(e)
    if record:
        mark_emitted(conn, out)
    return out


def mark_emitted(conn: sqlite3.Connection, events: list[Event]) -> None:
    for e in events:
        conn.execute("INSERT OR REPLACE INTO digest_state(key, fingerprint, emitted_at) VALUES (?,?,?)",
                     (e.key, e.fingerprint, db.now()))
    conn.commit()


# what a skill says about ITSELF; "flags deprecated APIs" or "searches archived mail" is no such thing (P9-F-4)
_INSTEAD = (r"(?:use(?! (?:of|when|for|this|it|to|with|if)\b)|see|replaced|superseded|since|"
            r"in favou?r|no longer|please)\b")
_DEPRECATED = re.compile(
    r"(?:^|[.!?]\s)[^\w\n]{0,20}(?:note: |status: |this is )?(?P<a>"
    r"(?:deprecated|archived|retired)(?=[^\w\n]{0,20}(?:$|[:.!;)\]*]|\s[—–-]\s)|"
    r" (?:in favou?r of|in v?(?=\d)|since|as of|on (?=\d)|(?:and )?(?:replaced|superseded) by)|"
    rf"(?: \(|, ?| ){_INSTEAD})|deprecated(?= by\b| (?:skill|plugin|package|tool|version)[.:!])|"
    r"(?-i:DEPRECATED|ARCHIVED|RETIRED)\b|superseded by\b|"
    r"no longer (?:actively )?maintained(?= ?(?:$|[.!;:,()—–-]|by\b|since\b))|deprecation notice(?=:))|"
    # after a first part, but not as the last word of a list of states (audit P9-J-3)
    rf"^[^,:.;]*(?:\s[—–-]|,|\s\()\s?(?P<c>deprecated)(?=[.;)]?\s*$|[.,;:)]+\s*{_INSTEAD})", re.I)
_THIS_IS = re.compile(
    r"\b(?:this (?:skill|plugin|repo|repository|project|package|tool)|the skill)(?: is| has been| was)(?: now)? "
    r"(?P<b>deprecated|archived(?! to\b)|retired|unmaintained|(?:superseded|replaced) by|"
    r"no longer (?:actively )?maintained)\b"
    r"(?!\?| (?:if|when|whenever|once|unless|nightly|daily|weekly|monthly|every)\b)", re.I)
# ... unless the sentence is about a case, a check or a quotation: "warn if this package is deprecated" (P9-H-2, P9-I-1)
_ABOUT = re.compile(r"[\"'`“‘]$|\b(?:if|when|whenever|whether|unless|until|once|where|says?|warns?|checks?|detects?|"
                    r"reports?|finds?|flags?|tells?|shows?|prints?|verify|verifies|confirms?|ensures?|sees?|"
                    r"means?|adds?|notices?|banners?|labels?|messages?)\b", re.I)


def _plain(text: str) -> str:
    """Markdown without emphasis, quote marks and [!WARNING] labels, on one line."""
    text = re.sub(r"(?m)^\s*#.*$", "", text)
    text = re.sub(r"(?m)^[\s>]+", "", text)
    return " ".join(re.sub(r"\[!\w+\]|\*+|(?<!\w)_+|_+(?!\w)", " ", text).split())


def _this_is(text: str) -> str:
    for m in _THIS_IS.finditer(text):
        before = re.split(r"[.!?;:]\s", text[:m.start()])[-1]
        if not _ABOUT.search(before):
            return m["b"]
    return ""


def says_deprecated(s: Installed) -> str:
    """The words with which a skill calls itself out of use, or ''. ONE rule for `check` and the digest."""
    if str(s.doc.meta.get("deprecated") or "").lower() in ("true", "yes"):
        return "deprecated"
    # of the body only its opening counts: "Deprecated" in a list or as a section is about something else (P9-G-3)
    top = [x.strip() for x in s.doc.body[:600].splitlines() if x.strip(" \t>") and "[!" not in x][:2]
    if top and top[0].startswith("#"):
        top = [top[0].lstrip("# "), *(x for x in top[1:] if not x.startswith("#"))]
    else:
        top = top[:1]
    said = s.doc.description[:600]
    own = re.compile(rf"(?:\bthe )?[`\"]?\b{re.escape(s.name)}\b[`\"]?(?: skill)?(?= (?:is|has been|was)\b)", re.I)
    for text in map(_plain, (said, *(x for x in top if not re.match(r"[-*+] |\d+[.)] ", x)))):
        if m := _DEPRECATED.search(text):
            return m["a"] or m["c"]
    if top and s.doc.body.lstrip().startswith("#") and (
            m := re.search(r"[(\[](deprecated|archived|retired)[)\]]", top[0], re.I)):
        return m[1]
    if m := re.match(r"\s*[\w-]+(?: [\w-]+)?\s*[(\[](deprecated|archived|retired)[)\]]\s*(?:$|[.:–—-])", said, re.I):
        return m[1]
    # paragraph by paragraph, so that a wrapped line is no new sentence; list items are steps or topics
    paras = [re.split(r"\n\s*(?:[-*+]|\d+[.)]) ", "\n" + p)[0] for p in re.split(r"\n\s*\n", s.doc.body[:600])]
    for text in (said, *paras):
        if says := _this_is(own.sub("this skill", _plain(text))):
            return says
    return ""


def deprecation_events(items: list[Installed], archived_sources: dict[str, bool] | None = None) -> list[Event]:
    evs = []
    for s in items:
        if says := says_deprecated(s):
            evs.append(Event("deprecation", f"deprecation:{s.path}", f"{s.name} marks itself '{says}'",
                             str(s.path / "SKILL.md"), s.content_hash, f"{_n(s.name)} marks itself '{says}'"))
    for src, archived in (archived_sources or {}).items():
        if archived:
            evs.append(Event("deprecation", f"deprecation:{src}", f"upstream repository archived: {src}", src, src,
                             "the upstream repository of an installed skill was archived"))
    return evs


def redundant_events(items: list[Installed]) -> list[Event]:
    """REMOVE: an exact copy of a skill in the same folder you manage yourself (what `check` calls REMOVE-OLD)."""
    from .check import user_managed
    groups: dict[str, list[Installed]] = {}
    for s in items:
        if user_managed(s):
            groups.setdefault(f"{s.root}|{s.tree_hash}", []).append(s)
    return [Event("remove_old", f"remove:{k}",
                  f"{g[0].name}: {len(g)} identical copies in {g[0].root}; one is enough - see "
                  f"`{_P()} check` for the undoable remove commands", ", ".join(sorted(str(x.path) for x in g)),
                  "|".join(sorted(str(x.path) for x in g)),
                  f"{_n(g[0].name)}: {len(g)} identical copies, one is enough")
            for k, g in sorted(groups.items()) if len(g) > 1]


def security_events(items: list[Installed], found: dict[str, list[str]] | None = None) -> list[Event]:
    """Local heuristic scan of installed skills (NOT a published advisory). Identical copies (same tree hash)
    are reported once, listing every location. Findings in Markdown are kept at full severity on purpose:
    SKILL.md and its docs are the instructions an agent executes. `found` collects them by tree hash."""
    by_hash: dict[str, list[Installed]] = {}
    for s in items:
        by_hash.setdefault(s.tree_hash, []).append(s)
    evs = []
    for th, copies in by_hash.items():
        s = copies[0]
        f = security.scan_dir(s.path)
        if not security.blocked(f):
            continue
        if found is not None:
            found[th] = sorted(_serious(s.path, f))
        hits = [x for x in f if x.severity in ("critical", "high")]
        where = "; ".join(f"{x.rule} at {x.file}:{x.line}" + (f" `{x.excerpt}`" if x.excerpt else "")
                          for x in hits[:3])
        more = f" (+{len(hits) - 3} more)" if len(hits) > 3 else ""
        locs = ", ".join(str(c.path) for c in copies)
        evs.append(Event("security_scan", f"security:{th}",
                         f"{s.name}: local heuristic scan finding (not a published advisory) - {where}{more}"
                         f"{f'; {len(copies)} identical copies' if len(copies) > 1 else ''}", locs,
                         json.dumps(security.summary(f)) + th,
                         f"{_n(s.name)}: local scan finding ({', '.join(sorted({x.rule for x in hits})[:3])})"))
    return evs


def upstream_row(conn: sqlite3.Connection, url: str) -> tuple[str, str | None, str | None] | None:
    """(source_url, norm_hash, fetched_at) of the stored candidate that IS this upstream (from `discover`)."""
    from . import provenance
    for su, nh, fa in conn.execute("SELECT source_url, norm_hash, fetched_at FROM candidates "
                                   "ORDER BY fetched_at DESC").fetchall():
        if provenance.canonical(su) == provenance.canonical(url):
            return su, nh, fa
    return None


_LOCKS: tuple[tuple[tuple[str, float], ...], list[dict[str, dict[str, Any]]]] | None = None


def _repo_of(url: str) -> str:
    return "/".join(url.lower().removesuffix(".git").split("/")[:5])


def lock_entry(conn: sqlite3.Connection, s: Installed) -> dict[str, Any] | None:
    """The lock-file entry about an installed skill, re-read whenever a lock file changes (cached per mtimes)."""
    global _LOCKS
    files = inventory.lock_files()
    key = tuple((str(p), p.stat().st_mtime) for p in files if p.is_file())
    if _LOCKS is None or _LOCKS[0] != key:
        _LOCKS = (key, inventory.locks_by_file())
    r = _noted(conn, s)
    seen = r["seen"].get(s.norm_hash)
    if not seen and r["claimed"] and _edited(s, r) and not s.doc.meta.get("metadata.source") and not conn.execute(
            "SELECT 1 FROM candidates WHERE norm_hash=?", (s.norm_hash,)).fetchone():
        seen = r["claimed"]  # your edit of it, and nothing says that it is another one
    known = {id(e): seen == inventory.lock_source_url(e) for d in _LOCKS[1] if (e := d.get(s.name))}
    found = [e for d in reversed(_LOCKS[1]) if (e := d.get(s.name)) and inventory.lock_applies(s, e, known=True)]
    if _disagree(found):  # only this very content is evidence, not that it looks like an edit (audit Q11-C-1)
        return _proven(conn, s, found, r["seen"].get(s.norm_hash))
    return next((e for e in found if inventory.lock_applies(s, e, known=known[id(e)])), None)


def _disagree(found: list[dict[str, Any]]) -> bool:
    """Installed from the home folder and with -g, from two sources? One that names only the repository of the other
    agrees with it, and is moved behind it."""
    from .provenance import canonical
    url = inventory.lock_source_url
    if not any(map(inventory.home_lock, found)):
        return False
    found.sort(key=lambda e: only_repo(url(e)))
    folders = [e for e in found if not only_repo(url(e))]
    if {_repo_of(url(e)) for e in folders} >= {_repo_of(url(e)) for e in found}:
        return len({canonical(url(e)) for e in folders}) > 1
    return len({canonical(url(e)) for e in found}) > 1


def _proven(conn: sqlite3.Connection, s: Installed, found: list[dict[str, Any]],
            seen: str | None) -> dict[str, Any] | None:
    """The entry whose upstream holds this content; none when both do (audit A11-D-1). Else where it was seen."""
    from .provenance import canonical
    url = inventory.lock_source_url
    same = [e for e in found if (r := upstream_row(conn, url(e))) and r[1] == s.norm_hash] or [
        e for e in found if seen and canonical(seen) == canonical(url(e))]
    return same[0] if len({canonical(url(e)) for e in same}) == 1 else None


def locks_disagree(conn: sqlite3.Connection, s: Installed) -> bool:
    """Two lock files name different sources for this skill and nothing says which one is right."""
    lock = lock_entry(conn, s)
    found = [e for d in (_LOCKS or ((), []))[1] if (e := d.get(s.name)) and
             inventory.lock_applies(s, e, known=True)]
    return lock is None and _disagree(found)


def _noted(conn: sqlite3.Connection, s: Installed) -> dict[str, Any]:
    """What was remembered about an installed folder. `seen`: which content had which lock-file or metadata source.
    `claimed`: that source for the skill that is there now. `chose`: the source you gave it instead, and the claim
    that was out of date then. `last`: its source by any other evidence, `sure` when you said it. `trees`: the
    versions of this skill it held, the last one with its `text`."""
    r = conn.execute("SELECT note, text FROM folder_sources WHERE path=?", (str(s.path),)).fetchone()
    return {"seen": {}, "claimed": "", "chose": [], "last": "", "sure": False, "trees": [],
            **(json.loads(r[0]) if r else {}), "text": r[1] if r else ""}


def _edited(s: Installed, r: dict[str, Any]) -> bool:
    """Is the skill in this folder still the one that was there, unchanged or edited?"""
    from .provenance import similarity
    return r["trees"][-1:] == [s.tree_hash] or bool(r["trees"]) and similarity(r["text"], s.doc.raw) >= 0.3


def _claim(conn: sqlite3.Connection, s: Installed) -> tuple[str, str] | None:
    """(source, mark) as the lock file, else the skill itself, says it; `mark` changes when the claim is renewed."""
    if e := lock_entry(conn, s):
        return inventory.lock_source_url(e), hashlib.sha256(json.dumps(e, sort_keys=True).encode()).hexdigest()
    m = s.doc.meta.get("metadata.source")
    return (m, m) if m else None


def last_source(conn: sqlite3.Connection, s: Installed) -> str | None:
    """The source this folder had before you edited the skill in it, or updated an identical copy (audits P9-N-2,
    A9-N-1)."""
    from . import provenance
    r = _noted(conn, s)
    if not r["sure"] and locks_disagree(conn, s):
        return None  # it may be the other one now, not an edit of yours (audit Q11-C-1)
    if not r["last"] or not _edited(s, r) or (not r["sure"] and provenance.was_ambiguous(conn, s.norm_hash)):
        return None
    sid = conn.execute("SELECT id FROM skills WHERE path=?", (str(s.path),)).fetchone()
    return None if sid and provenance.declined(conn, sid[0], r["last"], s.content_hash) else str(r["last"])


def versions_here(conn: sqlite3.Connection, items: list[Installed]) -> set[str]:
    """Tree hashes of the installed skills, and of what they were before you edited them: an eval of a skill is not
    forgotten because you added a line to it."""
    return {s.tree_hash for s in items} | {t for s in items if _edited(s, r := _noted(conn, s)) for t in r["trees"]}


def _there(path: str) -> bool:
    """Is there a folder of exactly this name? `Excel` is not `excel`, whatever the volume says (audit P9-T-3)."""
    d, name = os.path.split(path)
    try:
        return stat.S_ISDIR(os.stat(path).st_mode) and name in os.listdir(d)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:  # a background job may not list a project folder on the Desktop (audit A9-U-1): it is there
        return True


def note_sources(conn: sqlite3.Connection, items: list[Installed]) -> None:
    """Remember where each copy came from, so an update of one copy or an edit of yours does not lose it."""
    from .provenance import canonical, was_ambiguous
    # a folder that was renamed, or put back by a rollback, takes its memory along (audits A9-O-3, A9-O-4)
    rows = {p: (note, text) for p, note, text in conn.execute("SELECT path, note, text FROM folder_sources")}
    trees = {str(s.path): s.tree_hash for s in items}
    gone = {last: (n, t) for p, (n, t) in rows.items() if (last := json.loads(n)["trees"][-1]) != trees.get(p)
            and (p in trees or not _there(p))}  # also when another skill is there now (audit A9-R-4)
    for s in items:
        # also onto a name that was in use before (audit A9-T-3), but not by this very skill: your backup of an
        # earlier version, put back (audit A9-U-3), also if only the backup's folder knew that version and nothing
        # about its source (audit A9-V-4)
        if s.tree_hash not in gone:
            continue
        r, note = _noted(conn, s), json.loads(gone[s.tree_hash][0])
        if str(s.path) not in rows or not (s.tree_hash in r["trees"] or (
                r["sure"] and _edited(s, r) and not (note["last"] or note["claimed"] or note["chose"]))):
            conn.execute("INSERT OR REPLACE INTO folder_sources(path, note, text) VALUES (?,?,?)", (
                str(s.path), *gone[s.tree_hash]))
    groups: dict[str, list[Installed]] = {}
    for s in items:
        groups.setdefault(s.tree_hash, []).append(s)
    for copies in groups.values():
        shared, said_any = group_source(conn, copies), any(chosen_source(conn, c) for c in copies)
        for s in copies:
            r, claim, said = _noted(conn, s), _claim(conn, s), chosen_source(conn, s)
            src, edited = known_source(conn, s), _edited(s, r)
            same = src and canonical(src) in {canonical(x) for x in (r["claimed"], r["last"]) if x}
            if not edited:  # another skill: what was known about the folder says nothing about it
                r.update(claimed="", chose=[], last="", sure=False, trees=r["trees"] if same else [])  # P9-R-2
            if claim and src and canonical(src) == canonical(discovery.moved_to(claim[0])):
                r.update(last="", sure=False)  # it is read live: a removed lock entry counts nowhere (audit A8-C-4)
            elif src or shared:
                r.update(last=src or shared, sure=bool(said or (not src and said_any)) or (
                    r["sure"] and r["last"] == (src or shared)))
            elif not r["sure"] and was_ambiguous(conn, s.norm_hash):
                r["last"] = ""  # the content cannot tell, and your next edit does not change that (audit A9-O-2)
            if claim and said and canonical(said[0]) != canonical(claim[0]):
                r["chose"] = [said[0], claim[1]]
            elif claim and (said or not edited_choice(conn, s)):  # the newest thing you said counts (audit P9-N-3)
                r["seen"] = {**{k: v for k, v in list(r["seen"].items())[-9:] if k != s.norm_hash},
                             s.norm_hash: claim[0]}
                r["claimed"] = claim[0]
                r["chose"] = []
            r["trees"] = [*(t for t in r["trees"][-9:] if t != s.tree_hash), s.tree_hash]
            r["content"] = s.content_hash  # `text` has no BOM and other line ends (audit P9-Y-3)
            conn.execute("INSERT OR REPLACE INTO folder_sources(path, note, text) VALUES (?,?,?)", (
                str(s.path), json.dumps({k: v for k, v in r.items() if k != "text"}), s.doc.raw))
    for (p,) in conn.execute("SELECT path FROM folder_sources").fetchall():
        if not _there(p):
            conn.execute("DELETE FROM folder_sources WHERE path=?", (p,))
    conn.commit()


def keep_note(conn: sqlite3.Connection, items: list[Installed], folder: Path, aside: Path) -> None:
    """What is remembered about a folder goes to quarantine with it, for a rollback (audit A9-O-3)."""
    top = folder.resolve()
    for s in items:  # and the skills inside it (audit S9-R-2)
        if s.path.resolve().is_relative_to(top):
            conn.execute("INSERT OR REPLACE INTO folder_sources SELECT ?, note, text FROM folder_sources WHERE path=?",
                         (str(aside / s.path.resolve().relative_to(top)), str(s.path)))
    conn.commit()


def forget_folders(conn: sqlite3.Connection, paths: set[str]) -> None:
    """A rollback put back what was there before: what was learned since is about the other skill (audit A9-N-3)."""
    for p in paths:
        conn.execute("DELETE FROM folder_sources WHERE path=?", (p,))
    conn.commit()


def edited_choice(conn: sqlite3.Connection, s: Installed) -> str | None:
    """The source you gave this folder, after you edited the skill: the lock file or the skill's own claim was out of
    date before the edit and still is (audit P9-M-3). None once it holds again (rollback, a new install)."""
    r, claim = _noted(conn, s), _claim(conn, s)
    if not r["chose"] or not claim or not _edited(s, r) or r["chose"][1] != claim[1] or (
            r["seen"].get(s.norm_hash) == claim[0]):
        return None
    up = upstream_row(conn, claim[0])
    return None if up and up[1] == s.norm_hash else str(r["chose"][0])


def chosen_source(conn: sqlite3.Connection, s: Installed) -> tuple[str, str] | None:
    """(source, how) of exactly this copy as YOU said it: `provenance --confirm`, else the pin you gave it before
    `apply`. A lock file or the skill's own claim may be about what was there before (audits P9-L-1, P9-L-3)."""
    r = conn.execute("SELECT p.source_url FROM provenance p JOIN skills k ON k.id=p.skill_id WHERE k.path=? AND "
                     "p.confirmed=1 AND p.method='user' AND p.content_hash_at_confirm=? ORDER BY p.confirmed_at DESC",
                     (str(s.path), s.content_hash)).fetchone()
    if r:
        return str(r[0]), "user"
    r = conn.execute("SELECT source_url FROM trusted WHERE tree_hash=? AND source_url LIKE 'https://%'",
                     (s.tree_hash,)).fetchone()
    return (str(r[0]), "pin") if r else None


def installed_source(conn: sqlite3.Connection, s: Installed) -> str | None:
    """Where an installed skill comes from: what you said, else the lock file, else its own `metadata.source`, else
    identical content, else where it came from before you edited it. ONE rule, shared by `check` and the digest."""
    return known_source(conn, s) or ((u := last_source(conn, s)) and discovery.moved_to(u)) or None


def known_source(conn: sqlite3.Connection, s: Installed) -> str | None:
    from . import provenance
    said, e = chosen_source(conn, s), lock_entry(conn, s)  # read LIVE (audit A8-B-5: was only seen after `provenance`)
    lock = inventory.lock_source_url(e) if e else None
    top = (said[0] if said else edited_choice(conn, s)) or lock
    if not top:
        return _other_source(conn, s)
    if not only_repo(top):
        return discovery.moved_to(top)
    # it names no folder: a weaker source counts if it is in there (audits P9-E-2, A9-M-4)
    for u in (lock, _other_source(conn, s), s.doc.meta.get("metadata.source")):
        if u and provenance.canonical(u).startswith(provenance.canonical(top) + "/"):
            return discovery.moved_to(u)
    return top


def only_repo(url: str) -> bool:
    """A GitHub address that names a repository but no folder in it."""
    from .provenance import canonical
    return re.fullmatch(r"https?://(www\.)?github\.com/[^/]+/[^/]+", canonical(url)) is not None


def _one_per_repo(urls: list[str], keep: str) -> list[str]:
    """Two identical folders of ONE repository are one upstream: the address already saved, else the shortest
    (audit A9-F-2)."""
    from .provenance import canonical
    best: dict[str, str] = {}
    mine = canonical(discovery.moved_to(keep)) if keep else ""
    for u in sorted(urls, key=lambda x: (canonical(x) != mine, len(x), x)):
        if mine and canonical(u) != mine and canonical(u).split("/")[:5] == mine.split("/")[:5]:
            continue  # the saved one may have moved on already (audit A9-G-1)
        best.setdefault("/".join(canonical(u).split("/")[:5]), u)
    return list(best.values())


def _other_source(conn: sqlite3.Connection, s: Installed) -> str | None:
    from . import provenance
    cur = provenance.current_upstream_method(conn, str(s.path), s.content_hash, no_lock=True)  # a lock entry that is
    # gone no longer counts (audit A8-B-5)
    sid = conn.execute("SELECT id FROM skills WHERE path=?", (str(s.path),)).fetchone()
    same_urls = _one_per_repo([u for (u,) in conn.execute("SELECT source_url FROM candidates WHERE norm_hash=?",
                                                          (s.norm_hash,))], cur[0] if cur else "")
    if sid is None and len({provenance.canonical(u) for u in same_urls}) > 1:
        from .inventory import store
        store(conn, [s])
        sid = conn.execute("SELECT id FROM skills WHERE path=?", (str(s.path),)).fetchone()
    # this content is, or ONCE was, identical to more than one upstream: an exact match can never pick between
    # them, now or after one of them changes (audits S8-1, A8-L2-1, S8-L2-1, A8-L3-1); only your
    # `provenance --confirm` (method 'user'), metadata.source or a pin give it a source. Nothing is deleted.
    # the marker is per CONTENT: a copy or moved folder with no row of its own still sees it (audit S8-F-1)
    ambiguous = provenance.exact_ambiguous(conn, sid[0], s.content_hash, s.norm_hash, same_urls) if sid \
        else provenance.was_ambiguous(conn, s.norm_hash)
    if cur and cur[1] == "exact":
        # a SAVED exact match is never handed to a DIFFERENT upstream: while another upstream is identical to this
        # copy the source is unknown; once none is, the saved one counts again (its upstream moved on: an UPDATE)
        same = {provenance.canonical(u) for u in same_urls}
        if ambiguous or same - {provenance.canonical(discovery.moved_to(cur[0]))}:
            cur, ambiguous = None, True
    src = (cur[0] if cur else None) or s.doc.meta.get("metadata.source")
    # byte-identical (normalised) to exactly ONE upstream `discover` fetched, not declined by the user
    if not src and not ambiguous:
        urls = sorted(set(same_urls))
        urls = [u for u in urls if not (sid and provenance.declined(conn, sid[0], u, s.content_hash))]
        src = urls[0] if len({provenance.canonical(u) for u in urls}) == 1 else None  # ambiguous fork: unknown
        if src:  # remember it for THIS content, so a later upstream change is still an update (audit A7-V-2)
            if sid is None:
                from .inventory import store
                store(conn, [s])
                sid = conn.execute("SELECT id FROM skills WHERE path=?", (str(s.path),)).fetchone()
            provenance.save(conn, sid[0], provenance.Match(str(src), "exact", 1.0, True), s.content_hash)
    return discovery.moved_to(str(src)) if src else None


def group_source(conn: sqlite3.Connection, copies: list[Installed]) -> str | None:
    """The source of a group of identical copies (same tree hash): what you said about any of them (audit P9-M-2),
    else that of the first copy, by shortest path, that has one.
    ONE rule for `check` and the digest, so they never disagree about identical copies (audit A7-V-1)."""
    def rank(c: Installed) -> tuple[int, int, str]:
        said = chosen_source(conn, c)
        return ("user", "pin").index(said[1]) if said else 2, len(str(c.path)), str(c.path)
    for c in sorted(copies, key=rank):
        if src := installed_source(conn, c):
            return src
    return None


def installed_upstreams(conn: sqlite3.Connection, items: list[Installed]) -> set[str]:
    """Canonical upstream URLs of the installed skills, plus `nh:<norm_hash>` of every installed copy: a skill's own
    source, or any candidate byte-identical to an installed copy, is not a 'new candidate'."""
    from . import provenance
    src = [u for s in items if (u := installed_source(conn, s))]
    return {provenance.canonical(u) for u in src} | {f"nh:{s.norm_hash}" for s in items} | {
        f"nh:{r[1]}" for u in src if (r := upstream_row(conn, u)) and r[1]} | {  # a second copy of a source (A9-F-2)
        provenance.canonical(c) for u in src if (r := upstream_row(conn, u)) for c in discovery.copy_urls(conn, r[0])}


def upstream_differs(conn: sqlite3.Connection, s: Installed, src: str | None = None) -> \
        tuple[str, str, str | None] | None:
    """(upstream url, upstream norm_hash, fetched_at) when the upstream SKILL.md `discover` last fetched differs
    from this installed copy. 'Differs' only: it may be newer, or the cache may be older than a local edit.
    `src`: the copy group's source (group_source); defaults to this copy's own."""
    src = src or installed_source(conn, s)
    row = upstream_row(conn, src) if src and src.startswith("https://") else None
    if not row or not row[1]:
        return None
    c = discovery.newest(conn, row[0], s.norm_hash)  # its copies in the same repository are the same source
    return (c.url, str(c.norm_hash), c.at) if c else None


def _home_short(p: Path) -> str:
    from .check import _tilde
    return safe(_tilde(str(p)))


def update_events(conn: sqlite3.Connection, items: list[Installed]) -> list[Event]:
    """An installed skill whose upstream SKILL.md (as last fetched) differs from the installed copy.
    Local data only. Identical copies are reported once."""
    evs: list[Event] = []
    groups: dict[str, list[Installed]] = {}
    for s in items:
        groups.setdefault(s.tree_hash, []).append(s)
    names = [copies[0].name for copies in groups.values()]
    for copies in groups.values():
        s = min(copies, key=lambda x: (len(str(x.path)), str(x.path)))
        mine = "your copy" if names.count(s.name) == 1 else f"your copy in {_home_short(s.path)}"  # audit P9-N-4
        hit = upstream_differs(conn, s, group_source(conn, copies))
        bad = upstream_flagged(conn, hit[0]) if hit else []
        if hit and bad:
            evs.append(Event("update_available", f"update:{s.tree_hash}",
                             f"{s.name}: the new upstream version has serious scan findings ({', '.join(bad[:3])}) - "
                             f"do not update before you have read them; see `{_P()} check`", hit[0],
                             hit[1] + "|" + s.norm_hash + "|blocked",
                             f"{_n(s.name)}: the new upstream version has serious scan findings"))
        elif hit:
            # keyed by CONTENT, not by a path: retiring one identical copy never re-announces it (audit A8-4)
            evs.append(Event("update_available", f"update:{s.tree_hash}",
                             f"{s.name}: the upstream SKILL.md differs from {mine} ({hit[0]}, fetched {hit[2]}) - "
                             f"see `{_P()} check`", hit[0], hit[1] + "|" + s.norm_hash,
                             f"{_n(s.name)}: the upstream version differs from your copy"))
    return evs


def same_tasks(a: Any, b: Any) -> bool:
    """Are two categories measured with the same eval tasks (data and automation are)? Then an eval filed under one
    counts for the other (audit Q9-G-1)."""
    from .check import EVAL_SUITES
    return bool(EVAL_SUITES.get(str(a), a) == EVAL_SUITES.get(str(b), b))


def better_events(decisions: list[dict[str, str]], items: list[Installed] | None = None) -> list[Event]:
    """decisions: [{category, current, candidate, decision, reason, url, report}]. With `items`, only decisions
    about a copy that is still installed (the report's current tree hash) - the same rule as `check` (P7-V-2)."""
    def installed(d: dict[str, str]) -> bool:
        if items is None:
            return True
        from .discovery import topics_of
        if d.get("lost") or d.get("superseded"):  # said separately: see lost_reports
            return False
        th = d.get("current_hash")
        # the same rule as check._eval_evidence: that exact copy, and the decision's category fits its name (A8-3)
        return any(th and s.tree_hash == th and (not (c := topics_of([s])) or any(
            same_tasks(d.get("category"), x) for x in c))
                   for s in items)
    # filed under data or automation: the same news (audit Q9-H-4)
    return [Event("better_candidate", f"better:{'automation' if d['category'] == 'data' else d['category']}:" + (
                      f"{d['current_hash'][:16]}:{d['candidate_hash'][:16]}" if d.get("candidate_hash") else
                      f"{d['current']}:{d['candidate']}"),
                  f"{called(d)} beats {d['current']} for {d['category']}: {d['reason']} - see "
                  f"`{_P()} check` for the replace commands",
                  d.get("report") or d["url"], d["candidate"] + d["reason"],
                  f"{_n(d['candidate'])} beats {_n(d['current'])} for {_label(d['category'])} in an eval")
            for d in decisions if d["decision"] == "REPLACE" and installed(d)]


def called(d: dict[str, Any]) -> str:
    """The candidate by its label, and by its own name when the label says something else."""
    url = str(d.get("url") or "")
    name = url.removesuffix("/.").rstrip("/").rsplit("/", 1)[-1] if url.startswith("https://") else ""
    return safe(str(d["candidate"])) + (f" ({safe(name)})" if name and name != d["candidate"] else "")


def lost_reports(items: list[Installed]) -> list[str]:
    """A proven REPLACE about a skill you have whose report file is gone: said, never dropped (audit P9-D-2)."""
    here = {s.tree_hash for s in items}
    return [f"an eval showed {called(d)} is better than {safe(d['current'])}, but its report {safe(str(d['report']))} "
            "no longer says so (it is gone, unreadable or was overwritten by a later run): run the eval again"
            for d in load_decisions()
            if d.get("lost") and not d.get("superseded") and d["decision"] == "REPLACE"
            and (d.get("current_hash") or "") in here | {""}]


def _serious(root: Path, found: list[security.Finding]) -> dict[str, security.Finding]:
    """By rule, file and content of the file: an excerpt is short, and the same in another line (audit S9-Z-3)."""
    files: dict[str, str] = {}
    for x in found:
        if x.file not in files:
            try:
                files[x.file] = frontmatter.sha256_bytes((root / x.file).read_bytes())[:16] if x.line else ""
            except OSError:
                files[x.file] = ""
    return {f"{x.rule}|{x.file}|{files[x.file]}|{x.excerpt}": x for x in found if x.severity in ("critical", "high")}


def forget_baselines(conn: sqlite3.Connection, items: list[Installed]) -> None:
    """What was measured on versions that are neither installed nor remembered goes too (audit S9-Z-4)."""
    have = {s.tree_hash[:16] for s in items}
    for (n,) in conn.execute("SELECT note FROM folder_sources").fetchall():
        have |= {str(t)[:16] for t in json.loads(n)["trees"]}
    for f in (db.home() / "baseline").glob("*.*.json"):
        if f.name.split(".")[0] not in have:
            f.unlink(missing_ok=True)


def note_findings(conn: sqlite3.Connection, items: list[Installed], found: dict[str, list[str]]) -> None:
    """What a complete look at a skill found, for the day when one of its files may not be read."""
    for s in items:
        r = _noted(conn, s)
        if r["trees"] and ((now := found.get(s.tree_hash, [])) != r.get("found", []) or r.get("told")):
            conn.execute("UPDATE folder_sources SET note=? WHERE path=?", (
                json.dumps({**{k: v for k, v in r.items() if k not in ("text", "told")}, "found": now}), str(s.path)))
    conn.commit()


def told_in_part(conn: sqlite3.Connection, items: list[Installed], found: dict[str, list[str]]) -> set[str]:
    """Keys of security events that hold nothing that was not told while a file could not be read (audit P9-Z-3)."""
    out = set()
    for s in items:
        r = _noted(conn, s)
        if r.get("told") and {*found.get(s.tree_hash, ["?"])} <= {*r["told"], *r.get("found", [])}:
            out.add(f"security:{s.tree_hash}")
    return out


def note_told(conn: sqlite3.Connection, told: dict[str, list[str]]) -> None:
    for p, keys in told.items():
        for (n,) in conn.execute("SELECT note FROM folder_sources WHERE path=?", (p,)).fetchall():
            r = json.loads(n)
            conn.execute("UPDATE folder_sources SET note=? WHERE path=?", (
                json.dumps({**r, "told": sorted({*r.get("told", []), *keys})}), p))
    conn.commit()


def partial_findings(conn: sqlite3.Connection, items: list[Installed], told: dict[str, list[str]]) -> list[Event]:
    """Skills with a file that may not be read: what is dangerous in the others is told, unless it was there at the
    last complete look (audits A9-X-3, S9-Y-1). `told` collects it by folder."""
    evs = []
    for s in items:
        was = _noted(conn, s).get("found", [])
        now = _serious(s.path, security.scan_dir(s.path))
        if new := {k: x for k, x in now.items() if k not in was and x.rule != "unscannable-file"}:
            where = "; ".join(f"{x.rule} at {x.file}:{x.line}" for x in list(new.values())[:3])
            rules = ", ".join(sorted({x.rule for x in new.values()})[:3])
            told[str(s.path)] = sorted(new)
            mark = hashlib.sha256("\n".join([str(s.path), *sorted(new)]).encode()).hexdigest()
            evs.append(Event("security_scan", f"security:{mark}",
                             f"{s.name}: local heuristic scan finding (not a published advisory) - {where}; other "
                             "files of it may not be read", str(s.path), mark,
                             f"{_n(s.name)}: local scan finding ({rules})"))
    return evs


def _listed() -> set[str]:
    """Your skills folders that were readable once: an empty one has no skills to remember."""
    try:
        return {str(x) for x in json.loads((db.home() / "listed.json").read_text(encoding="utf-8"))}
    except (OSError, ValueError, TypeError):
        return set()


def last_seen(conn: sqlite3.Connection, items: list[Installed], unread: list[Path],
              partly: list[Path]) -> tuple[list[Installed], list[Installed], bool]:
    """Skills this run may not read count as they were when last seen, not as uninstalled or changed (audits A9-X-1,
    A9-X-3). Returns all skills, the remembered ones, and whether one of your own skills folders
    was never seen before."""
    rows = {p: ((r := json.loads(n))["trees"], t, r.get("content")) for p, n, t in conn.execute(
        "SELECT path, note, text FROM folder_sources")}
    odd = {s.path for s in items if s.path in partly and str(s.path) in rows
           and rows[str(s.path)][0][-1:] != [s.tree_hash]}
    unread += sorted(odd)
    out, old, new = [s for s in items if s.path not in odd], [], False
    own = {str(r) for n, r in inventory.known_roots() if n in inventory.USER_ROOTS}
    listed = _listed()
    if now := {r for r in own if os.path.isdir(r) and not any(Path(r).is_relative_to(p) for p in unread)} - listed:
        db.write_atomic(db.home() / "listed.json", json.dumps(sorted(listed | now)))
    have = {s.path for s in out}
    for p in unread:
        under = [x for x in map(Path, rows) if x.is_relative_to(p)]
        new = new or not under and any(Path(r).is_relative_to(p) for r in own - listed)  # audit A9-Y-1
        for x in (x for x in under if x not in have):
            trees, text, content = rows[str(x)]
            doc = frontmatter.parse(text)
            root = next((n for n, r in inventory.known_roots() if x.is_relative_to(r)), "")
            old.append(Installed(doc.name or x.name, x, root, doc,
                                 content or frontmatter.sha256_bytes(text.encode()), trees[-1],
                                 frontmatter.sha256_bytes(frontmatter.normalise(text).encode())))
            have.add(x)
    return out + old, old, new


def _same_skill(d: dict[str, Any], x: dict[str, Any], role: str) -> bool:
    """Is the skill in that role of `x` the candidate of `d`, in whichever version? The address of a skill folder says
    it. The eval of a newer version often has another address (typed, pinned, found in a fork, none: audits Q9-X-1,
    P9-X-1); then the same local folder does, or the same repository, if the texts are alike: both can hold another
    skill (audits A9-V-3, A9-X-2)."""
    from .provenance import alike, canonical
    a, b = str(d.get("url") or ""), str((x.get("url") if role == "candidate" else x.get("current_url")) or "")
    web = a.startswith("https://") and b.startswith("https://")
    if web and not only_repo(a) and canonical(a) == canonical(b):
        return True
    web = web and (only_repo(a) or only_repo(b)) and canonical(a).split("/")[:5] == canonical(b).split("/")[:5]
    ta, tb = str(d.get("candidate_text") or ""), str(x.get(f"{role}_text") or "")
    here = d.get("candidate_folder") or (a if not a.startswith("https://") else "")
    there = x.get(f"{role}_folder") or (b if not b.startswith("https://") else "")
    if not (here and here == there):  # one repository can hold two that are much alike (audits Q9-Y-5, Q9-Y-6)
        return web and bool(ta and tb) and frontmatter.parse(ta).name == frontmatter.parse(tb).name and alike(ta, tb)
    return alike(ta, tb) if ta and tb else True  # unknown: the folder decides (audit S9-W-1)


def _newer_version(d: dict[str, Any], x: dict[str, Any]) -> str:
    """The hash of the skill that `x`, a later eval on the same tasks, compared with another version of d's candidate;
    '' if it did not (audits Q9-T-2, P9-W-1)."""
    if x is d or not _settled(x) > _settled(d) or not _verdict(x) \
            or not same_tasks(x.get("category"), d.get("category")):
        return ""
    for mine, other in (("current", "candidate"), ("candidate", "current")):
        if x.get(f"{other}_hash") and x[f"{other}_hash"] != d.get("candidate_hash") and _same_skill(d, x, other):
            return str(x.get(f"{mine}_hash") or "")
    return ""


def outdated_wins(conn: sqlite3.Connection, items: list[Installed]) -> list[str]:
    """A proven REPLACE about a skill you edited or updated since: said, never dropped (audit P9-O-1), until an eval
    of the version you have now, or a newer one of a version in between, answers it (audit A9-R-1)."""
    done = [d for d in load_decisions() if not d.get("lost") and d.get("current_hash") and d.get("candidate_hash")]
    if not any(d["decision"] == "REPLACE" for d in done):
        return []
    out: dict[str, None] = {}
    for s in items:
        mine = versions_here(conn, [s])
        for d in done:
            if d["decision"] != "REPLACE" or d["current_hash"] not in mine - {s.tree_hash} or any(
                    x["current_hash"] == d["current_hash"] and x["candidate_hash"] in mine
                    and (x["decision"] == "REPLACE" or x is d) for x in done):
                continue  # not edited but replaced, by this one or another winner (audits Q9-P-1, P9-R-2)
            pairs = [({x["current_hash"], x["candidate_hash"]} - {d["candidate_hash"]}, x) for x in done
                     if _verdict(x) and d["candidate_hash"] in (x["current_hash"], x["candidate_hash"])
                     and same_tasks(x.get("category"), d.get("category"))]
            # a newer version of that candidate was evaluated since
            pairs += [({h}, x) for x in done if (h := _newer_version(d, x))]
            if not any(h == {s.tree_hash} or (h <= mine and _settled(x) > _settled(d)) for h, x in pairs):
                out[f"an eval showed {called(d)} is better than the version of {safe(d['current'])} you had before you "
                    "edited or updated it: run the eval again to know whether it still is"] = None
    return list(out)


def other_evals(conn: sqlite3.Connection, s: Installed, decisions: list[dict[str, Any]]) -> list[str]:
    """What `evaluated` counts too and `check` has to show: evals without a winner of this skill as it was before you
    edited it, and those in which it was the candidate (audits Q9-P-3, Q9-T-3). The newest per other skill."""
    mine = versions_here(conn, [s])
    updated = conn.execute("SELECT 1 FROM candidates WHERE norm_hash=?", (s.norm_hash,)).fetchone()
    last: dict[str, tuple[bool, dict[str, Any], str]] = {}
    for d in sorted((d for d in decisions if not d.get("lost")), key=_settled):
        cur, cand = str(d.get("current_hash") or ""), str(d.get("candidate_hash") or "")
        if (cur in mine) == (cand in mine):
            continue
        here, other = (cur, cand) if cur in mine else (cand, cur)
        now = here == s.tree_hash
        if now or not (updated or last.get(other, (False,))[0]):
            last[other] = (now, d, "current" if cur in mine else "candidate")
    out = []
    for now, d, role in last.values():
        if role == "current" and (now or d["decision"] == "REPLACE"):
            continue  # said already
        said = d["decision"] if role == "current" else "yours won" if d["decision"] == "REPLACE" else \
            f"{d['decision']} (yours was the candidate)"
        out.append(f"evaluated against {d['candidate' if role == 'current' else 'current']}"
                   f"{'' if now else ' before you edited it'}: {said} [{d['report']}]")
    return out


def evaluated(conn: sqlite3.Connection, decisions: list[dict[str, Any]], category: str, url: str, content: str | None,
              items: list[Installed]) -> str:
    """'' or the decision of an eval of exactly this candidate version against a skill version you have now. ONE rule
    for discover, check and the digest (audits P9-D-3, P9-D-4). A topic in your own words has no tasks of its own: an
    eval of the pair counts whatever its tasks were (audit P9-K-3)."""
    def is_it(d: dict[str, Any], role: str) -> bool:  # git on Windows may have changed the line ends of the copy
        return bool(content) and content in (d.get(f"{role}_content"), d.get(f"{role}_content_lf"))

    about = [(d, is_it(d, "candidate") if d.get("candidate_content") or d.get("candidate_hash") else
              d.get("url") == url, is_it(d, "current"))
             for d in sorted(reversed(decisions), key=lambda d: (_verdict(d), _settled(d)), reverse=True)
             if not d.get("lost") and not failed(d)  # audit P9-Z-1
             and (category.startswith(gap.CUSTOM) or same_tasks(d.get("category"), category))]
    about = [x for x in about if x[1] or x[2]]
    if not about:
        return ""
    now = {s.tree_hash for s in items}
    # an edit of yours keeps the eval; a version of somebody else (an update) was never evaluated (audit A9-O-1)
    mine = now | versions_here(conn, [s for s in items if not conn.execute(
        "SELECT 1 FROM candidates WHERE norm_hash=?", (s.norm_hash,)).fetchone()])
    for theirs, ours in ((now, now), (mine, versions_here(conn, items))):  # what you have now counts first (A9-R-2)
        for d, candidate, current in about:
            if candidate and d.get("current_hash") in theirs:
                if d["decision"] == "REPLACE" and d["current_hash"] not in now:
                    return ""  # proven for the version you had: open again, see outdated_wins (audit P9-O-1)
                return str(d.get("decision"))
            # you have the other one of the two: the one it was compared with is no news (audit P9-K-1)
            if current and d.get("candidate_hash") in ours:
                # KEEP said that the other one is not worse: it stays a candidate (audit Q9-L-2)
                return {"REPLACE": "KEEP (what you have won)", "KEEP": ""}.get(str(d["decision"]), str(d["decision"]))
    return ""


def _versions(d: dict[str, Any]) -> dict[str, Any]:
    """Which skill versions a decision is about, from its report (and the run next to it)."""
    out: dict[str, Any] = {}
    rp = Path(str(d.get("report") or ""))
    try:
        cs = json.loads(rp.read_text(encoding="utf-8"))["contestants"]
        out["current_hash"] = cs[d["current"]].get("tree_hash")
        out["candidate_hash"] = (cs.get(d["candidate"]) or {}).get("tree_hash")
        meta = json.loads((rp.parent / "meta.json").read_text(encoding="utf-8"))
        out["started"] = str(meta.get("started") or "")
        from .report import static
        kept = static(rp.parent)
        for role in ("current", "candidate"):
            x = kept.get(d[role]) or {}
            c: dict[str, Any] = next((c for c in meta["contestants"] if c["label"] == d[role]), {})
            at = os.path.expanduser(os.path.expandvars(str(c.get("skill_dir") or "")))
            out[f"{role}_folder"] = at if os.path.isabs(at) else ""
            if role == "current":
                out["current_url"] = str(c.get("source_url") or "")
            if out[f"{role}_hash"] and x.get("tree_hash") == out[f"{role}_hash"]:  # it may have changed since
                out[f"{role}_text"] = (x.get("facts") or {}).get("text")  # see _same_skill
                out[f"{role}_content"], out[f"{role}_content_lf"] = x.get("content"), x.get("content_lf")
                continue
            folder = next((Path(os.path.expandvars(str(c["skill_dir"]))).expanduser() for c in meta["contestants"]
                           if c["label"] == d[role]), None)
            if folder and out[f"{role}_hash"] and frontmatter.tree_hash(folder) == out[f"{role}_hash"]:
                raw = (folder / "SKILL.md").read_bytes()
                out[f"{role}_content"] = frontmatter.sha256_bytes(raw)
                out[f"{role}_content_lf"] = frontmatter.sha256_bytes(raw.replace(b"\r\n", b"\n"))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, StopIteration):
        pass
    return {k: v for k, v in out.items() if v}


def _measured(d: dict[str, Any]) -> bool:
    """The tasks of the run are about the category it was filed under: an earlier version did not check that when
    the report was made (audit Q9-K-1)."""
    from .evals import suites
    try:
        ran = json.loads(Path(str(d.get("report") or "")).read_text(encoding="utf-8")).get("tasks")
        return not ran or ran[0] not in {t.id for t in suites.all_tasks()} or \
            same_tasks(d.get("category"), suites.category_of(ran))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return True  # see _holds


def _holds(d: dict[str, Any]) -> bool:
    """The report is there and still says this about these skill versions: a later run into the same folder
    overwrites it (audit Q9-E-1)."""
    try:
        rep = json.loads(Path(str(d.get("report") or "")).read_text(encoding="utf-8"))
        cs = rep["contestants"]
        if any(d.get(k) and (cs.get(d[lab]) or {}).get("tree_hash") != d[k]
               for lab, k in (("current", "current_hash"), ("candidate", "candidate_hash"))):
            return False
        said = [x.get("decision") for x in rep.get("decisions") or [] if x.get("candidate") == d["candidate"]]
        return not said or said == [d["decision"]]
    except PermissionError:  # a background job may not read a run on the Desktop: it is there (audit A9-V-1)
        return True
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return False


def _decisions_file() -> Path:
    return db.home() / "decisions.json"


class StateError(RuntimeError):
    """A SkillMatchup state file is unreadable (e.g. cut short by a crash): an actionable message, not a traceback."""


def load_decisions() -> list[dict[str, str]]:
    f = _decisions_file()
    if not f.exists():
        return []
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
        if not isinstance(data, list) or not all(isinstance(d, dict) for d in data):
            raise ValueError("not a list of decisions")
        data = [d for d in data if _measured(d)]
        for d in data:
            if not _holds(d):
                d["lost"] = True
            elif not d.get("current_hash"):  # recorded by an earlier version
                d.update(_versions(d))
            elif not d.get("started"):  # so did 1175a7a (audit Q9-G-2)
                d["started"] = _versions(d).get("started", "")
            elif not d.get("current_content_lf"):  # and 94632e5 (audit A9-L-3)
                d.update({k: v for k, v in _versions(d).items() if "_content" in k})
            if not d.get("lost") and "candidate_folder" not in d and (v := _versions(d)).get("started"):
                d.update({"candidate_folder": "", **{k: x for k, x in v.items() if k.endswith((
                    "_folder", "_text", "_url"))}})  # nor did f7694ac (audits P9-X-1, A9-Y-5)
        last: dict[tuple[str, ...], dict[str, Any]] = {}
        for d in data:  # one per pair, whichever version wrote them down (audit A9-M-1)
            was = last.get(_pair(d))
            if was:
                when = max(_settled(x) for x in (d, was) if _verdict(x) or not (_verdict(d) or _verdict(was)))
                d = d if _outranks(d, was) else was
                d.update({"settled": when} if when > str(d.get("started") or "") else {})
            last[_pair(d)] = d
        data = [d for d in data if last[_pair(d)] is d]
        for d in data:
            if d["decision"] == "REPLACE" and d.get("current_hash") in {_newer_version(d, x) for x in data} - {""}:
                d["superseded"] = True
        return data
    except ValueError as e:  # battery B4-6
        raise StateError(f"{f} is unreadable ({e}); rename it (e.g. to decisions.json.bad) and re-run "
                         f"`{_P()} eval report` for your runs to record the decisions again") from e


def _pair(d: dict[str, Any]) -> tuple[str, ...]:
    """What a decision is about: two skill VERSIONS, whichever was called the current one, and the tasks."""
    from .check import EVAL_SUITES
    exact = d.get("current_hash") and d.get("candidate_hash")
    return (EVAL_SUITES.get(d["category"], d["category"]), *(
        sorted((d["current_hash"], d["candidate_hash"])) if exact else (d["current"], d["candidate"])))


def _verdict(d: dict[str, Any]) -> bool:
    """False if the eval says nothing about the skills (claude failed, refused runs, too few of them, checks that could
    not run): it never overrules one that does (audit A9-Y-2)."""
    why = str(d.get("reason") or "")
    return d.get("decision") != "INCONCLUSIVE" or not any(x in why for x in (
        "re-run", "run more trials", "could not be evaluated"))


def failed(d: dict[str, Any]) -> bool:
    """No verdict, but another try can give one: the pair is still to be evaluated. Not where this computer cannot
    check the answers."""
    return not _verdict(d) and "could not be evaluated" not in str(d.get("reason") or "")


def _settled(d: dict[str, Any]) -> str:
    """When the last word was given: later than the eval itself if a lost newer one said the same (audit Q9-N-2)."""
    return max(str(d.get("settled") or ""), str(d.get("started") or ""))


def overruled(ev: dict[str, Any]) -> dict[str, Any] | None:
    """The newer eval of the same two versions and tasks that does not agree with this plan's evidence (Q9-N-1)."""
    d = {"started": "", **_versions({**ev, "current": ev["current_label"], "candidate": ev["label"]}), **ev,
         "current": ev["current_label"], "candidate": ev["label"], "current_hash": ev["current_tree_hash"],
         "candidate_hash": ev["tree_hash"]}
    at = os.path.abspath(str(ev["report"]))
    return next((was for was in load_decisions() if _pair(was) == _pair(d)
                 and any(was.get(k) != d.get(k) for k in ("decision", "current_hash"))
                 and (was.get("report") == at or not _outranks(d, was))), None)


def _outranks(d: dict[str, Any], was: dict[str, Any]) -> bool:
    """The newer eval counts. Two that say the same: the one whose report is still there (audits Q9-G-3, Q9-M-1)."""
    if _verdict(d) != _verdict(was):
        return _verdict(d)
    same = all(d.get(k) == was.get(k) for k in ("decision", "current_hash"))
    if same and bool(d.get("lost")) != bool(was.get("lost")):
        return bool(was.get("lost"))
    return str(d.get("started") or "") >= str(was.get("started") or "") and _settled(d) >= _settled(was)


def renew_decisions() -> None:
    """Keep what an earlier version did not write down, while the evaluated folder is still unchanged (A9-L-3)."""
    now = [{k: v for k, v in d.items() if k not in ("lost", "superseded")} for d in load_decisions()]
    if now and now != json.loads(_decisions_file().read_text(encoding="utf-8")):
        db.write_atomic(_decisions_file(), json.dumps(now, indent=1))


def record_decisions(decisions: list[dict[str, Any]], report_path: str) -> list[dict[str, Any]]:
    """Remember eval-report decisions for `check` and the digest: one per pair of skill VERSIONS and category,
    whichever of the two was called the current one (audit Q9-L-1); the newest EVAL wins, and the newer ones that were
    kept are returned. The labels you typed do not matter (audit P9-D-3), nor where you typed them (P9-D-2)."""
    key = _pair
    kept: list[dict[str, Any]] = []
    at = os.path.abspath(report_path)  # what this report said before is overwritten (audit Q9-E-1)
    cur = {key(d): d for d in load_decisions() if d.get("report") != at or d.get("settled")}
    all_new = [{**d, "report": at} for d in decisions]
    for new in all_new:
        new.update(_versions(new))
    for new in all_new:
        if new["decision"] == "REPLACE" and any(key(o) == key(new) and o["decision"] != "REPLACE" for o in all_new):
            continue  # the same version twice in one run, and it did not win both times (audit Q9-K-2)
        was = cur.get(key(new))
        same = was and all(was.get(k) == new.get(k) for k in ("decision", "current_hash"))
        # one whose report is gone still tells that the older run was not the last word, unless both agree
        if was and not (same and was["report"] == at) and not _outranks(new, was):
            # printing an old report again never overrules a newer eval (audit Q9-F-1)
            kept.append({**was, "unanswered": not _verdict(new)})
            continue
        if was and _settled(was) > _settled(new) and _verdict(was) >= _verdict(new):
            new["settled"] = _settled(was)
        cur.pop(key(new), None)  # the newest is last
        cur[key(new)] = new
    db.write_atomic(_decisions_file(), json.dumps([{k: v for k, v in d.items() if k not in ("lost", "superseded")}
                                                   for d in cur.values()],
                                                  indent=1))
    return kept


PROVENANCE_PURPOSE = "installed-skill-sources"  # renamed with the wider notice: an older yes was for less (S9-D-1)
PROVENANCE_NOTICE = ("reads the GitHub folders your INSTALLED skills come from again (new versions, archived "
                     "repositories). This sends their repository names and folder paths to api.github.com (with your "
                     "GitHub login if you use one) and downloads changed files from there or "
                     "raw.githubusercontent.com.")


REFRESH_MAX_AGE = 12 * 3600  # a daily job must not be answered by yesterday's cache (audit A9-B-2)
REFRESH_LIMIT = 6  # candidates per category in a scheduled digest: fits GitHub's 60 requests/hour
SIGNED_IN = 4  # times as many with a GitHub login (5,000 requests/hour)


def refresh_limit() -> int:
    return REFRESH_LIMIT * (SIGNED_IN if login.token() else 1)


def _refreshed() -> dict[str, float]:
    try:
        d = json.loads((db.home() / "refreshed.json").read_text(encoding="utf-8"))
        return {str(k): float(v) for k, v in d.items()}
    except (OSError, ValueError, TypeError, AttributeError):
        return {}


def watched(items: list[Installed]) -> list[str]:
    """The topics the digest is about, and the only ones it searches for: the ones you saved and, unless
    `watch.from_skills` is off (ACCEPTANCE P13.4), those of your installed skills."""
    return compared(items) if config.from_skills() else config.active_interests()


def compared(items: list[Installed]) -> list[str]:
    """The topics for which what is stored is compared with what you have. On this computer only."""
    active = config.active_interests()
    off = set(config.interests()) - set(active)  # muted and snoozed ones: also when you have a skill for them
    return [c for c in dict.fromkeys([*discovery.topics_of(items), *active]) if c not in off]


def refresh_upstream(conn: sqlite3.Connection, items: list[Installed], *, offline: bool,
                     skipped: list[str] | None = None) -> dict[str, bool]:
    with netguard.max_age(REFRESH_MAX_AGE):
        return _refresh_upstream(conn, items, offline=offline, skipped=skipped)


def confirm_folder(s: Installed) -> str:
    if unsafe(str(s.path)):  # never a command with such a path in it (audit S9-I-2)
        return f"its folder name {safe(str(s.path))} holds control characters: rename it first"
    return (f"name it with `{_P()} provenance --confirm {shlex.quote(str(s.path))} "
            "https://github.com/<owner>/<repo>/tree/<branch>/<folder>` (<folder> is . for a SKILL.md at the top)")


def upstream_gone(conn: sqlite3.Connection, url: str) -> bool:
    """Its folder was no longer in the repository when that was last read (audit A9-F-4)."""
    r = conn.execute("SELECT rubric_json FROM candidates WHERE source_url=?", (url,)).fetchone()
    return bool(r and json.loads(r[0] or "{}").get("gone"))


def upstream_flagged(conn: sqlite3.Connection, url: str) -> list[str]:
    """Files with a critical/high scan finding in the stored upstream version ([] = not blocked) (audit P9-E-3)."""
    r = conn.execute("SELECT blocked, rubric_json FROM candidates WHERE source_url=?", (url,)).fetchone()
    if not r or not r[0]:
        return []
    f = json.loads(r[1] or "{}").get("flagged")
    return [str(x) for x in f] if isinstance(f, list) and f else ["a file"]


def _topic_of(s: Installed) -> str:
    """A topic to file this skill's own source under."""
    if cats := discovery.topics_of([s]):
        return cats[0]
    try:
        return gap.category_id(re.sub(r"[^A-Za-z0-9]+", " ", s.name)[:80])
    except ValueError:
        return "coding"


def _reread_upstreams(conn: sqlite3.Connection, items: list[Installed], skipped: list[str]) -> bool:
    """Read the source of every installed skill again, wherever it ranks in a search (audit A9-C-1), the one read
    longest ago first. True when GitHub's quota ran out. Needs the separate consent for installed skills' sources."""
    if not netguard.has_consent(conn, f"github:{PROVENANCE_PURPOSE}"):
        return False  # said below, with the archive check
    from .provenance import canonical
    srcs = [(s, u) for s in items if (u := installed_source(conn, s))]
    mine = {canonical(u) for _, u in srcs}
    rows = [r for r in conn.execute("SELECT name, source_url, category, installs, fetched_at FROM candidates "
                                    "ORDER BY fetched_at").fetchall() if canonical(r[1]) in mine]
    # sources `discover` never listed (audit P9-D-1): the address says where the folder is
    known = {canonical(r[1]) for r in rows}
    like: dict[str, str] = {}
    for s, src in srcs:
        m = re.fullmatch(r"https://(?:www\.)?github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?(?:/(?:tree|blob)/[^/]+/(.+?))?/?",
                         src, re.ASCII)
        if not m or canonical(src) in known:
            continue
        known.add(canonical(src))
        path = "." if m[3] == "SKILL.md" else re.sub(r"/SKILL\.md$", "", urllib.parse.unquote(m[3] or ""))
        if not path:
            skipped.append(f"update check of {safe(s.name)} not done: its source {safe(src)} names a repository, not "
                           f"the skill's folder in it; {confirm_folder(s)}")
            continue
        like[src] = f"{s.doc.description}\n{s.doc.body}"
        rows.insert(0, (f"{m[1]}/{m[2]}/{path}", src, _topic_of(s), None, "never"))
    start = netguard.core_left()
    copies: dict[str, int] = {}  # read per repository: one with hundreds of them never fills a run (audit S9-K-3)
    for n, (name, src, cat, installs, at) in enumerate(rows):
        st = discovery.DiscoveryStats()
        left = netguard.core_left()
        if n and left is not None and start is not None and left < start / 2 and watched(items):
            skipped.append(f"update check of {len(rows) - n} installed skill(s) postponed to the next run: half of "
                           "GitHub's hourly quota is kept for your topics")
            return False
        got = discovery.reread(conn, name, cat, installs, st, only_skill_md=config.get("github.content") == "api",
                               like=like.get(src))
        if start is None and (now := netguard.core_left()) is not None:
            start = now + 3
        if got:  # the same folder name, elsewhere in the same repository
            discovery.note_move(src, got)
        if st.resume_at is None:
            repo = "/".join(name.lower().split("/")[:2])
            more = [c for c in discovery.unread_copies(conn, got or src) if canonical(c.url) not in known] \
                if copies.get(repo, 0) < COPIES_PER_RUN else []
            more = more[:COPIES_PER_RUN - copies.get(repo, 0)]  # the others in the next runs
            copies[repo] = copies.get(repo, 0) + len(more)
            known |= {canonical(c.url) for c in more}  # versions of it in other folders there (audit A9-I-1): read
            rows[n + 1:n + 1] = [(c.id, c.url, cat, None, at) for c in more]  # at once, never postponed (A9-J-4)
        if st.resume_at is not None:
            skipped.append(f"update check of {len(rows) - n} installed skill(s) postponed: GitHub's hourly quota is "
                           "used up")
            return True
        if not got:
            why = next(iter(st.not_fetched.values()), "it is no longer there")
            skipped.append(f"update check of {safe(name)} not done, " + (
                f"its data is from {str(at)[:10]}: " if at != "never" else "") + why)
    return False


def _refresh_upstream(conn: sqlite3.Connection, items: list[Installed], *, offline: bool,
                      skipped: list[str] | None = None) -> dict[str, bool]:
    """Re-check upstream state without prompting: only services the user already consented to (or the cache)
    are used. Refreshes discovery for the categories of installed skills and returns {repo_url: archived} for
    installed skills whose CURRENT provenance (confirmed for their current content) is a GitHub repo. Anything
    that could not be checked is described in `skipped` (so silence never hides 'could not check')."""
    from . import compare, guard, watchlist
    skipped = skipped if skipped is not None else []
    mine, looked = config.active_interests(), {}  # type: tuple[list[str], dict[str, set[str]]]
    archived: dict[str, bool] = {}
    seen = _refreshed()
    cats = watched(items)
    out_of_quota = False
    if not offline and netguard.has_consent(conn, "github"):
        for cat in sorted((c for c in mine if c in cats), key=lambda c: float(seen.get(c) or 0)):
            left = netguard.core_left()  # what the last run had no quota for goes first, one skill per topic (A10-A-4)
            if left is None or left > 30:
                try:
                    watchlist.confirm(conn, cat, items, load_decisions(), most=1)
                except Exception as e:  # noqa: BLE001 - as below
                    skipped.append(f"{_label(cat)}: a skill could not be read in full ({type(e).__name__})")
    if not offline:
        with netguard.under(f"github:{PROVENANCE_PURPOSE}"):
            out_of_quota = _reread_upstreams(conn, items, skipped)
        if cats and login.token():  # is it accepted? else the first topic is read with a limit nobody has (A11-2)
            with contextlib.suppress(netguard.NetError, netguard.ConsentRequired):
                netguard.get_json(conn, "https://api.github.com/rate_limit", ttl=0, ask=None)
    # longest unchecked first, so a small quota rotates; of the never checked ones, those you asked for
    for cat in sorted(cats, key=lambda c: (float(seen.get(c) or 0), c not in mine)):
        if out_of_quota:
            skipped.append(f"{_label(cat)} discovery postponed: GitHub's hourly quota is used up")
            continue
        try:
            st = discovery.DiscoveryStats()
            # read besides, not instead of, the others
            again = watchlist.known_best(cat) if cat in mine else set()
            cs = discovery.discover(conn, cat, offline=offline, ask=None, stats=st,
                                    limit=(REFRESH_LIMIT if offline else refresh_limit()) + len(again),
                                    rotate=not offline, first=again | (
                                        watchlist.new_hits(cat) if cat in mine else set()),
                                    skill_md_only=not offline and config.get("github.content") == "api")
            cs = discovery.score_all(cs, cat, dt.date.today(), conn=conn, keep_reference=True)
            discovery.store(conn, cat, cs)
            skipped += [f"{_label(cat)} discovery: {src} unavailable ({why})" for src, why in st.errors.items()]
            out_of_quota = st.resume_at is not None and not offline
            compare.record(conn, cat, items, cs)
            if cat in mine and not offline:
                watchlist.note_look(cat, st)
                looked[cat] = set(st.read)
            if not offline and st.resume_at is not None:  # never silent about what was not looked at (audit A9-D-1)
                skipped.append(f"{_label(cat)} discovery: only partly read, GitHub's hourly quota is used up")
            elif not offline and st.not_fetched:
                skipped.append(f"{_label(cat)} discovery: {len(st.not_fetched)} candidate(s) or repositories could not "
                               f"be read ({safe(next(iter(st.not_fetched.values())))})")
            if not offline and not out_of_quota:  # also after an outage: every topic gets its turn (audit A9-A-9)
                seen[cat] = time.time()
                if not st.errors and not st.not_fetched:
                    discovery.note_topic(cat, looked=time.time())
                db.write_atomic(db.home() / "refreshed.json", json.dumps(seen))
        except netguard.ConsentRequired:
            skipped.append(f"{_label(cat)} discovery skipped: no consent "
                           f"(run `{_P()} discover {shlex.quote(_label(cat))} --yes`)")
        except netguard.NetError as e:
            skipped.append(f"{_label(cat)} discovery skipped: {str(e)[:100]}")
        except Exception as e:  # noqa: BLE001 - one malformed answer never hides the local findings (audit S9-A-5)
            skipped.append(f"{_label(cat)} discovery failed: {type(e).__name__}")
    # only after every topic had its look: this can take many requests
    for cat, fresh in looked.items() if not out_of_quota else []:
        try:
            watchlist.confirm(conn, cat, items, load_decisions(), fresh=fresh)
        except Exception as e:  # noqa: BLE001 - as above
            skipped.append(f"{_label(cat)}: the best skill could not be read in full ({type(e).__name__})")
    if not offline and not out_of_quota:
        try:
            guard.look_up(conn, mine)
        except Exception as e:  # noqa: BLE001 - as above
            skipped.append(f"suspicious publishers could not be looked up ({type(e).__name__})")
    urls = {u for s in items if (u := installed_source(conn, s))}  # the same source rule as updates (A8-B-6)
    gh = sorted(u for u in urls if u.startswith("https://github.com/"))
    no_consent = 0
    for url in gh:
        parts = url.split("/")
        if len(parts) < 5:
            continue
        repo = f"{parts[3]}/{parts[4].removesuffix('.git')}"
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):  # GitHub's own charset (battery B2-2)
            skipped.append(f"upstream check of {safe(repo)} skipped: not a valid GitHub owner/repo")
            continue
        try:  # reveals which repos your INSTALLED skills come from: separate, explicit consent (T4)
            meta = netguard.get_json(conn, f"https://api.github.com/repos/{repo}", offline=offline, ask=None,
                                     purpose=PROVENANCE_PURPOSE)
        except netguard.ConsentRequired:
            no_consent += 1
            continue
        except netguard.NetError as e:
            skipped.append(f"upstream check of {repo} skipped: {str(e)[:100]}")  # repo is charset-checked
            continue
        if isinstance(meta, dict):
            archived[f"https://github.com/{repo}"] = bool(meta.get("archived"))
            if meta.get("private"):
                netguard.forget(f"https://api.github.com/repos/{repo}")
    if no_consent:
        skipped.append(f"upstream check (new versions, archived) skipped for {no_consent} installed skill(s): no "
                       f"consent (run `{_P()} digest --allow-upstream-check`)")
    return archived


def prune_state(conn: sqlite3.Connection, current: list[Event], *, keep_prefixes: tuple[str, ...] = (),
                also_live: set[str] | None = None, elsewhere: set[str] | None = None) -> None:
    """Forget events whose CONDITION no longer holds, so a resolved condition that comes back is reported again.
    `current` + `also_live` must describe every condition that still holds - not just what was displayed (a
    candidate that merely drops out of the top-5 display is still live and must not be re-announced later).
    Keys under `keep_prefixes` are kept (their source could not be checked this run)."""
    live = {e.key for e in current} | (also_live or set()) | (elsewhere or set())
    for (key,) in conn.execute("SELECT key FROM digest_state").fetchall():
        if key not in live and not key.startswith(keep_prefixes):
            conn.execute("DELETE FROM digest_state WHERE key=?", (key,))
    conn.commit()


def renew_keys(conn: sqlite3.Connection) -> None:
    """Candidates are remembered by what they say, spaces aside (audit A9-M-5); earlier versions put the topic in too
    (audit P9-K-5), or the address instead (A9-M-2). The fingerprint covers the key (A9-L-2)."""
    from .provenance import canonical
    text, at = {}, {}
    for url, ch, nh in conn.execute("SELECT source_url, content_hash, norm_hash FROM candidates").fetchall():
        text[ch], at[canonical(url)] = nh, (ch, nh)
    for key, fp in conn.execute("SELECT key, fingerprint FROM digest_state WHERE key LIKE 'candidate:%'").fetchall():
        same = None
        if m := re.fullmatch(r"candidate:(?:.+:)?([0-9a-f]{64})", key):
            same = text.get(m[1]) or m[1]
        elif m := re.fullmatch(r"candidate:(?:.+?:)?(https://.+)", key):
            ch, nh = at.get(canonical(m[1]), ("", ""))
            if fp == Event("new_candidate", key, "", "", ch or "").fingerprint:  # it did not change since
                same = nh
        if same and key != f"candidate:{same}":
            conn.execute("UPDATE OR REPLACE digest_state SET key=?, fingerprint=? WHERE key=?", (
                f"candidate:{same}", Event("new_candidate", f"candidate:{same}", "", "", same).fingerprint, key))
    conn.commit()


def seen_elsewhere(conn: sqlite3.Connection, live: set[str], items: list[Installed]) -> set[str]:
    """Keys that were reported in ANOTHER project folder: whether they still hold cannot be seen from this one, so
    they are neither forgotten nor announced again there (audit P9-F-3). Which folder is kept in views.json."""
    f, here = db.home() / "views.json", str(Path.cwd())
    try:
        views = {str(k): str(v) for k, v in json.loads(f.read_text(encoding="utf-8")).items()}
    except (OSError, ValueError, AttributeError):
        views = {}
    proj = [s for s in items if s.root in ("claude-project", "agents-project")]
    user = {s.tree_hash for s in items if s not in proj}
    marks = {str(s.path) for s in proj} | {s.tree_hash for s in proj} - user | {"claude-project|", "agents-project|"}
    theirs = {installed_source(conn, s) or "" for s in items if s not in proj}
    for u in {installed_source(conn, s) or "" for s in proj} - theirs:  # an archived repository (audit A9-H-4)
        if u.startswith("https://") and not any(t.split("/")[3:5] == u.split("/")[3:5] for t in theirs):
            marks.add("deprecation:" + "/".join(u.split("/")[:5]).removesuffix(".git"))
    for k in live:
        if not proj or not (any(m in k for m in marks) or k.startswith(("better:", "candidate:", "more:"))):
            views[k] = ""  # holds without any project (audit P9-G-4)
        elif views.get(k) != "":
            views[k] = here
    kept = {k for (k,) in conn.execute("SELECT key FROM digest_state")} | live
    views = {k: v for k, v in views.items() if k in kept and (not v or os.path.isdir(v))}
    db.write_atomic(f, json.dumps(views))
    return {k for k, v in views.items() if v not in ("", here)}


def _label(cat: str) -> str:
    from . import gap
    return cat.removeprefix(gap.CUSTOM)


def new_candidate_events(conn: sqlite3.Connection, limit: int | None = 5, own: set[str] | None = None, *,
                         also_lower: bool = False, topics: list[str] | None = None,
                         items: list[Installed] | None = None) -> list[Event]:
    """Unevaluated, unblocked candidates with no MISSING required capability: 'evaluate me' signal. They are
    NOT a replace recommendation (that needs an eval REPLACE decision). `own`: canonical upstream URLs of the
    installed skills - an installed skill's own source is an update, not a new candidate. A candidate that scores no
    higher than what you have is not news (audit P9-A-9); `also_lower` lists it too, and one that was evaluated or
    that you have (for pruning: a version announced once is never new again, audit P9-K-2). `topics`: only
    these are news - a one-time `discover` or a topic you removed is not watched (audit A9-B-10)."""
    from . import provenance
    from .check import can_decide, no_eval
    done, here = load_decisions(), items or []
    evs: list[Event] = []
    seen: set[str] = set()
    for c in discovery.usable(conn):
        same = c.norm_hash or c.content_hash or c.url  # the same text under another address is not news (audit A9-E-5)
        if same in seen or not also_lower and (
                c.higher is False or evaluated(conn, done, c.category, c.url, c.content_hash, here)):
            continue
        if topics is not None and c.category not in topics:
            continue
        if own and (provenance.canonical(c.url) in own or f"nh:{c.norm_hash}" in own):
            continue
        seen.add(same)  # one event per skill, even when it fits several of your topics
        lab = _label(c.category)
        nxt = (f"no installed skill matches {lab}: see `{_P()} check` before you add one"
               if c.new_topic else f"see `{_P()} check` for the eval commands" if can_decide(c.category) else
               f"{no_eval(c.category, lab)} - compare it yourself")
        what = f"changed {lab} candidate" if c.changed else f"new {lab} candidate"  # audit P9-L-4
        part = f"; only {c.files[0]} of its {c.files[1]} files were read so far" if c.files[0] < c.files[1] else ""
        evs.append(Event("new_candidate", f"candidate:{same}",
                         f"{what} {c.name} (static {c.static}/60{part}) - not yet evaluated; {nxt}"
                         + ("" if c.new_topic else " before any replace"),
                         c.url, same,  # content, not the float score
                         f"{what} {c.name} (static {c.static}/60), not yet evaluated", c.category))
    return evs[:limit] if limit is not None else evs  # limit is for display; pruning uses the full set


SHOWN_PER_TOPIC = 5
COPIES_PER_RUN = 5


def shown(events: list[Event]) -> list[Event]:
    """At most 5 new candidates per topic are spelled out; the rest are counted, never silently dropped (A9-A-2)."""
    out: list[Event] = []
    more: dict[str, int] = {}
    n: dict[str, int] = {}
    for e in events:
        if e.kind == "new_candidate" and e.topic:
            n[e.topic] = n.get(e.topic, 0) + 1
            if n[e.topic] > SHOWN_PER_TOPIC:
                more[e.topic] = more.get(e.topic, 0) + 1
                continue
        out.append(e)
    for t, k in more.items():
        txt = f"{k} more new or changed {_label(t)} candidate(s) with the same or a lower static score"
        out.append(Event("new_candidate", f"more:{t}", f"{txt} - see `{_P()} discover "
                         f"{shlex.quote(_label(t))} --offline --limit {discovery.known_hits(t)}`", "", "", txt))
    return out


def render(events: list[Event]) -> str:
    if not events:
        return ""
    from .invoke import safe
    lines = [f"SkillMatchup digest - {len(events)} change(s)"]
    for e in events:  # author-controlled names: control characters escaped, never drawn
        lines.append(f"- [{e.kind}] {safe(e.summary)}\n    {'link' if e.detail else 'evidence'}: {safe(e.evidence)}")
        lines += [f"    provenance: {safe(e.origin)}"] if e.origin else []
        lines += [f"    {safe(x)}" for x in e.detail]
    return "\n".join(lines)


def schedule_command(python: str | None = None, online: bool = False) -> str:
    """Absolute interpreter path (a scheduled job has no venv on PATH) and explicit --home/--out paths."""
    from . import watch
    return watch.cron_line(watch.Spec(online=online))


STATUS_MARK = "skillmatchup-digest-status v1"


def status_path() -> Path:
    """Inside SKILLMATCHUP_HOME only - never next to a user-chosen --out path, so no user file is ever touched."""
    return db.home() / "digest.status.txt"


def status_changed(note: str) -> bool:
    """True unless our status file already holds exactly this note (change-only, like the digest itself)."""
    p = status_path()
    if not p.is_file():
        return True
    lines = p.read_text(encoding="utf-8", errors="replace").split("\n", 2)
    return not (len(lines) == 3 and lines[0] == STATUS_MARK and lines[2].rstrip("\n") == note)


def write_status(note: str) -> Path:
    """Status of checks that could not run (overwritten each run; carries a marker line)."""
    p = status_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"{STATUS_MARK}\n{db.now()}\n{note}\n", encoding="utf-8")
    return p


def clear_status() -> None:
    """Remove our own status file once every check ran (only if it carries our marker)."""
    p = status_path()
    if p.is_file() and p.read_text(encoding="utf-8", errors="replace").startswith(STATUS_MARK):
        p.unlink()


def write_digest(text: str, out: Path | None) -> None:
    """Silence when nothing changed. With --out, APPEND a dated section (earlier unread alerts are kept)."""
    if not text:
        return  # silence: no file write, no output
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("a", encoding="utf-8") as fh:
            fh.write(f"=== {db.now()} ===\n{text}\n\n")
    else:
        print(text)


def _notify_cmd(title: str, text: str) -> list[str] | None:
    """A local desktop notification command (argument list, no shell), or None where none is available."""
    import shutil
    if sys.platform == "darwin" and shutil.which("osascript"):
        def esc(x: str) -> str:
            return x.replace("\\", "\\\\").replace('"', '\\"')
        return ["osascript", "-e", f'display notification "{esc(text)}" with title "{esc(title)}"']
    if sys.platform.startswith("linux") and shutil.which("notify-send"):
        return ["notify-send", title, text]
    return None


def in_quiet_hours(window: str, now: dt.time) -> bool:
    """`22:00-08:00` style local window (may cross midnight); start included, end excluded."""
    if not window:
        return False
    a, b = (dt.time(int(x[:2]), int(x[3:])) for x in window.split("-"))
    return a <= now < b if a < b else now >= a or now < b


def _top(events: list[Event]) -> Event:
    order = ("security_scan", "better_candidate", "update_available", "deprecation", "remove_old", "publisher_warning",
             "new_candidate", "blocked_skill")
    return min(events, key=lambda e: order.index(e.kind) if e.kind in order else len(order))


def notification(events: list[Event], report: Path | None = None, owed: int = 0) -> tuple[str, str]:
    """(title, text): how many changes, the most important one, and where to read more. `owed`: changes of an earlier
    run that died before it could tell you (audit A9-B-7)."""
    top = _top(events)
    n = len(events) + owed
    link = top.evidence if top.evidence.startswith("https://") and n == 1 else str(report or top.evidence)
    other = [t for t in dict.fromkeys(t for e in events if e.detail for t in e.topics or (_label(e.topic),))
             if t and t not in (*top.topics, _label(top.topic))]  # each other topic once (audit P10-F-3)
    short = _CTRL.sub(" ", top.short or top.summary)  # skill names are author-controlled: no control chars / NUL
    where = safe(_CTRL.sub(" ", link))[:200]
    return f"SkillMatchup: {n} change{'s' if n > 1 else ''}", (
        f"{safe(short)[:110]}" + (f"; also a finding for {safe(', '.join(other))[:60]}" if other else "")
        + f" - see {where}")


def notify(events: list[Event], report: Path | None = None) -> bool:
    """One local notification for a NON-EMPTY change set; nothing at all otherwise. Never uses the network."""
    return notify_result(events, report) == "sent"


def notify_result(events: list[Event], report: Path | None = None, owed: int = 0) -> str:
    """'none' (no change) | 'sent' | 'off' | 'quiet hours' | 'not available' | 'failed'."""
    return show(*notification(events, report, owed)) if events else "none"


def show(title: str, text: str) -> str:
    if not config.get("notify.enabled"):
        return "off"
    if in_quiet_hours(config.get("notify.quiet_hours"), dt.datetime.now().time()):
        return "quiet hours"
    import subprocess
    cmd = _notify_cmd(title, text)
    if cmd is None:
        return "not available"
    try:
        cp = subprocess.run(cmd, check=False, capture_output=True, timeout=30)  # noqa: S603 - fixed argv, no shell
    except (OSError, ValueError, subprocess.SubprocessError):
        return "failed"  # a failed notification never stops the digest from recording what it wrote
    return "sent" if cp.returncode == 0 else "failed"


def outbound(events: list[Event]) -> list[dict[str, str]]:
    """What email/webhook may carry: kind, a sentence built from names and counts, an https link. Never the report's
    own text: that holds local paths and quoted lines of your skills (audits S9-A-1, P9-A-4)."""
    return [{"kind": e.kind, "summary": safe(_CTRL.sub(" ", e.short))[:200] or e.kind.replace("_", " "),
             "link": safe(e.evidence) if e.evidence.startswith("https://") else ""} for e in events]


def send_out(events: list[Event]) -> list[str]:
    """Optional email / webhook (both OFF by default): the digest summary only. Returns what happened."""
    if not events:
        return []
    out = []
    items = outbound(events)
    title = notification(events)[0]
    for ch in ("webhook", "email"):
        if not config.get(f"{ch}.enabled"):
            continue
        if need := config.missing(ch):
            out.append(f"{ch} not sent: {', '.join(need)} not set")
            continue
        try:
            if ch == "webhook":
                netguard.post_webhook(config.get("webhook.url"), {"source": "skillmatchup", "changes": len(items),
                                                                  "text": title, "items": items})
            else:
                pw = _password(config.get("email.password_file")) if config.get("email.user") else ""
                netguard.send_email(config.get("email.host"), config.get("email.port"),
                                    config.get("email.from") or config.get("email.to"), config.get("email.to"), title,
                                    "\n".join(f"- [{i['kind']}] {i['summary']}\n  {i['link']}".rstrip() for i in items),
                                    config.get("email.user"), pw)
            out.append(f"{ch} sent")
        except (netguard.NetError, config.ConfigError) as e:
            out.append(f"{ch} failed: {e}")
    return out


def _password(file: str) -> str:
    p = Path(os.path.expanduser(file))
    try:
        if not sys.platform.startswith("win") and p.stat().st_mode & 0o077:
            raise netguard.NetError(f"{p} can be read by others; run chmod 600 on it")
        return p.read_text(encoding="utf-8").strip()
    except OSError as e:
        raise netguard.NetError(f"cannot read email.password_file: {e.strerror}") from e


_CTRL = re.compile(r"[\x00-\x1f\x7f]")


LAUNCHD_LABEL = "com.skillmatchup.digest"


def scheduled_args(online: bool = False) -> list[str]:
    """The scheduled job: local-first (cache only) unless --online; change-only output; one notification."""
    home = db.home()
    return ["-P", "-m", "skillmatchup.cli", "--home", str(home), "digest", *([] if online else ["--offline"]),
            "--notify", "--out", str(home / "digest.txt")]


def launchd_plist(python: str | None = None, online: bool = False) -> str:
    """The default (weekly, Monday 09:00) agent; see skillmatchup.watch for the other schedules."""
    from . import watch
    return watch.plist(watch.Spec(online=online), python)
