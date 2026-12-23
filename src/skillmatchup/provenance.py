"""Provenance for installed skills, including copied skills with no source metadata.

Order: lock file -> frontmatter metadata.source -> exact hash -> fuzzy similarity
(proposal) -> one-time user confirmation, stored in SQLite and reused while the
file's content hash is unchanged.
"""

from __future__ import annotations

import functools
import os
import re
import sqlite3
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import db, frontmatter

FUZZY_THRESHOLD = 0.6
SHINGLE = 4


@dataclass
class Known:
    """A known public skill (e.g. a discovered candidate) to match against."""
    source_url: str
    text: str

    @property
    def content_hash(self) -> str:
        return frontmatter.sha256_bytes(self.text.replace("\r\n", "\n").encode())

    @property
    def norm_hash(self) -> str:
        return frontmatter.sha256_bytes(frontmatter.normalise(self.text).encode())


@dataclass
class Match:
    source_url: str
    method: str
    similarity: float
    confirmed: bool


def shingles(text: str, k: int = SHINGLE) -> set[tuple[str, ...]]:
    words = re.findall(r"[a-z0-9_]+", frontmatter.normalise(text))
    return {tuple(words[i:i + k]) for i in range(max(0, len(words) - k + 1))}


@functools.lru_cache(maxsize=4096)
def alike(a: str, b: str) -> bool:
    """Two versions of one skill, not two skills."""
    return a == b or similarity(a, b) >= 0.3


