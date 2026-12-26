"""Deny-by-default trust (ACCEPTANCE P6.2/P6.3).

A skill is trusted ONLY when the user explicitly pinned its exact content with `skillmatchup trust add`: the pin is
the tree hash over every file, so any byte change voids it. Nothing else creates trust: not a clean static scan
(the scanner is advisory), not stars, not an eval result, not provenance.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from . import db, frontmatter
from .invoke import prog as _P
from .invoke import safe, unsafe, unsafe_names

_COMMIT = re.compile(r"[0-9a-f]{40}")


class TrustError(RuntimeError):
    pass


@dataclass(frozen=True)
class Pin:
    tree_hash: str
    source_url: str
    commit_sha: str | None
    skill_name: str
    added_at: str


def _incomplete_file() -> Path:
    return db.home() / "incomplete.json"


def _incomplete() -> dict[str, dict[str, list[str]]]:
    """{tree hash: {where it was downloaded from: files that copy lacks}}; [] = that copy is complete."""
    try:
        d = json.loads(_incomplete_file().read_text(encoding="utf-8"))
        return {str(k): {str(o): [str(x) for x in m] for o, m in (v.items() if isinstance(v, dict) else [("", v)])}
                for k, v in d.items()}
    except (OSError, ValueError, TypeError, AttributeError, RecursionError):
        return {}


def _content(d: Path) -> str:
    """Like the tree hash, but blind to the files Finder and Explorer add by themselves (audit S9-B-5)."""
    h = hashlib.sha256()
    for p in sorted(x for x in d.rglob("*") if x.is_file() and x.name not in (".DS_Store", "Thumbs.db", "desktop.ini")):
        try:
            h.update(p.relative_to(d).as_posix().encode() + b"\0" + hashlib.sha256(p.read_bytes()).digest())
        except OSError:
            h.update(b"unreadable")
    return h.hexdigest()


def note_incomplete(skill_dir: Path, missing: list[str], origin: str) -> None:
    """Remember, by content AND origin, which files a downloaded copy lacks (none = complete). Two repositories can
    hold the same text files while only one of them has an image on top (audits A9-B-8, P9-B-5)."""
    d, th = _incomplete(), _content(skill_dir)
    if d.get(th, {}).get(origin) != missing[:200]:
        d.setdefault(th, {})[origin] = missing[:200]
        db.write_atomic(_incomplete_file(), json.dumps(d))


def _where(url: str) -> str:
    """owner/repo[/path] of a GitHub address, however it is written (audit S9-C-4)."""
    u = re.sub(r"[?#].*$", "", url.strip().lower())
    u = re.sub(r"/{2,}", "/", re.sub(r"^https?://(www\.)?", "", u))
    u = re.sub(r"^raw\.githubusercontent\.com/([^/]+/[^/]+)/[^/]+", r"github.com/\1", u)
    u = re.sub(r"^(github\.com/[^/]+/[^/]+?)(\.git)?(/(tree|blob)/[^/]+)?(/|$)", r"\1/", u)
    return re.sub(r"/skill\.md$", "", u.rstrip("/"))


def incomplete(skill_dir: Path, source: str = "") -> str:
    """'' or why this downloaded copy must not be evaluated, pinned or installed: files are missing (P9-A-1). Known by
    content, so a copy of the folder made elsewhere is recognised too - unless this very content is known to be the
    complete skill of another repository and `source` does not name the incomplete one."""
    known = _incomplete().get(_content(skill_dir)) or {}
    named = [m for o, m in known.items() if source and o and f"{_where(o)}/".startswith(f"{_where(source)}/")]
    miss = max(named, key=len) if named and all(named) else [] if any(not m for m in (named or (
        [] if source else known.values()))) else next((m for m in known.values() if m), [])
    side = skill_dir.parent / f"{skill_dir.name}.skipped.txt"
    ours = os.path.realpath(skill_dir.parent) == os.path.realpath(db.home() / "candidates")
    if ours and side.is_file():  # SkillMatchup's own download: its own record counts
        miss = [x for x in side.read_text(encoding="utf-8", errors="replace").splitlines() if x]
    if not miss:
        return ""
    later = any(x.endswith("(not read yet)") for x in miss)
    return (f"{safe(skill_dir.name)} is not a complete copy: {len(miss)} file(s) of the skill were not downloaded ("
            + ", ".join(safe(x) for x in miss[:5]) + (", ..." if len(miss) > 5 else "") + "). "
            + ("Run `discover` for it again without --skill-md-only (after GitHub's hourly limit resets), or get"
               if later else "SkillMatchup downloads text files only: get")
            + " the whole folder from its source yourself (e.g. `git clone`), review it, and use that folder")


def add(conn: sqlite3.Connection, skill_dir: Path, source_url: str, commit_sha: str | None = None, *,
        expected_tree: str | None = None) -> Pin:
    """expected_tree: the tree hash of the content the user was shown; a change since then refuses (B2-5)."""
    if not (skill_dir / "SKILL.md").is_file():
        raise TrustError(f"not a skill directory (no SKILL.md): {skill_dir}")
    if not re.match(r"(https://|installed:|local:)", source_url):
        raise TrustError("--source must be an https:// URL (or installed:/local: for a skill you wrote)")
    if commit_sha is not None and not _COMMIT.fullmatch(commit_sha):
        raise TrustError("--commit must be a full 40-hex git commit SHA")
    if why := incomplete(skill_dir, source_url):
        raise TrustError(f"nothing pinned: {why}")
    if any(p.is_symlink() for p in skill_dir.rglob("*")):
        raise TrustError("refusing to pin a skill that contains symlinks (its content is not self-contained)")
    if bad := unsafe_names(skill_dir):
        raise TrustError("refusing to pin: names with control/invisible, blank-padded or non-ASCII characters "
                         "could hide files from your "
                         f"review - rename them first: {', '.join(bad[:5])}")
    th = frontmatter.tree_hash(skill_dir)
    if expected_tree is not None and th != expected_tree:
        raise TrustError("the skill's files CHANGED while you were reviewing them - nothing pinned; review again")
    pin = Pin(th, source_url, commit_sha, skill_dir.name, db.now())
    conn.execute("INSERT OR REPLACE INTO trusted(tree_hash, source_url, commit_sha, skill_name, added_at) "
                 "VALUES (?,?,?,?,?)", (pin.tree_hash, pin.source_url, pin.commit_sha, pin.skill_name, pin.added_at))
    conn.commit()
    return pin


def lookup(conn: sqlite3.Connection, skill_dir: Path) -> Pin | None:
    """The pin for this directory's CURRENT content, or None (untrusted)."""
    if not os.path.isfile(skill_dir / "SKILL.md") or any(p.is_symlink() for p in skill_dir.rglob("*")):
        return None
    th = frontmatter.tree_hash(skill_dir)
    r = conn.execute("SELECT tree_hash, source_url, commit_sha, skill_name, added_at FROM trusted WHERE tree_hash=?",
                     (th,)).fetchone()
    return Pin(*r) if r else None


def pins(conn: sqlite3.Connection) -> list[Pin]:
    return [Pin(*r) for r in conn.execute(
        "SELECT tree_hash, source_url, commit_sha, skill_name, added_at FROM trusted ORDER BY added_at").fetchall()]


def voided_pins(conn: sqlite3.Connection, skill_dir: Path) -> list[Pin]:
    """Pins recorded for a skill of this folder name whose content is NOT the folder's current content: the
    files changed after they were pinned (product loop-6 P2-4)."""
    try:
        th = frontmatter.tree_hash(skill_dir) if os.path.isfile(skill_dir / "SKILL.md") else None
    except OSError:
        th = None
    return [p for p in pins(conn) if p.skill_name == skill_dir.name and p.tree_hash != th]


def untrusted_message(skill_dir: Path, purpose: str, conn: sqlite3.Connection | None = None,
                      source: str | None = None) -> str:
    """`source`: the https source the caller already knows (a plan's candidate URL), printed instead of a
    placeholder (audit P8-L2-2)."""
    src_arg = shlex.quote(source) if source and source.startswith("https://") and not unsafe(source) \
        else "<https URL>"  # a URL with control/bidi characters is never echoed into a command (S8-L3-2)
    old = voided_pins(conn, skill_dir) if conn is not None else []
    changed = (f" Its files CHANGED after you pinned it (pinned content {old[-1].tree_hash[:12]} from "
               f"{old[-1].source_url}; now {frontmatter.tree_hash(skill_dir)[:12]}), so that pin no longer "
               "applies - find out what changed before pinning again." if old else "")
    return (f"{purpose} DENIED: {skill_dir} is untrusted (deny by default).{changed} A clean static scan does NOT "
            "make a skill safe - the scanner is advisory. Review EVERY file of the skill, then pin this exact "
            "content with "
            f"`{_P()} trust add {shlex.quote(str(skill_dir))} --source {src_arg} [--commit <40-hex sha>]`; any "
            "later byte change voids the pin.")