def similarity(a: str, b: str) -> float:
    """Jaccard similarity over word 4-shingles: robust to small edits, reordering of sections."""
    sa, sb = shingles(a), shingles(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def identify(text: str, name: str, meta: dict[str, str], known: list[Known],
             locks: dict[str, dict[str, Any]] | None = None, lock_url: Callable[[dict[str, Any]], str] | None = None,
             ) -> list[Match]:
    """Return matches, best first. Lock/metadata/exact are auto-confirmed; fuzzy needs the user once."""
    locks = locks or {}
    if name in locks and lock_url is not None:
        return [Match(lock_url(locks[name]), "lock", 1.0, True)]
    src = meta.get("metadata.source") or meta.get("source")
    if src:
        return [Match(src, "metadata", 1.0, True)]
    ch = frontmatter.sha256_bytes(text.replace("\r\n", "\n").encode())
    nh = frontmatter.sha256_bytes(frontmatter.normalise(text).encode())
    exact = [Match(k.source_url, "exact", 1.0, True) for k in known if k.content_hash == ch or k.norm_hash == nh]
    if exact:
        return exact
    fuzzy = [Match(k.source_url, "fuzzy", round(similarity(text, k.text), 4), False) for k in known]
    return sorted([m for m in fuzzy if m.similarity >= FUZZY_THRESHOLD], key=lambda m: -m.similarity)


def canonical(url: str) -> str:
    """Compare GitHub skill URLs without their ref: .../tree/HEAD/x == .../tree/main/x."""
    # lower-case FIRST, and strip the ref only right after owner/repo: idempotent (B3-16)
    u = url.strip().lower()
    u = re.sub(r"^(https?://(?:www\.)?github\.com/[^/]+/[^/]+?)(?:\.git)?/(?:tree|blob)/[^/]+(/|$)", r"\1/",
               u).rstrip("/")
    u = urllib.parse.unquote(u).lower()  # as copied from a browser (audits P9-K-6, A9-L-5); a %2F in a ref is gone now
    if not re.match(r"https?://(?:www\.)?github\.com/", u):
        return u
    u = re.sub(r"^([^/]+//[^/]+/[^/]+/[^/]+)/skill\.md$", r"\1/.", u)  # at the top of the repository
    return re.sub(r"^([^/]+//[^/]+/[^/]+/[^/]+?)\.git$", r"\1", re.sub(r"(?<=/)skill\.md$", "", u).rstrip("/"))


def current_upstream_method(conn: sqlite3.Connection, path: str, content_hash: str, *,
                            no_lock: bool = False) -> tuple[str, str] | None:
    """(source_url, method) of the row current_upstream would return; `no_lock`: leaving out saved lock entries."""
    r = conn.execute(
        """SELECT p.source_url, p.method FROM provenance p JOIN skills k ON k.id=p.skill_id
           WHERE k.path=? AND p.confirmed=1 AND p.content_hash_at_confirm=? AND (? OR p.method<>'lock')
           ORDER BY CASE p.method WHEN 'user' THEN 0 WHEN 'lock' THEN 1 WHEN 'metadata' THEN 2 WHEN 'exact' THEN 3
                    ELSE 4 END, p.confirmed_at DESC LIMIT 1""", (path, content_hash, not no_lock)).fetchone()
    return (str(r[0]), str(r[1])) if r else None


def current_upstream(conn: sqlite3.Connection, path: str, content_hash: str) -> str | None:
    """The upstream the skill resolves to NOW: a confirmed row recorded for exactly this content (so declined,
    superseded lock/metadata and stale rows never count). Your own choice first."""
    r = conn.execute(
        """SELECT p.source_url FROM provenance p JOIN skills k ON k.id=p.skill_id
           WHERE k.path=? AND p.confirmed=1 AND p.content_hash_at_confirm=?
           ORDER BY CASE p.method WHEN 'user' THEN 0 WHEN 'lock' THEN 1 WHEN 'metadata' THEN 2 WHEN 'exact' THEN 3
                    ELSE 4 END, p.confirmed_at DESC LIMIT 1""", (path, content_hash)).fetchone()
    return str(r[0]) if r else None


def stored(conn: sqlite3.Connection, skill_id: int, content_hash: str, *, exact_ok: bool = True) -> Match | None:
    """The stored confirmation for this content: the user's own choice first (audit A8-F-1), then exact / fuzzy.
    exact_ok=False leaves out auto-accepted exact rows (content that is ambiguous)."""
    r = conn.execute(
        """SELECT source_url, method, similarity, confirmed FROM provenance
           WHERE skill_id=? AND confirmed=1 AND content_hash_at_confirm=? AND method IN ('exact','fuzzy','user')
             AND (? OR method<>'exact')
           ORDER BY CASE method WHEN 'user' THEN 0 ELSE 1 END, similarity DESC, confirmed_at DESC LIMIT 1""",
        (skill_id, content_hash, int(exact_ok))).fetchone()
    return Match(r[0], r[1], r[2], bool(r[3])) if r else None


DECLINED = -1  # `confirmed` value for a proposal the user explicitly rejected for this exact content


def declined(conn: sqlite3.Connection, skill_id: int, url: str, content_hash: str) -> bool:
    return conn.execute("""SELECT 1 FROM provenance WHERE skill_id=? AND source_url=? AND confirmed=?
                           AND content_hash_at_confirm=?""", (skill_id, url, DECLINED, content_hash)).fetchone() \
        is not None


def save(conn: sqlite3.Connection, skill_id: int, m: Match, content_hash: str, *, decline: bool = False) -> None:
    conn.execute(
        """INSERT INTO provenance(skill_id, source_url, method, similarity, confirmed, confirmed_at,
                                  content_hash_at_confirm)
           VALUES (?,?,?,?,?,?,?)
           ON CONFLICT(skill_id, source_url) DO UPDATE SET method=excluded.method, similarity=excluded.similarity,
             confirmed=excluded.confirmed, confirmed_at=excluded.confirmed_at,
             content_hash_at_confirm=excluded.content_hash_at_confirm
           -- for the SAME content, an automatic row never overwrites a confirmation: your 'user' choice survives
           -- every later run, and an unconfirmed proposal never downgrades a confirmed row (audit A8-F-1). An
           -- explicit answer (user / decline) always applies.
           WHERE excluded.confirmed = -1 OR excluded.method = 'user'
              OR provenance.content_hash_at_confirm IS NOT excluded.content_hash_at_confirm
              OR provenance.confirmed <> 1
              OR (provenance.method <> 'user' AND excluded.confirmed <> 0)""",
        (skill_id, m.source_url, m.method, m.similarity, DECLINED if decline else int(m.confirmed),
         db.now() if (m.confirmed or decline) else None, content_hash),
    )
    if m.method == "user" and m.confirmed and not decline:  # your latest choice replaces earlier ones, whatever
        conn.execute(  # the clock says (battery B4-10): they become unconfirmed proposals, not declines
            "UPDATE provenance SET confirmed=0 WHERE skill_id=? AND method='user' AND confirmed=1 AND source_url<>?",
            (skill_id, m.source_url))
    conn.commit()


def clear_stale_strong(conn: sqlite3.Connection, skill_id: int, keep_url: str | None) -> None:
    """lock/metadata rows are re-derived on every run: drop every one this run did not re-derive, and COMMIT at once
    (an uncommitted DELETE is rolled back when the process ends, so a removed lock entry would keep winning)."""
    if keep_url is None:
        conn.execute("DELETE FROM provenance WHERE skill_id=? AND method IN ('lock','metadata')", (skill_id,))
    else:
        conn.execute("DELETE FROM provenance WHERE skill_id=? AND method IN ('lock','metadata') AND source_url<>?",
                     (skill_id, keep_url))
    conn.commit()


AMBIGUOUS = "ambiguous:"  # + normalised-content hash: the source_url of a marker row (never confirmed)


def mark_ambiguous(conn: sqlite3.Connection, skill_id: int, norm_hash: str, content_hash: str) -> None:
    """Remember that this CONTENT (normalised hash, so any copy, moved folder or whitespace-only edit of it) was
    identical to more than one upstream (audits A8-L3-1, S8-L3-1, S8-F-1, A8-F-2): from then on no exact match is
    auto-accepted for it - a later change of one of them must not elect the other. Only the user's choice
    (`provenance --confirm`, method 'user') gives it a source. One marker per content; stored unconfirmed with
    method 'exact' (the table's CHECK allows no new method; no migration), so no source lookup returns it."""
    if not was_ambiguous(conn, norm_hash):
        save(conn, skill_id, Match(AMBIGUOUS + norm_hash, "exact", 0.0, False), content_hash)


def was_ambiguous(conn: sqlite3.Connection, norm_hash: str) -> bool:
    return conn.execute("SELECT 1 FROM provenance WHERE source_url=? LIMIT 1",
                        (AMBIGUOUS + norm_hash,)).fetchone() is not None


def exact_ambiguous(conn: sqlite3.Connection, skill_id: int, content_hash: str, norm_hash: str,
                    urls: list[str]) -> bool:
    """True when this content is (or once was) identical to more than one non-declined upstream; records it."""
    live = {canonical(u) for u in urls if not declined(conn, skill_id, u, content_hash)}
    if len(live) > 1:
        mark_ambiguous(conn, skill_id, norm_hash, content_hash)
    return was_ambiguous(conn, norm_hash)


def resolve(conn: sqlite3.Connection, skill_id: int, content_hash: str, matches: list[Match],
            confirm: Callable[[Match], bool | None] | None, *, norm_hash: str | None = None) -> Match | None:
    """Your own `--confirm` for this content wins. lock/metadata are re-derived on every run. Otherwise reuse a
    stored confirmation (only
    while the content hash is unchanged), auto-accept exact, and ask ONCE for fuzzy. `confirm` returns True/False
    for an explicit answer and None when nobody could be asked (non-interactive): only an explicit False is
    remembered as a decline."""
    strong = [m for m in matches if m.method in ("lock", "metadata")]
    said = stored(conn, skill_id, content_hash, exact_ok=False)
    if said and said.method == "user":  # you said so about exactly this content (audit P9-L-3)
        clear_stale_strong(conn, skill_id, None)
        return said
    if strong:  # superseded lock/metadata sources are removed, never consulted again
        clear_stale_strong(conn, skill_id, strong[0].source_url)
        save(conn, skill_id, strong[0], content_hash)
        return strong[0]
    # no lock/metadata source this run: any stored one is superseded (they are re-derived on every run), even if the
    # skill's content did not change - otherwise a removed lock entry would keep winning current_upstream()
    clear_stale_strong(conn, skill_id, None)
    # identical to several upstreams (now or ever): no exact match is auto-accepted and none is asked about ONE BY
    # ONE (a truthful "yes, it is a copy" would elect whichever is listed first, audit P8-F-1); the caller lists
    # them all with their `provenance --confirm` commands. Nothing is saved for them (A8-F-1).
    ambiguous = norm_hash is not None and exact_ambiguous(
        conn, skill_id, content_hash, norm_hash, [m.source_url for m in matches if m.method == "exact"])
    if ambiguous:
        matches = [m for m in matches if m.method != "exact"]
    prior = stored(conn, skill_id, content_hash, exact_ok=not ambiguous)
    if prior:
        return prior
    for m in matches:
        if m.confirmed:
            save(conn, skill_id, m, content_hash)
            return m
        if declined(conn, skill_id, m.source_url, content_hash):
            continue
        answer = confirm(m) if confirm is not None else None
        if answer is True:
            m = Match(m.source_url, "user", m.similarity, True)
            save(conn, skill_id, m, content_hash)
            return m
        if answer is False:
            save(conn, skill_id, m, content_hash, decline=True)
            continue
        save(conn, skill_id, m, content_hash)  # remember the unconfirmed proposal (not asked)
    return None


def https_source(conn: sqlite3.Connection, skill_dir: Path) -> str | None:
    """The https:// upstream of a skill FOLDER (e.g. an eval candidate), for `trust add --source`; never a local
    path. In order: your trust pin for this exact tree (if https), else exactly one fetched candidate with the
    same normalised SKILL.md (one canonical repo; ambiguous forks give None); never its own claim."""
    md = skill_dir / "SKILL.md"
    if not os.path.isfile(md):
        return None
    from . import trust
    pin = trust.lookup(conn, skill_dir)
    if pin and pin.source_url.startswith("https://"):
        return pin.source_url
    text = md.read_text(encoding="utf-8", errors="replace")
    nh = frontmatter.sha256_bytes(frontmatter.normalise(text).encode())
    urls = sorted({u for (u,) in conn.execute("SELECT source_url FROM candidates WHERE norm_hash=?", (nh,))
                   if str(u).startswith("https://")})
    if urls and len({canonical(u) for u in urls}) == 1:
        return str(urls[0])
    # never the folder's OWN metadata.source: a copycat can claim any popular repo there, and that claim would then
    # be pinned, printed and matched to the repo's facts (battery B2-1). Unknown -> the caller's placeholder.
    return None
